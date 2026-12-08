"""Provision and renew the optional LAN HTTPS certificate via DNS-01."""
from __future__ import annotations

import hashlib
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

import remote_access as access
import remote_dns
import release_manager

PROVIDERS = {
    'duckdns': ('DuckDNS', 'DUCKDNS_TOKEN', ('duckdns.org',), False),
    'cloudflare': ('Cloudflare', 'CF_DNS_API_TOKEN', (), True),
    'desec': ('deSEC', 'DESEC_TOKEN', ('dedyn.io',), True),
    'digitalocean': ('DigitalOcean', 'DO_AUTH_TOKEN', (), True),
}
AGREEMENT_URL = 'https://letsencrypt.org/repository/#let-s-encrypt-subscriber-agreement'
DIRECTORY = 'https://acme-v02.api.letsencrypt.org/directory'
REQUEST_TIMEOUT = 240
HTTP_TIMEOUT = 20
CONTACTING = 'Contacting Let’s Encrypt to request the certificate…'
PUBLISHING = 'Publishing the DNS verification record through your provider…'
VERIFYING = 'Waiting for the DNS verification record to propagate…'
FINALIZING = 'DNS verified. Waiting for Let’s Encrypt to issue the certificate…'


class SetupError(ValueError):
    """An error safe to display without exposing provider credentials."""


def _lego_supported(executable):
    try:
        version = subprocess.run([executable,'--version'],capture_output=True,encoding='utf-8',
                                 errors='replace',timeout=5,check=True)
    except (OSError,subprocess.SubprocessError):
        return False
    return bool(re.search(r'\bversion\s+v?5\.',version.stdout,re.I))


def _lego_in_next_deployment():
    ostree = shutil.which('rpm-ostree')
    if not ostree:
        return False
    try:
        report = subprocess.run([ostree,'status','--json'],capture_output=True,text=True,
                                timeout=5,check=True)
        default, *_ = json.loads(report.stdout)['deployments']
        return default.get('booted') is False and 'lego' in default.get('requested-packages',[])
    except (OSError,ValueError,TypeError,AttributeError,KeyError,subprocess.SubprocessError):
        return False


def status():
    executable = shutil.which('lego')
    if executable and _lego_supported(executable):
        state, message = 'ready', 'Certificate support is ready.'
    elif _lego_in_next_deployment():
        state, message = 'restart', 'Restart Bazzite to activate certificate support.'
    elif executable:
        state, message = 'update', 'Update the system to Lego 5 to use automatic HTTPS setup.'
    else:
        state, message = 'missing', 'Set up HTTPS installs the missing certificate support.'
    return {'available': state == 'ready', 'state': state, 'message': message,'port':access.https_port(),
            'providers': {provider: name for provider, (name, _, _, _) in PROVIDERS.items()},
            'domains': {provider: {'suffixes': suffixes, 'custom': custom}
                        for provider, (_, _, suffixes, custom) in PROVIDERS.items()}}


def _hostname_input(value):
    if not isinstance(value, str):
        raise SetupError('Enter your DNS name.')
    value = value.strip().lower()
    raw = re.fullmatch(r'(?:(?:https?)://)?([a-z0-9.-]+)(?::([0-9]{1,5}))?/?', value)
    if not raw or len(value) > 272 or (raw[2] is not None and not 1 <= int(raw[2]) <= 65535):
        raise SetupError('Enter a DNS name or an HTTP(S) address without a path.')
    return raw[1].removesuffix('.')


def complete_hostname(provider, value, suffix=None, *, infer=False):
    """Use one validator for live preview, certificate issuance and renewal."""
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise SetupError('Choose a DNS provider.')
    hostname = _hostname_input(value)
    if infer and '.' in hostname:
        suffix = None
    _, _, suffixes, custom = PROVIDERS[provider]
    if suffix is None:
        suffix = next((domain for domain in suffixes if hostname.endswith('.' + domain)), '')
        if not suffix and (not custom or '.' not in hostname) and len(suffixes) == 1:
            suffix = suffixes[0]
    if suffix not in suffixes and (suffix != '' or not custom):
        raise SetupError('Choose a DNS suffix supported by the selected provider.')
    if suffix:
        label = hostname.removesuffix('.' + suffix)
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label):
            raise SetupError('Enter a single subdomain for ' + suffix + '.')
        hostname = label + '.' + suffix
    if not access.setup_hostname(hostname):
        raise SetupError('Enter a valid DNS hostname from the selected provider.')
    return hostname


def preview(data):
    provider = data.get('provider')
    try:
        hostname = complete_hostname(provider, data.get('hostname'), data.get('suffix'),
                                     infer=data.get('infer') is True)
    except SetupError:
        return {'hostname': '', 'suffix': None}
    domains = PROVIDERS[provider][2]
    suffix = next((domain for domain in domains if hostname.endswith('.' + domain)), '')
    return {'hostname': hostname, 'suffix': suffix}


def request(data):
    provider = data.get('provider')
    hostname = data.get('hostname')
    token = data.get('token')
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise SetupError('Choose a DNS provider.')
    if data.get('confirmed') is not True:
        raise SetupError('Confirm the Let’s Encrypt subscriber agreement to continue.')
    hostname = complete_hostname(provider, hostname, data.get('suffix'))
    if not isinstance(token, str):
        raise SetupError('Enter the DNS API token.')
    token = token.strip()
    if not re.fullmatch(r'[!-~]{12,1024}', token):
        raise SetupError('Enter the DNS API token from your provider.')
    return provider, hostname, token


def local_address(hostname):
    """Accept an unambiguous IPv4 DNS answer owned by this PC."""
    try:
        records = socket.getaddrinfo(hostname, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except OSError:
        raise SetupError('This PC could not resolve the DNS name. Check the DNS record and try again.') from None
    addresses = {record[4][0] for record in records}
    if len(addresses) == 1:
        address = addresses.pop()
        if access.private_ipv4(address):
            try:
                with socket.socket() as probe:
                    probe.bind((address, 0))
                return address
            except OSError:
                pass
    raise SetupError('The DNS name must point to one private IPv4 address on this PC. Check the local DNS record.')


def publish_lan_address(provider, hostname, address, token):
    if not access.private_ipv4(address):
        raise SetupError('Choose this PC’s private LAN IPv4 address.')
    try:
        with socket.socket() as probe:
            probe.bind((address,0))
    except OSError:
        raise SetupError('The selected LAN address is no longer active on this PC. Refresh and retry.') from None
    directory = profile_dir(provider,hostname)
    ownership_path = directory/'lan-dns.json'
    if provider == 'duckdns':
        remote_dns.publish(provider,hostname,address,token)
    else:
        ownership = access.read(ownership_path,{})
        record = remote_dns.publish(provider,hostname,address,token,ownership or None)
        if record:
            _private_directory(directory)
            # Keep the working credential for recovery even if certificate issuance fails.
            access.write(ownership_path,{**record,'token':token})
    deadline = time.monotonic() + 35
    while True:
        try:
            if local_address(hostname) == address:
                return
        except SetupError:
            pass
        if time.monotonic() >= deadline:
            break
        time.sleep(2)
    public = remote_dns.public_ipv4_records(hostname)
    if public == {address}:
        raise SetupError(f'Public DNS points {hostname} to this PC, but the local resolver returns a different answer. '
                         'Check DNS rebinding protection or stale local cache. Allow this hostname in the resolver, '
                         'use a local DNS entry or select Tailscale HTTPS.')
    if public is not None:
        raise SetupError('The DNS provider accepted the update, but public DNS does not yet return just this PC’s '
                         'private address. Check propagation and the DNS record, then retry.')
    raise SetupError('The DNS provider accepted the update, but this PC could not verify local or public DNS. '
                     'Check the connection and local resolver, then retry.')


def refresh_lan_dns(config, address):
    host = urlsplit(config['endpoint']).hostname
    provider = config['acmeProvider']
    if host != complete_hostname(provider,host):
        raise SetupError('The saved DNS hostname is invalid.')
    secret = profile_dir(provider,host)/'dns-token'
    if not secret.is_file() or secret.is_symlink() or secret.stat().st_mode & 0o077:
        raise SetupError('The saved DNS token is unavailable.')
    publish_lan_address(provider,host,address,secret.read_text(encoding='ascii'))


def cleanup_lan_dns(root):
    retained = []
    directory = root/'remote-acme'
    if directory.is_symlink() or not directory.is_dir():
        return retained
    for provider in PROVIDERS:
        parent = directory/provider
        if parent.is_symlink():
            continue
        for path in parent.glob('*/lan-dns.json'):
            hostname = path.parent.name
            try:
                if path.parent.is_symlink() or complete_hostname(provider,hostname) != hostname:
                    raise SetupError('Unverified DNS profile')
                ownership = access.read(path,{})
                token = ownership.pop('token')
                if not isinstance(token,str) or not re.fullmatch(r'[!-~]{8,512}',token):
                    raise SetupError('Invalid ownership credential')
                remote_dns.restore(provider,hostname,token,ownership)
                path.unlink()
                print('Restored the managed DNS record for '+hostname+'.',flush=True)
            except (OSError,ValueError,TypeError,KeyError):
                retained.append(path)
    return retained



def profile_dir(provider, hostname):
    return access.ROOT / 'remote-acme' / provider / hostname


def _private_directory(path):
    release_manager._safe_parent(path / '.managed')
    path.chmod(0o700)


def _environment(provider, token_file):
    # Use known credentials and defaults even if the user's login has its own Lego profile.
    prefixes = ('LEGO_', 'DUCKDNS_', 'CLOUDFLARE_', 'CF_', 'DESEC_', 'DO_')
    env = {key: value for key, value in os.environ.items() if not key.startswith(prefixes)}
    env[PROVIDERS[provider][1] + '_FILE'] = str(token_file)
    return env


def _lego_progress(line):
    line = line.lower()
    if 'dns01: preparing to solve' in line:
        return PUBLISHING
    if 'dns01: trying to solve' in line or 'dns01: waiting for record propagation' in line:
        return VERIFYING
    if 'validations succeeded' in line or 'waiting for certificates' in line:
        return FINALIZING
    return None


def _lego_failure(lines, phase):
    # Lego can include provider credentials in URL query strings. Expose only
    # fixed messages matched against the diagnostic kept in memory.
    output = '\n'.join(lines).lower()
    if 'ratelimited' in output or 'too many certificates' in output or 'too many failed authorizations' in output:
        match = re.search(r'retry after (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} utc)', output)
        if match:
            return f'Let’s Encrypt reached a request limit. Retry after {match[1].upper()}.'
        return 'Let’s Encrypt reached a request limit. Wait before retrying.'
    if 'duckdns' in output and 'result (ko)' in output:
        return 'DuckDNS rejected the verification record. Check that the API token belongs to this DuckDNS subdomain.'
    if ('timed out' in output or 'timeout' in output or 'deadline exceeded' in output):
        if 'propagation' in output and phase == VERIFYING:
            return 'The DNS verification record did not propagate in time. Check the DNS provider and try again.'
        if phase == PUBLISHING:
            return 'The DNS provider did not respond in time. Check Internet access and retry.'
        return 'Let’s Encrypt did not respond in time. Check Internet access and retry.'
    if 'error presenting token' in output or 'invalid token' in output or phase == PUBLISHING:
        return 'The DNS provider could not publish the verification record. Check the DNS name and token permissions.'
    if phase == VERIFYING:
        return 'Let’s Encrypt could not verify the DNS record. Check public DNS for this hostname and retry.'
    return 'Certificate issuance failed. Check the DNS name and Internet access, then try again.'


def _retry_after(lines, now):
    output = '\n'.join(lines)
    limits = re.search(r'ratelimited|too many (?:certificates|failed authorizations|new orders)',output,re.I)
    candidates = []
    for value in re.findall(r'retry after (\d{4}-\d{2}-\d{2} \d\d:\d\d:\d\d UTC)',output,re.I):
        try:
            candidates.append(datetime.strptime(value.upper(),'%Y-%m-%d %H:%M:%S UTC').replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    for value in re.findall(r'retry-after:\s*([^\r\n]+)',output,re.I):
        try:
            candidates.append(now+int(value) if value.isdecimal() else parsedate_to_datetime(value).timestamp())
        except (ValueError,TypeError,OverflowError):
            continue
    return max(candidates,default=now+3600 if limits else 0)


def _delay_error(until):
    date = datetime.fromtimestamp(until,timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
    return SetupError(f'Let’s Encrypt reached a request limit. Retry after {date}.')


def _acme_failure(lines, phase, directory):
    until = _retry_after(lines,time.time())
    if until > time.time():
        access.write(directory/'retry-after.json',{'until':until})
        return _delay_error(until)
    return SetupError(_lego_failure(lines,phase))



def _run_lego(args, env, directory, progress):
    deadline = time.monotonic() + REQUEST_TIMEOUT
    phase = CONTACTING
    recent = deque(maxlen=24)
    if progress:
        progress(phase)

    def consume(raw):
        nonlocal phase
        line = raw.decode('utf-8', errors='replace')
        recent.append(line)
        next_phase = _lego_progress(line)
        if next_phase and next_phase != phase:
            phase = next_phase
            if progress:
                progress(phase)

    with subprocess.Popen(args, env=env, cwd=directory, umask=0o077, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                pending = b''
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(args, REQUEST_TIMEOUT)
                    chunk = os.read(process.stdout.fileno(), 8192)
                    if not chunk:
                        if pending:
                            consume(pending)
                        break
                    *lines, pending = (pending + chunk).split(b'\n')
                    for line in lines:
                        consume(line)
                    pending = pending[-16_384:]
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            raise _acme_failure([*recent, 'request timed out'],phase,directory) from None
        except BaseException:
            process.kill()
            raise
    if code:
        raise _acme_failure(recent,phase,directory)


def _lego_certificate(executable, provider, hostname, directory, token_file, *, progress=None, renewal=False):
    if not _lego_supported(executable):
        raise SetupError('Update the system to Lego 5 to use automatic HTTPS setup.')
    retry = directory/'retry-after.json'
    until = access.read(retry,{}).get('until',0)
    if type(until) in (int,float) and time.time() < until:
        raise _delay_error(until)
    env = _environment(provider, token_file)
    args = [executable,'renew' if renewal else 'run','--accept-tos','--server',DIRECTORY,'--path',str(directory),
            '--http-timeout',str(HTTP_TIMEOUT),'--dns',provider,'--domains',hostname]
    try:
        _run_lego(args, env, directory, progress)
        retry.unlink(missing_ok=True)
    except OSError:
        raise SetupError('The Manager could not run the certificate client. Check the installed certificate support.') from None


def _publish_certificate(hostname, directory):
    base = directory / 'lego/certificates'
    try:
        chain, key = (base / (hostname+'.crt')).read_bytes(), (base / (hostname+'.key')).read_bytes()
    except OSError:
        raise SetupError('The ACME client did not return a certificate and private key.') from None
    try:
        return access.publish_certificate(hostname,directory,chain,key)
    except ValueError as error:
        raise SetupError(str(error)) from None


def _valid_certificate(path, hostname):
    if not access.readable_file(path):
        return False
    try:
        # Validate the hostname, expiration and production trust chain before
        # treating an existing ACME certificate as reusable.
        access.tls_context({'certificate':str(path),'key':str(path)})
        result = subprocess.run(['openssl','verify','-verify_hostname',hostname,
                                 '-untrusted',str(path),str(path)],capture_output=True,timeout=5)
        return result.returncode == 0
    except (OSError,ValueError,subprocess.SubprocessError):
        return False



def provision(provider, hostname, token, *, progress=None):
    directory = profile_dir(provider,hostname)
    _private_directory(directory)
    cached = directory/'server.pem'
    if _valid_certificate(cached,hostname):
        if progress:
            progress('Using the existing trusted certificate…')
        release_manager._atomic_bytes(directory/'dns-token',token.encode('ascii'),0o600)
        return cached
    executable = shutil.which('lego')
    if not executable:
        raise SetupError('Install certificate support with the BSM Remote component first.')
    work = directory/'lego'
    _private_directory(work)
    renewal = (work/'certificates'/(hostname+'.crt')).is_file()
    with tempfile.NamedTemporaryFile(dir=directory) as secret:
        secret.write(token.encode('ascii'))
        secret.flush()
        _lego_certificate(executable,provider,hostname,work,Path(secret.name),progress=progress,renewal=renewal)
    path = _publish_certificate(hostname,directory)
    release_manager._atomic_bytes(directory/'dns-token',token.encode('ascii'),0o600)
    return path


def renew(config):
    provider = config.get('acmeProvider')
    hostname = urlsplit(config['endpoint']).hostname
    try:
        if not hostname or hostname != complete_hostname(provider, hostname):
            return False
    except SetupError:
        return False
    directory = profile_dir(provider,hostname)
    if any(config[key] != str(directory/'server.pem') for key in ('certificate','key')):
        return False
    try:
        valid = subprocess.run(['openssl','x509','-checkend',str(30*24*60*60),
                                '-noout','-in',config['certificate']],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
    except (OSError,subprocess.SubprocessError):
        raise SetupError('Certificate support is unavailable for renewal.') from None
    if valid.returncode == 0:
        return False
    executable = shutil.which('lego')
    if not executable:
        raise SetupError('Certificate support is unavailable for renewal.')
    with release_manager.installation_lock():
        if not access.active_config(config):
            return False
        secret = directory/'dns-token'
        if secret.is_symlink() or not secret.is_file() or secret.stat().st_mode & 0o077:
            raise SetupError('The stored DNS API token is unavailable.')
        before = hashlib.sha256((directory/'server.pem').read_bytes()).digest()
        _lego_certificate(executable,provider,hostname,directory/'lego',secret,renewal=True)
        pem = _publish_certificate(hostname,directory)
        return hashlib.sha256(pem.read_bytes()).digest() != before
