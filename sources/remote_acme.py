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
import signal
import socket
import subprocess
import sys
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
REQUEST_TIMEOUT = 360
HTTP_TIMEOUT = 20
PROVIDER_TIMEOUT = 60
PROPAGATION_TIMEOUT = 180
VALIDATION_TIMEOUT = 60
ISSUANCE_TIMEOUT = 45
DNS_CHECK_TIMEOUT = 50
INTERRUPTED_RETRY_DELAY = 600
# DNS preflight, Lego, verification and activation each have their own bounds.
SETUP_STATUS_TIMEOUT = 540
CONTACTING = 'Contacting Let’s Encrypt to request the certificate…'
PUBLISHING = 'Publishing the DNS verification record through your provider…'
VERIFYING = 'Waiting for the DNS verification record to propagate…'
VALIDATING = 'Let’s Encrypt is validating the DNS challenge…'
FINALIZING = 'DNS verified. Waiting for Let’s Encrypt to issue the certificate…'
PHASE_TIMEOUTS = {CONTACTING:60, PUBLISHING:PROVIDER_TIMEOUT,
                  VERIFYING:PROPAGATION_TIMEOUT+VALIDATION_TIMEOUT,
                  VALIDATING:VALIDATION_TIMEOUT, FINALIZING:ISSUANCE_TIMEOUT+HTTP_TIMEOUT}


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


def _publish_address(provider, hostname, address, token):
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


def _check_published_address(hostname, address):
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



def _stop_request(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=2)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _dns_step(operation, hostname, *, provider=None, address=None, token=None):
    """Run resolver and provider calls outside the Manager thread."""
    timeout = PROVIDER_TIMEOUT if operation == 'publish' else DNS_CHECK_TIMEOUT if address else HTTP_TIMEOUT
    args = [sys.executable,str(Path(__file__).resolve())]
    data = json.dumps([operation,hostname,provider,address,token])
    with subprocess.Popen(args,start_new_session=True,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,text=True) as process:
        try:
            output, _ = process.communicate(data,timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_request(process)
            subject = 'The DNS provider' if operation == 'publish' else 'The DNS address check'
            raise SetupError(f'{subject} did not respond within {timeout} seconds. Check the DNS configuration and connection.') from None
        except BaseException:
            _stop_request(process)
            raise
    if process.returncode:
        raise SetupError('The DNS check could not finish. Check the provider and local DNS settings.')
    result = json.loads(output)
    if 'error' in result:
        raise SetupError(result['error'])
    return result.get('address')


def resolve_address(hostname):
    return _dns_step('resolve',hostname)


def configure_dns(provider,hostname,address,token,progress=None):
    _dns_step('publish',hostname,provider=provider,address=address,token=token)
    if progress:
        progress('Checking the DNS address on this PC…')
    _dns_step('resolve',hostname,address=address)


def publish_lan_address(provider,hostname,address,token):
    configure_dns(provider,hostname,address,token)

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
    prefix = {'cloudflare':'CLOUDFLARE','digitalocean':'DO'}.get(provider,provider.upper())
    env[prefix+'_HTTP_TIMEOUT'] = str(HTTP_TIMEOUT)
    env[prefix+'_PROPAGATION_TIMEOUT'] = str(PROPAGATION_TIMEOUT)
    env['LEGO_LOG_FORMAT'] = 'text'
    return env


def _lego_progress(line):
    line = line.lower()
    if 'dns01: preparing to solve' in line:
        return PUBLISHING
    if 'dns01: trying to solve' in line or 'dns01: waiting for record propagation' in line:
        return VERIFYING
    if 'validating the challenge' in line or 'checking authorization status' in line or 'validation retrying' in line:
        return VALIDATING
    if 'validations succeeded' in line or 'waiting for certificates' in line or 'requesting certificates' in line or 'the server validated our request' in line:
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
    if phase in (VERIFYING, VALIDATING) or 'urn:ietf:params:acme:error:unauthorized' in output:
        return 'Let’s Encrypt could not verify the DNS record. Check public DNS for this hostname and retry.'
    if any(error in output for error in ('no such host','network is unreachable','connection refused')):
        return 'The certificate client could not reach Let’s Encrypt. Check Internet access and local DNS.'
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
            value = value.strip().strip('"')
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
    phase_deadline = time.monotonic() + PHASE_TIMEOUTS[phase]
    seen_retry = 0
    recent = deque(maxlen=24)
    if progress:
        progress(phase)

    def consume(raw):
        nonlocal phase, phase_deadline, seen_retry
        line = raw.decode('utf-8', errors='replace')
        recent.append(line)
        if 'retry' in line.lower():
            seen_retry = max(seen_retry,_retry_after([line],time.time()))
        next_phase = _lego_progress(line)
        if next_phase and next_phase != phase:
            phase = next_phase
            phase_deadline = time.monotonic() + PHASE_TIMEOUTS[phase]
            if progress:
                progress(phase)

    with subprocess.Popen(args, env=env, cwd=directory, umask=0o077, start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                pending = b''
                while True:
                    remaining = min(deadline,phase_deadline) - time.monotonic()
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
            code = process.wait(timeout=max(0,min(deadline,phase_deadline)-time.monotonic()))
        except subprocess.TimeoutExpired:
            _stop_request(process)
            now = time.time()
            interrupted_until = now+INTERRUPTED_RETRY_DELAY
            access.write(directory/'interrupted.json',{'until':interrupted_until})
            if seen_retry > now:
                access.write(directory/'retry-after.json',{'until':seen_retry})
            explanation = {
                CONTACTING:'Check your Internet connection and DNS configuration before trying again.',
                PUBLISHING:'The DNS provider did not respond in time.',
                VERIFYING:'The DNS verification record did not propagate or pass ACME validation in time.',
                VALIDATING:'Let’s Encrypt did not finish validating the DNS record in time.',
                FINALIZING:'Let’s Encrypt did not return the issued certificate in time.',
            }[phase]
            next_step = (str(_delay_error(seen_retry)) if seen_retry > interrupted_until else
                         'The previous order may still be active. Wait 10 minutes before trying again.')
            raise SetupError(f'The certificate request timed out. {explanation} {next_step}') from None
        except BaseException:
            _stop_request(process)
            raise
    if code:
        if seen_retry > time.time():
            access.write(directory/'retry-after.json',{'until':seen_retry})
            raise _delay_error(seen_retry)
        raise _acme_failure(recent,phase,directory)


def _lego_certificate(executable, provider, hostname, directory, token_file, *, progress=None):
    if not _lego_supported(executable):
        raise SetupError('Update the system to Lego 5 to use automatic HTTPS setup.')
    retry = directory/'retry-after.json'
    interrupted = directory/'interrupted.json'
    now = time.time()
    rate_until = access.read(retry,{}).get('until',0)
    interrupted_until = access.read(interrupted,{}).get('until',0)
    rate_until = rate_until if type(rate_until) in (int,float) else 0
    interrupted_until = interrupted_until if type(interrupted_until) in (int,float) else 0
    if rate_until >= interrupted_until and now < rate_until:
        raise _delay_error(rate_until)
    if now < interrupted_until:
        date = datetime.fromtimestamp(interrupted_until,timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
        raise SetupError(f'The interrupted certificate order may still be active. Retry after {date}.')
    env = _environment(provider, token_file)
    args = [executable,'run','--accept-tos','--server',DIRECTORY,'--path',str(directory),
            '--http-timeout',str(HTTP_TIMEOUT),'--cert.timeout',str(ISSUANCE_TIMEOUT),
            '--dns',provider,'--domains',hostname]
    # The Manager schedules renewal itself and bounds the lifetime of this process.
    args.append('--no-random-sleep')
    try:
        _run_lego(args, env, directory, progress)
        retry.unlink(missing_ok=True)
        interrupted.unlink(missing_ok=True)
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
    # Lego's CLI tracks certificates on disk, but cannot resume an unfinished order.
    # Recover a valid pair saved before interruption without requesting another order.
    work = directory/'lego'
    _private_directory(work)
    try:
        path = _publish_certificate(hostname,directory)
    except SetupError:
        executable = shutil.which('lego')
        if not executable:
            raise SetupError('Install certificate support with the BCM Remote component first.')
        with tempfile.NamedTemporaryFile(dir=directory) as secret:
            secret.write(token.encode('ascii'))
            secret.flush()
            _lego_certificate(executable,provider,hostname,work,Path(secret.name),progress=progress)
        path = _publish_certificate(hostname,directory)
    else:
        if progress:
            progress('Using the certificate already saved by the ACME client…')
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
        cert = directory/'lego/certificates'/(hostname+'.crt')
        if cert.is_file() and cert.stat().st_mtime_ns > (directory/'server.pem').stat().st_mtime_ns:
            try:
                pem = _publish_certificate(hostname,directory)
            except SetupError:
                pass
            else:
                if hashlib.sha256(pem.read_bytes()).digest() != before:
                    return True
        if not cert.with_suffix('.json').is_file():
            raise SetupError('The ACME renewal record is missing. Open Local HTTPS setup to review the saved certificate.')
        _lego_certificate(executable,provider,hostname,directory/'lego',secret)
        pem = _publish_certificate(hostname,directory)
        return hashlib.sha256(pem.read_bytes()).digest() != before


if __name__ == '__main__':
    operation, hostname, provider, address, token = json.load(sys.stdin)
    try:
        if operation == 'publish':
            _publish_address(provider,hostname,address,token)
            result = {}
        elif address:
            _check_published_address(hostname,address)
            result = {}
        else:
            result = {'address':local_address(hostname)}
    except ValueError as error:
        result = {'error':str(error)}
    print(json.dumps(result))
