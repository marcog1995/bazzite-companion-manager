"""Provision and renew the optional LAN HTTPS certificate via DNS-01."""
from __future__ import annotations

import hashlib
from collections import deque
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
        state, message = 'missing', 'Install certificate support to use automatic HTTPS setup.'
    return {'available': state == 'ready', 'state': state, 'message': message,'port':access.DEFAULT_PORT,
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
    remote_dns.publish(provider,hostname,address,token)
    deadline = time.monotonic() + 35
    while True:
        try:
            if local_address(hostname) == address:
                return
        except SetupError:
            pass
        if time.monotonic() >= deadline:
            raise SetupError('The DNS record was updated, but this network does not resolve it to the selected PC address. Check DNS cache or rebind protection. Use a resolver exception for this hostname or Local HTTP.')
        time.sleep(2)


def refresh_lan_dns(config, address):
    host = urlsplit(config['endpoint']).hostname
    provider = config['acmeProvider']
    if host != complete_hostname(provider,host):
        raise SetupError('The saved DNS hostname is invalid.')
    secret = profile_dir(provider,host)/'dns-token'
    if not secret.is_file() or secret.is_symlink() or secret.stat().st_mode & 0o077:
        raise SetupError('The saved DNS token is unavailable.')
    publish_lan_address(provider,host,address,secret.read_text(encoding='ascii'))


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
            raise SetupError(_lego_failure([*recent, 'request timed out'], phase)) from None
        except BaseException:
            process.kill()
            raise
    if code:
        raise SetupError(_lego_failure(recent, phase))


def _lego_certificate(executable, provider, hostname, directory, token_file, *, progress=None):
    if not _lego_supported(executable):
        raise SetupError('Update the system to Lego 5 to use automatic HTTPS setup.')
    env = _environment(provider, token_file)
    args = [executable,'run','--accept-tos','--server',DIRECTORY,'--path',str(directory),
            '--http-timeout',str(HTTP_TIMEOUT),'--dns',provider,'--domains',hostname]
    try:
        _run_lego(args, env, directory, progress)
    except OSError:
        raise SetupError('The Manager could not run the certificate client. Check the installed certificate support.') from None


def _publish_certificate(hostname, directory):
    base = directory / 'lego/certificates'
    try:
        chain, key = (base / (hostname+'.crt')).read_bytes(), (base / (hostname+'.key')).read_bytes()
    except OSError:
        raise SetupError('The ACME client did not return a certificate and private key.') from None
    if not 0 < len(chain) <= 512_000 or not 0 < len(key) <= 64_000:
        raise SetupError('The ACME client returned an invalid certificate.')
    pem = chain.rstrip(b'\n')+b'\n'+key
    target = directory / 'server.pem'
    # Publish both parts as one private atomic file. The listener can always
    # reload the last verified pair, even if Lego fails midway through renewal.
    with tempfile.NamedTemporaryFile(dir=directory) as candidate:
        candidate.write(pem)
        candidate.flush()
        try:
            access.tls_context({'certificate':candidate.name,'key':candidate.name})
            result = subprocess.run(['openssl','verify','-verify_hostname',hostname,
                                     '-untrusted',candidate.name,candidate.name],
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        except (OSError,ValueError,subprocess.SubprocessError):
            raise SetupError('Could not verify the issued HTTPS certificate.') from None
        if result.returncode:
            raise SetupError('The issued certificate is not trusted for this DNS name.')
    if not target.is_file() or target.is_symlink() or target.read_bytes() != pem or target.stat().st_mode & 0o077:
        release_manager._atomic_bytes(target,pem,0o600)
    return target


def provision(provider, hostname, token, *, progress=None):
    executable = shutil.which('lego')
    if not executable:
        raise SetupError('Install certificate support with the BSM Remote component first.')
    directory = profile_dir(provider,hostname)
    _private_directory(directory)
    _private_directory(directory / 'lego')
    with tempfile.NamedTemporaryFile(dir=directory) as secret:
        secret.write(token.encode('ascii'))
        secret.flush()
        _lego_certificate(executable,provider,hostname,directory/'lego',Path(secret.name),progress=progress)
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
        if access.settings() != config:
            return False
        secret = directory/'dns-token'
        if secret.is_symlink() or not secret.is_file() or secret.stat().st_mode & 0o077:
            raise SetupError('The stored DNS API token is unavailable.')
        before = hashlib.sha256((directory/'server.pem').read_bytes()).digest()
        _lego_certificate(executable,provider,hostname,directory/'lego',secret)
        pem = _publish_certificate(hostname,directory)
        return hashlib.sha256(pem.read_bytes()).digest() != before
