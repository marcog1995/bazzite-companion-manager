"""Provision private Tailscale HTTPS and maintain existing BSM Serve routes."""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import selectors
import socket
import tempfile
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlsplit

import remote_access as access
import host_dependencies
import release_manager
from release_manager import installation_lock

PORT = 8443
TARGET = f'http://127.0.0.1:{access.TAIL_PROXY_PORT}'
CERT_PORT = access.DEFAULT_PORT
CONSOLE = 'https://login.tailscale.com/admin/dns'


def _run(*args, elevated=False, interactive=False, timeout=8):
    prefix = (['sudo'] if interactive else ['sudo','-n']) if elevated else []
    return subprocess.run([*prefix, *args], capture_output=not interactive, text=True, timeout=timeout,
                          stdin=None if interactive else subprocess.DEVNULL)


def _json(*args):
    result = _run(*args)
    if result.returncode:
        raise ValueError('Tailscale did not return its configuration.')
    return json.loads(result.stdout)


def _object(value):
    return value if isinstance(value, dict) else {}


def _strings(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _daemon_active():
    try:
        return _run('systemctl','is-active','--quiet','tailscaled.service',timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


def status():
    installed = bool(shutil.which('tailscale'))
    info, daemon = {}, None
    if installed:
        try:
            info = _object(_json('tailscale','status','--json'))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        daemon = True if isinstance(info.get('BackendState'),str) and info['BackendState'] else _daemon_active()
    state = (info.get('BackendState') if daemon is True and isinstance(info.get('BackendState'),str) else None)
    state = state or ('NotInstalled' if not installed else 'Inactive' if daemon is False else 'Unavailable')
    node, tailnet = _object(info.get('Self')), _object(info.get('CurrentTailnet'))
    addresses = _strings(node.get('TailscaleIPs')) + _strings(info.get('TailscaleIPs'))
    address = next((ip for ip in addresses if access.tail_ipv4(ip)), '')
    name = node.get('DNSName')
    domain = ts_hostname(name)
    magic = tailnet.get('MagicDNSEnabled') is True
    secure = bool(domain and domain in {name.rstrip('.').lower() for name in _strings(info.get('CertDomains'))})
    running = state == 'Running'
    ready = bool(running and address and magic and secure and domain)
    configured = False
    message = {
        'NotInstalled':'Tailscale is not installed.',
        'Inactive':'The tailscaled service is stopped.',
        'Stopped':'Tailscale is disconnected from the tailnet.',
        'NeedsLogin':'Sign in to Tailscale to connect this PC.',
        'NeedsMachineAuth':'Approve this PC in the Tailscale admin console.',
        'Starting':'Tailscale is connecting.',
        'NoState':'Tailscale is initializing.',
        'Unavailable':'Could not read Tailscale status. Check the service and permissions.',
    }.get(state, 'Tailscale reported an unknown connection state.')
    if not installed and 'tailscale' in (host_dependencies.requested_layers() or ()):
        state = 'RestartRequired'
        message = 'Restart Bazzite to activate Tailscale, then run setup again.'
    if running:
        if not address:
            message = 'Tailscale is connected but has no tailnet IPv4 address.'
        elif not magic or not domain:
            message = 'Enable MagicDNS in the Tailscale admin console and wait for this PC’s DNS name.'
        elif not secure:
            message = 'Enable HTTPS Certificates in the Tailscale admin console for this tailnet.'
        else:
            try:
                configured = _owned(_serve_status(),domain)
                message = 'Private Tailscale Serve route is active.' if configured else 'Tailscale is ready to set up BSM Remote.'
            except ValueError as error:
                message = str(error)
    return {'available':installed,'daemon':daemon,'running':running,'state':state,'message':message,
            'magicDNS':magic,'certificates':secure,'ready':ready,'domain':domain if ready else '',
            'address':address,'serving':configured}


def _owned(data, domain):
    key = f'{domain}:{PORT}'
    paths = _object(_object(data.get('Web')).get(key)).get('Handlers') or {}
    root = paths.get('/',{})
    return (paths.keys() == {'/'} and root == {'Proxy':TARGET} and
            _object(_object(data.get('TCP')).get(str(PORT))).get('HTTPS') is True and
            not _object(data.get('AllowFunnel')).get(key))


def _serve_map(data, key, *, nullable=True):
    value = data.get(key)
    if value is None and nullable:
        return {}
    if not isinstance(value,dict):
        raise ValueError('Invalid Tailscale Serve configuration.')
    return value


def _validate_serve(data):
    for key in ('TCP','Web','Foreground'):
        for name in _serve_map(data,key):
            entry = _serve_map(data[key],name,nullable=False)
            if key == 'Web':
                for path in _serve_map(entry,'Handlers'):
                    _serve_map(entry['Handlers'],path,nullable=False)
            if key == 'Foreground':
                _validate_serve(entry)
    if any(type(allowed) is not bool for allowed in _serve_map(data,'AllowFunnel').values()):
        raise ValueError('Invalid Tailscale Funnel configuration.')


def _serve_status():
    try:
        data = _json('tailscale','serve','status','--json')
        if data is None:
            return {}
        if not isinstance(data,dict):
            raise ValueError('Invalid Tailscale Serve configuration.')
        _validate_serve(data)
        return data
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        raise ValueError('Could not inspect Tailscale Serve. Check the CLI version, service and permissions.') from error


def _occupied(config, port=PORT):
    return (str(port) in _serve_map(config,'TCP') or
            any(name.endswith(f':{port}') for name in _serve_map(config,'Web')) or
            any(_occupied(row,port) for row in _serve_map(config,'Foreground').values()))


def _serve(*args, interactive=False):
    for elevated in (False,True):
        try:
            result = _run('tailscale','serve',*args,elevated=elevated,interactive=interactive and elevated,
                          timeout=90 if interactive else 25)
            if result.returncode == 0:
                return
        except (OSError,subprocess.SubprocessError):
            break
    raise ValueError('Tailscale Serve could not change the BSM Remote listener. Check Tailscale permissions.')


def _wait_for_daemon(info):
    for _ in range(12):
        if info['state'] not in ('Inactive','Starting','NoState'):
            break
        time.sleep(1)
        info = status()
    return info


def enable_service():
    """Run in the local setup terminal so polkit/sudo and login are interactive."""
    if not shutil.which('tailscale'):
        if 'tailscale' in (host_dependencies.requested_layers() or ()):
            raise ValueError('Restart Bazzite to activate Tailscale, then run setup again.')
        if not shutil.which('rpm-ostree'):
            raise ValueError('Tailscale is unavailable on this Bazzite image.')
        with installation_lock():
            host_dependencies.stage(Path.home(),['tailscale'],
                                    lambda args: subprocess.run(args,check=True),idempotent=True)
        raise ValueError('Restart Bazzite to activate Tailscale, then run setup again.')
    info = status()
    if info['state'] == 'Inactive':
        command = ['sudo','systemctl','enable','--now','tailscaled.service']
        if shutil.which('ujust'):
            try:
                recipes = _run('ujust','--list',timeout=5)
                names = {line.split()[0] for line in recipes.stdout.splitlines() if line.split()}
                if recipes.returncode == 0 and 'enable-tailscale' in names:
                    command = ['ujust','enable-tailscale']
                elif recipes.returncode == 0 and 'tailscale' in names:
                    command = ['ujust','tailscale','enable']
            except (OSError, subprocess.SubprocessError):
                pass
        enabled = _run('systemctl','is-enabled','tailscaled.service').stdout.strip() == 'disabled'
        with installation_lock():
            if subprocess.run(command).returncode:
                raise ValueError('Could not start tailscaled. Check administrator permissions and the system service.')
            host_dependencies.remember_service(Path.home(),'tailscaled.service',
                                               enabled=enabled,started=True)
        info = status()
    info = _wait_for_daemon(info)
    if info['state'] in ('NeedsLogin','Stopped'):
        # Keep the authentication URL in the terminal, outside the Manager's operation log.
        operation = 'login' if info['state'] == 'NeedsLogin' else 'up'
        with open('/dev/tty','w') as terminal:
            if subprocess.run(['sudo','tailscale',operation],stdout=terminal,stderr=terminal).returncode:
                raise ValueError('Could not connect Tailscale. Check the terminal, network and permissions.')
        info = _wait_for_daemon(status())
    if not info['running']:
        raise ValueError(info['message'])


def _open_consent(address):
    # The CLI consent URL includes an account-specific value. Open it locally
    # and keep it out of the Manager's operation log.
    opener = shutil.which('xdg-open')
    if opener:
        try:
            browser = subprocess.Popen([opener,address],stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if browser.wait(timeout=2) == 0:
                return
        except subprocess.TimeoutExpired:
            return
        except OSError:
            pass
    with open('/dev/tty','w') as terminal:
        print(address,file=terminal,flush=True)


def _wait_for_settings(info, condition, *, deadline):
    while info['running'] and not condition(info) and time.monotonic() < deadline:
        time.sleep(2)
        info = status()
    return info


def _request_https_consent():
    routes = _serve_status()
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1',0))
        port = reservation.getsockname()[1]
        if _occupied(routes,port) or any(
                key.endswith(f':{port}') and enabled for key,enabled in _serve_map(routes,'AllowFunnel').items()):
            raise ValueError('The temporary Tailscale setup port is in use. Try setup again.')
        # Foreground Serve owns only the life of this CLI process. The target
        # is harmless static text, with no BSM API, credentials or other data.
        command = ['tailscale','serve',f'--https={port}','text:BSM Remote is preparing HTTPS.']
        with subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as cli, selectors.DefaultSelector() as selector:
            selector.register(cli.stdout,selectors.EVENT_READ)
            deadline = time.monotonic()+240
            next_check = 0
            opened = False
            line_buffer = b''
            try:
                while time.monotonic() < deadline:
                    if selector.select(timeout=1):
                        chunk = os.read(cli.stdout.fileno(),4096)
                        if chunk:
                            lines = (line_buffer+chunk).split(b'\n')
                            line_buffer = lines.pop()[-4096:]
                            for line in lines:
                                address = line.strip().decode('ascii',errors='ignore')
                                if not opened and re.fullmatch(r'https://login\.tailscale\.com/[^\s]+',address):
                                    print('Approve HTTPS for this tailnet in your browser. Setup will continue automatically.',flush=True)
                                    _open_consent(address)
                                    opened = True
                        else:
                            selector.unregister(cli.stdout)
                            if not opened:
                                print('Enable HTTPS Certificates in Tailnet DNS settings. Setup will continue automatically.',flush=True)
                                _open_consent(CONSOLE)
                                opened = True
                    now = time.monotonic()
                    if now >= next_check:
                        info = status()
                        if info['ready']:
                            return
                        if not info['running']:
                            raise ValueError(info['message'])
                        next_check = now+2
                raise ValueError('Tailscale HTTPS approval was not detected. Approve access in the browser or ask a tailnet administrator, then retry.')
            finally:
                if cli.poll() is None:
                    cli.terminate()
                    try:
                        cli.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        cli.kill()


def enable_https():
    info = status()
    if not info['running']:
        raise ValueError(info['message'])
    if not info['magicDNS']:
        print('Enable MagicDNS in Tailnet DNS settings. Setup will continue automatically.',flush=True)
        _open_consent(CONSOLE)
        info = _wait_for_settings(info,lambda state:state['magicDNS'],deadline=time.monotonic()+240)
    if not info['running'] or not info['magicDNS']:
        raise ValueError(info['message'])
    if not info['certificates']:
        _request_https_consent()
    elif not info['ready']:
        raise ValueError(info['message'])


def ts_hostname(value):
    name = value.rstrip('.').lower() if isinstance(value,str) else ''
    return name if name.endswith('.ts.net') and access.HOST.fullmatch(name) else ''


def local_tailscale_address(ip):
    if not access.tail_ipv4(ip):
        raise ValueError('Tailscale did not report a valid local tailnet IPv4 address.')
    try:
        with socket.socket() as probe:
            probe.bind((ip,0))
    except OSError:
        raise ValueError('The Tailscale IPv4 address is not active on this PC.') from None
    return ip


def profile_dir(hostname):
    return access.ROOT/'remote-tailscale'/hostname


class CertificatePermission(ValueError):
    pass


def _issue_certificate(executable, hostname, directory):
    with tempfile.TemporaryDirectory(prefix='.ts-cert-', dir=directory) as stage:
        stage_dir = Path(stage)
        stage_dir.chmod(0o700)
        cert_file = stage_dir / 'fullchain.crt'
        key_file = stage_dir / 'privkey.key'
        try:
            result = subprocess.run(
                [executable, 'cert', '--cert-file', str(cert_file), '--key-file', str(key_file), hostname],
                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=120, umask=0o077,
            )
        except subprocess.TimeoutExpired:
            raise ValueError('Tailscale certificate issuance timed out. Check Internet access and retry.') from None
        except OSError:
            raise ValueError('Could not execute the Tailscale CLI.') from None
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or '').lower()
            if any(token in detail for token in ('access denied', 'permission', 'must be root', 'operator', 'sudo')):
                raise CertificatePermission(
                    'Tailscale requires operator permission for your user to issue certificates. '
                    'Ask the tailnet device administrator to grant access, then retry.'
                )
            if any(token in detail for token in ('https', 'cert', 'not enabled', 'magicdns')):
                raise ValueError(
                    'Enable HTTPS Certificates in your Tailscale Admin Console (DNS tab), then retry.'
                )
            raise ValueError('Tailscale could not issue the HTTPS certificate. Check Tailscale status and retry.')
        try:
            cert_bytes = cert_file.read_bytes()
            key_bytes = key_file.read_bytes()
        except OSError:
            raise ValueError('Tailscale did not write the certificate and private key.') from None
    return access.publish_certificate(hostname, directory, cert_bytes, key_bytes)


def grant_certificate_access(executable):
    # Tailscale has one local operator. Never replace a different user's grant.
    try:
        readback = subprocess.run(['sudo',executable,'debug','prefs'],capture_output=True,
                                  text=True,check=True,timeout=90)
        saved = json.loads(readback.stdout)
    except (OSError,ValueError,subprocess.SubprocessError):
        raise ValueError('Could not verify the current Tailscale operator. Check administrator permissions.') from None
    if not isinstance(saved,dict) or 'WantRunning' not in saved or saved.get('OperatorUser') not in (None,''):
        raise ValueError('Tailscale already has an operator or its settings could not be verified. Ask the administrator to grant certificate access.')
    username = pwd.getpwuid(os.getuid()).pw_name
    with open('/dev/tty','w') as prompt, open('/dev/tty','r') as answer:
        print(f'Grant {username} Tailscale operator access for automatic HTTPS certificate renewal? [y/N] ',
              end='',file=prompt,flush=True)
        if answer.readline().strip().lower() not in ('y','yes'):
            raise CertificatePermission('Tailscale operator access is required for automatic HTTPS certificate renewal.')
    if subprocess.run(['sudo',executable,'set',f'--operator={username}'], timeout=90).returncode:
        raise ValueError('Tailscale operator access could not be granted.')


def provision(hostname=None, *, interactive=False):
    """Issue and atomically publish a verified Let's Encrypt certificate via Tailscale."""
    executable = shutil.which('tailscale')
    if not executable:
        raise ValueError('Tailscale is not installed on this system.')
    info = status()
    if not info['ready']:
        raise ValueError(info['message'])
    fqdn = ts_hostname(hostname or info['domain'])
    if not fqdn or fqdn != info['domain']:
        raise ValueError('The Tailscale hostname changed. Refresh BSM Remote and try again.')
    bind_ip = local_tailscale_address(info['address'])
    directory = profile_dir(fqdn)
    release_manager._safe_parent(directory / '.managed')
    directory.chmod(0o700)
    try:
        pem = _issue_certificate(executable,fqdn,directory)
    except CertificatePermission:
        if not interactive:
            raise
        grant_certificate_access(executable)
        pem = _issue_certificate(executable,fqdn,directory)
    return fqdn, bind_ip, pem


def renew(config):
    """Renew a Tailscale-managed certificate within 30 days of expiry."""
    if not access.direct_tailscale(config):
        return False
    hostname = ts_hostname(urlsplit(config.get('endpoint', '')).hostname or '')
    if not hostname:
        return False
    directory = profile_dir(hostname)
    if any(config.get(key) != str(directory / 'server.pem') for key in ('certificate', 'key')):
        return False
    try:
        valid = subprocess.run(
            ['openssl', 'x509', '-checkend', str(30 * 24 * 60 * 60),
             '-noout', '-in', config['certificate']],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError('OpenSSL is unavailable to check Tailscale certificate expiry.') from None
    if valid.returncode == 0:
        return False
    executable = shutil.which('tailscale')
    if not executable:
        raise ValueError('Tailscale is unavailable for certificate renewal.')
    with release_manager.installation_lock():
        if access.settings() != config:
            return False
        before = hashlib.sha256((directory / 'server.pem').read_bytes()).digest()
        pem = _issue_certificate(executable, hostname, directory)
        return hashlib.sha256(pem.read_bytes()).digest() != before


def configuration(current, *, interactive=False):
    if access.mode(current) == 'tailscale' and current.get('tailscaleOwned'):
        return _serve_configuration(current,interactive=interactive)
    info = status()
    if not info['ready']:
        raise ValueError(info['message'])
    serve = _serve_status()
    if _occupied(serve,CERT_PORT) or any(
            key.endswith(f':{CERT_PORT}') and allowed for key,allowed in _serve_map(serve,'AllowFunnel').items()):
        raise ValueError(f'Tailscale Serve or Funnel already uses port {CERT_PORT}. BSM Remote preserved that configuration.')
    hostname, bind, certificate = provision(info['domain'],interactive=interactive)
    endpoint = f'https://{hostname}:{CERT_PORT}'
    return {'mode':'tailscale','tlsProvider':'tailscale','enabled':True,
            'endpoint':endpoint,'origin':endpoint,'app':endpoint+'/', 'bind':bind,
            'name':current.get('name') or hostname.split('.')[0],
            'staticDirectory':str(access.app_directory()),'certificate':str(certificate),
            'key':str(certificate)}, False


def _serve_configuration(current, *, interactive=False):
    info = status()
    if not info['ready']:
        raise ValueError(info['message'])
    domain = info['domain']
    config = _serve_status()
    key = f'{domain}:{PORT}'
    if any(name.endswith(f':{PORT}') and allowed for name,allowed in _serve_map(config,'AllowFunnel').items()):
        raise ValueError('Tailscale Funnel already uses the BSM Remote port. Disable Funnel on that port before setup.')
    if _occupied(config):
        if not (_owned(config,domain) and current.get('tailscaleOwned') and current.get('endpoint') == f'https://{key}'):
            raise ValueError(f'Tailscale Serve already uses port {PORT}. BSM Remote preserved that configuration.')
    created = not _owned(config,domain)
    if created:
        _serve('--bg',f'--https={PORT}','--yes',TARGET,interactive=interactive)
    if not _owned(_serve_status(),domain):
        raise ValueError('Tailscale did not confirm the private BSM Remote Serve route.')
    endpoint = f'https://{key}'
    return {'mode':'tailscale','enabled':True,'tailscaleOwned':True,'endpoint':endpoint,'origin':endpoint,
            'app':endpoint+'/','bind':info['address'],'name':current.get('name') or domain.split('.')[0],
            'staticDirectory':str(access.app_directory())}, created


def remove(config, *, interactive=False):
    if access.mode(config) != 'tailscale' or not config.get('tailscaleOwned'):
        return
    endpoint = config.get('endpoint')
    if not isinstance(endpoint,str):
        raise ValueError('The saved BSM Tailscale endpoint is invalid.')
    domain = urlsplit(endpoint).hostname
    if not domain or not domain.endswith('.ts.net'):
        raise ValueError('The saved BSM Tailscale endpoint is invalid.')
    data = _serve_status()
    if _owned(data,domain):
        _serve(f'--https={PORT}','off',interactive=interactive)


def other_uses():
    if not shutil.which('tailscale'):
        return False
    try:
        routes = _serve_status()
        prefs = _json('tailscale','debug','prefs')
        if not isinstance(prefs,dict) or 'WantRunning' not in prefs:
            raise ValueError('Missing Tailscale preferences.')
        return any(routes.get(key) for key in ('TCP','Web','Foreground','Services','AllowFunnel')) or any(
            prefs.get(key) for key in ('AdvertiseRoutes','ExitNodeID','ExitNodeIP','RunSSH','RouteAll','AdvertiseServices'))
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        raise ValueError('Could not verify whether Tailscale is shared. Its service and package were kept.') from error
