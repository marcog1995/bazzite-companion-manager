"""Configure and inspect the private Tailscale Serve route used by BSM Remote."""
from __future__ import annotations

from functools import lru_cache
import json
import os
import re
import selectors
import socket
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlsplit

import remote_access as access
import host_dependencies
from release_manager import installation_lock

PORT = 8443
TARGET = f'http://127.0.0.1:{access.TAIL_PROXY_PORT}'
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


def status(config=None):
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
                port = (urlsplit(config.get('endpoint','')).port if config else None) or PORT
                configured = _owned(_serve_status(),domain,port)
                message = 'Private Tailscale Serve route is active.' if configured else 'Tailscale is ready to set up BSM Remote.'
            except ValueError as error:
                message = str(error)
    return {'available':installed,'daemon':daemon,'running':running,'state':state,'message':message,
            'magicDNS':magic,'certificates':secure,'ready':ready,'nodeDomain':domain or '', 'domain':domain if ready else '',
            'address':address,'serving':configured}


def _owned(data, domain, port=PORT):
    key = f'{domain}:{port}'
    if any(name != key and name.endswith(f':{port}') for name in _serve_map(data,'Web')):
        return False
    if any(name.endswith(f':{port}') and allowed for name,allowed in _serve_map(data,'AllowFunnel').items()):
        return False
    if any(_occupied(row,port) for row in _serve_map(data,'Foreground').values()):
        return False
    paths = _object(_object(data.get('Web')).get(key)).get('Handlers') or {}
    root = paths.get('/',{})
    return (paths.keys() == {'/'} and root == {'Proxy':TARGET} and
            _object(_object(data.get('TCP')).get(str(port))) == {'HTTPS':True})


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


def enable_service(*, sign_in=False):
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
    if info['state'] in ('NeedsLogin','Stopped') or (sign_in and info['running']):
        # Keep the authentication URL in the terminal, outside the Manager's operation log.
        operation = 'login' if sign_in or info['state'] == 'NeedsLogin' else 'up'
        with open('/dev/tty','w') as terminal:
            if subprocess.run(['sudo','tailscale',operation,'--timeout=2m'],stdout=terminal,stderr=terminal).returncode:
                raise ValueError('Could not connect Tailscale. Check the terminal, network and permissions.')
        info = _wait_for_daemon(status())
    if not info['running']:
        raise ValueError(info['message'])


def prepare_reauthentication(saved, disable):
    """Retire only our route before signing out the active Tailscale profile."""
    if not shutil.which('tailscale'):
        return
    info = status()
    state = info['state']
    if state == 'Inactive':
        # Start the daemon without changing the existing account.
        if subprocess.run(['sudo','systemctl','start','tailscaled.service']).returncode:
            raise ValueError('Could not start Tailscale to check the current account.')
        info = _wait_for_daemon(status())
        state = info['state']
    if state == 'NeedsLogin':
        if saved.get('enabled'):
            disable()
        return
    if state not in ('Running','Stopped','NeedsMachineAuth'):
        raise ValueError(info['message'])
    if (saved.get('tailscaleOwned') and info.get('nodeDomain') and
            urlsplit(saved.get('endpoint','')).hostname == info['nodeDomain']):
        remove(saved,interactive=True)
    if saved.get('enabled'):
        disable()
    with open('/dev/tty','w') as terminal:
        if subprocess.run(['sudo','tailscale','logout'],stdout=terminal,stderr=terminal).returncode:
            raise ValueError('Could not sign out of Tailscale. Check the setup terminal and try again.')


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


def peer_ipv4(peer):
    if access.tail_ipv4(peer):
        return peer
    if not access.tail_peer(peer):
        return ''
    return _ipv4_for_peer(peer,int(time.monotonic()//30))


@lru_cache(maxsize=32)
def _ipv4_for_peer(peer, _interval):
    try:
        info = _object(_json('tailscale','whois','--json',peer))
        addresses = _strings(_object(info.get('Node')).get('Addresses'))
        if not any(address.split('/')[0] == peer for address in addresses):
            return ''
        return next((address.split('/')[0] for address in addresses if access.tail_ipv4(address.split('/')[0])),'')
    except (OSError,ValueError,subprocess.SubprocessError):
        return ''


def configuration(current, *, interactive=False):
    info = status()
    if not info['ready']:
        raise ValueError(info['message'])
    domain = info['domain']
    bind = local_tailscale_address(info['address'])
    saved = urlsplit(current.get('endpoint',''))
    port = saved.port if saved.hostname == domain and saved.port and saved.port >= 1024 else PORT
    key = f'{domain}:{port}'
    endpoint = f'https://{key}'
    routes = _serve_status()
    owned = _owned(routes,domain,port) and current.get('tailscaleOwned') and current.get('endpoint') == endpoint
    if (_occupied(routes,port) and not owned) or any(
            name.endswith(f':{port}') and allowed for name,allowed in _serve_map(routes,'AllowFunnel').items()):
        raise ValueError(f'Tailscale Serve or Funnel already uses port {port}. Its configuration was preserved.')
    if not owned:
        _serve('--bg',f'--https={port}','--yes',TARGET,interactive=interactive)
    config = {'mode':'tailscale','enabled':True,'tailscaleOwned':True,'endpoint':endpoint,'origin':endpoint,
              'app':endpoint+'/','bind':bind,'name':current.get('name') or domain.split('.')[0],
              'staticDirectory':str(access.app_directory())}
    try:
        if not _owned(_serve_status(),domain,port):
            raise ValueError('Tailscale did not confirm the private BSM Remote Serve route.')
    except ValueError:
        if not owned:
            remove(config,interactive=interactive)
        raise
    return config, not owned


def remove(config, *, interactive=False):
    if access.mode(config) != 'tailscale' or not config.get('tailscaleOwned'):
        return
    endpoint = urlsplit(config.get('endpoint',''))
    domain,port = ts_hostname(endpoint.hostname),endpoint.port
    if not domain or not port:
        raise ValueError('The saved BSM Tailscale endpoint is invalid.')
    if _owned(_serve_status(),domain,port):
        _serve(f'--https={port}','off',interactive=interactive)
        return True
    return False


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
