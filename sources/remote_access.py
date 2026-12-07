"""Desktop administration and credentials for the unified BSM Remote API (HTTP and HTTPS)."""
from __future__ import annotations

import base64
import ctypes
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
import uuid
from contextlib import contextmanager

import release_manager

ROOT = Path.home() / '.config/bazzite-shortcuts-manager'
SETTINGS = ROOT / 'remote-settings.json'
DEVICES = ROOT / 'remote-devices.json'
INVITE = ROOT / 'remote-invite.json'
UNIT = 'bazzite-shortcuts-lan.service'
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
LAN_NETWORKS = tuple(map(ipaddress.IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
TAILSCALE_NETWORK = ipaddress.IPv4Network('100.64.0.0/10')
DEFAULT_PORT = 8766
LETS_ENCRYPT_LIVE = Path('/etc/letsencrypt/live')
STATIC = release_manager.REMOTE_ASSETS


@contextmanager
def pairing_lock():
    with (release_manager.runtime_dir() / 'bsm-remote-pairing.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read(path, default):
    if path.is_symlink():
        raise ValueError('Unsafe BSM Remote configuration path')
    if not path.exists():
        return default
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError('BSM Remote configuration must be a private regular file')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Invalid BSM Remote configuration')
    return value


def write(path, data):
    if ROOT.is_symlink() or path.is_symlink():
        raise ValueError('Unsafe BSM Remote configuration path')
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    release_manager._atomic_bytes(path, json.dumps(data, ensure_ascii=False).encode(), 0o600)


def settings():
    config = read(SETTINGS, {})
    config.pop('mac', None)
    config.pop('remoteOnly', None)
    return config


def devices():
    return read(DEVICES, {})


def digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 64 or not value.isprintable():
        raise ValueError('Enter a printable name of 1–64 characters')
    return value.strip()


def https_url(value, *, origin=False):
    if not isinstance(value, str) or len(value) > 320 or not value.isascii():
        raise ValueError('Enter a valid HTTPS address')
    parts = urlsplit(value)
    try:
        ipaddress.ip_address(parts.hostname or '')
    except ValueError:
        pass
    else:
        raise ValueError('Use the DNS hostname from the certificate')
    if (parts.scheme != 'https' or not HOST.fullmatch(parts.hostname or '') or
            parts.hostname.endswith(('.local', '.localhost', '.internal')) or
            parts.netloc != parts.hostname + (f':{parts.port}' if parts.port and parts.port != 443 else '') or
            parts.query or parts.fragment or any(ord(c) <= 32 for c in value) or
            parts.path and (origin or not re.fullmatch(r'/(?:[A-Za-z0-9_-]+/)*', parts.path))):
        raise ValueError('Use a canonical HTTPS address with a public DNS name (add a trailing slash to the app path)')
    return value


def http_url(value, *, origin=False):
    if not isinstance(value, str) or len(value) > 320 or not value.isascii():
        raise ValueError('Enter a valid private LAN HTTP address')
    parts = urlsplit(value)
    if not private_ipv4(parts.hostname or ''):
        raise ValueError('Instant LAN HTTP requires this PC’s private IPv4 address')
    if (parts.scheme != 'http' or parts.username or parts.password or
            not parts.port or parts.port < 1024 or parts.port > 65535 or
            parts.netloc != f'{parts.hostname}:{parts.port}' or
            parts.query or parts.fragment or any(ord(c) <= 32 for c in value) or
            (origin and parts.path) or (not origin and parts.path not in ('', '/'))):
        raise ValueError('Use a canonical private LAN HTTP address on a port above 1023')
    return value


def tls_context(config):
    for key in ('certificate', 'key'):
        path = Path(config[key])
        if not path.is_absolute() or not path.is_file():
            raise ValueError('Certificate and key must be readable absolute file paths')
        if key == 'key' and path.stat().st_mode & 0o077:
            raise ValueError('The TLS private key must have mode 0600 or stricter')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config['certificate'], config['key'], password=lambda: '')
    return context


def private_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return any(address in network for network in LAN_NETWORKS)


def tailscale_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return address in TAILSCALE_NETWORK


def setup_hostname(value):
    try:
        https_url(f'https://{value}:{DEFAULT_PORT}', origin=True)
    except ValueError:
        return ''
    return value if not value.endswith(('.lan', '.home.arpa', '.test', '.invalid', '.example')) else ''


def readable_file(path):
    return os.access(path, os.R_OK) and path.is_file()


def certificate_names(path):
    openssl = shutil.which('openssl')
    if not openssl or not readable_file(path):
        return ()
    try:
        result = subprocess.run([openssl, 'x509', '-in', str(path), '-noout', '-ext', 'subjectAltName'],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                timeout=2, check=True)
    except (OSError, subprocess.SubprocessError):
        return ()
    return tuple(dict.fromkeys(re.findall(r'dns:([^,\s]+)', result.stdout.lower())))


def certificate_matches(hostname, names):
    return hostname in names or any(name.startswith('*.') and hostname.partition('.')[2] == name[2:]
                                    for name in names)


def setup_defaults(lan_ip):
    """Suggest local values without changing the network or saving settings."""
    hostname = socket.gethostname().rstrip('.')
    pc_name = ''.join(char for char in hostname.split('.')[0] if char.isprintable())[:64].strip()
    dns_name = setup_hostname(hostname.lower())
    tls = ROOT / 'remote-tls'
    candidates = [tls / 'imported', tls]
    live = LETS_ENCRYPT_LIVE
    if dns_name:
        candidates.append(live / dns_name)
    try:
        accessible = [path for path in live.iterdir()
                      if all(readable_file(path / name) for name in ('fullchain.pem', 'privkey.pem'))]
    except OSError:
        accessible = []
    if len(accessible) == 1:
        candidates.extend(accessible)
    tls_dir = next((path for path in candidates
                    if all(readable_file(path / name) for name in ('fullchain.pem', 'privkey.pem'))), tls)
    certificate, key = tls_dir / 'fullchain.pem', tls_dir / 'privkey.pem'
    names = certificate_names(certificate)
    if names and not certificate_matches(dns_name, names):
        names = [name for name in names if setup_hostname(name)]
        dns_name = names[0] if len(names) == 1 else ''

    static = app_directory()
    bind = lan_ip if private_ipv4(lan_ip) else ''
    endpoint = f'https://{dns_name or "<dns-name>"}:{DEFAULT_PORT}'
    hints = []
    if not bind:
        hints.append('Enter the private IPv4 address of your Wi-Fi or Ethernet connection under Advanced settings.')
    if not dns_name:
        hints.append('Enter the DNS name on your trusted certificate. It must point to this PC on your LAN.')
    if not readable_file(certificate) or not readable_file(key):
        hints.append('Use Automatic HTTPS setup to obtain a trusted certificate. You can also use an existing certificate here.')
    if not addon_installed():
        hints.append('Install BSM Remote under Optional interfaces to deploy the phone app.')
    return {'name': pc_name or 'Bazzite PC', 'bind': bind, 'endpoint': endpoint, 'app': endpoint + '/',
            'certificate': str(certificate), 'key': str(key),
            'staticDirectory': str(static)}, hints


def app_directory():
    return Path.home() / '.local/share/bazzite-shortcuts-manager/remote-app'


def addon_installed():
    directory = app_directory()
    return not directory.is_symlink() and (directory / 'index.html').is_file() and (directory / 'sw.js').is_file()


def certbot_pairs(dns_name, *, interactive=False, accept_single=False):
    live = LETS_ENCRYPT_LIVE
    try:
        hosts = sorted(path.name for path in live.iterdir() if setup_hostname(path.name))
    except FileNotFoundError:
        return []
    except PermissionError:
        if not interactive or not shutil.which('sudo'):
            return []
        print('Checking the local Let’s Encrypt store for a matching HTTPS certificate.', flush=True)
        try:
            result = subprocess.run(['sudo','--','/usr/bin/find',str(live),'-mindepth','1','-maxdepth','1',
                                     '-type','d','-printf','%f\n'],
                                    capture_output=True,text=True,timeout=120,check=True)
            hosts = sorted(name for name in result.stdout.splitlines() if setup_hostname(name))
        except (OSError,subprocess.SubprocessError):
            return []
    if dns_name in hosts:
        hosts = [dns_name]
    elif dns_name and not accept_single:
        return []
    if len(hosts) != 1:
        return []
    directory = live / hosts[0]
    return [(directory / 'fullchain.pem', directory / 'privkey.pem', interactive)]


def read_pem(path, elevated):
    try:
        return path.read_bytes()
    except PermissionError:
        if not elevated:
            raise
        # The caller only enables sudo for a known Certbot lineage.
        result = subprocess.run(['sudo','--','/usr/bin/cat',str(path)],capture_output=True,timeout=120,check=True)
        return result.stdout


def import_addon_tls(config, *, interactive=False):
    root = ROOT / 'remote-tls'
    target = root / 'imported'
    endpoint_name = urlsplit(config.get('endpoint','')).hostname or ''
    dns_name = setup_hostname(endpoint_name or socket.gethostname().rstrip('.').lower())
    pairs = []
    if config.get('certificate') and config.get('key'):
        pairs.append((Path(config['certificate']), Path(config['key']), False))
    pairs.append((root / 'fullchain.pem',root / 'privkey.pem',False))
    if dns_name:
        for folder in (dns_name+'_ecc', dns_name):
            directory = Path.home() / '.acme.sh' / folder
            pairs.append((directory / 'fullchain.cer',directory / (dns_name+'.key'),False))
    pairs.extend(certbot_pairs(dns_name,interactive=interactive,accept_single=not endpoint_name))
    for certificate, key, elevated in pairs:
        if (certificate,key) == (target / 'fullchain.pem',target / 'privkey.pem'):
            continue
        try:
            chain, private_key = read_pem(certificate,elevated), read_pem(key,elevated)
            if not (0 < len(chain) <= 512_000 and 0 < len(private_key) <= 64_000):
                continue
            with tempfile.TemporaryDirectory(prefix='bsm-remote-tls-') as staged:
                files = Path(staged)
                (files / 'fullchain.pem').write_bytes(chain)
                (files / 'privkey.pem').write_bytes(private_key)
                (files / 'privkey.pem').chmod(0o600)
                tls_context({'certificate':str(files / 'fullchain.pem'),'key':str(files / 'privkey.pem')})
                names = certificate_names(files / 'fullchain.pem')
                if endpoint_name and names and not certificate_matches(endpoint_name, names):
                    continue
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        release_manager._atomic_bytes(target / 'fullchain.pem',chain,0o600)
        release_manager._atomic_bytes(target / 'privkey.pem',private_key,0o600)
        return {'certificate':str(target / 'fullchain.pem'),'key':str(target / 'privkey.pem')}
    return {}


def install_addon(source, *, interactive=False):
    config = settings()
    for name in (*STATIC,'LICENSE'):
        path = source / name
        if not path.is_file() or path.is_symlink():
            raise ValueError('Missing BSM Remote package file: ' + name)
    target = app_directory()
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError('Unsafe BSM Remote installation directory')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.remote-app-', dir=target.parent) as stage:
        staged = Path(stage) / 'app'
        backup = Path(stage) / 'previous'
        for name in (*STATIC,'LICENSE'):
            release_manager._atomic_bytes(staged / name, (source / name).read_bytes())
        if target.exists():
            target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            if backup.exists():
                backup.rename(target)
            raise
    raw_settings = read(SETTINGS, {})
    if 'mac' in raw_settings or 'remoteOnly' in raw_settings:
        write(SETTINGS, config)
    if config.get('transport') == 'http':
        if config.get('staticDirectory'):
            write(SETTINGS, {**config, 'staticDirectory': str(app_directory())})
        return False
    if config.get('acmeProvider') or config.get('tlsProvider') == 'tailscale':
        # Renewals keep using the managed certificate across component updates.
        return all(readable_file(Path(config.get(name, ''))) for name in ('certificate','key'))
    tls = import_addon_tls(config,interactive=interactive)
    if config.get('staticDirectory'):
        # Keep the existing hostname and pairing while updating the local app.
        write(SETTINGS,{**config,**tls,'staticDirectory':str(app_directory())})
    return bool(tls or readable_file(ROOT / 'remote-tls/imported/fullchain.pem'))


def configure(data):
    transport = data.get('transport', 'https')
    if transport not in ('http', 'https'):
        raise ValueError('Choose HTTP or HTTPS transport')
    tls_provider = data.get('tlsProvider', '')
    if tls_provider not in ('', 'tailscale'):
        raise ValueError('Unsupported HTTPS certificate provider')
    if tls_provider and transport != 'https':
        raise ValueError('Tailscale mode requires HTTPS transport')
    bind = ipaddress.IPv4Address(data.get('bind', ''))
    if tls_provider == 'tailscale':
        if not tailscale_ipv4(bind):
            raise ValueError('Choose this PC’s Tailscale IPv4 address (100.64.0.0/10)')
        try:
            with socket.socket() as local_probe:
                local_probe.bind((str(bind), 0))
        except OSError as error:
            raise ValueError('The Tailscale IPv4 address must belong to an active local interface on this PC') from error
    elif not private_ipv4(bind):
        raise ValueError('Choose this PC’s private IPv4 address')
    if transport == 'http':
        endpoint = http_url(data.get('endpoint') or f'http://{bind}:{DEFAULT_PORT}', origin=True)
        endpoint_parts = urlsplit(endpoint)
        if endpoint_parts.hostname != str(bind):
            raise ValueError('The Instant LAN HTTP address must match this PC’s private IPv4 address')
        port = endpoint_parts.port
        app = http_url(data.get('app') or endpoint + '/')
        app_parts = urlsplit(app)
        origin = f'http://{app_parts.netloc}'
        if origin != endpoint or app_parts.path != '/':
            raise ValueError('Instant LAN HTTP serves BSM Remote from the same origin root')
        static_dir = data.get('staticDirectory') or str(app_directory())
        static = Path(static_dir)
        if not static.is_absolute() or not (static / 'index.html').is_file():
            raise ValueError('Install BSM Remote under Optional interfaces first')
        config = {'enabled': True, 'transport': 'http', 'endpoint': endpoint, 'app': app,
                  'origin': origin, 'bind': str(bind), 'name': label(data.get('name')),
                  'certificate': '', 'key': '', 'staticDirectory': str(static)}
    else:
        endpoint = https_url(data.get('endpoint'), origin=True)
        app = https_url(data.get('app'))
        endpoint_parts = urlsplit(endpoint)
        port = endpoint_parts.port or 443
        if port < 1024:
            raise ValueError('Choose this PC’s local IPv4 address and an HTTPS port above 1023')
        if tls_provider == 'tailscale' and not (endpoint_parts.hostname or '').endswith('.ts.net'):
            raise ValueError('Tailscale HTTPS requires a *.ts.net MagicDNS hostname')
        app_parts = urlsplit(app)
        origin = f'https://{app_parts.netloc}'
        config = {'enabled': True, 'transport': 'https', 'endpoint': endpoint, 'app': app, 'origin': origin,
                  'bind': str(bind), 'name': label(data.get('name')),
                  'certificate': data.get('certificate', ''), 'key': data.get('key', ''),
                  'staticDirectory': data.get('staticDirectory', '')}
        if tls_provider:
            config['tlsProvider'] = tls_provider
        if origin == endpoint:
            static = Path(config['staticDirectory'])
            if app_parts.path not in ('', '/') or not static.is_absolute() or not (static / 'index.html').is_file():
                raise ValueError('Same-origin hosting needs the installed BSM Remote app directory')
        elif config['staticDirectory']:
            raise ValueError('A local static directory requires the PWA address to match the endpoint')
        tls_context(config)
    old = settings()
    old_port = urlsplit(old.get('endpoint', '')).port or (80 if old.get('transport') == 'http' else 443)
    if not old.get('enabled') or (old.get('bind'), old_port) != (config['bind'], port):
        try:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind((str(bind), port))
        except OSError as error:
            raise ValueError('Cannot bind the configured LAN address and port') from error
    return config


def public_settings(*, lan_ip=None):
    config = settings()
    result = {'config': config, 'installed': addon_installed(), 'devices': [
        {'id': key, 'name': entry['name'], 'scopes': entry['scopes']}
        for key, entry in devices().items()
    ], 'qrAvailable': qr_library() is not None}
    if lan_ip is not None:
        bind = lan_ip if private_ipv4(lan_ip) else ''
        result['lanIp'] = bind
        result['httpEndpoint'] = f'http://{bind}:{DEFAULT_PORT}' if bind else ''
        result['httpApp'] = f'http://{bind}:{DEFAULT_PORT}/' if bind else ''
        if not {'name', 'bind', 'endpoint', 'app', 'certificate', 'key', 'staticDirectory'} <= config.keys():
            result['defaults'], result['setupHints'] = setup_defaults(lan_ip)
    return result


def qr_library():
    try:
        return ctypes.CDLL('libqrencode.so.4')
    except OSError:
        return None


def qr_matrix(value):
    library = qr_library()
    if library is None:
        return []
    class Code(ctypes.Structure):
        _fields_ = [('version', ctypes.c_int), ('width', ctypes.c_int),
                    ('data', ctypes.POINTER(ctypes.c_ubyte))]
    library.QRcode_encodeString8bit.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    library.QRcode_encodeString8bit.restype = ctypes.POINTER(Code)
    library.QRcode_free.argtypes = [ctypes.POINTER(Code)]
    code = library.QRcode_encodeString8bit(value.encode('ascii'), 0, 1)
    if not code:
        return []
    try:
        width = code.contents.width
        return [[code.contents.data[y * width + x] & 1 for x in range(width)] for y in range(width)]
    finally:
        library.QRcode_free(code)


def invite(request, *, owner=None):
    code = secrets.token_urlsafe(32)
    scopes = ['configuration'] + [name for name in ('control', 'clipboard', 'custom') if request.get(name) is True]
    with pairing_lock():
        config = settings()
        if config.get('enabled') is not True:
            raise ValueError('Enable BSM Remote first')
        payload = {'endpoint': config['endpoint'], 'name': config['name']}
        def link(data):
            encoded = base64.urlsafe_b64encode(json.dumps(data, ensure_ascii=True, separators=(',', ':')).encode())
            return config['app'] + '#pair=' + encoded.decode().rstrip('=')
        manual = link(payload)
        qr = qr_matrix(link({**payload, 'code': code}))
        record = {'digest': digest(code), 'expires': time.time() + 300, 'scopes': scopes}
        if owner:
            record['owner'] = digest(owner)
        write(INVITE, record)
    return {'code': code, 'link': manual, 'qr': qr}


def cancel_invite(code):
    if not isinstance(code, str) or not TOKEN.fullmatch(code):
        raise ValueError('Invalid pairing code')
    clear_invite('digest', code)


def clear_invite(field=None, value=None):
    with pairing_lock():
        record = read(INVITE, {})
        if field is None or hmac.compare_digest(record.get(field, ''), digest(value)):
            INVITE.unlink(missing_ok=True)


def redeem(code, name):
    name = label(name)
    if not isinstance(code, str) or not TOKEN.fullmatch(code):
        raise PermissionError
    with pairing_lock():
        record = read(INVITE, {})
        if record.get('expires', 0) <= time.time() or not hmac.compare_digest(record['digest'], digest(code)):
            raise PermissionError
        registered = devices()
        if len(registered) >= 32:
            raise ValueError('Device limit reached. Revoke a device in the Manager.')
        INVITE.unlink()
        key = uuid.uuid4().hex
        token = secrets.token_urlsafe(32)
        registered[key] = {'name': name, 'digest': digest(token), 'scopes': record['scopes']}
        write(DEVICES, registered)
    return {'device': key, 'token': token, 'scopes': record['scopes']}


def authorize(header):
    key, separator, token = header.removeprefix('Bearer ').partition('.')
    if (not header.startswith('Bearer ') or not separator or
            not re.fullmatch(r'[0-9a-f]{32}', key) or not TOKEN.fullmatch(token)):
        raise PermissionError
    device = devices().get(key)
    if not device or not hmac.compare_digest(device['digest'], digest(token)):
        raise PermissionError
    return key, device['scopes']


def revoke(key):
    with pairing_lock():
        registered = devices()
        if not isinstance(key, str) or key not in registered:
            raise ValueError('Choose a paired device')
        del registered[key]
        write(DEVICES, registered)
