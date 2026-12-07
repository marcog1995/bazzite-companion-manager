"""Version 1 of the unified BSM Remote listener (Instant LAN HTTP and HTTPS)."""
from __future__ import annotations

from collections import deque
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import ssl
import subprocess
import threading
import time
from urllib.parse import urlsplit, parse_qs

import manager as bsm
import remote_access as access
import remote_acme
import remote_sync as sync
import remote_tailscale
from lan_server import LimitedServer

PREFIX = '/remote/v1/'
STATIC = access.STATIC
DNS_SYNC_INTERVAL = 5 * 60
RENEW_INTERVAL = 24 * 60 * 60
ROUTES = {
    'GET': {'status', 'snapshot', 'audio', 'audio-outputs', 'displays', 'connected-displays', 'changes'},
    'POST': {'pair', 'sync', 'action', 'clipboard', 'apply-display', 'custom-details', 'select-audio-output', 'select-display'},
}


class RemoteServer(LimitedServer):
    def __init__(self, config):
        self.config = config
        self.transport = config.get('transport', 'https')
        self.tls = access.tls_context(config) if self.transport == 'https' else None
        self.attempts = {'pair': deque(), 'auth': deque()}
        self.stop_event = threading.Event()
        self.rebind_requested = False
        endpoint = urlsplit(config['endpoint'])
        default_port = access.DEFAULT_PORT if self.transport == 'http' else 443
        super().__init__((config['bind'], endpoint.port or default_port), RemoteHandler)
        try:
            self.changes = sync.ConfigurationChanges()
        except OSError:
            self.changes = None

    def shutdown(self):
        self.stop_event.set()
        super().shutdown()

    def server_close(self):
        self.stop_event.set()
        if self.changes:
            self.changes.close()
            self.changes = None
        super().server_close()

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            if self.tls is not None:
                with self.tls.wrap_socket(request, server_side=True) as secure:
                    self.finish_request(secure, client_address)
            else:
                self.finish_request(request, client_address)
        except (OSError, ssl.SSLError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def rate(self, key, limit, seconds):
        with self.session_lock:
            now = time.monotonic()
            attempts = self.attempts[key]
            while attempts and now - attempts[0] >= seconds:
                attempts.popleft()
            if len(attempts) >= limit:
                return False
            attempts.append(now)
            return True


def audio():
    def read(*args):
        result = bsm.script_check(args, 3)
        return result['output'].strip() if result['code'] == 0 else None

    return {'output': read('pactl', 'get-default-sink'), 'volume': read('pactl', 'get-sink-volume', '@DEFAULT_SINK@'),
            'mute': read('pactl', 'get-sink-mute', '@DEFAULT_SINK@'),
            'inventory': bsm.screen_audio_outputs(), 'microphone': read('pactl', 'get-default-source'),
            'micMute': read('pactl', 'get-source-mute', '@DEFAULT_SOURCE@'),
            'media': read('playerctl', 'status')}


class ClipboardError(ValueError):
    pass


def clipboard(data):
    command = bsm.BIN / 'clipboard-ssh'
    if not command.is_file():
        raise ClipboardError('Install the Clipboard component in the Manager.')
    operation = data.get('operation')
    read = operation == 'read'
    encoded = b''
    if not read:
        if operation not in ('insert', 'type', 'send', 'paste'):
            raise ClipboardError('Unknown clipboard operation.')
        value = data.get('text')
        if not isinstance(value, str) or not value or chr(0) in value:
            raise ClipboardError('Enter plain text to send.')
        try:
            encoded = value.encode('utf-8')
        except UnicodeEncodeError as error:
            raise ClipboardError('The text contains invalid Unicode.') from error
        if len(encoded) > 32768:
            raise ClipboardError('Send up to 32 KiB of plain text at a time.')
    # The web unit isolates /tmp and cannot acquire the ydotool group through
    # sg. Run the fixed SSH command in the user's service manager. Keep its
    # clipboard owner alive after the command exits, as in an SSH session.
    argv = ['systemd-run', '--user', '--pipe', '--wait', '--collect', '--quiet',
            '-p', 'RuntimeMaxSec=25s', '-p', 'KillMode=process', '--', str(command)]
    failure = ('Could not read the active PC clipboard. Copy plain text on the PC and try again.' if read else
               'The PC did not confirm text insertion. Check the Clipboard component and the active text field.')
    try:
        result = subprocess.run(argv + (['--read'] if read else []), input=encoded,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=27)
        if result.returncode == 0:
            return {'text': result.stdout.decode('utf-8')} if read else {
                'message': 'Text sent to the focused field.'}
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired) as error:
        raise ClipboardError(failure) from error
    raise ClipboardError(failure)


def run_action(data, scopes):
    action = data.get('action')
    entry = next((entry for group in sync.catalog()['groups'] for entry in group['entries']
                  if entry['id'] == action and entry['runnable']), None)
    if entry is None or 'control' not in scopes or (entry['custom'] and 'custom' not in scopes):
        raise PermissionError
    if entry['confirm'] and data.get('confirmation') != entry['confirm']:
        raise ValueError('Explicit confirmation required')
    result = bsm.run_test_action(action, '', True, data.get('confirmation'))
    return {'message': result['message']} if entry['custom'] else result


class RemoteHandler(BaseHTTPRequestHandler):
    server_version = 'BSM-Remote'
    timeout = 8

    def log_message(self, fmt, *args):
        pass

    def send(self, code, payload=b'', mime='application/json; charset=utf-8', extra=None):
        if isinstance(payload, dict):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Vary', 'Origin')
        origin = self.headers.get('Origin')
        if origin == self.server.config['origin']:
            self.send_header('Access-Control-Allow-Origin', origin)
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def client_allowed(self):
        if self.server.config.get('transport', 'https') != 'http':
            return True
        client_ip = self.client_address[0] if self.client_address else ''
        server_ip = (self.connection.getsockname()[0]
                     if getattr(self, 'connection', None) is not None else self.server.config.get('bind', ''))
        if access.private_ipv4(server_ip) and access.private_ipv4(client_ip):
            return True
        return server_ip == '127.0.0.1' and client_ip == '127.0.0.1' and self.server.config.get('bind') == '127.0.0.1'

    def host_allowed(self):
        return self.client_allowed() and self.headers.get_all('Host') == [urlsplit(self.server.config['endpoint']).netloc]

    def request_origin_allowed(self):
        origin = self.headers.get_all('Origin') or []
        if origin == [self.server.config['origin']]:
            return True
        return not origin and self.server.config['origin'] == self.server.config['endpoint'] and self.command == 'GET'

    def do_OPTIONS(self):
        method = self.headers.get('Access-Control-Request-Method')
        headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers', '').split(',')}
        route = urlsplit(self.path).path.removeprefix(PREFIX)
        if (not self.host_allowed() or not self.request_origin_allowed() or not self.path.startswith(PREFIX) or
                route not in ROUTES.get(method, ()) or not headers <= {'authorization', 'content-type', 'x-bsm-remote'} or
                'x-bsm-remote' not in headers):
            return self.send(403, {'error': 'Request denied'})
        self.send(204, extra={'Access-Control-Allow-Methods': method, 'Access-Control-Max-Age': '300',
                              'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-BSM-Remote'})

    def content(self):
        sizes = self.headers.get_all('Content-Length') or []
        if (self.headers.get('Transfer-Encoding') or len(sizes) != 1 or not re.fullmatch(r'[0-9]{1,6}', sizes[0]) or
                not 2 <= int(sizes[0]) <= 512_000 or
                self.headers.get('Content-Type', '').split(';')[0] != 'application/json'):
            raise ValueError('Bounded JSON body required')
        def reject_nonfinite(value):
            raise ValueError('Non-finite JSON values are not accepted')
        data = json.loads(self.rfile.read(int(sizes[0])).decode('utf-8'), parse_constant=reject_nonfinite)
        if not isinstance(data, dict):
            raise ValueError('JSON object required')
        return data

    def do_GET(self):
        if self.path.startswith(PREFIX):
            return self.dispatch()
        if not self.host_allowed():
            return self.send(403, {'error': 'Request denied'})
        route = urlsplit(self.path).path.removeprefix('/') or 'index.html'
        root = self.server.config.get('staticDirectory')
        if not root or route not in STATIC:
            return self.send(404, {'error': 'Not found'})
        directory = Path(root).resolve()
        target = (directory / route).resolve()
        if not target.is_relative_to(directory) or not target.is_file() or target.stat().st_size > 1_000_000:
            return self.send(404, {'error': 'Not found'})
        self.send(200, target.read_bytes(), STATIC[route])

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        if not self.host_allowed() or not self.request_origin_allowed() or self.headers.get('X-BSM-Remote') != '1':
            return self.send(403, {'error': 'Request denied'})
        route = urlsplit(self.path).path.removeprefix(PREFIX)
        if not self.path.startswith(PREFIX) or route not in ROUTES[self.command]:
            return self.send(404, {'error': 'Unknown API route', 'protocol': 1})
        try:
            # Honor Disable immediately, including while the process is restarting.
            config = access.settings()
            if config != self.server.config or not config.get('enabled'):
                return self.send(503, {'error': 'BSM Remote is disabled or restarting'})
            if route == 'pair':
                if not self.server.rate('pair', 8, 60):
                    return self.send(429, {'error': 'Wait before pairing again'})
                data = self.content()
                result = access.redeem(data.get('code'), data.get('deviceName'))
                return self.send(200, {**result, 'protocol': 1, 'manager': bsm.APP_VERSION})
            try:
                device, scopes = access.authorize(self.headers.get('Authorization', ''))
            except PermissionError:
                if not self.server.rate('auth', 40, 60):
                    return self.send(429, {'error': 'Wait before retrying authentication'})
                return self.send(401, {'error': 'Pair this device again in the Manager'})
            if route in {'snapshot','sync','displays','changes','audio-outputs','connected-displays'} and 'configuration' not in scopes:
                raise PermissionError
            if self.command == 'GET':
                result = self.read_route(route, scopes, device)
            elif route == 'sync':
                result = sync.apply(self.content(), device)
            else:
                result = self.run_route(route, scopes, self.content())
        except PermissionError:
            return self.send(403, {'error': 'Action or pairing request denied'})
        except ClipboardError as error:
            return self.send(422, {'error': str(error), 'feature': 'clipboard'})
        except sync.RevisionConflict:
            return self.send(409, {'error': 'Configuration changed. Read the latest revision.'})
        except (ValueError, KeyError, TypeError, RecursionError, RuntimeError) as error:
            message = str(error)[:350] if route in {'sync', 'select-audio-output', 'apply-display', 'select-display'} and isinstance(error, ValueError) else 'Manager rejected the request. Check the action, session and configuration.'
            return self.send(422, {'error': message})
        except OSError:
            return self.send(503, {'error': 'The Manager could not access a required resource'})
        return self.send(200, result)

    def read_route(self, route, scopes, device):
        changes = getattr(self.server, 'changes', None)
        cursor = changes.cursor if changes else None
        if route == 'changes':
            since = parse_qs(urlsplit(self.path).query, max_num_fields=1).get('since', [''])[0]
            if not changes or not re.fullmatch(r'[0-9]{1,24}', since):
                raise ValueError('Change notifications are unavailable.')
            cursor = changes.wait(since)
            if cursor is None:
                raise ValueError('Change notifications are busy.')
            access.authorize(self.headers['Authorization'])
            return {'protocol':1, 'cursor':cursor}
        if route == 'status':
            return {'protocol': 1, 'manager': bsm.APP_VERSION, 'scopes': scopes,
                    'transport': self.server.config.get('transport', 'https'),
                    'features': ['clipboard-send','clipboard-paste','clipboard-insert','display-audio'], 'cursor':cursor, **sync.version_info(device)}
        if route == 'snapshot':
            return {**sync.snapshot(device), 'cursor':cursor}
        if route == 'displays':
            return bsm.detect_displays()
        if route == 'connected-displays':
            return bsm.connected_displays()
        if route == 'audio-outputs':
            return bsm.screen_audio_outputs()
        if 'control' not in scopes:
            raise PermissionError
        return audio()

    def run_route(self, route, scopes, data):
        if not self.server.action_gate.acquire(blocking=False):
            raise ValueError('Another action is running')
        try:
            if route == 'clipboard':
                if 'clipboard' not in scopes:
                    raise PermissionError
                return clipboard(data)
            if route == 'select-display':
                if 'control' not in scopes:
                    raise PermissionError
                with bsm.controller_config_lock():
                    return bsm.select_display(data.get('id'))
            if route == 'select-audio-output':
                if 'control' not in scopes:
                    raise PermissionError
                return bsm.DISPLAY_AUDIO.select_output(data.get('id'))
            with bsm.controller_config_lock():
                sync.recover()
                if route == 'custom-details':
                    if 'custom' not in scopes:
                        raise PermissionError
                    for group in bsm.ssh_command_catalog()['groups']:
                        if group['id'] != 'custom':
                            continue
                        for item in group['entries']:
                            if item['id'] == data.get('action'):
                                return {'command': item['command']}
                    raise PermissionError
                if route == 'apply-display':
                    if 'control' not in scopes:
                        raise PermissionError
                    name = data.get('name')
                    if 'profile' in data:
                        profiles = sync.display_profiles(bsm.get_screens()['doc'])
                        if not isinstance(name, str) or profiles.get(name) != data['profile']:
                            raise ValueError('This display profile changed on the PC. Sync and review it before applying.')
                    result = bsm.apply_screen(name, data.get('confirmed') is True)
                    if result['exit']:
                        raise ValueError('The display mode could not be applied')
                    return result
                return run_action(data, scopes)
        finally:
            self.server.action_gate.release()


def start():
    config = access.settings()
    if not config.get('enabled'):
        return None
    if (config.get('transport', 'https') == 'https' and not config.get('tlsProvider')
            and config.get('acmeProvider') and config.get('acmeAutoDns')):
        try:
            current_ip = bsm._detect_lan_ip()
            if current_ip and current_ip != config.get('bind'):
                updated = remote_acme.sync_private_ipv4(config, current_ip)
                if updated:
                    config = updated
                    print(f'BSM Remote updated its DNS A record to {current_ip}.', flush=True)
        except (OSError, ValueError):
            print('BSM Remote could not synchronize its LAN IPv4 DNS record at startup.', flush=True)
    with bsm.controller_config_lock():
        sync.recover()
    server = RemoteServer(config)
    server.listen_thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 1}, daemon=True)
    server.listen_thread.start()
    if config.get('transport', 'https') == 'https' and (config.get('acmeProvider') or config.get('tlsProvider') == 'tailscale'):
        def renew_certificate():
            while server.listen_thread.is_alive() and not server.stop_event.is_set():
                try:
                    renewed = (remote_tailscale.renew(config) if config.get('tlsProvider') == 'tailscale'
                               else remote_acme.renew(config))
                    if renewed:
                        server.tls = access.tls_context(config)
                        print('BSM Remote HTTPS certificate renewed.', flush=True)
                except (OSError, ValueError):
                    provider = 'Tailscale' if config.get('tlsProvider') == 'tailscale' else 'the DNS provider'
                    print(f'BSM Remote could not renew its HTTPS certificate. Check {provider} in the Manager.', flush=True)
                # The existing service owns the listener and exits on disable.
                if server.stop_event.wait(RENEW_INTERVAL):
                    return
        threading.Thread(target=renew_certificate, daemon=True).start()
    if (config.get('transport', 'https') == 'https' and not config.get('tlsProvider')
            and config.get('acmeProvider') and config.get('acmeAutoDns')):
        def sync_lan_ip():
            while server.listen_thread.is_alive() and not server.stop_event.wait(DNS_SYNC_INTERVAL):
                try:
                    current_ip = bsm._detect_lan_ip()
                    if current_ip and current_ip != config.get('bind'):
                        updated = remote_acme.sync_private_ipv4(config, current_ip)
                        if updated:
                            server.rebind_requested = True
                            print(f'BSM Remote LAN IPv4 changed to {current_ip}; updated DNS and rebinding.', flush=True)
                            server.shutdown()
                            return
                except (OSError, ValueError):
                    print('BSM Remote could not update its LAN IPv4 DNS record. Will retry.', flush=True)
        threading.Thread(target=sync_lan_ip, daemon=True).start()
    return server
