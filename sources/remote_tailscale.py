"""Configure BSM's own private Tailscale Serve listener."""
from __future__ import annotations

import json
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
    domain = name.rstrip('.').lower() if isinstance(name,str) else ''
    magic = tailnet.get('MagicDNSEnabled') is True
    secure = bool(domain and domain in {name.rstrip('.').lower() for name in _strings(info.get('CertDomains'))})
    running = state == 'Running'
    has_domain = domain.endswith('.ts.net') and access.HOST.fullmatch(domain)
    ready = bool(running and address and magic and secure and has_domain)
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
    if running:
        if not address:
            message = 'Tailscale is connected but has no tailnet IPv4 address.'
        elif not magic or not has_domain:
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


def _occupied(config):
    return (str(PORT) in _serve_map(config,'TCP') or
            any(name.endswith(f':{PORT}') for name in _serve_map(config,'Web')) or
            any(_occupied(row) for row in _serve_map(config,'Foreground').values()))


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
        if not shutil.which('rpm-ostree'):
            raise ValueError('Tailscale is unavailable on this Bazzite image.')
        with installation_lock():
            host_dependencies.stage(Path.home(),['tailscale'],
                                    lambda args: subprocess.run(args,check=True),idempotent=True)
        raise ValueError('Restart Bazzite to activate Tailscale, then run setup again.')
    info = status()
    if info['state'] == 'Inactive':
        recipe = False
        if shutil.which('ujust'):
            try:
                recipes = _run('ujust','--list',timeout=5)
                recipe = recipes.returncode == 0 and any(
                    line.split()[:1] == ['tailscale'] for line in recipes.stdout.splitlines())
            except (OSError, subprocess.SubprocessError):
                pass
        command = ['ujust','tailscale','enable'] if recipe else ['sudo','systemctl','enable','--now','tailscaled.service']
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


def configuration(current, *, interactive=False):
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
