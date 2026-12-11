"""Manage the optional local Sunshine and Moonlight Web Stream integration."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import ipaddress
import json
import os
from pathlib import Path

import bcm_paths
import platform
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import tarfile
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

import release_manager as release
import remote_access as access
import remote_layout

APP_ID = 'dev.lizardbyte.app.Sunshine'
BRIDGE_VERSION = 'v3.0.2'
BRIDGE_ASSETS = {
    'x86_64': '4b6de5c1c35553e9d35bd67a3343ebd01f67d0a4216116c09b78b12adccc03df',
    'aarch64': '0a358a0b44e42cd15a77d42c193c518f19d35e4423b77499745afd78f803ae73',
}
SUNSHINE_VERSION = '2026.914.233613'
SUNSHINE_ASSETS = {
    'x86_64': '6f80297a853bcf8cda114ff131b5c0a8c9a4d96a2a9c3dee1f04c39c54206846',
    'aarch64': 'd352134d9e6161ac1e3d7d1699fb0e5eff0a3460eee4d5cc131d52b04cb91152',
}
HOME = Path.home()
ROOT = access.ROOT / 'remote-desktop'
SETTINGS = ROOT / 'settings.json'
BRIDGE_CONFIG = ROOT / 'bridge.json'
ARTIFACTS = bcm_paths.data_dir(HOME)/'remote-desktop'
ARTIFACT = ARTIFACTS / BRIDGE_VERSION
PORTABLE = ARTIFACTS / ('sunshine-' + SUNSHINE_VERSION)
HOST_UNIT = 'bcm-remote-sunshine.service'
BRIDGE_UNIT = bcm_paths.REMOTE_DESKTOP_UNIT
EXTERNAL_UNITS = (f'app-{APP_ID}.service', 'sunshine.service', 'sunshine-kms.service',
                  'homebrew.sunshine.service', 'homebrew.sunshine-beta.service')
PREFIX = '/bcm-desktop/'
WEBRTC = 'api/host/stream/webrtc'
BRIDGE_PORT = 48765
MEDIA_PORTS = (48950, 48955)
SUNSHINE_PORT = 47989
LEASE_SECONDS = 55
GPU_VENDORS = {'0x1002': 'AMD', '0x10de': 'NVIDIA', '0x8086': 'Intel'}
REQUIRED_COMMANDS = ('systemd-run', 'systemctl', 'loginctl', 'ip', 'pgrep')
STATIC = re.compile(r'(?:stream\.html|config\.js|stream\.js|common\.js|[0-9]+\.js|moonlight\.svg|[a-f0-9]{20}\.(?:js|png|svg|wasm))')
STREAM = re.compile(WEBRTC + r'/[0-9]{1,10}')
COOKIE_TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')


def command(*args, timeout=8):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)


def successful(*args, timeout=20):
    try:
        result = command(*args, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f'{Path(args[0]).name} did not complete.') from error
    if result.returncode:
        raise ValueError(f'{Path(args[0]).name} failed (exit {result.returncode}).')
    return result.stdout.strip()


def active(unit):
    try:
        return command('systemctl', '--user', 'is-active', '--quiet', unit, timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def start_unit(unit, argv, *, cwd=None, variables=()):
    if active(unit):
        return
    options = ['--unit='+unit, '--collect', '--quiet', '-p', 'UMask=0077', '-p', 'TimeoutStopSec=10s']
    options.extend('--setenv='+value for value in variables)
    if cwd is not None:
        options.append('--working-directory='+str(cwd))
    successful('systemd-run', '--user', *options, '--', *map(str, argv))


def settings():
    return access.read(SETTINGS, {})


def installed():
    if not selected() or not (ARTIFACT/'web-server').is_file():
        return False
    try:
        return not settings().get('managed') or (PORTABLE/'usr/bin/sunshine').is_file()
    except (OSError,ValueError):
        return False


def selected():
    return SETTINGS.is_file()


def local_app(config):
    endpoint = config.get('endpoint', '')
    if not (config.get('enabled') and endpoint and endpoint == config.get('origin') and config.get('staticDirectory')):
        return False
    scheme = urlsplit(endpoint).scheme
    kind, bind = access.mode(config), config.get('bind', '')
    if kind == 'http':
        return scheme == 'http' and access.same_lan(config, bind)
    if kind == 'tailscale':
        return scheme == 'https' and access.tail_ipv4(bind)
    return kind == 'https' and scheme == 'https' and access.private_ipv4(bind)


def session_kind():
    try:
        session = successful('loginctl', 'show-user', str(os.getuid()), '-p', 'Display', '--value', timeout=3)
        details = successful('loginctl', 'show-session', session, '-p', 'Desktop', '-p', 'Type',
                             '-p', 'Active', '-p', 'Remote', timeout=3)
    except ValueError:
        return 'unavailable'
    data = dict(line.split('=', 1) for line in details.splitlines() if '=' in line)
    if data.get('Active') != 'yes' or data.get('Remote') != 'no':
        return 'unavailable'
    if 'gamescope' in data.get('Desktop', '').lower():
        return 'game'
    if data.get('Type') in ('wayland', 'x11'):
        if command('pgrep', '-u', str(os.getuid()), '-x', 'gamescope', timeout=2).returncode == 0:
            if data.get('Desktop', '').lower() in ('steam', 'gamescope', ''):
                return 'game'
        return data['Type']
    return 'unavailable'


def flatpak_locations():
    if not shutil.which('flatpak'):
        return []
    return [scope for scope in ('--user', '--system')
            if command('flatpak', 'info', scope, APP_ID).returncode == 0]


def provider():
    flats = flatpak_locations()
    native = shutil.which('sunshine')
    units = [unit for unit in EXTERNAL_UNITS if active(unit)]
    brew_units = [unit for unit in EXTERNAL_UNITS if unit.startswith('homebrew.') and
                  command('systemctl','--user','cat',unit,timeout=3).returncode == 0]
    if len(units) > 1 or len(flats) > 1 or (flats and (native or brew_units)):
        raise ValueError('Multiple Sunshine installations or services were detected. Keep one active installation.')
    if flats:
        return 'flatpak', flats[0], units
    if native or units or brew_units:
        return 'native', native or '', units
    return None, '', []


def download_verified(url, target, sha, limit):
    opener = build_opener(ProxyHandler({}))
    with opener.open(url, timeout=25) as source, target.open('wb') as file:
        if urlsplit(source.geturl()).scheme != 'https':
            raise ValueError('Streaming component downloads require HTTPS.')
        digest = hashlib.sha256()
        while chunk := source.read(64 * 1024):
            limit -= len(chunk)
            if limit < 0:
                raise ValueError('The streaming component download is too large.')
            digest.update(chunk)
            file.write(chunk)
        if digest.hexdigest() != sha:
            raise ValueError('The streaming component download checksum is invalid.')


@contextmanager
def extraction(target):
    ARTIFACTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ARTIFACTS.is_symlink() or target.is_symlink() or ARTIFACTS.stat().st_mode & 0o077:
        raise ValueError('Unsafe streaming component directory.')
    if target.exists():
        raise ValueError('The pinned component directory is incomplete. Remove Remote Desktop Streaming and reinstall it.')
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as work:
        yield Path(work)


def download_bridge():
    arch = platform.machine()
    sha = BRIDGE_ASSETS[arch]
    if (ARTIFACT/'web-server').is_file() and (ARTIFACT/'.checksum').is_file() and (
            ARTIFACT/'.checksum').read_text() == sha:
        return
    url = (f'https://github.com/MrCreativ3001/moonlight-web-stream/releases/download/{BRIDGE_VERSION}/'
           f'moonlight-web-{arch}-unknown-linux-gnu.tar.gz')
    with extraction(ARTIFACT) as work:
        archive = work/'download.tar.gz'
        download_verified(url, archive, sha, 16_000_000)
        extracted = work/'package'
        with tarfile.open(archive, 'r:gz') as package:
            package.extractall(work, filter='data')
        if not (extracted/'static/stream.html').is_file() or not (extracted/'web-server').is_file():
            raise ValueError('The bridge package is incomplete.')
        (extracted/'web-server').chmod(0o700)
        (extracted/'.checksum').write_text(sha)
        extracted.replace(ARTIFACT)


def download_sunshine():
    arch = platform.machine()
    sha = SUNSHINE_ASSETS[arch]
    if (PORTABLE/'usr/bin/sunshine').is_file() and (PORTABLE/'.checksum').is_file() and (
            PORTABLE/'.checksum').read_text() == sha:
        return
    base = f'https://github.com/SunshineStream/Sunshine/releases/download/v{SUNSHINE_VERSION}'
    with extraction(PORTABLE) as work:
        image = work/'sunshine.AppImage'
        download_verified(f'{base}/Sunshine_{SUNSHINE_VERSION}_{arch}.AppImage', image, sha, 70_000_000)
        image.chmod(0o700)
        result = subprocess.run([image,'--appimage-extract'], cwd=work, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        extracted = work/'squashfs-root'
        if result.returncode or not (extracted/'usr/bin/sunshine').is_file():
            raise ValueError('The verified Sunshine AppImage could not be extracted.')
        (extracted/'.checksum').write_text(sha)
        extracted.replace(PORTABLE)


def sunshine_config():
    return ROOT/'sunshine-config/sunshine/sunshine.conf'


def portable_environment():
    return ('CONFIGURATION_DIRECTORY='+str(sunshine_config().parent.parent), 'SUNSHINE_MIGRATE_CONFIG=0')


def preflight():
    if platform.machine() not in BRIDGE_ASSETS:
        raise ValueError('Moonlight Web Stream is available on x86-64 and ARM64.')
    missing = [command for command in REQUIRED_COMMANDS if not shutil.which(command)]
    if missing:
        raise ValueError('Missing streaming dependencies: ' + ', '.join(missing))
    return provider()


def install():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.is_symlink() or ROOT.stat().st_mode & 0o077:
        raise ValueError('The Remote Desktop configuration directory must be private.')
    current = settings()
    kind, scope, _ = preflight()
    download_bridge()
    managed = kind is None
    if kind is None:
        print('Installing the verified Sunshine AppImage for the current desktop user.', flush=True)
        download_sunshine()
        kind = 'portable'
    if current.get('kind') and current['kind'] != kind:
        raise ValueError('The Sunshine provider changed. Remove and reinstall Remote Desktop Streaming to select it.')
    current.update(kind=kind, scope=scope, managed=managed)
    if 'bridgeHeader' not in current:
        current['bridgeHeader'] = 'X-bcm-Bridge-' + secrets.token_hex(18)
    access.write(SETTINGS, current)
    return current


def prepare_managed(config):
    path = sunshine_config()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        apps = path.with_name('apps.json')
        access.write(apps, {'env': {}, 'apps': [{'name': 'Desktop', 'cmd': ''}]})
        release._atomic_bytes(path, ('bind_address = 127.0.0.1\nupnp = disabled\nsystem_tray = disabled\n'
                                     'sunshine_name = BCM Remote Desktop\n'
                                     'origin_web_ui_allowed = pc\n').encode(), 0o600)
    secret_path = ROOT/'sunshine-console.json'
    secret = access.read(secret_path, {})
    if not secret:
        secret = {'username': 'bcm-streaming', 'password': secrets.token_urlsafe(32)}
        process = subprocess.run([PORTABLE/'usr/bin/sunshine',path,'--creds',secret['username'],secret['password']],
                                 cwd=PORTABLE, env={**os.environ, **dict(v.split('=',1) for v in portable_environment())},
                                 capture_output=True, timeout=20)
        if process.returncode:
            raise ValueError('Could not create the local Sunshine credentials.')
        access.write(secret_path, secret)
    return secret


def start_host(config, mode, output=''):
    kind, _, units = provider()
    if kind is None and config.get('managed'):
        kind = 'portable'
    if kind != config.get('kind'):
        raise ValueError('The installed Sunshine provider changed. Reconfigure Remote Desktop Streaming.')
    if mode == 'game' and (kind != 'native' or not units):
        raise ValueError('Game Mode streaming requires an active native Sunshine service with KMS capture.')
    if mode == 'unavailable':
        raise ValueError('Open an active local graphical session before streaming.')
    if config.get('managed'):
        if units:
            raise ValueError('Another Sunshine service is active. Stop it before using the managed instance.')
        prepare_managed(config)
        if tcp_open(config.get('sunshinePort', SUNSHINE_PORT)) and not active(HOST_UNIT):
            raise ValueError('Sunshine is already running on the managed port. Close the other instance on the PC.')
        options = ['capture=kwin' if mode == 'wayland' else 'capture=x11']
        if output:
            options.append('output_name='+output)
        start_unit(HOST_UNIT, [PORTABLE/'usr/bin/sunshine', sunshine_config(), *options],
                   cwd=PORTABLE, variables=portable_environment())
    elif not tcp_open(config.get('sunshinePort', SUNSHINE_PORT)) and not units:
        for unit in EXTERNAL_UNITS:
            is_flatpak_unit = unit.startswith('app-')
            if is_flatpak_unit == (kind == 'flatpak') and command(
                    'systemctl', '--user', 'cat', unit, timeout=3).returncode == 0:
                successful('systemctl', '--user', 'start', unit)
                break
        else:
            raise ValueError('Start the existing Sunshine service on the PC and retry.')


def tcp_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.4):
            return True
    except OSError:
        return False


def wait_port(port, unit=None, *, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if tcp_open(port) and (unit is None or active(unit)):
            return
        time.sleep(.25)
    raise ValueError('The local streaming service did not start. Check capture approval and the local Sunshine service.')


def start_bridge(config, bind):
    desired = {'data_storage': {'type': 'json', 'path': str(ROOT/'bridge-data.json'),
                                'session_expiration_check_interval': {'secs': 300, 'nanos': 0}},
               'web_server': {'bind_address': f'127.0.0.1:{BRIDGE_PORT}', 'url_path_prefix': PREFIX.rstrip('/'),
                              'first_login_create_admin': False, 'first_login_assign_global_hosts': False,
                              'forwarded_header': {'username_header': config['bridgeHeader']}},
               'webrtc': {'ice_servers': [], 'port_range': dict(zip(('min','max'), MEDIA_PORTS)),
                          'nat_1to1': {'ice_candidate_type': 'host', 'ips': [bind]}}}
    if access.read(BRIDGE_CONFIG, {}) != desired:
        stop_unit(BRIDGE_UNIT)
        access.write(BRIDGE_CONFIG, desired)
    if tcp_open(BRIDGE_PORT) and not active(BRIDGE_UNIT):
        raise ValueError('The Moonlight Web Stream loopback port is in use.')
    start_unit(BRIDGE_UNIT, [ARTIFACT/'web-server', '--config-path', BRIDGE_CONFIG],
               cwd=ARTIFACT, variables=('RUST_LOG=warn',))
    wait_port(BRIDGE_PORT, BRIDGE_UNIT)


@contextmanager
def bridge(config, method, route, *, body=None, mime=None, etag=None):
    connection = HTTPConnection('127.0.0.1', BRIDGE_PORT, timeout=15)
    headers = {config['bridgeHeader']: 'bcm-local'}
    if mime:
        headers['Content-Type'] = mime
    if etag:
        headers['If-Match'] = etag
    try:
        connection.request(method, PREFIX + route, body=body, headers=headers)
        yield connection.getresponse()
    finally:
        connection.close()


def bridge_json(config, method, route, data=None):
    body = json.dumps(data).encode() if data is not None else None
    with bridge(config, method, route, body=body, mime='application/json' if body else None) as response:
        if response.status != 200:
            raise ValueError(f'Moonlight Web Stream could not complete its local request ({response.status}).')
        return json.loads(response.readline(128_000))


def sunshine_paths(config):
    if config.get('managed'):
        return sunshine_config().parent
    if config.get('kind') == 'flatpak':
        return HOME/'.var/app'/APP_ID/'config/sunshine'
    return Path(os.environ.get('XDG_CONFIG_HOME', HOME/'.config'))/'sunshine'


def sunshine_api(config, secret, route, data=None):
    certificate = sunshine_paths(config)/'credentials/cacert.pem'
    if not certificate.is_file():
        raise ValueError('Sunshine has not created a local certificate at its standard location.')
    context = ssl.create_default_context(cafile=str(certificate))
    # Sunshine's self-signed certificate is trusted from the selected local installation.
    context.check_hostname = False
    connection = HTTPSConnection('127.0.0.1', config.get('sunshinePort', SUNSHINE_PORT)+1, context=context, timeout=12)
    auth = base64.b64encode(f'{secret["username"]}:{secret["password"]}'.encode()).decode()
    headers = {'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json'}
    try:
        connection.request('POST' if data is not None else 'GET', '/api/'+route,
                           body=json.dumps(data).encode() if data is not None else None, headers=headers)
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError('Sunshine rejected the local request. Check the existing credentials and port.')
            return json.loads(response.read(128_000))
    finally:
        connection.close()


def desktop_entry(config):
    path = sunshine_paths(config)/'apps.json'
    sunshine = path.with_name('sunshine.conf')
    conf = sunshine.read_text() if sunshine.is_file() else ''
    app_file = re.search(r'^\s*file_apps\s*=\s*(\S[^\r\n]*)', conf, re.M)
    if app_file:
        path = path.parent / app_file[1].strip()
    data = json.loads(path.read_text(encoding='utf-8'))
    choices = [item for item in data.get('apps', []) if item.get('name') == 'Desktop']
    if len(choices) != 1 or any(choices[0].get(key) for key in ('cmd', 'prep-cmd', 'detached')):
        raise ValueError('Sunshine needs one Desktop application entry without launch or preparation commands.')
    if not choices[0].get('exclude-global-prep-cmd') and re.search(
            r'^\s*global_prep_cmd\s*=\s*(?!\[\s*\]\s*$)\S', conf, re.M):
        raise ValueError('Exclude the Desktop entry from existing Sunshine global preparation commands.')


def configure(username='', password='', port=SUNSHINE_PORT):
    if not isinstance(username, str) or not isinstance(password, str) or len(username)>128 or len(password)>256:
        raise ValueError('Check the existing Sunshine credentials.')
    try:
        return configure_services(username, password, port)
    finally:
        stop()


def configure_services(username, password, port):
    if not installed():
        raise ValueError('Install Remote Desktop Streaming first.')
    if type(port) is not int or not 1025 <= port <= 65534:
        raise ValueError('Enter the local Sunshine HTTP port.')
    config = settings()
    if config['managed']:
        port = SUNSHINE_PORT
    if config.get('hostId') and config.get('sunshinePort') != port:
        raise ValueError('The existing bridge pairing uses a different Sunshine port.')
    config['sunshinePort'] = port
    start_host(config, session_kind())
    verify_host(config, seconds=45)
    desktop_entry(config)
    start_bridge(config, '127.0.0.1')
    host = config.get('hostId')
    if host:
        data = bridge_json(config, 'GET', 'api/host?' + urlencode({'host_id':host}))['host']
    else:
        data = bridge_json(config, 'POST', 'api/host', {'address':'127.0.0.1','http_port':port})['host']
        host = config['hostId'] = data['host_id']
        access.write(SETTINGS, config)
    if data['paired'] != 'Paired':
        secret = prepare_managed(config) if config['managed'] else {'username':username, 'password':password}
        if not secret['username'] or not secret['password']:
            raise ValueError('Enter the existing Sunshine credentials to approve the one-time pairing.')
        if sunshine_api(config, secret, 'pin')['pairings']:
            raise ValueError('Finish existing Sunshine pairing requests before continuing.')
        payload = json.dumps({'host_id':host}).encode()
        with bridge(config, 'POST', 'api/pair', body=payload, mime='application/json') as response:
            first = json.loads(response.readline(4096))
            pin = first.get('Pin') if isinstance(first, dict) else None
            if not isinstance(pin, str) or not re.fullmatch(r'[0-9]{4}', pin):
                raise ValueError('Moonlight Web Stream did not start a pairing request.')
            for _ in range(25):
                requests = sunshine_api(config, secret, 'pin')['pairings']
                if requests:
                    break
                time.sleep(.15)
            if len(requests) != 1 or requests[0]['address'] != '127.0.0.1':
                raise ValueError('Sunshine did not report a unique local pairing request.')
            if not sunshine_api(config, secret, 'pin', {'pairing_id':requests[0]['id'], 'pin':pin,
                                                       'name':'BCM Remote Desktop'})['status']:
                raise ValueError('Sunshine did not confirm the pairing.')
            result = json.loads(response.readline(128_000))
            if not isinstance(result, dict) or 'Paired' not in result:
                raise ValueError('Moonlight Web Stream did not confirm the pairing.')
    apps = bridge_json(config, 'GET', 'api/apps?' + urlencode({'host_id':host}))['apps']
    choices = [item['app_id'] for item in apps if item['title'] == 'Desktop']
    if len(choices) != 1:
        raise ValueError('The paired Sunshine host did not report a unique Desktop entry.')
    config['appId'] = choices[0]
    access.write(SETTINGS, config)
    return status(diagnostics=True)


def capture_log(config):
    log = sunshine_paths(config)/'sunshine.log'
    try:
        with log.open('rb') as source:
            source.seek(max(0, log.stat().st_size-128_000))
            return source.read(128_000).decode(errors='replace')
    except OSError:
        return ''


def capture_info(config):
    tail = capture_log(config)
    codecs = dict(re.findall(r'Found (H\.264|HEVC|H\.265|AV1) encoder: ([A-Za-z0-9_ .\[\]-]+)', tail))
    capture = re.findall(r'Screencasting with ([A-Za-z0-9 /()-]+)', tail)
    return codecs, capture[-1].strip() if capture else ''


def verify_host(config, *, seconds):
    wait_port(config.get('sunshinePort', SUNSHINE_PORT), HOST_UNIT if config['managed'] else None, seconds=seconds)
    if config['managed'] and not capture_info(config)[0]:
        raise ValueError('Sunshine could not initialize screen capture or an encoder. Check the approval on the PC.')


def service_status():
    bridge_active = active(BRIDGE_UNIT)
    sunshine_active = active(HOST_UNIT)
    return {'bridgeActive':bridge_active,'managedSunshineActive':sunshine_active,
            'canStop':bridge_active or sunshine_active,
            'recoveryPending':not bridge_active and not sunshine_active and remote_layout.journal_path().exists()}



def status(remote=None, *, diagnostics=False):
    if remote is None:
        remote = next((entry for entry in access.connections().values() if local_app(entry)),{})
    config = settings()
    present = installed()
    configured = bool(present and config.get('appId'))
    result = {'installed':present, 'configured':configured, 'available':configured and local_app(remote)}
    if diagnostics:
        mode = session_kind() if present else 'unavailable'
        vendors = set()
        if present:
            for node in Path('/sys/class/drm').glob('renderD*'):
                try:
                    vendor = (node/'device/vendor').read_text().strip()
                    vendors.add(GPU_VENDORS.get(vendor, vendor))
                except OSError:
                    pass
        codecs, capture = capture_info(config) if present else ({}, '')
        result.update(session=mode, provider=config.get('kind', ''), managed=bool(config.get('managed')),
                      **service_status(), gpu=sorted(vendors),
                      codecs=codecs, capture=capture, sunshinePort=config.get('sunshinePort', SUNSHINE_PORT),
                      inputReady=os.access('/dev/uinput',os.W_OK),
                      captureIssue=('Game Mode requires a native Sunshine service with KMS capture.'
                                    if mode == 'game' and config.get('kind') != 'native' else ''))
    return result


def unit_state(unit):
    result = command('systemctl','--user','show','--property=LoadState,ActiveState',unit,timeout=4)
    values = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') == 'not-found':
        return 'inactive'
    if result.returncode or 'ActiveState' not in values:
        raise ValueError('Could not inspect the Manager streaming service.')
    return values['ActiveState']


def require_capture_idle():
    if any(unit_state(unit) not in ('inactive','failed') for unit in (BRIDGE_UNIT,HOST_UNIT)):
        raise ValueError('Stop Remote Desktop before changing or accepting the display layout.')


def stop_unit(unit):
    if unit_state(unit) not in ('inactive','failed'):
        successful('systemctl','--user','stop',unit)
        if unit_state(unit) not in ('inactive','failed'):
            raise ValueError('The streaming service has not released its resources.')


def stop():
    stop_unit(BRIDGE_UNIT)
    stop_unit(HOST_UNIT)
    restore_audio_output()


def stop_and_restore():
    if remote_layout.journal_path().exists():
        layout = remote_layout.Layout(None,session_kind)
        if not layout.restore(stop):
            raise ValueError('Streaming stopped. Open a KDE Wayland desktop to finish display recovery.')
    else:
        stop()



def audio_recovery_path():
    return ROOT/'previous-audio-output.json'


def default_audio_output():
    return successful('pactl','get-default-sink',timeout=3)


def remember_audio_output():
    try:
        sink = default_audio_output()
        if sink and not sink.startswith('sink-sunshine-'):
            access.write(audio_recovery_path(),{'sink':sink})
    except (OSError,ValueError):
        pass


def restore_audio_output():
    path = audio_recovery_path()
    if not path.is_file() or active(HOST_UNIT):
        return
    try:
        original = access.read(path,{}).get('sink')
        if original and default_audio_output().startswith('sink-sunshine-'):
            outputs = successful('pactl','list','short','sinks',timeout=3)
            if any(row.split('\t')[1:2] == [original] for row in outputs.splitlines()):
                successful('pactl','set-default-sink',original,timeout=3)
        path.unlink(missing_ok=True)
    except (OSError,ValueError):
        # PipeWire may be starting after login. Keep the saved output for recovery.
        pass


def capture_permission_files(home):
    data = Path(os.environ.get('XDG_DATA_HOME', home/'.local/share'))
    artifacts = bcm_paths.data_dir(home)/'remote-desktop'
    applications = data/'applications'
    if applications.is_symlink():
        return
    for path in applications.glob(APP_ID+'.kwin*.desktop'):
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid():
            continue
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        if 'X-KDE-Wayland-Interfaces=zkde_screencast_unstable_v1' not in lines or 'NoDisplay=true' not in lines:
            continue
        executable = next((Path(line.removeprefix('Exec=')) for line in lines if line.startswith('Exec=')), None)
        if executable and executable.name == 'sunshine' and executable.is_relative_to(artifacts.resolve()):
            yield path


def remove_capture_permissions(home=None):
    for path in capture_permission_files(home or HOME):
        path.unlink()


def remove(*, preserve_settings=False):
    stop_and_restore()
    remove_capture_permissions()
    for path in (ARTIFACTS,) if preserve_settings else (ARTIFACTS, ROOT):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
    if not preserve_settings:
        access.clear_streaming_permissions()


def allowed_peer(remote, client):
    if access.mode(remote) == 'http':
        return access.same_lan(remote, client)
    if access.mode(remote) == 'tailscale':
        return access.tail_ipv4(client)
    try:
        address = ipaddress.IPv4Address(client)
        bind = ipaddress.IPv4Address(remote['bind'])
        interfaces = json.loads(successful('ip','-j','-4','address','show',timeout=3))
        return any(addr['local'] == str(bind) and address in ipaddress.IPv4Network(
            (bind, addr['prefixlen']), strict=False) for interface in interfaces for addr in interface['addr_info'])
    except (ValueError, KeyError):
        return False


def quality(data):
    size, fps, bitrate = data.get('resolution'), data.get('fps'), data.get('bitrate')
    if (size not in ('720p','1080p') or type(fps) is not int or fps not in (30,60) or
            type(bitrate) is not int or not 2000 <= bitrate <= 20000):
        raise ValueError('Choose a supported resolution, frame rate and bitrate.')
    return size, fps, bitrate


def display_options(inventory):
    if not settings().get('managed') or session_kind() not in ('wayland','x11'):
        return []
    options = [{'id':row['output'], 'label':row.get('label') or row['output'], 'mode':row.get('mode', ''),
                'connector':row.get('name') or row['output'], 'primary':bool(row.get('primary')),
                'orientation':row.get('orientation','normal')}
            for row in inventory().get('connected', [])
            if row.get('enabled') and re.fullmatch(r'[A-Za-z0-9_-]{1,48}', row.get('output', ''))]
    return sorted(options,key=lambda row:(not row['primary'],row['id']))


def display_dimensions(size, display=None):
    width, height = (1280,720) if size == '720p' else (1920,1080)
    if not display or not (mode := re.match(r'^([0-9]{3,5})x([0-9]{3,5})(?:@|$)',display.get('mode',''))):
        return width,height
    physical_width, physical_height = map(int,mode.groups())
    if display.get('orientation') in ('left','right'):
        physical_width,physical_height = physical_height,physical_width
    if min(physical_width,physical_height) < 128:
        return width,height
    if physical_height > physical_width:
        width,height = height,width
    scale = min(width/physical_width,height/physical_height)
    dimensions = tuple(round(side*scale/2)*2 for side in (physical_width,physical_height))
    return dimensions if min(dimensions) >= 128 else (width,height)


def start_capture(config, mode, display, alternatives):
    output = display['id'] if display else ''

    def verify_output(output):
        log = capture_log(config)
        if mode == 'x11':
            names = re.findall(r"Streaming display: ([A-Za-z0-9_-]+) with res |Couldn't get info for requested display",log)
        else:
            names = re.findall(r'\[kwingrab\] Screencasting output name ([A-Za-z0-9_-]+) ',log)
        if names and names[-1] != output:
            raise ValueError('Sunshine could not capture the selected KDE output.')

    try:
        start_host(config,mode,output)
        verify_host(config,seconds=32 if alternatives else 45)
        if output:
            verify_output(output)
    except ValueError:
        if not alternatives:
            raise
        # Only the managed Sunshine service is restarted. The graphical session
        # and the display layout are outside this operation.
        stop_unit(HOST_UNIT)
        fallback = alternatives[0]
        start_host(config,mode,fallback['id'])
        verify_host(config,seconds=16)
        verify_output(fallback['id'])
        return fallback, 'The primary display could not be captured. Streaming a compatible display.'
    return display, ''


def cookie_name(kind):
    return 'bcmDesktopHttp' if kind == 'http' else 'bcmDesktop'


def cookie_token(header, kind='https'):
    name = cookie_name(kind)
    values = [value.strip().partition('=')[2] for value in header.split(';')
              if value.strip().partition('=')[0] == name]
    return values[0] if len(values) == 1 and COOKIE_TOKEN.fullmatch(values[0]) else None


def check_offer(body, config, stream_quality, dimensions=None):
    size, fps, bitrate = stream_quality
    width, height = dimensions or display_dimensions(size)
    expected = {'host-id': str(config['hostId']), 'app-id': str(config['appId']),
                'mode': f'{width}x{height}x{fps}', 'bitrate': str(bitrate), 'hdr': '0'}
    fields = {}
    for key, value in re.findall(r'^a=x-moonlight-([a-z-]+):([^\r\n]+)', body.decode(), re.M):
        if key in fields:
            raise PermissionError('Duplicate stream option.')
        fields[key] = value
    if any(fields.get(key) != value for key, value in expected.items()):
        raise PermissionError('Stream does not match the authorized desktop session.')


def local_ice(body, peer, *, replace_mdns=False):
    # The LAN signaling socket already identifies the approved client. Chrome
    # can advertise its host candidate as a .local name even when multicast
    # between client and bridge fails. Use that socket's peer IP and keep the
    # browser's UDP port. The answer and the tailnet path require exact IPs.
    output = []
    for line in body.decode().splitlines(keepends=True):
        if line.startswith('a=candidate:'):
            candidate = line.rstrip('\r\n')
            parts = candidate.split()
            if len(parts) < 8 or parts[2].lower() != 'udp':
                continue
            if parts[4] != peer:
                if not (replace_mdns and parts[6:8] == ['typ', 'host']
                        and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.local', parts[4], re.I)
                        and re.fullmatch(r'[1-9][0-9]{0,4}', parts[5]) and int(parts[5]) <= 65535):
                    continue
                parts[4] = peer
                line = ' '.join(parts) + line[len(candidate):]
        output.append(line)
    return ''.join(output).encode()


class Sessions:
    """One short-lived viewing lease for the physical PC."""

    def __init__(self, remote, inventory=lambda: {}, layout=None):
        self.remote = remote
        self.inventory = inventory
        self.layout = layout
        self.recovery_due = 0.0
        self.recovery_failures = 0
        self.recovery_event = None
        self.recovery_budget_blocked = False
        self.recovery_phase = 'pending'
        self.lock = threading.RLock()
        self.lease_changed = threading.Condition(self.lock)
        self.current = None
        self.done = threading.Event()
        self.monitor = None

    def authorized(self, lease):
        device = access.devices().get(lease['device'], {})
        return (device.get('digest') == lease['digest'] and 'streaming' in device.get('scopes', [])
                and access.active_config(lease.get('remote',self.remote)) and installed())

    def recover_layout(self, *, force=False, event=None, capture_stopped=False, reset_attempts=False):
        if not remote_layout.journal_path().exists():
            self.recovery_due = self.recovery_failures = 0
            self.recovery_budget_blocked = False
            return True
        if not self.layout or self.current:
            return False
        now = time.monotonic()
        if event is not None and event != self.recovery_event:
            self.recovery_event = event
            self.recovery_budget_blocked = False
            self.recovery_failures = 0
            if not self.recovery_due or now >= self.recovery_due - 50:
                self.recovery_due = min(now+2,self.recovery_due)
        if not force and now < self.recovery_due:
            return False
        if session_kind() != 'wayland':
            self.recovery_phase = 'unavailable'
            self.recovery_due = now+15
            return False
        previously_blocked = self.recovery_budget_blocked and not reset_attempts
        self.recovery_due = now + min(60,15 * 2**min(2,self.recovery_failures))
        if not previously_blocked:
            self.recovery_phase = 'restoring'
        try:
            release_capture = (lambda: None) if capture_stopped else require_capture_idle if previously_blocked else stop
            if reset_attempts:
                complete = self.layout.retry_restore(release_capture)
            else:
                complete = self.layout.restore(release_capture)
            self.recovery_phase = 'clear' if complete else 'pending'
            if complete:
                self.recovery_failures = 0
                self.recovery_budget_blocked = False
            return complete
        except remote_layout.LIFECYCLE_ERRORS as error:
            self.recovery_failures += 1
            if isinstance(error,remote_layout.RecoveryBudgetExhausted):
                self.recovery_budget_blocked = True
            self.recovery_phase = 'failed'
            if self.recovery_failures == 1:
                print(f'BCM Remote display recovery is pending. {error}',flush=True)
            return False

    def capture_target(self, output, mode):
        displays = display_options(self.inventory)
        if not isinstance(output,str) or (output and output not in {row['id'] for row in displays}):
            raise ValueError('The selected capture display is no longer available.')
        chosen = next((row for row in displays if row['id'] == output),None) if output else next(iter(displays),None)
        if chosen:
            if output:
                return chosen,[], ''
            if chosen['primary']:
                return chosen,displays[1:], ''
            return chosen,[], 'KDE has no available primary capture target. Using a compatible display.'
        if mode == 'game':
            active_outputs = [row for row in self.inventory().get('connected',[]) if row.get('enabled')]
            if len(active_outputs) == 1:
                row = active_outputs[0]
                name = row.get('label') or row['name']
                return None,[],f'Gamescope has one active output ({name}). Sunshine uses its configured KMS capture target.'
            return None,[], 'Sunshine selects its configured KMS output. BCM cannot identify a unique Gamescope output.'
        return None,[], 'Sunshine uses its configured capture target on this session.'

    def begin(self, device, client, options, *, remote=None):
        remote = self.remote if remote is None else remote
        if self.done.is_set() or not local_app(remote) or not allowed_peer(remote, client):
            raise PermissionError
        preset = quality(options)
        selection = options.get('configuration','current')
        if selection not in ('adaptive','current','profile'):
            raise ValueError('Choose a supported display configuration.')
        output = options.get('display','')
        replacement = options.get('replaceLease')
        recovery_notice = ''
        with self.lock:
            approved = access.devices().get(device,{})
            if (self.done.is_set() or 'streaming' not in approved.get('scopes',[])
                    or not access.active_config(remote)):
                raise PermissionError
            current = self.current
            mode = session_kind()
            if replacement is not None:
                if (not current or current['id'] != replacement or current['device'] != device
                        or current['client'] != client or current['remote'] != remote or not self.authorized(current)
                        or time.monotonic() >= current['deadline'] or mode != current['mode']):
                    raise PermissionError
                targeted = self.capture_target(output,mode)
            else:
                if current and self.authorized(current) and time.monotonic() < current['deadline']:
                    raise ValueError('Another approved device is already using Remote Desktop.')
                self.end()
                if remote_layout.journal_path().exists():
                    if selection == 'profile':
                        raise ValueError('Resolve display recovery before streaming with a temporary profile.')
                    if selection == 'adaptive':
                        selection = 'current'
                        recovery_notice = 'Display recovery is pending. Streaming with the current layout.'
                targeted = self.capture_target(output,mode) if selection == 'current' else None
            config = settings()
            if not config.get('appId'):
                raise ValueError('Configure Remote Desktop Streaming in the Manager first.')
            lease_id = replacement or secrets.token_urlsafe(18)
            layout_notice = current.get('layoutNotice','') if replacement is not None else recovery_notice
            with release.installation_lock():
                try:
                    if replacement is not None:
                        current['restarting'] = True
                        self.stop_media(current)
                        current['resource'] = None
                    elif self.layout:
                        if selection != 'current' and mode == 'wayland' and not config.get('managed'):
                            if selection == 'profile':
                                raise ValueError('Profile streaming requires Sunshine managed by BCM.')
                            layout_notice = 'Sunshine uses an existing capture configuration. Keeping the current layout.'
                        else:
                            layout_notice = self.layout.apply(selection,{**options,'_layoutSession':lease_id}) or layout_notice
                    if targeted is None:
                        targeted = self.capture_target('',mode)
                    display,alternatives,notice = targeted
                    if not display and mode == 'wayland' and selection != 'current' and remote_layout.journal_path().exists():
                        raise ValueError('Sunshine could not identify an output in the temporary KDE layout.')
                    if config.get('managed'):
                        remember_audio_output()
                    display,fallback = start_capture(config,mode,display,alternatives)
                    notice = fallback or notice
                    desktop_entry(config)
                    start_bridge(config,remote['bind'])
                    host = bridge_json(config,'GET','api/host?'+urlencode({'host_id':config['hostId']}))['host']
                    if host['paired'] != 'Paired':
                        raise ValueError('Approve the Sunshine pairing again in the Manager.')
                    if host['current_game'] not in (0,config['appId']):
                        raise ValueError('Sunshine is streaming a different application. Close that session first.')
                except (*remote_layout.LIFECYCLE_ERRORS,HTTPException,KeyError):
                    try:
                        stop()
                    finally:
                        if replacement is not None:
                            current['deadline'] = time.monotonic()+LEASE_SECONDS
                        elif selection != 'current':
                            self.recover_layout(force=True)
                    raise
            token = secrets.token_urlsafe(32)
            input_id = secrets.token_urlsafe(18)
            dimensions = display_dimensions(preset[0],display)
            self.current = {'device':device,'digest':approved['digest'],'token':token,'client':client,'id':lease_id,
                            'deadline':time.monotonic()+LEASE_SECONDS,'mode':mode,'quality':preset,'config':config,
                            'dimensions':dimensions,'resource':None,'layoutNotice':layout_notice,'inputId':input_id,'remote':remote}
            self.current['layoutChanged'] = (current.get('layoutChanged',False) if replacement is not None
                else selection != 'current' and not layout_notice and remote_layout.journal_path().exists())
            if self.monitor is None:
                self.monitor = threading.Thread(target=self.watch,daemon=True,name='BCM desktop leases')
                self.monitor.start()
            self.lease_changed.notify()
        _,fps,bitrate = preset
        query = urlencode({'hostId':config['hostId'],'appId':config['appId'],'videoSize':'custom',
                           'videoSizeCustom.width':dimensions[0],'videoSizeCustom.height':dimensions[1],'fps':fps,
                           'bitrate':bitrate,'hdr':'false','dataTransport':'webrtc','language':'en'})
        return {'path':PREFIX+'stream.html?'+query,'lease':lease_id,'display':display,
                'captureNotice':' '.join(part for part in (layout_notice,notice) if part),'textMode':mode,
                'inputId':input_id},token

    def insert_text(self, device, client, lease_id, insert, *, input_id=None, remote=None):
        with self.lock:
            current = self.current
            if (not current or current['device'] != device or current['client'] != client
                    or (remote is not None and current['remote'] != remote)
                    or current['id'] != lease_id or (input_id is not None and current['inputId'] != input_id)
                    or not current['resource'] or not self.authorized(current)
                    or time.monotonic() >= current['deadline'] or not active(BRIDGE_UNIT)
                    or session_kind() != current['mode']):
                raise PermissionError
            if current['mode'] not in ('wayland','game'):
                raise ValueError('Text insertion requires KDE Wayland or a supported Game Mode session.')
            return insert()

    def refresh(self, device, lease_id, *, remote=None):
        with self.lock:
            current = self.current
            if (not current or current['device'] != device or current['id'] != lease_id
                    or (remote is not None and current['remote'] != remote) or not self.authorized(current) or not active(BRIDGE_UNIT)
                    or time.monotonic() >= current['deadline']):
                raise PermissionError
            if current['resource']:
                current['deadline'] = time.monotonic()+LEASE_SECONDS
            return bool(current['resource'])

    def stop_media(self, current):
        try:
            if current['resource'] and active(BRIDGE_UNIT):
                with bridge(current['config'],'DELETE',current['resource']) as response:
                    response.read(4096)
        except (OSError,HTTPException):
            pass
        finally:
            stop()

    def end(self, device=None, lease_id=None, *, remote=None):
        with self.lock:
            current = self.current
            if (not current or (remote is not None and current['remote'] != remote)
                    or (device is not None and (current['device'] != device or current['id'] != lease_id))):
                return
            self.current = None
            stopped = False
            try:
                self.stop_media(current)
                stopped = True
            finally:
                if current.get('layoutChanged'):
                    self.recover_layout(force=True,capture_stopped=stopped)

    def layout_pending(self):
        with self.lock:
            return self.current is None and remote_layout.journal_path().exists()

    def recovery_status(self, mode=None):
        if not remote_layout.journal_path().exists():
            return 'clear'
        if self.current is not None:
            return 'temporary' if self.current.get('layoutChanged') else 'pending'
        if self.recovery_phase == 'restoring':
            return 'restoring'
        if mode is not None and mode != 'wayland':
            return 'unavailable'
        return 'failed' if self.recovery_phase == 'failed' else 'pending'

    def keep_current_layout(self):
        with self.lock, release.installation_lock():
            if self.current is not None:
                raise ValueError('Stop Remote Desktop before accepting the current display layout.')
            if self.layout and remote_layout.journal_path().exists():
                self.layout.keep_current(require_capture_idle)
                self.recovery_due = self.recovery_failures = 0
                self.recovery_phase = 'clear'

    def retry_layout_recovery(self):
        with self.lock:
            if self.current is not None:
                raise ValueError('Stop the active stream before restoring the saved display layout.')
            path = remote_layout.journal_path()
            if not path.exists():
                return False
            if not self.layout or session_kind() != 'wayland':
                raise ValueError('Open a KDE Wayland desktop to retry display recovery.')
            self.recovery_due = self.recovery_failures = 0
            # A user-requested retry gets a fresh bounded correction budget.
            # Keep the original snapshot intact until KDE verifies restoration.
            if not self.recover_layout(force=True,reset_attempts=True):
                raise ValueError('KDE could not verify the saved layout. The recovery snapshot is still available for another retry.')
            return True

    def close(self):
        with self.lease_changed:
            self.done.set()
            self.lease_changed.notify()
        try:
            self.end()
        finally:
            self.recover_layout()

    def watch(self):
        while True:
            with self.lease_changed:
                self.lease_changed.wait_for(lambda: self.current is not None or self.done.is_set())
            if self.done.wait(4):
                return
            with self.lock:
                current = self.current
                if not current:
                    continue
                try:
                    if (time.monotonic() >= current['deadline'] or not self.authorized(current)
                            or (not current.get('restarting') and not active(BRIDGE_UNIT))
                            or (current['config']['managed'] and not current.get('restarting') and not active(HOST_UNIT))
                            or session_kind() != current['mode']):
                        self.end()
                except remote_layout.LIFECYCLE_ERRORS:
                    try:
                        self.end()
                    except remote_layout.LIFECYCLE_ERRORS:
                        pass

    def forward(self, token, client, method, path, headers, body, *, remote=None):
        with self.lock:
            lease = self.current
            if (not lease or not token or not secrets.compare_digest(lease['token'],token)
                    or lease['client'] != client or (remote is not None and lease['remote'] != remote)
                    or not self.authorized(lease)
                    or time.monotonic() >= lease['deadline']):
                raise PermissionError
            config = lease['config']
            tailnet = access.mode(lease['remote']) == 'tailscale'
            url = urlsplit(path)
            route = url.path.removeprefix(PREFIX)
            query = parse_qs(url.query, max_num_fields=24)
            static = method == 'GET' and STATIC.fullmatch(route)
            mime = headers.get('Content-Type','').split(';',1)[0]
            if static:
                upstream = route
            elif method == 'GET' and route in ('api/authenticate','api/user','api/role',
                                               'api/settings/default','api/settings/permissions'):
                if query:
                    raise PermissionError
                upstream = route
            elif method == 'OPTIONS' and route == WEBRTC:
                upstream = WEBRTC
            elif method == 'POST' and route == WEBRTC and mime == 'application/sdp':
                if lease['resource']:
                    raise PermissionError
                check_offer(body,config,lease['quality'],lease['dimensions'])
                body = local_ice(body, client, replace_mdns=not tailnet)
                upstream = WEBRTC
            elif method in ('PATCH','DELETE') and route == lease['resource'] and STREAM.fullmatch(route):
                if method == 'PATCH':
                    if mime != 'application/trickle-ice-sdpfrag':
                        raise PermissionError
                    body = local_ice(body, client, replace_mdns=not tailnet)
                upstream = route
            else:
                raise PermissionError
            etag = headers.get('If-Match') if method == 'PATCH' else None
            if etag and (len(etag) > 160 or '\r' in etag or '\n' in etag):
                raise PermissionError
            with bridge(config, method, upstream, body=body or None, mime=mime or None, etag=etag) as response:
                result = response.read(6_000_001)
                if len(result) > 6_000_000:
                    raise ValueError('Streaming response is too large.')
                code = response.status
                extra = {}
                if method == 'POST' and code == 201:
                    location = response.getheader('Location','')
                    if not location.startswith(PREFIX) or not STREAM.fullmatch(location[len(PREFIX):]):
                        stop_unit(BRIDGE_UNIT)
                        raise ValueError('Moonlight Web Stream returned an invalid session path.')
                    lease['resource'] = location[len(PREFIX):]
                    extra['Location'] = location
                    result = local_ice(result, lease['remote']['bind'])
                if method == 'DELETE' and code < 400:
                    lease['resource'] = None
                for header in ('Accept-Post','ETag'):
                    if value := response.getheader(header):
                        extra[header] = value
                for value in response.headers.get_all('Link', []):
                    if 'ice-server' in value:
                        raise ValueError('External ICE services are disabled.')
                if route == 'stream.html':
                    # The upstream viewer logs keyboard events and clipboard payloads via console.debug.
                    result = result.replace(b'<script src=stream.js>', (
                        b'<script>console.debug=()=>{};if(window.RTCPeerConnection){'
                        b'window.RTCPeerConnection=new Proxy(window.RTCPeerConnection,{construct(target,args){'
                        b'return window.bcmDesktopPeer=new target(...args);}});}</script><script src=stream.js>'),1)
                    extra['Content-Security-Policy'] = stream_csp(result)
                return code,result,response.getheader('Content-Type','application/octet-stream'),extra


def stream_csp(html):
    scripts = re.findall(rb'<script>(.*?)</script>', html, re.S)
    hashes = ' '.join("'sha256-"+base64.b64encode(hashlib.sha256(script).digest()).decode()+"'" for script in scripts)
    return ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval' " + hashes + "; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; "
            "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")


