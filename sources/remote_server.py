"""Shared BCM Remote application and independent connection listeners."""
from __future__ import annotations

from collections import deque
import base64
import binascii
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import CookieError, SimpleCookie
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import ssl
import subprocess
import threading
import time
import release_manager
from urllib.parse import urlsplit, parse_qs, quote

import file_transfer as transfers
import manager as bcm
from components import has_scripts
import remote_access as access
import remote_acme
import remote_tailscale
import remote_desktop as desktop
import remote_layout
import remote_input
import remote_sync as sync

PREFIX = '/bcm/v1/'
DOWNLOAD = PREFIX + 'file-download/'
FAVORITES_ACCEPT = 'application/json; bcm-favorites=1'
STATIC = access.STATIC
ROUTES = {
    'GET': {'status', 'snapshot', 'audio', 'audio-outputs', 'displays', 'connected-displays', 'changes',
            'desktop-displays', 'aliases', 'host-info', 'wake-on-lan', 'files', 'catalog'},
    'POST': {'pair', 'sync', 'action', 'clipboard', 'apply-display', 'custom-details', 'select-audio-output', 'select-display',
             'desktop-start', 'desktop-refresh', 'desktop-stop', 'desktop-recover', 'desktop-keep-layout', 'desktop-text', 'aliases-update', 'profile-exchange',
             'file-upload', 'file-ticket', 'file-decline', 'diagnostics', 'action-preview', 'display-preview', 'display-audio-test','keyboard-defaults'},
}
ROUTE_PROVIDERS = {
    'audio': ('audio',), 'audio-outputs': ('audio','displays'),
    'select-audio-output': ('audio','displays'),
    'displays': ('displays',), 'connected-displays': ('displays',),
    'select-display': ('displays',), 'apply-display': ('displays',),
    'display-preview': ('displays',), 'display-audio-test': ('displays',),
}
ROUTE_FEATURES = {
    'clipboard':'remote-clipboard','files':'file-transfer','file-upload':'file-transfer',
    'file-ticket':'file-transfer','file-decline':'file-transfer',
    'desktop-displays':'remote-desktop','desktop-start':'remote-desktop',
    'desktop-refresh':'remote-desktop','desktop-stop':'remote-desktop',
    'desktop-recover':'remote-desktop','desktop-keep-layout':'remote-desktop','desktop-text':'remote-desktop',
    'audio':'system-audio','select-audio-output':'system-audio',
    'displays':'display-hdr','connected-displays':'display-hdr','select-display':'display-hdr',
    'apply-display':'display-hdr','display-preview':'display-hdr','display-audio-test':'display-hdr',
}


def action_entry(action, scopes):
    entry = next((entry for group in sync.catalog()['groups'] for entry in group['entries']
                  if entry['id'] == action and entry['runnable']), None)
    if entry is None or 'control' not in scopes or (entry['custom'] and 'custom' not in scopes):
        raise PermissionError
    component = entry['component']
    if component == 'clipboard':
        if 'clipboard' not in scopes:
            raise PermissionError
        component = 'remote-clipboard'
    if not bcm.component_enabled(component):
        raise PermissionError
    return entry


def component_enablement(components):
    import component_state

    disabled = set(component_state.read(bcm.HOME)['disabled'])
    return {key:bcm.component_enabled(key, components, disabled)
            for key in (*bcm.FEATURES, *bcm.FEATURE_FOR_COMPONENT)}


def scoped_groups(scopes, groups):
    """Expose commands only to devices authorized to use their kind of action."""
    import component_state

    installed = bcm.installed_components()
    disabled = set(component_state.read(bcm.HOME)['disabled'])
    availability = {}

    def available(component):
        if component not in availability:
            feature = 'remote-clipboard' if component == 'clipboard' else component
            availability[component] = bcm.component_enabled(feature,installed,disabled)
        return availability[component]

    for group in groups:
        entries = [action for action in group['entries']
                   if (not action['custom'] or 'custom' in scopes)
                   and ('clipboard' if action['component'] == 'clipboard' else 'control') in scopes
                   and available(action['component'])]
        if entries:
            yield {**group, 'entries': entries}


class RemoteApplication:
    def __init__(self):
        self.desktop = desktop.Sessions({},bcm.connected_displays,remote_layout.Layout(bcm.SCREENS,desktop.session_kind))
        self.attempts = {'pair':deque(),'auth':deque()}
        self.slots = threading.BoundedSemaphore(12)
        self.action_gate = threading.BoundedSemaphore(1)
        self.session_lock = threading.Lock()
        self.transfers = transfers.Transfers()
        self.transfer_slots = threading.BoundedSemaphore(3)
        self.input_slot = threading.BoundedSemaphore(1)
        self.download_tickets = {}
        try:
            self.changes = sync.ConfigurationChanges()
        except OSError:
            self.changes = None

    def close(self):
        try:
            self.desktop.close()
        finally:
            if self.changes is not None:
                self.changes.close()
                self.changes = None


class RemoteServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 16
    allow_reuse_address = True

    def __init__(self, config, application=None):
        self.config = config
        kind = access.mode(config)
        if kind not in ('http','https','tailscale') or urlsplit(config['endpoint']).scheme != (
                'http' if kind == 'http' else 'https'):
            raise ValueError('The BCM Remote connection mode and address do not match.')
        self.tls = access.tls_context(config) if kind == 'https' else None
        self.finished = threading.Event()
        self.application = None
        self.owns_application = application is None
        # socketserver can call server_close() before the listener has started.
        super().__init__(access.listener(config), RemoteHandler)
        if application is None:
            application = RemoteApplication()
        self.application = application
        self.desktop = application.desktop
        self.changes = application.changes
        self.attempts = application.attempts
        self.slots = application.slots
        self.action_gate = application.action_gate
        self.session_lock = application.session_lock

    def server_close(self):
        self.finished.set()
        try:
            if self.application is not None:
                if self.owns_application:
                    self.application.close()
                else:
                    self.desktop.end(remote=self.config)
        finally:
            super().server_close()

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            if self.tls is None:
                self.finish_request(request, client_address)
            else:
                with self.tls.wrap_socket(request, server_side=True) as secure:
                    self.finish_request(secure, client_address)
        except (OSError, ssl.SSLError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def process_request(self,request,client_address):
        config = self.config
        kind = access.mode(config)
        if ((kind == 'http' and not access.same_lan(config, client_address[0]))
                or (kind == 'tailscale' and client_address[0] != '127.0.0.1')
                or not self.slots.acquire(blocking=False)):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request,client_address)
        except Exception:
            self.slots.release()
            raise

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
        result = bcm.script_check(args, 3)
        return result['output'].strip() if result['code'] == 0 else None

    return {'output': read('pactl', 'get-default-sink'), 'volume': read('pactl', 'get-sink-volume', '@DEFAULT_SINK@'),
            'mute': read('pactl', 'get-sink-mute', '@DEFAULT_SINK@'),
            'inventory': bcm.screen_audio_outputs(), 'microphone': read('pactl', 'get-default-source'),
            'micMute': read('pactl', 'get-source-mute', '@DEFAULT_SOURCE@'),
            'media': read('playerctl', 'status')}


class ClipboardError(ValueError):
    pass


def clipboard(data, *, plain=False):
    command = bcm.BIN / 'clipboard-ssh'
    if not has_scripts(bcm.BIN,'clipboard'):
        raise ClipboardError('Install the Clipboard component in the Manager.')
    operation = data.get('operation')
    read = operation == 'read'
    direct = {'copy-selection': ('--copy','Copy requested on the PC.'),
              'paste-pc': ('--paste','Paste requested on the PC.'),
              'probe': ('--probe','The PC clipboard is available.')}.get(operation) if isinstance(operation,str) and not plain else None
    encoded = b''
    if plain and operation == 'live-edits':
        edits = data.get('edits')
        if not isinstance(edits,list) or not 1 <= len(edits) <= 32:
            raise ClipboardError('Invalid remote keyboard batch.')
        try:
            encoded = json.dumps(edits,ensure_ascii=False,allow_nan=False).encode('utf-8')
        except (UnicodeEncodeError,ValueError) as error:
            raise ClipboardError('Invalid remote keyboard input.') from error
        if len(encoded) > 65536:
            raise ClipboardError('The remote keyboard batch is too large.')
    elif not read and direct is None:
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
    if direct:
        failure = 'The PC did not complete the clipboard action.'
    try:
        option = [direct[0]] if direct else ['--read'] if read else ['--live-edits'] if operation == 'live-edits' else ['--plain'] if plain else []
        result = subprocess.run(argv + option, input=encoded,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=27)
        if result.returncode == 0:
            return {'text': result.stdout.decode('utf-8')} if read else {
                'message': direct[1] if direct else 'Text sent to the focused field.'}
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired) as error:
        raise ClipboardError(failure) from error
    raise ClipboardError(failure)


def run_action(data, scopes):
    action = data.get('action')
    entry = action_entry(action,scopes)
    if entry['confirm'] and data.get('confirmation') != entry['confirm']:
        raise ValueError('Explicit confirmation required')
    result = bcm.run_test_action(action, '', True, data.get('confirmation'))
    return {'message': result['message']} if entry['custom'] else result


class RemoteHandler(BaseHTTPRequestHandler):
    server_version = 'BCM-Remote'
    timeout = 8

    def log_message(self, fmt, *args):
        pass

    def send(self, code, payload=b'', mime='application/json; charset=utf-8', extra=None, *, embedded=False):
        if isinstance(payload, dict):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'SAMEORIGIN' if embedded else 'DENY')
        if embedded:
            self.send_header('Permissions-Policy', 'camera=(), microphone=()')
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

    def host_allowed(self):
        config = self.server.config
        hosts = self.headers.get_all('Host') or []
        if len(hosts) != 1:
            return False
        kind = access.mode(config)
        if kind == 'tailscale':
            peers = self.headers.get_all('X-Forwarded-For') or []
            if (self.client_address[0] != '127.0.0.1' or self.headers.get_all('X-Forwarded-Proto') != ['https']
                    or self.headers.get_all('Tailscale-Funnel-Request')
                    or len(peers) != 1 or not access.tail_peer(peers[0])):
                return False
        port = urlsplit(config['endpoint']).port
        if kind == 'http' and hosts[0].lower() in [f'{name}:{port}' for name in config.get('aliases', ())]:
            return True
        return hosts[0] == urlsplit(config['endpoint']).netloc

    def request_origin(self):
        if access.mode(self.server.config) == 'http':
            return 'http://' + self.headers['Host']
        return self.server.config['origin']

    def media_peer(self):
        config = self.server.config
        if access.mode(config) == 'tailscale':
            peers = self.headers.get_all('X-Forwarded-For') or []
            return remote_tailscale.peer_ipv4(peers[0]) if len(peers) == 1 else ''
        return self.client_address[0]

    def request_origin_allowed(self):
        origin = self.headers.get_all('Origin') or []
        if origin == [self.request_origin()]:
            return True
        return not origin and self.server.config['origin'] == self.server.config['endpoint'] and self.command == 'GET'

    def do_OPTIONS(self):
        if self.path.startswith(desktop.PREFIX):
            return self.desktop_proxy()
        if access.mode(self.server.config) in ('http','tailscale'):
            return self.send(403, {'error': 'Cross-origin access is unavailable in this connection mode'})
        method = self.headers.get('Access-Control-Request-Method')
        headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers', '').split(',')}
        route = urlsplit(self.path).path.removeprefix(PREFIX)
        if (not self.host_allowed() or not self.request_origin_allowed() or not self.path.startswith(PREFIX) or
                route not in ROUTES.get(method, ()) or not headers <= {'authorization', 'content-type', 'x-bcm-remote'} or
                'x-bcm-remote' not in headers):
            return self.send(403, {'error': 'Request denied'})
        self.send(204, extra={'Access-Control-Allow-Methods': method, 'Access-Control-Max-Age': '300',
                              'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-BCM-Remote'})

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
        if self.path == PREFIX + 'remote-input-socket':
            return self.remote_input_socket()
        if self.path.startswith(DOWNLOAD):
            return self.file_download()
        if self.path.startswith(desktop.PREFIX):
            return self.desktop_proxy()
        if self.path.startswith(PREFIX):
            return self.dispatch()
        if not self.host_allowed():
            return self.send(403, {'error': 'Request denied'})
        config = self.server.config
        if not access.active_config(config):
            return self.send(503, {'error':'This connection is disabled or restarting'})
        route = urlsplit(self.path).path.removeprefix('/') or 'index.html'
        if route == '.well-known/bcm-remote':
            kind = access.mode(config)
            return self.send(204, extra={'X-BCM-Connection':kind})
        root = config.get('staticDirectory')
        if not root or route not in STATIC:
            return self.send(404, {'error': 'Not found'})
        directory = Path(root).resolve()
        target = (directory / route).resolve()
        if not target.is_relative_to(directory) or not target.is_file() or target.stat().st_size > 1_000_000:
            return self.send(404, {'error': 'Not found'})
        self.send(200, target.read_bytes(), STATIC[route])

    def do_POST(self):
        if self.path.startswith(desktop.PREFIX):
            return self.desktop_proxy()
        self.dispatch()

    def _websocket_read(self):
        original_timeout = self.connection.gettimeout()

        def exact(size):
            data = bytearray()
            while len(data) < size:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('WebSocket frame took too long.')
                self.connection.settimeout(remaining)
                try:
                    part = self.connection.recv(size-len(data))
                except socket.timeout as error:
                    raise ValueError('Incomplete WebSocket frame.') from error
                if not part:
                    raise EOFError
                data.extend(part)
            return bytes(data)
        # A buffered HTTP reader cannot be reused after a socket timeout.
        # Browser clients begin sending frames only after the upgrade reply.
        first_byte = self.connection.recv(1)
        if not first_byte:
            raise EOFError
        deadline = time.monotonic()+3
        try:
            first, second = first_byte[0], exact(1)[0]
            final, opcode = bool(first & 0x80), first & 0x0f
            if first & 0x70 or not final or not second & 0x80:
                raise ValueError('Invalid WebSocket frame.')
            length = second & 0x7f
            if length == 126:
                length = int.from_bytes(exact(2),'big')
            elif length == 127:
                length = int.from_bytes(exact(8),'big')
            if length > remote_input.MAX_EVENT_BYTES or opcode >= 8 and length > 125:
                raise ValueError('Oversized WebSocket frame.')
            mask = exact(4)
            payload = bytearray(exact(length))
        finally:
            self.connection.settimeout(original_timeout)
        for index in range(length):
            payload[index] ^= mask[index & 3]
        return opcode, bytes(payload)

    def _websocket_send(self, opcode, payload=b''):
        if len(payload) > 125:
            raise ValueError('WebSocket control frame is too large.')
        self.connection.sendall(bytes((0x80|opcode,len(payload)))+payload)

    def _websocket_close(self, code=1000):
        self._websocket_send(8,code.to_bytes(2,'big'))

    def remote_input_socket(self):
        config = self.server.config
        origins = self.headers.get_all('Origin') or []
        keys = self.headers.get_all('Sec-WebSocket-Key') or []
        protocols = self.headers.get_all('Sec-WebSocket-Protocol') or []
        connection = {part.strip().lower() for value in self.headers.get_all('Connection') or []
                      for part in value.split(',')}
        upgrade = self.headers.get_all('Upgrade') or []
        offered = [part.strip() for value in protocols for part in value.split(',')]
        auth_values = [value for value in offered if value.startswith('bcm-auth.')]
        match = re.fullmatch(r'bcm-auth\.([0-9a-f]{32})\.([A-Za-z0-9_-]{43})',auth_values[0]) if len(auth_values)==1 else None
        device = token = None
        try:
            if match:
                device,token = match.groups()
                authenticated,scopes = access.authorize(f'Bearer {device}.{token}',mode=access.mode(config))
            else:
                authenticated,scopes = None,()
            valid_key = len(keys)==1 and len(base64.b64decode(keys[0],validate=True))==16
        except (ValueError,binascii.Error,PermissionError):
            valid_key = False
            authenticated,scopes = None,()
        if (self.path != PREFIX+'remote-input-socket' or not self.host_allowed() or
                not access.active_config(config) or origins != [self.request_origin()] or
                self.headers.get('Sec-WebSocket-Version') != '13' or upgrade != ['websocket'] or
                'upgrade' not in connection or 'bcm-remote-input-v1' not in offered or not valid_key or
                authenticated != device or remote_input.SCOPE not in scopes):
            return self.send(403,{'error':'Remote Input access denied'})
        if not bcm.component_enabled('remote-input'):
            return self.send(409,{'error':'Remote Input is disabled in Manager Settings.'})
        if not has_scripts(bcm.BIN,'remote-input'):
            return self.send(409,{'error':'Install the Remote Input component in the Manager.'})
        if not remote_input.socket_available():
            return self.send(503,{'error':'Remote Input is unavailable. Check the ydotool input service.'})
        app = self.server.application
        if not app.input_slot.acquire(blocking=False):
            return self.send(409,{'error':'Another device is controlling Remote Input.'})
        worker = None
        try:
            worker = remote_input.InputWorker(bcm.BIN)
            accept = base64.b64encode(hashlib.sha1(
                (keys[0]+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()).decode('ascii')
            self.wfile.write(('HTTP/1.1 101 Switching Protocols\r\n'
                'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                f'Sec-WebSocket-Accept: {accept}\r\n'
                'Sec-WebSocket-Protocol: bcm-remote-input-v1\r\n'
                'Cache-Control: no-store\r\n\r\n').encode('ascii'))
            self.wfile.flush()
            self.connection.settimeout(remote_input.IDLE_TIMEOUT)
            self._websocket_send(1,b'{"type":"ready"}')
            ping_sent = False
            last_auth_check = time.monotonic()
            interval_start = time.monotonic()
            interval_count = 0
            while not self.server.finished.is_set():
                try:
                    opcode,payload = self._websocket_read()
                except socket.timeout:
                    if ping_sent:
                        break
                    if not self._remote_input_still_authorized(device,token,config):
                        self._websocket_close(1008)
                        break
                    self._websocket_send(9,secrets.token_bytes(8))
                    ping_sent = True
                    self.connection.settimeout(remote_input.PONG_TIMEOUT)
                    continue
                now = time.monotonic()
                if now-last_auth_check >= remote_input.AUTHORIZATION_INTERVAL:
                    if not self._remote_input_still_authorized(device,token,config):
                        self._websocket_close(1008)
                        break
                    last_auth_check = now
                if opcode == 8:
                    self._websocket_send(8,payload[:125])
                    break
                if opcode == 9:
                    self._websocket_send(10,payload)
                    continue
                if opcode == 10:
                    ping_sent = False
                    self.connection.settimeout(remote_input.IDLE_TIMEOUT)
                    continue
                if opcode != 1:
                    self._websocket_close(1003)
                    break
                try:
                    event = json.loads(payload.decode('utf-8'),parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
                    remote_input.event_arguments(event)
                    import component_state
                    if not component_state.enabled('remote-input', bcm.HOME):
                        self._websocket_close(1008)
                        break
                    now = time.monotonic()
                    if now-interval_start >= 1:
                        interval_start,interval_count = now,0
                    interval_count += 1
                    if interval_count > 100:
                        self._websocket_close(1013)
                        break
                    if event.get('type') == 'keepalive':
                        self._websocket_send(1,b'{"type":"heartbeat"}')
                    elif event.get('type') != 'release':
                        worker.send(event)
                except remote_input.TextUnavailable:
                    self._websocket_send(1,b'{"type":"text-unavailable"}')
                except RuntimeError:
                    self._websocket_close(1011)
                    break
                except (UnicodeDecodeError,ValueError,TypeError,RecursionError):
                    self._websocket_close(1008)
                    break
        except (EOFError,OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            # Before switching protocols, report a normal HTTP failure.
            if worker is None:
                return self.send(503,{'error':'The Remote Input worker could not start.'})
        finally:
            if worker is not None:
                worker.close()
            app.input_slot.release()

    def _remote_input_still_authorized(self,device,token,config):
        if (self.server.finished.is_set() or not access.active_config(config) or
                not remote_input.available(bcm.BIN) or not bcm.component_enabled('remote-input')):
            return False
        try:
            key,scopes = access.authorize(f'Bearer {device}.{token}',mode=access.mode(config))
            return key == device and remote_input.SCOPE in scopes
        except (OSError,ValueError,PermissionError):
            return False

    def do_PATCH(self):
        self.desktop_proxy()

    def do_DELETE(self):
        self.desktop_proxy()

    def desktop_proxy(self):
        origin = self.headers.get_all('Origin') or []
        config = self.server.config
        if (not access.active_config(config) or not desktop.local_app(config)
                or not bcm.component_enabled('remote-desktop')
                or not self.path.startswith(desktop.PREFIX) or not self.host_allowed()
                or (origin and origin != [self.request_origin()])
                or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'
                or (self.command in ('POST','PATCH','DELETE') and not origin)):
            return self.send(403, {'error':'Request denied'})
        sizes = self.headers.get_all('Content-Length') or ['0']
        if self.headers.get('Transfer-Encoding') or len(sizes) != 1 or not re.fullmatch(r'[0-9]{1,6}', sizes[0]):
            return self.send(400, {'error':'Invalid signaling request'})
        size = int(sizes[0])
        if size > 96_000:
            return self.send(413, {'error':'Signaling request is too large'})
        token = desktop.cookie_token('; '.join(self.headers.get_all('Cookie') or []), access.mode(config))
        try:
            code, result, mime, headers = self.server.desktop.forward(
                token, self.media_peer(), self.command, self.path, self.headers, self.rfile.read(size),remote=config)
        except PermissionError:
            return self.send(403, {'error':'Remote Desktop session unavailable'})
        except (OSError, ValueError, RuntimeError, HTTPException):
            return self.send(503, {'error':'Remote Desktop signaling unavailable'})
        return self.send(code,result,mime,headers,embedded=True)

    def dispatch(self):
        if not self.host_allowed() or not self.request_origin_allowed() or self.headers.get('X-BCM-Remote') != '1':
            return self.send(403, {'error': 'Request denied'})
        route = urlsplit(self.path).path.removeprefix(PREFIX)
        if not self.path.startswith(PREFIX) or route not in ROUTES[self.command]:
            return self.send(404, {'error': 'Unknown API route', 'protocol': 1})
        try:
            # Honor Disable immediately, including while the process is restarting.
            config = self.server.config
            if not access.active_config(config):
                return self.send(503, {'error': 'BCM Remote is disabled or restarting'})
            if route == 'pair':
                if not self.server.rate('pair', 8, 60):
                    return self.send(429, {'error': 'Wait before pairing again'})
                data = self.content()
                try:
                    result = access.redeem(data.get('code'), data.get('deviceName'), config)
                except access.ExpiredInvitation:
                    return self.send(410,{'error':'This pairing invitation expired. Create a new code in the Manager.'})
                return self.send(200, {**result, 'protocol': 1, 'manager': bcm.APP_VERSION})
            try:
                device, scopes = access.authorize(self.headers.get('Authorization', ''),mode=access.mode(config))
            except PermissionError:
                if not self.server.rate('auth', 40, 60):
                    return self.send(429, {'error': 'Wait before retrying authentication'})
                return self.send(401, {'error': 'Pair this device again in the Manager'})
            if route in {'snapshot','sync','displays','audio-outputs','connected-displays'} and 'configuration' not in scopes:
                raise PermissionError
            if route in {'audio','select-audio-output','select-display','apply-display','display-preview',
                         'display-audio-test'} and 'control' not in scopes:
                raise PermissionError
            if route == 'clipboard' and 'clipboard' not in scopes:
                raise PermissionError
            if route in {'files', 'file-upload', 'file-ticket', 'file-decline'} and transfers.SCOPE not in scopes:
                raise PermissionError
            if route in ROUTE_PROVIDERS and not any(has_scripts(bcm.BIN,name) for name in ROUTE_PROVIDERS[route]):
                return self.send(409, {'error':'Install the required component in the Manager.'})
            feature=ROUTE_FEATURES.get(route)
            if feature and not bcm.component_enabled(feature):
                return self.send(409, {'error':'This feature is disabled in Manager Settings.'})
            if route in {'files', 'file-upload', 'file-ticket', 'file-decline'}:
                return self.file_request(route, device)
            if route == 'desktop-displays':
                streaming = desktop.status(self.server.config,diagnostics=False)
                if 'streaming' not in scopes or not streaming['available']:
                    raise PermissionError
                session = self.server.desktop
                changes = getattr(self.server,'changes',None)
                cursor = changes.cursor if changes else None
                with session.lock:
                    layouts = None if session.current else session.layout.options()
                    if layouts and not desktop.settings().get('managed'):
                        layouts = {'adaptive':False,'profiles':[]}
                    result = {'displays':desktop.display_options(session.inventory),'layouts':layouts,'cursor':cursor,
                              'recoveryPending':session.layout_pending(),
                              'displayRecovery':session.recovery_status(desktop.session_kind())}
                return self.send(200,result)
            if route.startswith('desktop-'):
                data = self.content()
                if 'streaming' not in scopes or not desktop.local_app(self.server.config):
                    raise PermissionError
                if route in {'desktop-recover','desktop-keep-layout'}:
                    if not self.server.action_gate.acquire(blocking=False):
                        raise ValueError('Another action is running.')
                    try:
                        if route == 'desktop-keep-layout':
                            if data.get('confirmed') is not True:
                                raise ValueError('Confirm that the current display layout should be kept.')
                            self.server.desktop.keep_current_layout()
                        else:
                            self.server.desktop.retry_layout_recovery()
                    finally:
                        self.server.action_gate.release()
                    return self.send(200,{'active':False,'recoveryPending':self.server.desktop.layout_pending(),
                                          'displayRecovery':self.server.desktop.recovery_status()})
                if route == 'desktop-start':
                    if not self.server.action_gate.acquire(blocking=False):
                        raise ValueError('Another action is running.')
                    try:
                        result, cookie = self.server.desktop.begin(device,self.media_peer(),data,remote=config)
                    finally:
                        self.server.action_gate.release()
                    kind = access.mode(config)
                    flags = '; Secure' if kind != 'http' else ''
                    result['textAvailable'] = has_scripts(bcm.BIN,'clipboard') and result.get('textMode') in ('wayland','game')
                    return self.send(200,result,extra={'Set-Cookie':
                        f'{desktop.cookie_name(kind)}={cookie}; Path=/bcm-desktop/; HttpOnly; SameSite=Strict{flags}'})
                if route == 'desktop-text':
                    live = 'edits' in data
                    if live and not isinstance(data.get('inputId'),str):
                        raise PermissionError
                    payload = {'operation':'live-edits','edits':data['edits']} if live else {
                        'operation':'insert','text':data.get('text')}
                    result = self.server.desktop.insert_text(device,self.media_peer(),data.get('lease'),
                        lambda: clipboard(payload,plain=True),input_id=data.get('inputId'),remote=config)
                    return self.send(200,result)
                if route == 'desktop-refresh':
                    active = self.server.desktop.refresh(device,data.get('lease'),remote=config)
                    changes = getattr(self.server,'changes',None)
                    return self.send(200,{'active':active,'cursor':changes.cursor if changes else None})
                else:
                    self.server.desktop.end(device,data.get('lease'),remote=config)
                    return self.send(200,{'active':False,'recoveryPending':self.server.desktop.layout_pending()})
            if self.command == 'GET':
                result = self.read_route(route, scopes, device)
            elif route == 'sync':
                changes = getattr(self.server, 'changes', None)
                cursor = changes.cursor if changes else None
                result = sync.apply(self.content(), device)
                result['catalog']['groups'] = list(scoped_groups(scopes,result['catalog']['groups']))
                result.update(self.host_state(scopes, device, result['components']), cursor=cursor)
            else:
                result = self.run_route(route, scopes, self.content())
        except PermissionError:
            return self.send(403, {'error': 'Action or pairing request denied'})
        except transfers.TransferError as error:
            return self.send(422, {'error': str(error)})
        except ClipboardError as error:
            return self.send(422, {'error': str(error), 'feature': 'clipboard'})
        except sync.RevisionConflict:
            return self.send(409, {'error': 'Configuration changed. Read the latest revision.'})
        except (ValueError, KeyError, TypeError, RecursionError, RuntimeError) as error:
            message = str(error)[:350] if route in {'sync', 'select-audio-output', 'apply-display', 'select-display',
                'desktop-start','desktop-stop','desktop-recover','desktop-keep-layout','desktop-text','aliases-update','profile-exchange','action-preview','display-preview',
                'display-audio-test'} and isinstance(error, ValueError) else 'Manager rejected the request. Check the action, session and configuration.'
            return self.send(422, {'error': message})
        except (OSError, HTTPException):
            return self.send(503, {'error': 'The Manager could not access a required resource'})
        if route in {'snapshot', 'sync'} and self.headers.get('Accept') != FAVORITES_ACCEPT:
            result['configuration'] = {key:value for key,value in result['configuration'].items() if key != 'favorites'}
        return self.send(200, result)

    def verify_transfer(self, device):
        if (self.server.finished.is_set() or not access.active_config(self.server.config)
                or not transfers.authorized(device) or not bcm.component_enabled('file-transfer')):
            raise PermissionError

    def file_request(self, route, device):
        app = self.server.application
        queue = app.transfers
        if route == 'files':
            return self.send(200, {'files': queue.rows(device)})
        if route == 'file-upload':
            query = parse_qs(urlsplit(self.path).query, max_num_fields=2, errors='strict')
            lengths = self.headers.get_all('Content-Length') or []
            if (self.headers.get('Transfer-Encoding') or len(lengths) != 1
                    or not re.fullmatch(r'[0-9]{1,11}', lengths[0])
                    or self.headers.get('Content-Type') != 'application/octet-stream'
                    or set(query) != {'id','name'} or any(len(values) != 1 for values in query.values())):
                raise transfers.TransferError('Send a single file with its name and size.')
            if not app.transfer_slots.acquire(blocking=False):
                return self.send(429, {'error':'Other files are being transferred. Try again shortly.'})
            try:
                with transfers.maintenance_gate():
                    self.verify_transfer(device)
                    result = queue.receive(query['id'][0], device, query['name'][0], int(lengths[0]),
                                           self.rfile, lambda: self.verify_transfer(device))
            finally:
                app.transfer_slots.release()
            return self.send(200, result)
        payload = self.content()
        key = transfers.identifier(payload.get('id'))
        if route == 'file-decline':
            queue.remove(key, device=device)
            return self.send(200, {'state':'declined'})
        if self.headers.get('Origin') != self.request_origin() or not self.media_peer():
            raise transfers.TransferError('Open BCM Remote directly from the paired PC to download files.')
        with queue.download(key, device):
            pass
        preview = payload.get('purpose') == 'preview'
        now = time.monotonic()
        ticket = secrets.token_urlsafe(32)
        with app.session_lock:
            app.download_tickets = {value: entry for value, entry in app.download_tickets.items()
                                    if entry[0] > now}
            if len(app.download_tickets) >= 96:
                return self.send(429, {'error':'Too many pending downloads. Try again shortly.'})
            app.download_tickets[ticket] = (now + 90, device, key, self.request_origin(), self.media_peer(), preview)
        flags = '; Secure' if access.mode(self.server.config) != 'http' else ''
        cookie = f'bcm_file={ticket}; Path={DOWNLOAD}{key}; Max-Age=90; HttpOnly; SameSite=Strict{flags}'
        return self.send(200, {'path':DOWNLOAD + key}, extra={'Set-Cookie':cookie})

    def file_download(self):
        started = False
        reporting = False
        app = self.server.application
        try:
            if not self.host_allowed() or self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
                raise PermissionError
            key = transfers.identifier(self.path.removeprefix(DOWNLOAD))
            cookies = SimpleCookie(self.headers.get('Cookie', ''))
            ticket = cookies.get('bcm_file')
            with app.session_lock:
                entry = app.download_tickets.get(ticket.value) if ticket else None
                if not entry or entry[0] <= time.monotonic() or entry[2:5] != (
                        key, self.request_origin(), self.media_peer()):
                    raise PermissionError
            device = entry[1]
            preview = entry[5]
            self.verify_transfer(device)
            if not app.transfer_slots.acquire(blocking=False):
                return self.send(429, {'error':'Other files are being transferred. Try again shortly.'})
            try:
                with transfers.maintenance_gate(), app.transfers.download(key, device,exclusive=True) as (source, row):
                    self.verify_transfer(device)
                    try:
                        if not preview:
                            app.transfers.download_progress(key,device,0)
                            reporting = True
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(row['size']))
                        encoded = quote(row['name'], safe='')
                        fallback = re.sub(r'[^A-Za-z0-9._ -]','_',row['name']).strip('.') or 'download'
                        self.send_header('Content-Disposition', f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{encoded}")
                        self.send_header('Cache-Control', 'private, no-store')
                        self.send_header('X-Content-Type-Options', 'nosniff')
                        self.send_header('Referrer-Policy', 'no-referrer')
                        self.end_headers()
                        started = True
                        last = time.monotonic()
                        digest = hashlib.sha256()
                        remaining = row['size']
                        while content := source.read(transfers.CHUNK):
                            digest.update(content)
                            remaining -= len(content)
                            if remaining == 0 and digest.hexdigest() != row['digest']:
                                raise transfers.TransferError('The download failed its integrity check.')
                            now = time.monotonic()
                            if now - last >= 1:
                                self.verify_transfer(device)
                                app.transfers.check_download(key, device)
                                if not preview:
                                    app.transfers.download_progress(key,device,row['size']-remaining)
                                last = now
                            self.wfile.write(content)
                        if remaining or digest.hexdigest() != row['digest']:
                            raise transfers.TransferError('The download failed its integrity check.')
                        if not preview:
                            app.transfers.delivered(key, device)
                            reporting = False
                    finally:
                        if reporting:
                            app.transfers.download_progress(key,device,None)
            finally:
                app.transfer_slots.release()
        except (CookieError, OSError, ValueError):
            if not started:
                self.send(403, {'error':'This download is unavailable. Open Incoming Files again.'})

    def host_state(self, scopes, device=None, components=None):
        files = transfers.SCOPE in scopes
        if components is None:
            components = {**bcm.installed_components(),'controllers':bcm.installed_universal()}
        enabled = component_enablement(components)
        files=files and enabled['file-transfer']
        session = desktop.session_kind()
        streaming = 'streaming' in scopes and enabled['remote-desktop']
        controller = getattr(self.server,'desktop',None)
        return {'scopes':scopes, 'fileTransfer':files, 'components':components,'componentEnabled':enabled,
                'remoteInputReady':bool(components.get('remote-input') and enabled['remote-input'] and remote_input.available(bcm.BIN)),
                'clipboard':'clipboard' in scopes and components['clipboard'] and enabled['remote-clipboard'],
                'incomingCount':self.server.application.transfers.count(device) if files else 0, 'mode':access.mode(self.server.config),'session':session,
                'desktop':streaming and desktop.status(self.server.config)['available'],
                'displayRecovery':controller.recovery_status(session) if streaming and controller else 'clear'}

    def read_route(self, route, scopes, device):
        changes = getattr(self.server, 'changes', None)
        cursor = changes.cursor if changes else None
        if route == 'changes':
            change_scopes = {'configuration','control','clipboard','streaming',remote_input.SCOPE,transfers.SCOPE}
            if not change_scopes.intersection(scopes):
                raise PermissionError
            since = parse_qs(urlsplit(self.path).query, max_num_fields=1).get('since', [''])[0]
            if not changes or not re.fullmatch(r'[0-9]{1,24}', since):
                raise ValueError('Change notifications are unavailable.')
            cursor = changes.wait(since)
            if cursor is None:
                raise ValueError('Change notifications are busy.')
            config = self.server.config
            _, current_scopes = access.authorize(self.headers['Authorization'],mode=access.mode(config))
            if not access.active_config(config) or not change_scopes.intersection(current_scopes):
                raise PermissionError
            return {'protocol':1, 'cursor':cursor}
        if route == 'status':
            return {'protocol': 1, 'manager': bcm.APP_VERSION, 'scopes': scopes,
                    **self.host_state(scopes, device),
                    'features': ['clipboard-send','clipboard-paste','clipboard-insert','display-audio','remote-input'],
                    'cursor':cursor, **sync.version_info(device)}
        if route == 'snapshot':
            result = sync.snapshot(device)
            result['catalog']['groups'] = list(scoped_groups(scopes,result['catalog']['groups']))
            return {**result, **self.host_state(scopes, device, result['components']), 'cursor':cursor}
        if route == 'catalog':
            if not {'control', 'clipboard', 'configuration'}.intersection(scopes):
                raise PermissionError
            catalog = sync.catalog()
            result = {'groups':list(scoped_groups(scopes,catalog['groups']))}
            if 'configuration' in scopes:
                result.update({key:catalog[key] for key in ('selectable','targets','supported','minHoldMs')})
            return result
        if route == 'displays':
            return bcm.detect_displays()
        if route == 'connected-displays':
            return bcm.connected_displays()
        if route == 'aliases':
            return self.aliases(scopes)
        if route == 'wake-on-lan':
            if 'configuration' not in scopes:
                raise PermissionError
            return bcm.wake_on_lan.public_inventory(home=bcm.HOME)
        if route == 'host-info':
            if 'configuration' not in scopes:
                raise PermissionError
            components = bcm.installed_components()
            controllers = bcm.installed_universal()
            return {'components':components, 'controllers':controllers,
                    'componentEnabled':component_enablement(components), 'services':bcm.visible_services(),
                    'controllerWake':bcm.wake_inventory() if controllers else {}}
        if route == 'audio-outputs':
            return bcm.screen_audio_outputs()
        if 'control' not in scopes:
            raise PermissionError
        return audio()

    def aliases(self, scopes):
        if 'configuration' not in scopes:
            raise PermissionError
        data = bcm.get_aliases()
        return {'revision':sync.revision(data['preferences']),
                'targets':[{'id':row['target'],'label':row['label'],'aliases':row['aliases'],
                            'defaultAlias':row['defaultAlias'],'category':row['category']}
                           for row in data['targets'] if not row['target'].startswith('custom:') or 'custom' in scopes]}

    def run_route(self, route, scopes, data):
        if not self.server.action_gate.acquire(blocking=False):
            raise ValueError('Another action is running')
        try:
            if route == 'keyboard-defaults':
                if 'configuration' not in scopes:
                    raise PermissionError
                return bcm.restore_default_keyboard(data.get('confirmed'))
            if route == 'diagnostics':
                if 'control' not in scopes:
                    raise PermissionError
                return bcm.diagnose()
            if route == 'action-preview':
                action_entry(data.get('action'),scopes)
                return bcm.preview_test_action(data['action'])
            if route in ('display-preview','display-audio-test'):
                if 'control' not in scopes:
                    raise PermissionError
                with bcm.controller_config_lock():
                    if route == 'display-preview':
                        return bcm.screen_preview(data.get('name'))
                    return bcm.screen_test_audio(data.get('name'))
            if route == 'profile-exchange':
                if 'configuration' not in scopes:
                    raise PermissionError
                if 'document' in data:
                    return bcm.import_portable_profile(data.get('section'),data['document'])
                return bcm.export_portable_profile(data.get('section'))
            if route == 'aliases-update':
                with bcm.controller_config_lock():
                    aliases = self.aliases(scopes)
                    if aliases['revision'] != data.get('revision'):
                        raise ValueError('Aliases changed on the PC. Load the latest aliases before saving.')
                    current = bcm.ALIASES.load_preferences()
                    changes = data.get('changes')
                    known = {row['id']:row for row in aliases['targets']}
                    if not isinstance(changes,dict) or not changes.keys() <= known.keys():
                        raise ValueError('Choose an editable alias target.')
                    for target, name in changes.items():
                        if not isinstance(name,str):
                            raise ValueError('Enter an alias name.')
                        if target.startswith('hdr:'):
                            current['extra'] = {key:value for key,value in current['extra'].items() if value != target}
                            if name:
                                if name in current['extra']:
                                    raise ValueError('This alias name is already assigned.')
                                current['extra'][name] = target
                        else:
                            current['overrides'][target] = name
                    bcm.save_alias_settings(current)
                    return self.aliases(scopes)
            if route == 'clipboard':
                if 'clipboard' not in scopes:
                    raise PermissionError
                return clipboard(data)
            if route == 'select-display':
                if 'control' not in scopes:
                    raise PermissionError
                with bcm.controller_config_lock():
                    return bcm.select_display(data.get('id'))
            if route == 'select-audio-output':
                if 'control' not in scopes:
                    raise PermissionError
                return bcm.DISPLAY_AUDIO.select_output(data.get('id'))
            with bcm.controller_config_lock():
                sync.recover()
                if route == 'custom-details':
                    if 'custom' not in scopes:
                        raise PermissionError
                    for group in bcm.ssh_command_catalog()['groups']:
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
                        profiles = sync.display_profiles(bcm.get_screens()['doc'])
                        if not isinstance(name, str) or profiles.get(name) != data['profile']:
                            raise ValueError('This display profile changed on the PC. Sync and review it before applying.')
                    result = bcm.apply_screen(name, data.get('confirmed') is True)
                    if result['exit']:
                        raise ValueError('The display mode could not be applied')
                    return result
                return run_action(data, scopes)
        finally:
            self.server.action_gate.release()


def start(config, application=None):
    if not config.get('enabled') or not config.get('endpoint'):
        return None
    server = RemoteServer(config,application)
    server.listen_thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.25}, daemon=True)
    server.listen_thread.start()
    if config.get('acmeProvider'):
        def renew_certificate():
            while not server.finished.is_set():
                try:
                    if remote_acme.renew(config):
                        server.tls = access.tls_context(config)
                        print('BCM Remote Local HTTPS certificate renewed.',flush=True)
                except (OSError,ValueError):
                    print('BCM Remote could not renew its Local HTTPS certificate. Check the DNS provider in the Manager.',flush=True)
                if server.finished.wait(24*60*60):
                    return
        threading.Thread(target=renew_certificate,daemon=True).start()
    return server


def refresh_address(config):
    kind = access.mode(config)
    if not config.get('enabled') or not (kind == 'http' or config.get('manageDns')):
        return config
    network = access.network_for(config.get('interface',''))
    if not network or (network['address'] == config.get('bind')
                       and (kind != 'http' or network['prefix'] == config.get('prefix'))):
        return config
    with release_manager.installation_lock():
        entries = access.connections()
        if entries.get(kind) != config:
            return config
        if kind == 'http':
            updated = access.http_config(network,old=config)
        else:
            remote_acme.refresh_lan_dns(config,network['address'])
            updated = {**config,'bind':network['address']}
        entries[kind] = updated
        access.save_connections(entries)
    return updated


class Listeners:
    def __init__(self):
        self.application = RemoteApplication()
        self.listeners = {}
        self.errors = {}
        self.dns_refresh_due = 0
        self.http_refresh_due = 0
        self.http_config = None
        self.route_events = None

    def network_changed(self):
        if self.route_events is None:
            try:
                # RTMGRP_LINK, RTMGRP_IPV4_IFADDR and RTMGRP_IPV4_ROUTE.
                self.route_events = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW | socket.SOCK_NONBLOCK,
                                                  socket.NETLINK_ROUTE)
                self.route_events.bind((0, 0x1 | 0x10 | 0x40))
            except OSError:
                self.close_route_events()
                return True
        changed = False
        for _ in range(32):
            try:
                self.route_events.recv(4096)
            except BlockingIOError:
                break
            except OSError:
                self.close_route_events()
                return True
            changed = True
        return changed

    def close_route_events(self):
        if self.route_events is not None:
            self.route_events.close()
            self.route_events = None

    def close_listener(self, kind):
        listener = self.listeners.pop(kind)
        listener.shutdown()
        listener.server_close()

    def reconcile(self, entries):
        effective = {kind: config for kind,config in entries.items() if config.get('enabled') and config.get('endpoint')}
        # Close stale endpoints before binding their replacements. Each close
        # can end the viewing lease only if it belongs to that listener.
        for kind, listener in tuple(self.listeners.items()):
            if listener.config != effective.get(kind):
                self.close_listener(kind)
        previous, self.errors = self.errors, {}
        for kind,config in effective.items():
            if kind in self.listeners:
                continue
            try:
                self.listeners[kind] = start(config,self.application)
            except (OSError,ValueError,TypeError,KeyError) as error:
                message = str(error) if isinstance(error,OSError) else 'Invalid connection or certificate settings.'
                self.errors[kind] = message
                if previous.get(kind) != message:
                    print(f'BCM Remote {kind}: {message}',flush=True)

    def refresh_network(self, entries):
        def refresh_https(config):
            try:
                refresh_address(config)
            except (OSError,ValueError):
                print('BCM Remote could not update the LAN DNS address. Check the provider and network settings.',flush=True)
        https = entries.get('https',{})
        if https.get('enabled') and https.get('manageDns') and time.monotonic() >= self.dns_refresh_due:
            self.dns_refresh_due = time.monotonic()+120
            threading.Thread(target=refresh_https,args=(https,),daemon=True).start()
        http = entries.get('http',{})
        if http.get('enabled'):
            changed = self.network_changed()
            now = time.monotonic()
            if changed or http != self.http_config or now >= self.http_refresh_due:
                self.http_config = http
                self.http_refresh_due = now + 30
                try:
                    if refresh_address(http) != http:
                        return access.connections()
                except (OSError,ValueError):
                    self.http_refresh_due = now
        else:
            self.close_route_events()
            self.http_config = None
        return entries

    def close(self):
        self.close_route_events()
        try:
            for kind in tuple(self.listeners):
                self.close_listener(kind)
        finally:
            self.application.close()


def main():
    if os.geteuid() == 0:
        raise SystemExit('Run BCM Remote as the desktop user.')
    stopping = threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stopping.set())
    with bcm.controller_config_lock():
        sync.recover()
    runtime = Listeners()
    session = runtime.application.desktop
    events = runtime.application.changes
    next_cleanup = 0
    try:
        while not stopping.is_set():
            try:
                entries = runtime.refresh_network(access.connections())
                runtime.reconcile(entries)
                if time.monotonic() >= next_cleanup:
                    next_cleanup = time.monotonic() + 60
                    runtime.application.transfers.cleanup()
            except (OSError,ValueError,TypeError,KeyError):
                # A pending configuration write or network change can recover.
                pass
            try:
                with session.lock:
                    session.recover_layout(event=events.hotplug_cursor if events else None)
                    if session.current is None and desktop.audio_recovery_path().exists():
                        desktop.restore_audio_output()
            except (OSError,ValueError,TypeError,KeyError):
                pass
            stopping.wait(2)
    finally:
        runtime.close()


if __name__ == '__main__':
    main()
