"""Provision and renew the optional LAN HTTPS certificate via DNS-01."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import remote_access as access
import release_manager

PROVIDERS = {
    'duckdns': ('DuckDNS', 'DUCKDNS_TOKEN', ('duckdns.org',), False),
    'cloudflare': ('Cloudflare', 'CF_DNS_API_TOKEN', (), True),
    'desec': ('deSEC', 'DESEC_TOKEN', ('dedyn.io',), True),
    'digitalocean': ('DigitalOcean', 'DO_AUTH_TOKEN', (), True),
}
AGREEMENT_URL = 'https://letsencrypt.org/repository/#let-s-encrypt-subscriber-agreement'
DIRECTORY = 'https://acme-v02.api.letsencrypt.org/directory'
DOH_ENDPOINTS = (
    'https://cloudflare-dns.com/dns-query',
    'https://dns.google/resolve',
)
API_TIMEOUT = 10
DOH_TIMEOUT = 5
MAX_API_BYTES = 262_144
RECORD_ID = re.compile(r'[A-Za-z0-9_-]{8,128}')
TOKEN_PATTERN = re.compile(r'[!-~]{12,1024}')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _https_request(method, url, *, headers=None, json_body=None, timeout=API_TIMEOUT):
    """Run one strict-TLS HTTPS request without following redirects or leaking secrets."""
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.netloc:
        raise SetupError('Refused non-HTTPS DNS API request.')
    request_headers = {'User-Agent': 'Bazzite-Shortcuts-Manager', **(headers or {})}
    payload = None
    if json_body is not None:
        payload = json.dumps(json_body).encode('utf-8')
        request_headers.setdefault('Content-Type', 'application/json')
    req = Request(url, data=payload, headers=request_headers, method=method)
    opener = build_opener(_NoRedirect, urllib_https_handler())
    try:
        with opener.open(req, timeout=timeout) as response:
            status_code = getattr(response, 'status', 200)
            body = response.read(MAX_API_BYTES + 1)
    except HTTPError as exc:
        body = b''
        try:
            body = exc.read(4096)
        except OSError:
            pass
        return exc.code, body
    except (URLError, OSError, TimeoutError):
        return 0, b''
    if len(body) > MAX_API_BYTES:
        raise SetupError('The DNS provider returned an oversized response.')
    return status_code, body


def urllib_https_handler():
    from urllib.request import HTTPSHandler
    return HTTPSHandler(context=ssl.create_default_context())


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
    if not TOKEN_PATTERN.fullmatch(token):
        raise SetupError('Enter the DNS API token from your provider.')
    return provider, hostname, token


def _verify_local_private_ipv4(ipv4):
    if not isinstance(ipv4, str) or not access.private_ipv4(ipv4):
        raise SetupError('Choose a private LAN IPv4 address owned by this PC.')
    try:
        with socket.socket() as probe:
            probe.bind((ipv4, 0))
    except OSError:
        raise SetupError('The private LAN IPv4 address is not bound to an active interface on this PC.') from None
    return str(ipaddress.IPv4Address(ipv4))


def _parse_json(body, provider_name):
    try:
        return json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SetupError(f'{provider_name} returned an unexpected response while updating DNS.') from None


def _candidate_zones(hostname):
    labels = hostname.split('.')
    return ['.'.join(labels[i:]) for i in range(len(labels) - 1)]


def _publish_duckdns(hostname, token, ipv4):
    label = hostname.removesuffix('.duckdns.org')
    query = urlencode({'domains': label, 'token': token, 'ip': ipv4})
    code, body = _https_request('GET', f'https://www.duckdns.org/update?{query}')
    if code == 0:
        raise SetupError('Could not reach DuckDNS to publish the LAN IPv4 address. Check Internet access and retry.')
    text = body.decode('utf-8', errors='replace').strip()
    first = text.splitlines()[0].strip() if text else ''
    if code != 200 or first != 'OK':
        raise SetupError('DuckDNS rejected the automatic DNS A record update. Check the subdomain and API token.')


def _publish_desec(hostname, token, ipv4):
    headers = {'Authorization': f'Token {token}', 'Accept': 'application/json'}
    code, body = _https_request('GET', 'https://desec.io/api/v1/domains/', headers=headers)
    if code == 0:
        raise SetupError('Could not reach deSEC to publish the LAN IPv4 address. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('deSEC rejected the API token while updating DNS. Check token permissions.')
    if code != 200:
        raise SetupError('deSEC could not list domains while updating DNS. Check your account and retry.')
    domains = _parse_json(body, 'deSEC')
    if not isinstance(domains, list):
        raise SetupError('deSEC returned an unexpected domain list.')
    matched = None
    for item in domains:
        if not isinstance(item, dict):
            continue
        name = str(item.get('name', '')).strip().lower().rstrip('.')
        if name and (hostname == name or hostname.endswith('.' + name)):
            if matched is None or len(name) > len(matched[0]):
                matched = (name, item)
    if matched is None:
        raise SetupError(f'deSEC did not report a managed domain matching {hostname}. Check the domain name and token.')
    zone, zone_info = matched
    try:
        min_ttl = int(zone_info.get('minimum_ttl') or 3600)
    except (TypeError, ValueError):
        min_ttl = 3600
    ttl = max(60, min_ttl)
    subname = '' if hostname == zone else hostname[:-(len(zone) + 1)]
    url = f"https://desec.io/api/v1/domains/{quote(zone, safe='')}/rrsets/"
    payload = [{'subname': subname, 'type': 'A', 'ttl': ttl, 'records': [ipv4]}]
    code, _ = _https_request('PUT', url, headers=headers, json_body=payload)
    if code == 0:
        raise SetupError('Could not reach deSEC to save the DNS A record. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('deSEC denied permission to update the DNS A record. Check token permissions.')
    if code not in (200, 201):
        raise SetupError('deSEC rejected the automatic DNS A record update. Check the domain and token permissions.')


def _publish_cloudflare(hostname, token, ipv4):
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
    zone_id = None
    for candidate in _candidate_zones(hostname):
        code, body = _https_request('GET', f"https://api.cloudflare.com/client/v4/zones?{urlencode({'name': candidate})}",
                                    headers=headers)
        if code == 0:
            raise SetupError('Could not reach Cloudflare to publish the LAN IPv4 address. Check Internet access and retry.')
        if code in (401, 403):
            raise SetupError('Cloudflare rejected the API token. Ensure it has Zone Read and DNS Edit permissions.')
        if code != 200:
            raise SetupError('Cloudflare could not look up the DNS zone. Check the domain and token permissions.')
        data = _parse_json(body, 'Cloudflare')
        if not isinstance(data, dict) or data.get('success') is not True:
            continue
        for item in data.get('result') or []:
            if isinstance(item, dict) and str(item.get('name', '')).lower().rstrip('.') == candidate:
                raw_id = str(item.get('id', ''))
                if RECORD_ID.fullmatch(raw_id):
                    zone_id = raw_id
                    break
        if zone_id:
            break
    if not zone_id:
        raise SetupError(f'Cloudflare could not find a zone matching {hostname}. Check the domain name and token scope.')
    query = urlencode({'type': 'A', 'name': hostname})
    code, body = _https_request('GET', f'https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records?{query}',
                                headers=headers)
    if code == 0:
        raise SetupError('Could not reach Cloudflare to inspect existing DNS records. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('Cloudflare denied permission to read DNS records. Ensure the token includes DNS Edit scope.')
    if code != 200:
        raise SetupError('Cloudflare could not list DNS records for this zone.')
    data = _parse_json(body, 'Cloudflare')
    if not isinstance(data, dict) or data.get('success') is not True:
        raise SetupError('Cloudflare returned an error while listing DNS records.')
    matches = [item for item in (data.get('result') or [])
               if isinstance(item, dict) and item.get('type') == 'A'
               and str(item.get('name', '')).lower().rstrip('.') == hostname]
    if len(matches) > 1:
        raise SetupError(f'Multiple A records already exist for {hostname} in Cloudflare. Keep one A record or uncheck automatic DNS updates.')
    record_body = {'type': 'A', 'name': hostname, 'content': ipv4, 'ttl': 60, 'proxied': False}
    if len(matches) == 1:
        record_id = str(matches[0].get('id', ''))
        if not RECORD_ID.fullmatch(record_id):
            raise SetupError('Cloudflare returned an invalid DNS record identifier.')
        method = 'PUT'
        url = f'https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records/{record_id}'
    else:
        method = 'POST'
        url = f'https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records'
    code, body = _https_request(method, url, headers=headers, json_body=record_body)
    if code == 0:
        raise SetupError('Could not reach Cloudflare to save the DNS A record. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('Cloudflare denied permission to update DNS records. Ensure the token has DNS Edit scope.')
    if code not in (200, 201):
        raise SetupError('Cloudflare rejected the automatic DNS A record update.')
    result = _parse_json(body, 'Cloudflare')
    if not isinstance(result, dict) or result.get('success') is not True:
        raise SetupError('Cloudflare did not accept the automatic DNS A record update.')


def _publish_digitalocean(hostname, token, ipv4):
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
    code, body = _https_request('GET', 'https://api.digitalocean.com/v2/domains?per_page=200', headers=headers)
    if code == 0:
        raise SetupError('Could not reach DigitalOcean to publish the LAN IPv4 address. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('DigitalOcean rejected the API token while updating DNS. Check token write permissions.')
    if code != 200:
        raise SetupError('DigitalOcean could not list domains while updating DNS.')
    data = _parse_json(body, 'DigitalOcean')
    domains = data.get('domains') if isinstance(data, dict) else None
    if not isinstance(domains, list):
        raise SetupError('DigitalOcean returned an unexpected domain list.')
    zone = ''
    for item in domains:
        if not isinstance(item, dict):
            continue
        name = str(item.get('name', '')).strip().lower().rstrip('.')
        if name and (hostname == name or hostname.endswith('.' + name)) and len(name) > len(zone):
            zone = name
    if not zone:
        raise SetupError(f'DigitalOcean did not report a managed domain matching {hostname}. Check the domain name and token.')
    record_name = '@' if hostname == zone else hostname[:-(len(zone) + 1)]
    query = urlencode({'type': 'A', 'name': hostname})
    base_url = f"https://api.digitalocean.com/v2/domains/{quote(zone, safe='')}/records"
    code, body = _https_request('GET', f'{base_url}?{query}', headers=headers)
    if code == 0:
        raise SetupError('Could not reach DigitalOcean to inspect DNS records. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('DigitalOcean denied permission to read DNS records. Check token scope.')
    if code != 200:
        raise SetupError('DigitalOcean could not list DNS records for this domain.')
    data = _parse_json(body, 'DigitalOcean')
    records = data.get('domain_records') if isinstance(data, dict) else None
    if not isinstance(records, list):
        raise SetupError('DigitalOcean returned an unexpected DNS record list.')
    matches = [item for item in records
               if isinstance(item, dict) and item.get('type') == 'A'
               and (str(item.get('name', '')).lower() == record_name
                    or (record_name == '@' and str(item.get('name', '')).lower() in ('@', '', zone)))]
    if len(matches) > 1:
        raise SetupError(f'Multiple A records already exist for {hostname} in DigitalOcean. Keep one A record or uncheck automatic DNS updates.')
    record_body = {'type': 'A', 'name': record_name, 'data': ipv4, 'ttl': 60}
    if len(matches) == 1:
        try:
            record_id = int(matches[0]['id'])
        except (KeyError, TypeError, ValueError):
            raise SetupError('DigitalOcean returned an invalid DNS record identifier.') from None
        if record_id <= 0:
            raise SetupError('DigitalOcean returned an invalid DNS record identifier.')
        method = 'PUT'
        url = f'{base_url}/{record_id}'
    else:
        method = 'POST'
        url = base_url
    code, _ = _https_request(method, url, headers=headers, json_body=record_body)
    if code == 0:
        raise SetupError('Could not reach DigitalOcean to save the DNS A record. Check Internet access and retry.')
    if code in (401, 403):
        raise SetupError('DigitalOcean denied permission to update DNS records. Ensure the token has write access.')
    if code not in (200, 201):
        raise SetupError('DigitalOcean rejected the automatic DNS A record update.')


def publish_private_ipv4(provider, hostname, token, ipv4):
    """Publish this PC's private LAN IPv4 as an A record via the selected DNS provider API."""
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise SetupError('Choose a DNS provider.')
    hostname = complete_hostname(provider, hostname)
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token.strip()):
        raise SetupError('Enter the DNS API token from your provider.')
    token = token.strip()
    ipv4 = _verify_local_private_ipv4(ipv4)
    publishers = {
        'duckdns': _publish_duckdns,
        'desec': _publish_desec,
        'cloudflare': _publish_cloudflare,
        'digitalocean': _publish_digitalocean,
    }
    publishers[provider](hostname, token, ipv4)
    return ipv4


def public_ipv4_records(hostname):
    """Query public DNS-over-HTTPS directly to distinguish router DNS Rebinding Protection from propagation."""
    if not access.setup_hostname(hostname):
        return None
    query = urlencode({'name': hostname, 'type': 'A'})
    headers = {'Accept': 'application/dns-json'}
    for endpoint in DOH_ENDPOINTS:
        code, body = _https_request('GET', f'{endpoint}?{query}', headers=headers, timeout=DOH_TIMEOUT)
        if code != 200 or not body:
            continue
        try:
            data = json.loads(body.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        answers = set()
        for entry in data.get('Answer') or []:
            if not isinstance(entry, dict) or entry.get('type') != 1:
                continue
            raw = str(entry.get('data', '')).strip()
            try:
                answers.add(str(ipaddress.IPv4Address(raw)))
            except ValueError:
                continue
        return answers
    return None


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


def resolve_or_diagnose(hostname, expected_ip=None, *, published=False, attempts=6, delay=1.5):
    """Verify local resolution, or diagnose router DNS Rebinding Protection vs propagation."""
    tries = max(1, attempts if published else 1)
    last_error = None
    for attempt in range(tries):
        try:
            address = local_address(hostname)
            if not expected_ip or address == expected_ip:
                return address
            last_error = SetupError(
                'The DNS name must point to one private IPv4 address on this PC. Check the local DNS record.'
            )
        except SetupError as exc:
            last_error = exc
        if attempt + 1 < tries and delay > 0:
            time.sleep(delay)
    if expected_ip:
        public = public_ipv4_records(hostname)
        if public is not None and expected_ip in public:
            lead = (f'Your DNS record ({hostname} -> {expected_ip}) was configured automatically'
                    if published else f'Public DNS already resolves {hostname} to {expected_ip}')
            raise SetupError(
                f'{lead}, but your router is blocking private LAN addresses in public DNS responses '
                '(DNS Rebinding Protection, common on Fritz!Box, OpenWrt, and pfSense). '
                f'Add {hostname} to your router’s DNS Rebinding exceptions (or add a local DNS entry on your router), '
                'or use Tailscale HTTPS instead.'
            )
        if published:
            if public is not None:
                raise SetupError(
                    f'Your DNS record for {hostname} was updated to {expected_ip}, but public DNS has not propagated yet. '
                    'Wait a minute and retry, or check your DNS provider.'
                )
            raise SetupError(
                f'Your DNS record for {hostname} was updated to {expected_ip}, but this PC could not resolve it locally yet. '
                'Wait a minute and retry, or check your router’s local DNS and DNS Rebinding settings.'
            )
    raise last_error or SetupError('This PC could not resolve the DNS name. Check the DNS record and try again.')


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


def _lego_certificate(executable, provider, hostname, directory, token_file):
    if not _lego_supported(executable):
        raise SetupError('Update the system to Lego 5 to use automatic HTTPS setup.')
    env = _environment(provider, token_file)
    args = ['run','--accept-tos','--server',DIRECTORY,'--path',str(directory),'--dns',provider,'--domains',hostname]
    captured = {'stdout':subprocess.DEVNULL, 'stderr':subprocess.DEVNULL, 'stdin':subprocess.DEVNULL}
    try:
        subprocess.run([executable,*args],env=env,cwd=directory,timeout=240,check=True,umask=0o077,**captured)
    except subprocess.TimeoutExpired:
        raise SetupError('The certificate request timed out. Check Internet access and the DNS provider, then retry.') from None
    except (OSError,subprocess.CalledProcessError):
        raise SetupError('Certificate issuance failed. Check the DNS name, token permissions and Internet access.') from None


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


def provision(provider, hostname, token):
    executable = shutil.which('lego')
    if not executable:
        raise SetupError('Install certificate support with the BSM Remote component first.')
    directory = profile_dir(provider,hostname)
    _private_directory(directory)
    _private_directory(directory / 'lego')
    with tempfile.NamedTemporaryFile(dir=directory) as secret:
        secret.write(token.encode('ascii'))
        secret.flush()
        _lego_certificate(executable,provider,hostname,directory/'lego',Path(secret.name))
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


def sync_private_ipv4(config, current_ip):
    """Update the provider DNS A record and saved bind address when DHCP changes this PC's LAN IPv4."""
    provider = config.get('acmeProvider')
    if (not config.get('enabled') or config.get('transport', 'https') != 'https'
            or config.get('tlsProvider') or not config.get('acmeAutoDns')
            or provider not in PROVIDERS):
        return None
    if not current_ip or current_ip == config.get('bind') or not access.private_ipv4(current_ip):
        return None
    hostname = urlsplit(config.get('endpoint', '')).hostname
    try:
        if not hostname or hostname != complete_hostname(provider, hostname):
            return None
    except SetupError:
        return None
    directory = profile_dir(provider, hostname)
    secret = directory / 'dns-token'
    if secret.is_symlink() or not secret.is_file() or secret.stat().st_mode & 0o077:
        raise SetupError('The stored DNS API token is unavailable.')
    token = secret.read_text(encoding='ascii').strip()
    ipv4 = publish_private_ipv4(provider, hostname, token, current_ip)
    with release_manager.installation_lock():
        latest = access.settings()
        if latest != config:
            return None
        updated = {**latest, 'bind': ipv4}
        access.write(access.SETTINGS, updated)
        return updated
