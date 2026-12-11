"""Remote config transactions and authenticated HTTPS, with isolated state."""
from collections import deque
from base64 import urlsafe_b64decode
from contextlib import ExitStack, closing
from copy import deepcopy
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from io import BytesIO
import errno
import importlib
import json
import os
from pathlib import Path
import runpy
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0, str(SRC_DIR))
import release_manager


class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        payload = directory / 'payload'
        release_manager.extract_payload(archive, payload)
        cls.payload = payload
        sys.path.insert(0, str(payload))
        cls.addClassCleanup(sys.path.remove, str(payload))
        cls.backend = importlib.import_module('remote_server')
        cls.manager = cls.backend.bcm
        cls.access = cls.backend.access
        cls.acme = cls.backend.remote_acme
        cls.sync = cls.backend.sync
        cls.certificate = directory / 'cert.pem'
        cls.key = directory / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(cls.key), '-out', str(cls.certificate), '-days', '1',
                        '-subj', '/CN=pc.example.test', '-addext', 'subjectAltName=DNS:pc.example.test'],
                       check=True, capture_output=True)
        cls.key.chmod(0o600)

    def setUp(self):
        stack = self.enterContext(ExitStack())
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(Path, 'home', return_value=home))
        metadata = home/'.local/share/bazzite-companion-manager/backend/release.json'
        metadata.parent.mkdir(parents=True)
        metadata.write_text(json.dumps({'app_id': release_manager.APP_ID, 'format':2,
                                        'channel':release_manager.CHANNEL,'version':current_version()}),encoding='utf-8')
        self.backend_metadata = metadata
        cfg = home / 'settings'
        cfg.mkdir()
        bin_dir = home / 'bin'
        bin_dir.mkdir()
        bcm, access, sync = self.manager, self.access, self.sync
        for obj, values in (
            (bcm, {'HOME': home, 'CONF': cfg, 'UNIVERSAL_CONF': cfg/'controllers', 'BIN': bin_dir,
                   'CUSTOM_BIN': home/'actions', 'PREFERRED_CONTROLLER_FILE': cfg/'preferences.json'}),
            (bcm.ALIASES, {'CONF': cfg, 'BIN': bin_dir, 'MANIFEST': cfg/'ssh-aliases.json',
                           'PREFERENCES': cfg/'action-aliases.json', 'DISPATCHER': bin_dir/'bcm-action'}),
            (access, {'ROOT': cfg, 'SETTINGS': cfg/'remote-settings.json', 'DEVICES': cfg/'remote-devices.json',
                      'INVITE': cfg/'remote-invite.json'}),
            (sync, {'JOURNAL': cfg/'remote-transaction.json', 'BACKUP': cfg/'remote-last-backup.json',
                    'PREFERENCE': cfg/'remote-controller-preference.json', 'RECEIPTS': cfg/'remote-receipts.json'}),
        ):
            for key, value in values.items():
                stack.enter_context(patch.object(obj, key, value))
        self.runtime = stack.enter_context(patch.object(bcm.release_manager, 'runtime_dir', return_value=home))
        self.status = stack.enter_context(patch.object(bcm, '_fresh_status', return_value='inactive'))
        self.detector = stack.enter_context(patch.object(bcm, 'detect_displays', return_value={'displays': []}))
        self.config = {'enabled': True, 'endpoint':'https://pc.example.test:8766',
                       'app':'https://app.example.test/', 'origin':'https://app.example.test',
                       'bind':'127.0.0.1', 'certificate':str(self.certificate), 'key':str(self.key),
                       'name':'Test PC'}
        access.save_connections({'https':self.config})

    def start_https(self):
        app = self.access.app_directory()
        app.mkdir(parents=True,exist_ok=True)
        for name in ('index.html','sw.js','file-transfer.js'):
            (app/name).touch()
        self.backend_metadata.with_name('file_transfer.py').touch()
        # Exercise TLS and HTTP parsing without opening a listening socket.
        self.server = SimpleNamespace(config=self.config, attempts={'pair':deque(),'auth':deque()},
                                      session_lock=threading.RLock(), action_gate=threading.BoundedSemaphore(1))
        self.server.rate = lambda *args: self.backend.RemoteServer.rate(self.server, *args)
        self.server.application = SimpleNamespace(transfers=self.backend.transfers.Transfers(),
            transfer_slots=threading.BoundedSemaphore(3), input_slot=threading.BoundedSemaphore(1),
            download_tickets={}, session_lock=self.server.session_lock)
        self.server.finished = threading.Event()
        (self.manager.BIN/'gamescope_keyboard.py').touch()
        return 8766

    def test_keep_display_layout_requires_streaming_scope_and_confirmation(self):
        port = self.start_https()
        authorized, _ = self.pair(port,streaming=True)
        regular, _ = self.pair(port)
        self.server.desktop = SimpleNamespace(keep_current_layout=Mock(),layout_pending=lambda: False,
                                               recovery_status=lambda: 'clear')
        with patch.object(self.backend.desktop,'local_app',return_value=True), \
                patch.object(self.manager,'component_enabled',return_value=True):
            route = 'desktop-keep-layout'
            self.assertEqual(self.send(port,route,{'confirmed':True},auth=regular)[0],403)
            self.assertEqual(self.send(port,route,{},auth=authorized)[0],422)
            self.server.desktop.keep_current_layout.assert_not_called()
            status, reply, _ = self.send(port,route,{'confirmed':True},auth=authorized)
            self.assertEqual(status,200,reply)
            self.assertEqual(reply['displayRecovery'],'clear')
            self.server.desktop.keep_current_layout.assert_called_once_with()

    def run_input_websocket(self, auth, *, event=None, revoke=False, abrupt=False, idle=False):
        import base64
        import socket
        import remote_input
        helper=self.manager.BIN/'remote-input'
        helper.write_text('#!/bin/sh\n',encoding='utf-8')
        created=[]
        class Worker:
            def __init__(worker,_directory):
                worker.events=[]; worker.closed=False; created.append(worker)
            def send(worker,value):worker.events.append(value)
            def close(worker):worker.closed=True
        device,token=auth.removeprefix('Bearer ').split('.')
        key=base64.b64encode(b'0123456789abcdef').decode()
        request=(f'GET /bcm/v1/remote-input-socket HTTP/1.1\r\n'
                 f'Host: pc.example.test:8766\r\nOrigin: https://app.example.test\r\n'
                 'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n'
                 f'Sec-WebSocket-Key: {key}\r\n'
                 f'Sec-WebSocket-Protocol: bcm-remote-input-v1, bcm-auth.{device}.{token}\r\n\r\n').encode()
        client,server=socket.socketpair()
        client.settimeout(3)
        failure=[]
        def serve():
            try:self.backend.RemoteHandler(server,('127.0.0.1',12345),self.server)
            except BaseException as error:failure.append(error)
        from unittest.mock import patch
        with patch.object(remote_input,'socket_available',return_value=True), \
             patch.object(remote_input,'AUTHORIZATION_INTERVAL',0), \
             patch.object(remote_input,'IDLE_TIMEOUT',0.15 if idle else remote_input.IDLE_TIMEOUT), \
             patch.object(remote_input,'InputWorker',Worker):
            thread=threading.Thread(target=serve,daemon=True);thread.start()
            client.sendall(request)
            incoming=client.makefile('rb')
            headers=[]
            while line:=incoming.readline():
                headers.append(line)
                if line==b'\r\n':break
            if headers and b'101 Switching Protocols' in headers[0]:
                # The worker announces readiness before it accepts input.
                first=incoming.read(2)
                self.assertEqual(first[0]&0x0f,1)
                length=first[1]&0x7f
                ready=json.loads(incoming.read(length))
                self.assertEqual(ready,{'type':'ready'})
                if idle:
                    def send_frame(opcode, payload):
                        mask = b'abcd'
                        client.sendall(bytes((0x80|opcode,0x80|len(payload)))+mask+
                                       bytes(value^mask[index%4] for index,value in enumerate(payload)))
                    for _ in range(4):
                        self.assertEqual(incoming.read(2),b'\x89\x08')
                        send_frame(10,incoming.read(8))
                        send_frame(1,b'{"type":"keepalive"}')
                        header = incoming.read(2)
                        self.assertEqual(header[0],0x81)
                        self.assertEqual(json.loads(incoming.read(header[1])),{'type':'heartbeat'})
                incoming.close()
                if revoke:
                    self.access.revoke(device)
                if event is not None:
                    payload=json.dumps(event,separators=(',',':')).encode()
                    mask=b'abcd'
                    client.sendall(bytes((0x81,0x80|len(payload)))+mask+
                                   bytes(value^mask[index%4] for index,value in enumerate(payload)))
                if abrupt:
                    client.shutdown(socket.SHUT_RDWR)
                    client.close()
                else:
                    client.sendall(bytes((0x88,0x80))+b'efgh')
            else:
                incoming.close()
                client.close()
            thread.join(3)
            client.close()
            self.assertFalse(thread.is_alive(),'Remote Input handler did not close')
            server.close()
        if failure:raise failure[0]
        return b''.join(headers),created

    def test_remote_input_idle_ping_leaves_the_socket_usable(self):
        port = self.start_https()
        auth,_ = self.pair(port,**{'remote-input':True})
        event = {'type':'click','button':'left'}
        response,workers = self.run_input_websocket(auth,event=event,idle=True)
        self.assertIn(b'101 Switching Protocols',response)
        self.assertEqual(workers[0].events,[event])
        self.assertTrue(workers[0].closed)

    def test_disabled_remote_features_reject_stale_requests_and_keep_pairing(self):
        import component_state
        port = self.start_https()
        auth,_ = self.pair(port,**{'file-transfer':True,'remote-input':True})
        component_state.set_enabled('file-transfer',False,self.manager.HOME)
        self.assertEqual(self.send(port,'files',auth=auth)[0],409)
        self.assertFalse(self.send(port,'status',auth=auth)[1]['fileTransfer'])
        component_state.set_enabled('file-transfer',True,self.manager.HOME)
        self.assertEqual(self.send(port,'files',auth=auth)[0],200)
        component_state.set_enabled('remote-input',False,self.manager.HOME)
        response,workers = self.run_input_websocket(auth,event={'type':'click','button':'left'})
        self.assertIn(b'409 Conflict',response)
        self.assertEqual(workers,[])

    def test_clipboard_activation_and_remote_permission_are_independent(self):
        import component_state
        port = self.start_https()
        for name in ('clipboard-ssh','clipboard_bridge.py'):
            (self.manager.BIN/name).touch()
        auth,_ = self.pair(port,clipboard=True)
        home = self.manager.HOME
        component_state.set_enabled('remote-clipboard',False,home)
        (self.manager.BIN/'gamescope_keyboard.py').touch()
        self.assertTrue(self.manager.component_enabled('clipboard'))
        self.assertEqual(self.send(port,'clipboard',{'operation':'read'},auth=auth)[0],409)
        component_state.set_enabled('remote-clipboard',True,home)
        component_state.set_enabled('clipboard',False,home)
        self.assertEqual(self.send(port,'clipboard',{'operation':'read'},auth=auth)[0],409)
        component_state.set_enabled('clipboard',True,home)
        with patch.object(self.backend,'clipboard',return_value={'text':'fixture'}):
            self.assertEqual(self.send(port,'clipboard',{'operation':'read'},auth=auth)[0],200)

    def test_action_route_enforces_remote_clipboard_scope_and_activation(self):
        import component_state
        port = self.start_https()
        for name in ('clipboard-ssh','clipboard_bridge.py'):
            (self.manager.BIN/name).touch()
        control,_ = self.pair(port,control=True)
        allowed,_ = self.pair(port,control=True,clipboard=True)
        action = {'id':'clipboard-fixture','component':'clipboard','runnable':True,'custom':False,'confirm':''}
        with (patch.object(self.sync,'catalog',return_value={'groups':[{'entries':[action]}]}),
              patch.object(self.manager,'run_test_action',return_value={'message':'simulated'}) as runner):
            payload = {'action':action['id']}
            self.assertEqual(self.send(port,'action',payload,auth=control)[0],403)
            component_state.set_enabled('remote-clipboard',False,self.manager.HOME)
            self.assertEqual(self.send(port,'action',payload,auth=allowed)[0],403)
            runner.assert_not_called()
            component_state.set_enabled('remote-clipboard',True,self.manager.HOME)
            self.assertEqual(self.send(port,'action',payload,auth=allowed)[0],200)
            runner.assert_called_once()

    def test_remote_input_websocket_scope_events_and_revocation(self):
        port=self.start_https()
        allowed,_=self.pair(port,**{'remote-input':True,'configuration':False})
        response,workers=self.run_input_websocket(allowed,event={'type':'move','dx':12,'dy':-4})
        self.assertIn(b'101 Switching Protocols',response)
        self.assertEqual(workers[0].events,[{'type':'move','dx':12,'dy':-4}])
        self.assertTrue(workers[0].closed)

        disconnected,_=self.pair(port,**{'remote-input':True,'configuration':False})
        response,workers=self.run_input_websocket(disconnected,event={'type':'click','button':'left'},abrupt=True)
        self.assertIn(b'101 Switching Protocols',response)
        self.assertEqual(workers[0].events,[{'type':'click','button':'left'}])
        self.assertTrue(workers[0].closed)

        no_scope,_=self.pair(port,configuration=False)
        response,workers=self.run_input_websocket(no_scope,event={'type':'click','button':'left'})
        self.assertIn(b'403 Forbidden',response)
        self.assertEqual(workers,[])

        authorized,_=self.pair(port,**{'remote-input':True,'configuration':False})
        self.server.application.input_slot.acquire()
        try:
            response,workers=self.run_input_websocket(authorized,event={'type':'click','button':'left'})
        finally:
            self.server.application.input_slot.release()
        self.assertIn(b'409 Conflict',response)
        self.assertEqual(workers,[])

        malformed,_=self.pair(port,**{'remote-input':True,'configuration':False})
        response,workers=self.run_input_websocket(malformed,event={'type':'move','dx':999999,'dy':0})
        self.assertIn(b'101 Switching Protocols',response)
        self.assertEqual(workers[0].events,[])
        self.assertTrue(workers[0].closed)

        revoked,_=self.pair(port,**{'remote-input':True,'configuration':False})
        response,workers=self.run_input_websocket(revoked,event={'type':'key','keys':['LEFTCTRL','C']},revoke=True)
        self.assertIn(b'101 Switching Protocols',response)
        self.assertEqual(workers[0].events,[])
        self.assertTrue(workers[0].closed)

    def send(self, port, route, body=None, *, auth='', origin='https://app.example.test', raw_body=None, raw_response=False, **headers):
        values = {'Host': f'pc.example.test:{port}', 'X-BCM-Remote':'1'}
        if origin is not None:
            values['Origin'] = origin
        if auth:
            values['Authorization'] = auth
        payload = json.dumps(body).encode() if body is not None else b''
        if payload:
            values.update({'Content-Type':'application/json','Content-Length':len(payload)})
        if raw_body is not None:
            payload = raw_body
            values['Content-Length'] = len(payload)
        values.update(headers)
        method = values.pop('method', 'GET' if body is None else 'POST')
        raw = f'{method} /bcm/v1/{route} HTTP/1.1\r\n'
        raw += ''.join(f'{key}: {value}\r\n' for key, value in values.items()) + '\r\n'
        if self.access.mode(self.config) == 'https':
            client_in, client_out, server_in, server_out = (ssl.MemoryBIO() for _ in range(4))
            client = ssl.create_default_context(cafile=str(self.certificate)).wrap_bio(
                client_in, client_out, server_hostname='pc.example.test')
            server = self.access.tls_context(self.config).wrap_bio(server_in, server_out, server_side=True)
            for side, outgoing, incoming in ((client,client_out,server_in),(server,server_out,client_in)) * 3:
                try:
                    side.do_handshake()
                except ssl.SSLWantReadError:
                    pass
                incoming.write(outgoing.read())

            def received(peer):
                response = bytearray()
                while True:
                    try:
                        response.extend(peer.read())
                    except ssl.SSLWantReadError:
                        return bytes(response)

            client.write(raw.encode() + payload)
            server_in.write(client_out.read())
            request = received(server)
        else:
            request = raw.encode() + payload
        reply = BytesIO()

        class Streams(self.backend.RemoteHandler):
            def setup(handler):
                handler.rfile = BytesIO(request)
                handler.wfile = reply

            def finish(handler):
                pass

        Streams(None, ('127.0.0.1',12345), self.server)
        result = reply.getvalue()
        if self.access.mode(self.config) == 'https':
            server.write(result)
            client_in.write(server_out.read())
            result = received(client)
        response = HTTPResponse(SimpleNamespace(makefile=lambda *_: BytesIO(result)))
        response.begin()
        raw = response.read()
        return response.status, raw if raw_response else json.loads(raw) if raw else {}, dict(response.getheaders())

    def pair(self, port, **scopes):
        code = self.access.invite(scopes)
        response, device, _ = self.send(port,'pair',{'code':code['code'],'deviceName':'Test Phone'})
        self.assertEqual(response, 200, device)
        return 'Bearer ' + device['device'] + '.' + device['token'], code

    def test_file_upload_download_and_scope_are_enforced_on_same_origin_https(self):
        port = self.start_https()
        origin = f'https://pc.example.test:{port}'
        self.config.update(origin=origin,app=origin+'/')
        self.access.save_connections({'https':self.config})
        fixture_root = self.access.ROOT.parent
        self.server.application.transfers.set_folder(fixture_root)
        self.assertFalse((self.manager.BIN/'clipboard-ssh').exists())

        def linked(scopes):
            invite = self.access.invite(scopes,config=self.config)
            reply, result, _ = self.send(port,'pair',{'code':invite['code'],'deviceName':'Test device'},origin=origin)
            self.assertEqual(reply,200)
            return 'Bearer '+result['device']+'.'+result['token'],result['device']

        allowed, device = linked({'file-transfer':True,'configuration':False})
        other, _ = linked({'file-transfer':True})
        prior, prior_id = linked({'clipboard':True})
        self.assertEqual(self.send(port,'files',auth=prior,origin=origin)[0],403)
        self.assertEqual(self.send(port,'snapshot',auth=allowed,origin=origin)[0],403)
        _, state, _ = self.send(port,'status',auth=allowed,origin=origin)
        self.assertTrue(state['fileTransfer'])
        self.assertFalse(state['clipboard'])
        self.assertFalse(state['components']['clipboard'])
        self.access.set_device_permission(prior_id,True,'file-transfer')
        self.assertEqual(self.send(port,'files',auth=prior,origin=origin)[0],200)

        updates = self.sync.ConfigurationChanges(local=True)
        self.addCleanup(updates.close)
        cursor = updates.cursor
        with patch.object(self.backend.transfers.bcm_paths,'runtime_dir',return_value=fixture_root):
            route = 'file-upload?id='+'9'*32+'&name=Example.txt'
            response, result, _ = self.send(port,route,auth=allowed,origin=origin,method='POST',raw_body=b'sample',
                                            **{'Content-Type':'application/octet-stream'})
            self.assertEqual((response,result['name']),(200,'Example.txt'))
            self.assertEqual((fixture_root/'Example.txt').read_bytes(),b'sample')
            deadline = time.monotonic() + 2
            while 'file-transfer-changes.json' not in updates.recent and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertIn('file-transfer-changes.json', updates.recent)
            self.assertIn('file-transfer-progress.json', updates.local_changes(cursor)['keys'])
            self.assertEqual(self.server.application.transfers.activity()['recent'][0]['state'],'completed')
            source = fixture_root/'staged.txt'
            source.write_bytes(b'only this device')
            key = self.server.application.transfers.enqueue('7'*32,device,source)
            self.assertEqual(self.send(port,'files',auth=other,origin=origin)[1],{'files':[]})
            self.assertEqual(self.send(port,'file-ticket',{'id':key},auth=other,origin=origin)[0],403)
            status, _, preview = self.send(port,'file-ticket',{'id':key,'purpose':'preview'},auth=allowed,origin=origin)
            self.assertEqual(status,200)
            preview_cookie = preview['Set-Cookie'].split(';')[0]
            self.assertEqual(self.send(port,'file-download/'+key,origin=None,raw_response=True,Cookie=preview_cookie)[0],200)
            self.assertEqual(self.server.application.transfers.count(device),1)
            status, _, headers = self.send(port,'file-ticket',{'id':key},auth=allowed,origin=origin)
            self.assertEqual(status,200)
            self.assertIn('HttpOnly',headers['Set-Cookie'])
            self.assertIn('Secure',headers['Set-Cookie'])
            cookie = headers['Set-Cookie'].split(';')[0]
            status, body, headers = self.send(port,'file-download/'+key,origin=None,raw_response=True,Cookie=cookie)
            self.assertEqual((status,body),(200,b'only this device'))
            self.assertIn('attachment',headers['Content-Disposition'])
            self.assertIn('no-store',headers['Cache-Control'])
            self.access.revoke(device)
            self.assertEqual(self.send(port,'file-download/'+key,origin=None,Cookie=cookie)[0],403)

    def test_file_flow_on_local_http_and_tailscale_proxy(self):
        port = self.start_https()
        fixture_root = self.access.ROOT.parent
        self.server.application.transfers.set_folder(fixture_root)
        self.assertFalse((self.manager.BIN/'clipboard-ssh').exists())
        with patch.object(self.backend.transfers.bcm_paths,'runtime_dir',return_value=fixture_root):
            for mode,key in (('http','1'),('tailscale','2')):
                with self.subTest(mode=mode):
                    origin = f'{"http" if mode == "http" else "https"}://pc.example.test:{port}'
                    self.config.update(mode=mode,endpoint=origin,origin=origin,app=origin+'/')
                    self.access.save_connections({mode:self.config})
                    invitation = self.access.invite({'file-transfer':True},config=self.config)
                    headers = ({'X-Forwarded-Proto':'https','X-Forwarded-For':'100.100.4.2'} if mode == 'tailscale' else {})
                    code, device, _ = self.send(port,'pair',{'code':invitation['code'],'deviceName':'Test device'},
                                                origin=origin,**headers)
                    self.assertEqual(code,200)
                    auth = 'Bearer '+device['device']+'.'+device['token']
                    route = f'file-upload?id={key*32}&name={mode}.txt'
                    code, _, _ = self.send(port,route,auth=auth,origin=origin,method='POST',raw_body=b'sample',
                                           **headers,**{'Content-Type':'application/octet-stream'})
                    self.assertEqual(code,200)
                    source = fixture_root/(mode+'.txt')
                    self.assertEqual(source.read_bytes(),b'sample')
                    file = self.server.application.transfers.enqueue(key*31+'3',device['device'],source)
                    code, _, reply = self.send(port,'file-ticket',{'id':file},auth=auth,origin=origin,**headers)
                    self.assertEqual(code,200)
                    self.assertEqual('Secure' in reply['Set-Cookie'],mode != 'http')
                    cookie = reply['Set-Cookie'].split(';')[0]
                    code, data, _ = self.send(port,'file-download/'+file,origin=None,raw_response=True,
                                              Cookie=cookie,**headers)
                    self.assertEqual((code,data),(200,b'sample'))

    def test_scoped_live_catalog_and_safe_full_commands_on_partial_install(self):
        import shlex
        port = self.start_https()
        phone, _ = self.pair(port, control=True, configuration=False)
        clipboard, _ = self.pair(port, clipboard=True, configuration=False)
        denied, _ = self.pair(port, configuration=False)
        self.assertEqual(self.send(port,'catalog',auth=denied)[0],403)
        self.assertEqual(self.send(port,'catalog',auth=phone)[1],{'groups':[]})
        (self.manager.BIN/'audio-control').touch()
        self.assertEqual(self.send(port,'catalog',auth=clipboard)[1],{'groups':[]})
        groups = self.send(port,'catalog',auth=phone)[1]['groups']
        self.assertTrue(groups)
        self.assertTrue(all(entry['component']=='audio' for group in groups for entry in group['entries']))
        args = ('semi; colon','name with "quotes"','price $5','È già pronto')
        command = self.manager.ssh_target_command(('custom','example.sh',*args))
        self.assertEqual(shlex.split(command),[str(self.manager.CUSTOM_BIN/'example.sh'),*args])
        target = self.manager.ssh_target_command(('profile','Living Room'))
        self.assertTrue(target.startswith('~/.local/'))
        self.assertEqual(shlex.split(target)[1:],['apply','Living Room'])

    def test_host_info_distinguishes_controller_installation_and_activation(self):
        import component_state

        port = self.start_https()
        authorized, _ = self.pair(port, configuration=True)
        denied, _ = self.pair(port, control=True, configuration=False)
        self.assertEqual(self.send(port,'host-info',auth=denied)[0],403)
        absent = self.send(port,'host-info',auth=authorized)[1]
        self.assertFalse(absent['controllers'])
        self.assertFalse(absent['componentEnabled']['controller-input'])
        bcm = self.manager
        bcm.UNIVERSAL_CONF.mkdir(exist_ok=True)
        (bcm.UNIVERSAL_CONF/'generic.json').touch()
        for name in ('steam_hid.py','bcm-controller-gamepads.py'):
            (bcm.BIN/name).touch()
        services = {'managed':[{'unit':'bcm-controller-gamepads.service','scope':'user','state':'inactive'}]}
        with patch.object(bcm,'visible_services',return_value=services), patch.object(bcm,'wake_inventory',return_value={}):
            for enabled in (True, False):
                component_state.set_enabled('controller-input',enabled,bcm.HOME)
                status, info, headers = self.send(port,'host-info',auth=authorized)
                self.assertEqual(status,200,info)
                self.assertTrue(info['controllers'])
                self.assertEqual(info['componentEnabled']['controller-input'],enabled)
                self.assertEqual(info['services'],services)
                self.assertEqual(headers['Cache-Control'],'no-store')

    def test_https_origin_auth_replay_revocation_and_cache_headers(self):
        port = self.start_https()
        auth, code = self.pair(port)
        self.assertEqual(self.send(port,'pair',{'code':code['code'],'deviceName':'Repeat'})[0],403)
        if self.access.qr_library():
            self.assertGreater(len(code['qr']), 20)
        self.assertEqual(self.send(port,'status',auth=auth,origin='https://other.example.test')[0],403)
        self.assertEqual(self.send(port,'status',auth=auth,Host='other.example.test')[0],403)
        self.assertEqual(self.send(port,'status',auth=auth,**{'X-BCM-Remote':'0'})[0],403)
        self.assertEqual(self.send(port,'status')[0],401)
        self.assertEqual(self.send(port,'clipboard',{'operation':'read'},auth=auth)[0],403)
        self.assertEqual(self.send(port,'status',method='OPTIONS',**{'Access-Control-Request-Method':'GET',
                         'Access-Control-Request-Headers':'authorization, x-bcm-remote'})[0],204)
        result, status, headers = self.send(port,'status',auth=auth)
        self.assertEqual((result,status['protocol']), (200,1))
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertEqual(headers['Access-Control-Allow-Origin'],'https://app.example.test')
        device_id, token = auth.removeprefix('Bearer ').split('.')
        self.assertNotIn(token,self.access.DEVICES.read_text())
        self.access.revoke(device_id)
        self.assertEqual(self.send(port,'status',auth=auth)[0],401)

    def test_audio_inventory_excludes_sunshine_sinks(self):
        audio = self.manager.DISPLAY_AUDIO
        physical = {'name':'physical-output','index':3,'description':'Test speakers'}
        virtual = {'name':'sink-sunshine-stereo','index':4,'description':'Test streaming sink'}
        with patch.object(audio,'_pactl_available',return_value=True), \
                patch.object(audio,'_run_pactl',return_value=(0,'physical-output','')), \
                patch.object(audio,'_pactl_json',side_effect=[[physical,virtual],[]]), \
                patch.object(audio,'drm_display_edids',return_value={}), \
                patch.object(audio,'alsa_eld_entries',return_value=[]):
            inventory = audio.inventory()
        self.assertEqual([row['target']['sink_name'] for row in inventory['outputs']], ['physical-output'])
        self.assertEqual(inventory['current']['target']['sink_name'], 'physical-output')

    def test_pairing_link_requires_separate_code_and_leaving_invalidates_only_that_invite(self):
        first = self.access.invite({}, owner='desktop-session')
        second = self.access.invite({}, owner='other-session')
        fragment = second['link'].split('#pair=')[1]
        payload = json.loads(urlsafe_b64decode(fragment + '=' * (-len(fragment) % 4)))
        self.assertNotIn('code', payload)
        self.assertEqual(payload['endpoint'], self.config['endpoint'])
        self.access.cancel_invite(first['code'])
        self.access.clear_invite('owner', 'desktop-session')
        self.assertTrue(self.access.INVITE.exists())
        self.access.cancel_invite(second['code'])
        self.assertFalse(self.access.INVITE.exists())
        with self.assertRaises(PermissionError):
            self.access.redeem(second['code'], 'Test phone')
        expired = self.access.invite({})
        with patch.object(self.access.time, 'time', return_value=time.time()+301):
            with self.assertRaises(self.access.ExpiredInvitation):
                self.access.redeem(expired['code'], 'Test phone')
            self.assertEqual(self.send(self.start_https(),'pair',{'code':expired['code'],'deviceName':'Test Phone'})[0],410)

    def test_sync_revision_and_shared_file_change_notification(self):
        port = self.start_https()
        auth, _ = self.pair(port)
        with ExitStack() as cleanup:
            updates = self.sync.ConfigurationChanges()
            cleanup.callback(updates.close)
            self.server.changes = updates
            _, snapshot, _ = self.send(port,'snapshot',auth=auth)
            _, status, _ = self.send(port,'status',auth=auth)
            self.assertEqual(status['revision'], snapshot['revision'])
            self.assertEqual(status['catalogStamp'], snapshot['catalogStamp'])
            self.manager.set_preferred_controller('xbox')
            deadline = time.monotonic() + 2
            while updates.cursor == status['cursor'] and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertNotEqual(updates.cursor, status['cursor'])
            status_code, change, _ = self.send(port,'changes?since='+status['cursor'],auth=auth)
            self.assertEqual(status_code, 200)
            self.assertNotEqual(change['cursor'], status['cursor'])
            _, changed, _ = self.send(port,'status',auth=auth)
            self.assertNotEqual(changed['revision'], status['revision'])

    def test_action_favorites_share_revisions_and_keep_older_clients_compatible(self):
        port = self.start_https()
        auth, _ = self.pair(port)
        (self.manager.BIN/'audio-control').touch()
        accept = {'Accept':self.backend.FAVORITES_ACCEPT}
        action, other = (item['id'] for item in self.manager.actions_test_catalog()['groups'][0]['entries'][:2])
        _, before, _ = self.send(port,'snapshot',auth=auth,**accept)
        with self.enterContext(ExitStack()) as cleanup:
            updates = self.sync.ConfigurationChanges()
            cleanup.callback(updates.close)
            self.server.changes = updates
            cursor = updates.cursor
            self.manager.toggle_action_favorite(action,True)
            _, change, _ = self.send(port,'changes?since='+cursor,auth=auth)
            self.assertNotEqual(change['cursor'],cursor)
            _, saved, _ = self.send(port,'snapshot',auth=auth,**accept)
            self.assertEqual(saved['configuration']['favorites'],{action:''})
            self.assertNotEqual(before['revision'],saved['revision'])
            config = {**saved['configuration'],'favorites':{other:'Preferred'}}
            code, reply, _ = self.send(port,'sync',{'revision':saved['revision'],'configuration':config,
                                                   'transaction':'c'*32},auth=auth,**accept)
            self.assertEqual(code,200)
            self.assertEqual(reply['configuration']['favorites'],{other:'Preferred'})
            self.assertEqual(self.manager.action_favorites(),{other:'Preferred'})
            _, old, _ = self.send(port,'snapshot',auth=auth)
            self.assertNotIn('favorites',old['configuration'])
            code, _, _ = self.send(port,'sync',{'revision':old['revision'],'configuration':old['configuration'],
                                               'transaction':'d'*32},auth=auth)
            self.assertEqual(code,200)
            self.assertEqual(self.manager.action_favorites(),{other:'Preferred'})

    def test_overview_reports_shared_backend_and_disabled_connections(self):
        with patch.object(self.access,'addon_installed',return_value=True), \
             patch.object(self.manager,'_fresh_status',return_value='active'):
            self.assertEqual(self.manager.interface_states(),{'bcm-remote':'Running'})
            self.access.save_connections({'https':{**self.config,'enabled':False}})
            self.assertEqual(self.manager.interface_states(),{'bcm-remote':'Disabled'})

    def test_listener_can_retry_when_the_lan_address_is_unavailable_at_startup(self):
        access = self.access
        config = access.http_config({'address':'127.0.0.1','interface':'fixture','prefix':8})
        unavailable = OSError(errno.EADDRNOTAVAIL, 'Address is not available yet')
        with patch.object(access,'listener',return_value=('127.0.0.1',0)):
            with patch.object(self.backend.RemoteServer,'server_bind',side_effect=unavailable), \
                    patch.object(self.backend.desktop,'Sessions') as sessions:
                with self.assertRaises(OSError) as error:
                    self.backend.RemoteServer(config)
                self.assertEqual(error.exception.errno,errno.EADDRNOTAVAIL)
                sessions.assert_not_called()
            recovered = self.backend.RemoteServer(config)
            self.addCleanup(recovered.server_close)
            self.assertGreater(recovered.server_port,0)

    def test_http_pairing_and_token_survive_listener_restart_and_isolate_https(self):
        access = self.access
        _, secure_device = self._device(self.config)
        with closing(access.socket.socket()) as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]
        network = {'interface':'fixture','address':'127.0.0.1','prefix':24}
        with patch.object(access,'HTTP_PORT',port), patch.object(access,'same_lan',return_value=True):
            config = access.http_config(network)
            access.save_connections({access.mode(config):config})
            code = access.invite({'streaming':True})['code']
            local = config['origin']

            def check(server, method, route, payload=None, auth=None, origin=local, extra=None):
                headers = {'Host':local.split('//')[1],'Origin':origin,'X-BCM-Remote':'1'}
                headers.update(extra or {})
                if auth:
                    headers['Authorization'] = auth
                if payload is not None:
                    headers['Content-Type'] = 'application/json'
                with closing(HTTPConnection('127.0.0.1',server.server_port,timeout=3)) as connection:
                    connection.request(method,route,json.dumps(payload) if payload is not None else None,headers)
                    reply = connection.getresponse()
                    return reply.status, json.loads(reply.read()), reply.getheader('Set-Cookie')

            def serve():
                server = self.backend.RemoteServer(config)
                thread = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.02},daemon=True)
                thread.start()
                return server

            server = serve()
            try:
                status, result, _ = check(server,'POST','/bcm/v1/pair',{'code':code,'deviceName':'Browser'})
                self.assertEqual(status,200,result)
                auth = 'Bearer '+result['device']+'.'+result['token']
                self.assertEqual(check(server,'GET','/bcm/v1/status',auth=secure_device)[0],401)
                self.assertEqual(check(server,'GET','/bcm/v1/status',auth=auth,origin='http://elsewhere.test')[0],403)
                self.assertEqual(check(server,'GET','/api/state',auth=auth)[0],404)
                self.assertEqual(check(server,'GET','/bcm-desktop/stream.html',auth=auth)[0],403)
                lease = 'a'*43
                # The test supplies a simulated installed streaming provider.
                self.enterContext(patch.object(access,'addon_installed',return_value=True))
                self.enterContext(patch.object(self.backend.desktop,'installed',return_value=True))
                with patch.object(server.desktop,'begin',return_value=({'lease':'id'},lease)) as begin:
                    route = '/bcm/v1/desktop-start'
                    self.assertEqual(check(server,'POST',route,{},secure_device)[0],401)
                    self.assertEqual(check(server,'POST',route,{},auth,origin='http://elsewhere.test')[0],403)
                    begin.assert_not_called()
                    status, result, cookie = check(server,'POST',route,{},auth)
                    self.assertEqual(status,200)
                    self.assertEqual(cookie,f'bcmDesktopHttp={lease}; Path=/bcm-desktop/; HttpOnly; SameSite=Strict')
                with patch.object(server.desktop,'forward',return_value=(200,{},'application/json',{})) as forward:
                    route = '/bcm-desktop/stream.html'
                    check(server,'GET',route,extra={'Cookie':'bcmDesktop='+lease})
                    self.assertIsNone(forward.call_args.args[0])
                    self.assertEqual(check(server,'GET',route,extra={'Cookie':cookie.split(';')[0]})[0],200)
                    self.assertEqual(forward.call_args.args[0],lease)
                    forward.reset_mock()
                    self.assertEqual(check(server,'GET',route,origin='https://other.test',extra={'Cookie':cookie})[0],403)
                    forward.assert_not_called()
                with self.assertRaises(PermissionError):
                    access.authorize(auth)
            finally:
                server.shutdown()
                server.server_close()
            server = serve()
            try:
                status,result,_ = check(server,'GET','/bcm/v1/status',auth=auth)
                self.assertEqual((status,result['mode']),(200,'http'))
                access.revoke(auth.removeprefix('Bearer ').split('.')[0])
                self.assertEqual(check(server,'GET','/bcm/v1/status',auth=auth)[0],401)
            finally:
                server.shutdown()
                server.server_close()

    def _device(self, config):
        self.access.save_connections({self.access.mode(config):config})
        invitation = self.access.invite({})
        device = self.access.redeem(invitation['code'],'Fixture')
        return device, 'Bearer '+device['device']+'.'+device['token']

    def test_independent_listeners_cover_all_combinations_and_share_pairing(self):
        access = self.access
        with ExitStack() as sockets:
            ports = {}
            for kind in access.CONNECTIONS:
                probe = sockets.enter_context(closing(access.socket.socket()))
                probe.bind(('127.0.0.1',0))
                ports[kind] = probe.getsockname()[1]
        tls_context = ssl._create_unverified_context()
        http = access.http_config({'address':'127.0.0.1','interface':'fixture','prefix':8})
        def config(mode, endpoint, data):
            return {**data,'enabled':True,'mode':mode,'endpoint':endpoint,'origin':endpoint,'app':endpoint+'/'}
        configs = {
            'http':config('http',f'http://127.0.0.1:{ports["http"]}',http),
            'https':config('https',f'https://pc.example.test:{ports["https"]}',self.config),
            'tailscale':config('tailscale','https://pc.fixture.ts.net:8443',{**self.config,'bind':'100.100.1.1'}),
        }
        def request(kind, route, body=None, auth=None):
            origin = configs[kind]['origin']
            headers = {'Host':origin.split('//')[1],'Origin':origin,'X-BCM-Remote':'1'}
            if kind == 'tailscale':
                headers.update({'X-Forwarded-Proto':'https','X-Forwarded-For':'100.100.1.2'})
            if auth:
                headers['Authorization'] = auth
            if body is not None:
                headers['Content-Type'] = 'application/json'
            conn = (HTTPSConnection('127.0.0.1',ports[kind],context=tls_context,timeout=3) if kind == 'https'
                    else HTTPConnection('127.0.0.1',ports[kind],timeout=3))
            with closing(conn):
                conn.request('POST' if body is not None else 'GET',route,
                             json.dumps(body) if body is not None else None,headers)
                reply = conn.getresponse()
                content = reply.read()
                return reply.status, json.loads(content) if content else {}

        runtime = self.backend.Listeners()
        try:
            with patch.object(access,'TAIL_PROXY_PORT',ports['tailscale']), patch.object(access,'same_lan',return_value=True):
                for combination in (0,1,3,2,6,7,5,4):
                    enabled = {kind for index,kind in enumerate(access.CONNECTIONS) if combination & (1<<index)}
                    access.save_connections({kind:{**cfg,'enabled':kind in enabled} for kind,cfg in configs.items()})
                    previous = dict(runtime.listeners)
                    runtime.reconcile(access.connections())
                    self.assertEqual(set(runtime.listeners),enabled)
                    for kind in enabled:
                        server = runtime.listeners[kind]
                        self.assertIs(server.desktop,runtime.application.desktop)
                        self.assertIs(server.session_lock,runtime.application.session_lock)
                        if kind in previous:
                            self.assertIs(server,previous[kind])
                        self.assertEqual(request(kind,'/.well-known/bcm-remote')[0],204)
                    for kind in set(configs)-enabled:
                        with self.assertRaises(ConnectionRefusedError):
                            request(kind,'/.well-known/bcm-remote')
                    if combination == 7:
                        code = access.invite({'connection':'https'})['code']
                        pair = '/bcm/v1/pair'
                        body = {'code':code,'deviceName':'Secure fixture'}
                        self.assertEqual(request('http',pair,body)[0],403)
                        self.assertEqual(request('tailscale',pair,body)[0],403)
                        status, device = request('https',pair,body)
                        self.assertEqual(status,200)
                        auth = f"Bearer {device['device']}.{device['token']}"
                        self.assertEqual(request('https','/bcm/v1/status',auth=auth)[0],200)
                        self.assertEqual(request('tailscale','/bcm/v1/status',auth=auth)[0],200)
                        self.assertEqual(request('http','/bcm/v1/status',auth=auth)[0],401)
                        self.assertEqual(request('https',pair,body)[0],403)
                        access.revoke(device['device'])
                        self.assertEqual(request('tailscale','/bcm/v1/status',auth=auth)[0],401)
        finally:
            runtime.close()

    def test_local_http_rechecks_network_on_events_with_a_bounded_fallback(self):
        runtime = self.backend.Listeners()
        self.addCleanup(runtime.close)
        entries = {'http':{'mode':'http','enabled':True}}
        with (patch.object(runtime,'network_changed',side_effect=[False,False,True,False,False]),
              patch.object(self.backend.time,'monotonic',side_effect=[0,2,4,32,34]),
              patch.object(self.backend,'refresh_address',side_effect=lambda config: config) as probe):
            for _ in range(5):
                self.assertEqual(runtime.refresh_network(entries),entries)
            self.assertEqual(probe.call_count,3)
            runtime.refresh_network({'http':{'enabled':False}})
            self.assertIsNone(runtime.http_config)

    def test_tailnet_proxy_still_requires_bcm_authorization(self):
        access = self.access
        url = 'https://pc.fixture.ts.net:8443'
        config = {**self.config,'mode':'tailscale','endpoint':url,'origin':url,'app':url+'/',
                  'bind':'100.100.1.1'}
        _, auth = self._device(config)
        with closing(access.socket.socket()) as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]
        with patch.object(access,'TAIL_PROXY_PORT',port):
            server = self.backend.RemoteServer(config)
        thread = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.02},daemon=True)
        thread.start()
        try:
            headers = {'Host':'pc.fixture.ts.net:8443','X-BCM-Remote':'1','X-Forwarded-For':'100.100.1.2'}
            def status(extra):
                with closing(HTTPConnection('127.0.0.1',port,timeout=3)) as connection:
                    connection.request('GET','/bcm/v1/status',headers={**headers,**extra})
                    reply = connection.getresponse()
                    reply.read()
                    return reply.status
            self.assertEqual(status({'Authorization':auth}),403)
            self.assertEqual(status({'X-Forwarded-Proto':'https'}),401)
            self.assertEqual(status({'X-Forwarded-Proto':'https','Authorization':auth}),200)
            self.assertEqual(status({'X-Forwarded-Proto':'https','Authorization':auth,'X-Forwarded-For':'192.168.10.2'}),403)
            self.assertEqual(status({'X-Forwarded-Proto':'https','Authorization':auth,'Tailscale-Funnel-Request':'?1'}),403)
            self.assertEqual(status({'X-Forwarded-Proto':'https','Authorization':auth,'Origin':'https://wrong.test'}),403)
        finally:
            server.shutdown()
            server.server_close()

    def test_tailscale_only_changes_its_own_serve_route(self):
        ts = importlib.import_module('remote_tailscale')
        info = {'ready':True,'domain':'pc.fixture.ts.net','address':'100.100.1.1'}
        key = f"{info['domain']}:{ts.PORT}"
        owned = {'TCP':{str(ts.PORT):{'HTTPS':True}}, 'Web':{key:{'Handlers':{'/':{'Proxy':ts.TARGET}}}}}
        unrelated = {'TCP':{'443':{'HTTPS':True}},'Web':{'pc.fixture.ts.net:443':{'Handlers':{'/':{'Proxy':'http://127.0.0.1:99'}}}}}
        with patch.object(ts,'status',return_value=info), patch.object(ts,'local_tailscale_address',return_value=info['address']), \
                patch.object(ts,'_serve') as command:
            with patch.object(ts,'_serve_status',side_effect=[unrelated,owned]):
                config,created = ts.configuration({})
            self.assertTrue(created)
            self.assertEqual(config['endpoint'],'https://'+key)
            command.assert_called_once_with('--bg',f'--https={ts.PORT}','--yes',ts.TARGET,interactive=False)
            command.reset_mock()
            with patch.object(ts,'_serve_status',return_value=owned):
                with self.assertRaisesRegex(ValueError,'already uses port'):
                    ts.configuration({})
                ts.remove(config)
            command.assert_called_once_with(f'--https={ts.PORT}','off',interactive=False)
            command.reset_mock()
            with patch.object(ts,'_serve_status',return_value={**owned,'AllowFunnel':{key:True}}):
                ts.remove(config)
            command.assert_not_called()

    def test_unrecognized_backend_keeps_saved_connections(self):
        access, manager = self.access, self.manager
        self.backend_metadata.write_text(json.dumps({'app_id':'org.example.OtherManager','format':2,'channel':'stable','version':'1.0.0'}), encoding='utf-8')
        original = access.SETTINGS.read_bytes()
        with patch.object(access,'addon_installed',return_value=True):
            with self.assertRaisesRegex(ValueError,'Update the installed Manager'):
                manager.apply_remote_config({**self.config,'enabled':False})
            self.assertFalse(manager.connection_statuses()['compatible'])
        self.assertEqual(access.SETTINGS.read_bytes(),original)

    def test_failed_serve_setup_preserves_saved_connections(self):
        access, manager = self.access, self.manager
        ts = importlib.import_module('remote_tailscale')
        domain = 'pc.fixture.ts.net'
        endpoint = f'https://{domain}:8766'
        previous = {'mode':'tailscale','enabled':False,'endpoint':endpoint,'app':endpoint+'/',
                    'origin':endpoint,'bind':'100.100.10.2'}
        candidate = {**previous,'enabled':True}
        local = {**self.config,'mode':'https'}
        access.save_connections({'https':local,'tailscale':previous})
        self.status.return_value = 'active'
        with patch.object(access,'addon_installed',return_value=True), \
                patch.object(ts,'configuration',return_value=(candidate,True)), \
                patch.object(ts,'remove') as remove, \
                patch.object(manager,'verify_remote_https',side_effect=ValueError('Fixture TLS failure')):
            with self.assertRaisesRegex(ValueError,'Fixture TLS failure'):
                manager.apply_tailscale_connection()
        remove.assert_called_once_with(candidate,interactive=False)
        self.assertEqual(access.connection('tailscale'),previous)
        self.assertEqual(access.connection('https'),local)

    def test_reconfigure_signs_out_and_preserves_local_connections(self):
        manager, access = self.manager, self.access
        ts = importlib.import_module('remote_tailscale')
        old = {'mode':'tailscale','enabled':True,'tailscaleOwned':True,
               'endpoint':'https://pc.fixture.ts.net:8443','bind':'100.100.10.2'}
        local = {**self.config,'mode':'https'}
        candidate = {**old,'endpoint':'https://new.changed.ts.net:8443','bind':'100.100.10.9'}
        candidate['origin'] = candidate['endpoint']
        candidate['app'] = candidate['endpoint']+'/'
        access.save_connections({'https':local,'tailscale':old})
        self.status.return_value = 'active'
        with patch.object(access,'addon_installed',return_value=True), \
                patch.object(ts.shutil,'which',return_value='/usr/bin/tailscale'), \
                patch.object(ts,'status',return_value={'state':'Running','nodeDomain':'pc.fixture.ts.net'}), \
                patch.object(ts,'remove',return_value=True) as remove, \
                patch.object(ts,'configuration',return_value=(candidate,True)) as setup, \
                patch.object(ts,'enable_service') as login, patch.object(ts,'enable_https'), \
                patch.object(ts,'open',create=True) as tty, \
                patch.object(ts.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run, \
                patch.object(manager,'verify_remote_https'):
            manager.configure_tailscale(reconfigure=True)
        remove.assert_called_once_with(old,interactive=True)
        setup.assert_called_once_with({**old,'enabled':False},interactive=True)
        login.assert_called_once_with(sign_in=True)
        self.assertEqual(run.call_args.args[0],['sudo','tailscale','logout'])
        tty.assert_called_once_with('/dev/tty','w')
        self.assertEqual(access.connections(),{'https':local,'tailscale':candidate})

    def test_tailscale_logout_failure_keeps_local_routes_and_skips_sign_in(self):
        manager, access = self.manager,self.access
        ts = importlib.import_module('remote_tailscale')
        old = {'mode':'tailscale','enabled':True,'tailscaleOwned':True,
               'endpoint':'https://pc.fixture.ts.net:8443','bind':'100.100.10.2'}
        local = {**self.config,'mode':'https'}
        access.save_connections({'https':local,'tailscale':old})
        self.status.return_value = 'active'
        with patch.object(access,'addon_installed',return_value=True), \
                patch.object(ts.shutil,'which',return_value='/usr/bin/tailscale'), \
                patch.object(ts,'status',return_value={'state':'Running','nodeDomain':'pc.fixture.ts.net'}), \
                patch.object(ts,'remove') as remove, patch.object(ts,'enable_service') as login, \
                patch.object(ts,'open',create=True), \
                patch.object(ts.subprocess,'run',return_value=SimpleNamespace(returncode=1)):
            with self.assertRaisesRegex(ValueError,'Could not sign out'):
                manager.configure_tailscale(reconfigure=True)
        remove.assert_called_once_with(old,interactive=True)
        login.assert_not_called()
        self.assertEqual(access.connections(),{'https':local,'tailscale':{**old,'enabled':False}})

    def test_tailscale_prelogin_null_fields_and_missing_prerequisites(self):
        ts = importlib.import_module('remote_tailscale')
        info = {'BackendState':'NeedsLogin','TailscaleIPs':None,'CertDomains':None,'CurrentTailnet':None,
                'Self':{'DNSName':'','TailscaleIPs':None}}
        with patch.object(ts.shutil,'which',return_value='/usr/bin/tailscale'), \
                patch.object(ts,'_json',return_value=info), patch.object(ts,'_serve_status',return_value={}) as serve:
            status = ts.status()
            self.assertEqual(status['state'],'NeedsLogin')
            self.assertTrue(status['daemon'])
            self.assertFalse(status['ready'])
            serve.assert_not_called()
            with self.assertRaisesRegex(ValueError,'Sign in'):
                ts.configuration({})
            info.update(BackendState='NeedsMachineAuth')
            with self.assertRaisesRegex(ValueError,'Approve this PC'):
                ts.configuration({})
            info.update(BackendState='Running', TailscaleIPs=[None, '100.100.1.1'],
                        Self={'DNSName':'test.fixture.ts.net.','TailscaleIPs':None})
            with self.assertRaisesRegex(ValueError,'MagicDNS'):
                ts.configuration({})
            info.update(CurrentTailnet={'MagicDNSEnabled':True})
            with self.assertRaisesRegex(ValueError,'HTTPS Certificates'):
                ts.configuration({})
            info.update(CertDomains=[None,'TEST.fixture.ts.net.'])
            status = ts.status()
            self.assertTrue(status['ready'])
            self.assertFalse(status['serving'])
            self.assertEqual(status['address'],'100.100.1.1')

    def test_tailscale_ambiguous_serve_state_does_not_change_existing_routes(self):
        ts = importlib.import_module('remote_tailscale')
        info = {'ready':True,'domain':'pc.fixture.ts.net','address':'100.100.1.1'}
        with patch.object(ts,'status',return_value=info), patch.object(ts,'local_tailscale_address',return_value=info['address']), \
                patch.object(ts,'_serve') as command:
            for value in (False, [], {'TCP':[]}, {'Web':{'pc.fixture.ts.net:8443':None}},
                          {'Foreground':{'session':{'AllowFunnel':[]}}}):
                with self.subTest(value=value), patch.object(ts,'_json',return_value=value):
                    with self.assertRaisesRegex(ValueError,'Could not inspect'):
                        ts.configuration({})
            with patch.object(ts,'_json',return_value={'TCP':None,'Web':None,'Foreground':None,'AllowFunnel':None}):
                self.assertFalse(ts._occupied(ts._serve_status()))
            command.assert_not_called()

    def test_tailscale_https_approval_opens_only_the_official_url_and_stops_serve(self):
        ts = importlib.import_module('remote_tailscale')
        approved = 'https://login.tailscale.com/fixture-approval'
        start_process = subprocess.Popen
        children = []

        def launch(args, **options):
            self.assertEqual(args[:2],['tailscale','serve'])
            self.assertRegex(args[2],r'^--https=\d+$')
            self.assertEqual(args[3],'text:BCM Remote is preparing HTTPS.')
            code = ('import time; print("https://login.tailscale.com.invalid/redirect",flush=True); '
                    f'print({approved!r},flush=True); time.sleep(60)')
            child = start_process([sys.executable,'-c',code],**options)
            children.append(child)
            return child

        with patch.object(ts,'_open_consent') as consent, \
                patch.object(ts,'_serve_status',return_value={}), \
                patch.object(ts,'status',side_effect=lambda: {'running':True,'ready':consent.called}), \
                patch.object(ts.subprocess,'Popen',side_effect=launch):
            ts._request_https_consent()
        consent.assert_called_once_with(approved)
        self.assertEqual(len(children),1)
        self.assertIsNotNone(children[0].poll())

    def test_tailscale_https_requests_only_missing_prerequisites(self):
        ts = importlib.import_module('remote_tailscale')
        incomplete = {'running':True,'magicDNS':False,'certificates':False,'ready':False}
        enabled = {**incomplete,'magicDNS':True}
        with patch.object(ts,'status',return_value=incomplete), patch.object(ts,'_open_consent') as consent, \
                patch.object(ts,'_wait_for_settings',return_value=enabled), patch.object(ts,'_request_https_consent') as request:
            ts.enable_https()
        consent.assert_called_once_with(ts.CONSOLE)
        request.assert_called_once()
        with patch.object(ts,'status',return_value={**enabled,'ready':True,'certificates':True}), \
                patch.object(ts,'_request_https_consent') as request:
            ts.enable_https()
        request.assert_not_called()

    def test_tailscale_initial_setup_enables_then_logs_in_only_when_needed(self):
        ts = importlib.import_module('remote_tailscale')
        inactive = {'state':'Inactive','running':False}
        login = {'state':'NeedsLogin','running':False}
        running = {'state':'Running','running':True}
        with patch.object(ts.shutil,'which',return_value='/usr/bin/tailscale'), \
                patch.object(ts,'status',side_effect=[inactive,login,running, running]), \
                patch.object(ts,'_run') as inspect, patch.object(ts.subprocess,'run') as run, \
                patch('builtins.open') as terminal:
            inspect.return_value.returncode = 0
            inspect.return_value.stdout = '    tailscale ACTION=""'
            run.return_value.returncode = 0
            ts.enable_service()
            ts.enable_service()
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [['ujust','tailscale','enable'],['sudo','tailscale','login','--timeout=2m']])
            terminal.assert_called_once_with('/dev/tty','w')

    def test_saved_tailnet_reuses_its_serve_origin(self):
        ts = importlib.import_module('remote_tailscale')
        info = {'ready':True,'domain':'pc.fixture.ts.net','address':'100.100.1.1'}
        port = 8766
        key = f"{info['domain']}:{port}"
        owned = {'TCP':{str(port):{'HTTPS':True}},'Web':{key:{'Handlers':{'/':{'Proxy':ts.TARGET}}}}}
        previous = {'mode':'tailscale','name':'Saved PC','endpoint':'https://'+key}
        with patch.object(ts,'status',return_value=info), \
                patch.object(ts,'local_tailscale_address',return_value=info['address']), \
                patch.object(ts,'_serve_status',side_effect=[{},owned]), patch.object(ts,'_serve') as serve:
            config,created = ts.configuration(previous,interactive=True)
        self.assertTrue(created)
        self.assertEqual(self.access.listener(config),('127.0.0.1',self.access.TAIL_PROXY_PORT))
        self.assertEqual(config['endpoint'],previous['endpoint'])
        self.assertEqual(config['name'],'Saved PC')
        self.assertNotIn('certificate',config)
        serve.assert_called_once_with('--bg',f'--https={port}','--yes',ts.TARGET,interactive=True)

    def test_dns_rebinding_diagnosis_and_public_resolver_fallback(self):
        acme = self.acme
        dns = acme.remote_dns
        name,address = 'example.duckdns.org','192.168.10.2'
        replies = [b'{"Status":0,"Answer":42}',b'{"Status":0,"Answer":[{"type":1,"data":"192.168.10.2"}]}']
        with patch.object(dns,'_request',side_effect=replies) as request:
            self.assertEqual(dns.public_ipv4_records(name),{address})
            self.assertEqual(request.call_count,2)
            self.assertNotIn('authorization',request.call_args.kwargs)
        with patch.object(acme.time,'monotonic',side_effect=[0,36]), \
                patch.object(acme.socket,'socket'), \
                patch.object(acme,'local_address',side_effect=acme.SetupError('Local resolution failed.')), \
                patch.object(dns,'publish') as publish, \
                patch.object(dns,'public_ipv4_records',return_value={address}), \
                self.assertRaisesRegex(acme.SetupError,'rebinding protection'):
            acme._publish_address('duckdns',name,address,'test-token')
            acme._check_published_address(name,address)
        publish.assert_called_once_with('duckdns',name,address,'test-token')

    def test_tailscale_probe_checks_the_page_after_the_tls_handshake(self):
        config = {'mode':'tailscale','endpoint':'https://pc.fixture.ts.net:8443','bind':'100.100.1.1'}
        unavailable = b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n'
        page = b'HTTP/1.1 204 No Content\r\nX-BCM-Connection: tailscale\r\nContent-Length: 0\r\n\r\n'
        with patch('socket.create_connection') as connect, patch('ssl.create_default_context') as tls, patch('time.sleep'):
            secure = tls.return_value.wrap_socket.return_value.__enter__.return_value
            secure.makefile.side_effect = [BytesIO(unavailable),BytesIO(page)]
            self.manager.verify_remote_https(config)
            self.assertEqual(connect.call_count,2)
            self.assertIn(b'Host: pc.fixture.ts.net:8443',secure.sendall.call_args.args[0])

    def test_dns_update_publishes_only_explicit_private_ipv4(self):
        from urllib.parse import parse_qs, urlsplit
        dns = self.acme.remote_dns
        with patch.object(dns,'_request',return_value=b'OK') as request:
            dns.publish('duckdns','pc.duckdns.org','192.168.10.2','fixture-dns-token')
            self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query),
                             {'domains':['pc'],'token':['fixture-dns-token'],'ip':['192.168.10.2']})
            request.reset_mock()
            with self.assertRaises(ValueError):
                dns.publish('duckdns','pc.duckdns.org','8.8.8.8','fixture-dns-token')
            request.assert_not_called()
        with patch.object(dns,'_json',side_effect=[
                {'success':True,'result':[]}, {'success':True,'result':[{'id':'zone'}]},
                {'success':True,'result':[{'id':'record','type':'A','content':'192.168.10.1'}]},
                {'success':True,'result':{'id':'record','content':'192.168.10.2','proxied':False}}]) as api:
            dns.publish('cloudflare','pc.example.net','192.168.10.2','fixture-dns-token')
            self.assertEqual(api.call_args.kwargs['method'],'PATCH')
            self.assertEqual(api.call_args.kwargs['data']['content'],'192.168.10.2')
            self.assertFalse(api.call_args.kwargs['data']['proxied'])

    def test_install_all_selects_only_missing_compatible_modules(self):
        manager = self.manager
        decky = importlib.import_module('decky_installer')
        with (patch.object(manager,'installed_components',return_value={
                part:part in ('ssh','displays','bcm-remote','remote-desktop') for part in manager.COMPONENTS}),
              patch.object(manager,'installed_universal',return_value=True),
              patch.object(decky,'installed_loader',return_value=False),
              patch.object(manager,'install_start',return_value={'jobToken':'test'}) as install):
            self.assertEqual(manager.install_all(True),{'jobToken':'test'})
        parts,choice,confirmed = install.call_args.args
        self.assertEqual(parts,['system-features','bcm-remote','input-keyboard'])
        self.assertEqual((choice,confirmed),('none',True))

    def test_clipboard_reads_and_sends_through_active_session(self):
        manager = self.manager
        bin_dir = manager.HOME/'.local/share/bazzite-companion-manager/bin'
        bin_dir.mkdir(parents=True)
        toolkit = manager.BASE/'BCM-Toolkit/bin'
        command = bin_dir/'clipboard-ssh'
        command.write_bytes((toolkit/'clipboard-ssh').read_bytes())
        command.chmod(0o700)
        clipboard = manager.HOME/'selection'
        injected = manager.HOME/'injected'
        keys = manager.HOME/'keypresses'
        env = dict(os.environ, HOME=str(manager.HOME), PATH=f"{bin_dir}:{os.environ['PATH']}",
                   BCM_FIXTURE_MODE='plasma', BCM_FIXTURE_SELECTION=str(clipboard), BCM_FIXTURE_INPUT=str(injected),
                   BCM_FIXTURE_KEYS=str(keys))
        bridge = bin_dir/'clipboard_bridge.py'
        bridge.write_text(
            "import os, runpy, sys\n"
            f"sys.path.insert(0,{str(toolkit)!r})\n"
            f"main = runpy.run_path({str(toolkit/'clipboard_bridge.py')!r})['main']\n"
            "main.__globals__.update(mode=lambda: os.environ['BCM_FIXTURE_MODE'], "
            "session_environment=lambda: dict(os.environ), plasma_wayland=lambda env=None: 'fixture')\n"
            "main()\n")
        for binary, code in {
            'wl-copy':'cat > "$BCM_FIXTURE_SELECTION"',
            'wl-paste':'cat "$BCM_FIXTURE_SELECTION"',
            'ydotool':'''
                test "${BCM_FIXTURE_FAIL:-0}" != 1 || exit 1
                if test "$1" = type; then
                    test "$2:$3" = --file:-
                    cat > "$BCM_FIXTURE_INPUT"
                else
                    printf '%s\n' "$*" >> "$BCM_FIXTURE_KEYS"
                    if test "$*" = "key 29:1 47:1 47:0 29:0"; then
                        cat "$BCM_FIXTURE_SELECTION" > "$BCM_FIXTURE_INPUT"
                    fi
                fi
            ''',
            'sg':'exit 1',
        }.items():
            path = bin_dir/binary
            path.write_text('#!/bin/sh\nset -eu\n' + code)
            path.chmod(0o700)
        real_run = subprocess.run
        forwarded = []

        def relay(argv, **kwargs):
            if argv[0] != 'systemd-run':
                return real_run(argv, **kwargs)
            self.assertEqual(argv[1:6], ['--user','--pipe','--wait','--collect','--quiet'])
            self.assertEqual(argv[argv.index('--') + 1], str(command))
            forwarded.append(kwargs['input'])
            return real_run(argv[argv.index('--') + 1:], env=env, **kwargs)

        with patch.object(manager, 'BIN', bin_dir), patch.object(subprocess, 'run', side_effect=relay):
            port = self.start_https()
            auth, _ = self.pair(port,clipboard=True)
            clipboard.write_text('Read from PC ✓\nmore')
            code, reply, headers = self.send(port,'clipboard',{'operation':'read'},auth=auth)
            self.assertEqual((code,reply['text'],headers['Cache-Control']), (200,'Read from PC ✓\nmore','no-store'))
            value = 'Über \n--copy $HOME & "quoted" 😀'
            for mode in ('plasma','game'):
                env['BCM_FIXTURE_MODE'] = mode
                real_run([str(command)], input=value.encode(), env=env, check=True, capture_output=True)
                self.assertEqual(injected.read_bytes(), value.encode())
                injected.unlink()
                status, result, _ = self.send(port,'clipboard',{'operation':'insert','text':value},auth=auth)
                self.assertEqual((status,result['message']), (200,'Text sent to the focused field.'))
                self.assertEqual(forwarded[-1],value.encode())
                self.assertEqual(injected.read_bytes(),value.encode())
                literal = '<html>Été + 42</html>\n\n--copy'
                self.backend.clipboard({'operation':'insert','text':literal},plain=True)
                self.assertEqual(injected.read_bytes(),literal.encode())
            self.assertEqual(self.send(port,'clipboard',{'operation':'insert','text':''},auth=auth)[0],422)
            env['BCM_FIXTURE_MODE']='plasma'
            keys.write_text('')
            literal = 'Été 42\n😀'
            edits = [{'erase':2,'text':literal},{'key':'Enter'},{'key':'Delete'}]
            self.backend.clipboard({'operation':'live-edits','edits':edits},plain=True)
            self.assertEqual(json.loads(forwarded[-1]),edits)
            self.assertEqual(injected.read_bytes(),literal.encode())
            expected = ['key 14:1 14:0 14:1 14:0','key 29:1 47:1 47:0 29:0','key 28:1 28:0','key 111:1 111:0']
            self.assertEqual(keys.read_text().splitlines(),expected)
            for invalid in ({'erase':257},{'key':'F12'},{'text':'invalid\0text'}):
                with self.assertRaises(self.backend.ClipboardError):
                    self.backend.clipboard({'operation':'live-edits','edits':[{'text':'should not be typed'},invalid]},plain=True)
                self.assertEqual(keys.read_text().splitlines(),expected)
            env.update(BCM_FIXTURE_MODE='plasma', BCM_FIXTURE_FAIL='1')
            injected.unlink()
            status, result, _ = self.send(port,'clipboard',{'operation':'insert','text':'fixture'},auth=auth)
            self.assertEqual(status,422)
            self.assertIn('did not confirm text insertion',result['error'])
            self.assertFalse(injected.exists())

    def test_live_and_saved_audio_output_selection(self):
        from components import SCRIPTS
        bcm = self.manager
        target = {'sink_name':'fixture_sink','label':'Fixture output'}
        item = {'id':'fixture_sink','label':'Fixture output','available':True,'target':target}
        port = self.start_https()
        auth, _ = self.pair(port, control=True)
        edit_only, _ = self.pair(port)
        self.assertEqual(self.send(port,'audio-outputs',auth=edit_only)[0],409)
        (bcm.BIN/'audio-control').touch()
        with patch.object(bcm.DISPLAY_AUDIO,'inventory',return_value={'outputs':[item]}), \
             patch.object(bcm.DISPLAY_AUDIO,'_activate_candidate',return_value={'message':'Switched'}) as activate:
            self.assertEqual(self.send(port,'audio-outputs',auth=edit_only)[:2],(200,{'outputs':[item]}))
            self.assertEqual(self.send(port,'select-audio-output',{'id':item['id']},auth=edit_only)[0],403)
            self.assertEqual(self.send(port,'select-audio-output',{'id':'gone'},auth=auth)[0],422)
            activate.assert_not_called()
            self.assertEqual(self.send(port,'select-audio-output',{'id':item['id']},auth=auth)[:2],
                             (200,{'message':'Switched'}))
            activate.assert_called_once_with(item,True)
        _, initial, _ = self.send(port,'snapshot',auth=auth)
        config = deepcopy(initial['configuration'])
        profile = {'description':'Portrait on left','audio':{'mode':'device','move_streams':True,'target':target},
                   'outputs':{'DP-1':{'enabled':True,'mode':'2560x1440@60','orientation':'left',
                                      'scale':1.5,'position':'-960,-314'},
                              'DP-2':{'enabled':True,'mode':'1920x1080@60','position':'0,0'},
                              'DP-3':{'enabled':True,'mode':'1920x1080@60','position':'1920,200'}}}
        label = 'Living Room'
        config['displays'][label] = profile
        with patch.dict(os.environ, {'PATH':'/usr/bin:/bin'}):
            code, reply, _ = self.send(port,'sync',{'transaction':'f'*32,'revision':initial['revision'],
                                                    'configuration':config},auth=edit_only)
        self.assertEqual(code,200,reply)
        self.assertEqual(self.send(port,'snapshot',auth=auth)[1]['configuration']['displays'][label],profile)
        with patch.object(bcm,'script_check',return_value={'code':0,'output':'fixture'}) as run:
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':profile},auth=auth)[0],409)
            for name in SCRIPTS['displays']:
                (bcm.BIN/name).touch()
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':{}},auth=auth)[0],422)
            run.assert_not_called()
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':profile},auth=auth)[0],200)
            run.assert_called_once_with([str(bcm.BIN/'display-profiles'),'apply',label],20)

    def test_direct_display_switch_is_scoped_verified_and_restores_on_error(self):
        from components import SCRIPTS
        backend = self.manager.display_backend()
        target, original = 'card0-DP-2','card0-HDMI-A-1'
        old = {'id':original,'output':'HDMI-A-1','enabled':True,'primary':True,'position':'0,0'}
        new = {'id':target,'output':'DP-2','enabled':False,'primary':False,'mode':'2560x1440@120'}
        selected = {**new,'enabled':True,'primary':True}
        original_layout = {'canSelect':True,'message':'','connected':[old,new]}
        enabled_layout = {'canSelect':True,'message':'','connected':[old,{**new,'enabled':True}]}
        final = {'canSelect':True,'message':'','connected':[{**old,'enabled':False,'primary':False},selected]}
        with patch.object(self.manager,'connected_displays',side_effect=[original_layout,enabled_layout,
                   enabled_layout,final]), patch.object(self.manager,'script_check',return_value={'code':0}) as shell:
            for name in SCRIPTS['displays']:
                (self.manager.BIN/name).touch()
            port = self.start_https()
            limited, _ = self.pair(port)
            authorized, _ = self.pair(port,control=True)
            self.assertEqual(self.send(port,'select-display',{'id':target},auth=limited)[0],403)
            self.assertEqual(self.send(port,'select-display',{'id':target},auth=authorized)[:2],(200,final))
        self.assertEqual([call.args[0][1:] for call in shell.call_args_list], [
            ['output.DP-2.enable','output.DP-2.position.0,0'],
            ['output.DP-2.enable','output.DP-2.position.0,0','output.DP-2.primary','output.HDMI-A-1.disable']])
        commands = []
        def apply(commands_to_run):
            commands.append(commands_to_run)
            if 'output.HDMI-A-1.disable' in commands_to_run:
                raise ValueError('KDE rejected the layout')
        snapshots = iter([original_layout,enabled_layout,enabled_layout,enabled_layout,enabled_layout])
        with self.assertRaisesRegex(ValueError,'previously active'):
            backend.select_display(target, lambda: next(snapshots), apply)
        self.assertEqual(commands[-1],['output.DP-2.disable'])
        with self.assertRaisesRegex(ValueError,'Game Mode'):
            backend.select_display(target, lambda: backend.connected_displays({}, {}, game=True), apply)

    def test_display_inventory_matches_physical_connected_devices(self):
        backend = self.manager.display_backend()
        root = self.manager.HOME/'drm'
        for name, state, active in [('card1-DP-2','connected','disabled'),('card1-HDMI-A-1','connected','enabled'),
                                    ('card1-Virtual-1','connected','enabled'),('card1-DP-3','disconnected','disabled')]:
            port = root/name
            port.mkdir(parents=True)
            (port/'status').write_text(state)
            (port/'enabled').write_text(active)
        ports = backend.physical_displays(root)
        data = backend.connected_displays(ports,{'available':True,'displays':[
            {'name':'DP-2','enabled':False},
            {'name':'HDMI-1','enabled':True,'label':'Fixture Display'}]})
        self.assertEqual([(row['name'],row['enabled']) for row in data['connected']],
                         [('DP-2',False),('HDMI-A-1',True)])
        self.assertEqual(data['connected'][1]['output'],'HDMI-1')
        self.assertTrue(self.sync.ConfigurationChanges.drm_change(b'ACTION=change\0SUBSYSTEM=drm\0HOTPLUG=1\0',(0,1)))
        self.assertFalse(self.sync.ConfigurationChanges.drm_change(b'SUBSYSTEM=drm\0HOTPLUG=1\0',(10,1)))

    def test_apply_named_preview_uses_translated_logical_positions(self):
        screens = self.manager.SCREENS
        positions = {'DP-1':'-960,-314','DP-2':'0,0'}
        profile = {'outputs':{name:{'enabled':True,'position':pos} for name,pos in positions.items()}}
        live = ('Output: 1 DP-1\n connected\n enabled\n Geometry: 0,0 960x1707\n'
                'Output: 2 DP-2\n connected\n enabled\n Geometry: 960,314 1920x1080\n'
                'Output: 3 DP-3\n connected\n enabled\n Geometry: 1920,200 1920x1080\n')
        with patch.object(screens,'load',return_value={'profiles':{'preview':profile}}), \
             patch.object(screens,'apply_verified_profile',return_value=False), \
             patch.object(screens,'status',return_value=SimpleNamespace(returncode=0,stdout=live)), \
             patch.object(screens.subprocess,'call',return_value=1) as run:
            self.assertEqual(screens.main(['apply','preview']),1)
        self.assertEqual(run.call_args.args[0][1:], ['output.DP-1.enable','output.DP-1.position.0,0',
            'output.DP-2.enable','output.DP-2.position.960,314','output.DP-3.position.2880,514'])
        self.assertEqual(profile['outputs']['DP-1']['position'],positions['DP-1'])
        with self.assertRaisesRegex(ValueError,'Duplicate profile name'):
            screens.validate({'profiles':{'Living Room':profile,'living room':profile}})

    def test_atomic_write_revision_receipt_and_offline_retry(self):
        port = self.start_https()
        auth, _ = self.pair(port)
        code, first, _ = self.send(port,'snapshot',auth=auth)
        self.assertEqual(code,200,first)
        config = deepcopy(first['configuration'])
        row = next(iter(config['controllers']['steam'].values()))
        row['hold_ms'] += 100
        config['preferred'] = 'xbox'
        write = {'revision':first['revision'],'configuration':config,'transaction':'a'*32}
        self.assertEqual(self.send(port,'sync',write,auth=auth)[0],200)
        # Discard the first response as if a connection had dropped after commit.
        _, final, _ = self.send(port,'snapshot',auth=auth)
        self.assertEqual(final['receipt'],'a'*32)
        self.assertEqual(final['configuration'],config)
        self.assertEqual(self.send(port,'sync',write,auth=auth)[0],200)
        self.assertEqual(self.send(port,'sync',{**write,'transaction':'b'*32},auth=auth)[0],409)
        self.assertTrue(self.sync.BACKUP.exists())

    def test_rollback_on_validation_after_a_configuration_write(self):
        port = self.start_https()
        auth, _ = self.pair(port)
        _, first, _ = self.send(port,'snapshot',auth=auth)
        config = deepcopy(first['configuration'])
        next(iter(config['controllers']['steam'].values()))['hold_ms'] += 100
        next(iter(config['keyboard'].values()))['key'] = '?'
        write = {'revision':first['revision'],'configuration':config,'transaction':'b'*32}
        result, reply, _ = self.send(port,'sync',write,auth=auth)
        self.assertEqual(result,422,reply)
        _, restored, _ = self.send(port,'snapshot',auth=auth)
        self.assertEqual(first['revision'],restored['revision'])
        self.assertIsNone(restored['receipt'])
        self.assertFalse(self.sync.JOURNAL.exists())

    def test_same_origin_and_recovery_before_next_snapshot(self):
        self.config['app'] = self.config['endpoint'] + '/'
        self.config['origin'] = self.config['endpoint']
        self.access.save_connections({'https':self.config})
        port = self.start_https()
        invite = self.access.invite({})
        pair = {'code':invite['code'],'deviceName':'Same Origin'}
        response, device, _ = self.send(port,'pair',pair,origin=None)
        self.assertEqual(response,403)
        response, device, _ = self.send(port,'pair',pair,origin=self.config['origin'])
        self.assertEqual(response,200)
        auth = 'Bearer ' + device['device'] + '.' + device['token']
        _, first, _ = self.send(port,'snapshot',auth=auth,origin=None)
        previous = self.sync.copy_files()
        self.access.write(self.sync.JOURNAL,previous)
        self.manager.backup_atomic(self.manager.PREFERRED_CONTROLLER_FILE,{'preferred_controller':'xbox'})
        _, recovered, _ = self.send(port,'snapshot',auth=auth,origin=None)
        self.assertEqual(recovered['revision'],first['revision'])
        self.assertFalse(self.sync.JOURNAL.exists())

    def test_desktop_controller_editor_retains_remote_identity_and_preference(self):
        kind = 'steam'
        first = self.manager.controller_bindings(kind)
        initial = self.manager.remote_controller_id(kind,first[0])
        first[0]['name'] = 'Edited in the desktop Manager'
        first[0]['hold_ms'] += 100
        self.manager.save_controller(kind,first)
        after = self.manager.controller_bindings(kind)
        self.assertEqual(after[0]['remote_id'],initial)
        self.manager.save_controller_sync_preference(False)
        self.assertFalse(self.manager.get_controller(kind)['syncControllers'])
        self.assertFalse(self.sync.snapshot()['configuration']['controllerSync'])

    def test_setup_defaults_detect_local_files_without_saving_settings(self):
        access = self.access
        access.SETTINGS.unlink()
        bundle = access.app_directory()
        bundle.mkdir(parents=True)
        for name in ('index.html', 'sw.js', 'manifest.webmanifest'):
            (bundle / name).touch()
        with patch.object(access.socket, 'gethostname', return_value='bazzite'), \
             patch.object(access, 'LETS_ENCRYPT_LIVE', Path.home() / 'empty-live'):
            response = access.public_settings(lan_ip='192.168.10.15')
        defaults = response['defaults']
        self.assertEqual(defaults, {
            'name': 'bazzite', 'bind': '192.168.10.15',
            'endpoint': 'https://<dns-name>:8766', 'app': 'https://<dns-name>:8766/',
            'certificate': str(access.ROOT / 'remote-tls/fullchain.pem'),
            'key': str(access.ROOT / 'remote-tls/privkey.pem'), 'staticDirectory': str(bundle),
        })
        self.assertEqual(len(response['setupHints']), 2)
        self.assertFalse(access.SETTINGS.exists())
        with self.assertRaises(ValueError):
            access.https_url(defaults['endpoint'], origin=True)

    def test_setup_defaults_read_certificate_name_and_keep_saved_values(self):
        access = self.access
        tls = access.ROOT / 'remote-tls'
        tls.mkdir()
        (tls / 'fullchain.pem').write_bytes(self.certificate.read_bytes())
        (tls / 'privkey.pem').write_bytes(self.key.read_bytes())
        self.assertEqual(access.certificate_names(tls / 'fullchain.pem'), ('pc.example.test',))
        with patch.object(access, 'certificate_names', return_value=('pc.example.net',)), \
             patch.object(access.socket, 'gethostname', return_value='bazzite.local'), \
             patch.object(access, 'LETS_ENCRYPT_LIVE', Path.home() / 'empty-live'):
            defaults, hints = access.setup_defaults('127.0.0.1')
        self.assertEqual(defaults['endpoint'], 'https://pc.example.net:8766')
        self.assertEqual(defaults['certificate'], str(tls / 'fullchain.pem'))
        self.assertEqual(defaults['bind'], '')
        self.assertNotIn('mac', defaults)
        self.assertEqual(len(hints), 2)

        saved = self.config | {'staticDirectory': ''}
        access.save_connections({'https':saved})
        with patch.object(access, 'setup_defaults') as detect:
            response = access.public_settings(lan_ip='192.168.10.15')
        detect.assert_not_called()
        self.assertEqual(response['connections']['https'], saved)
        bundled = self.payload/'BCM-Remote'
        with patch.object(access,'import_addon_tls',return_value={}):
            access.install_addon(bundled)
        self.assertEqual(access.connection('https'),saved)

    def test_desktop_setup_guide_is_in_the_packaged_docs(self):
        guide = self.manager.open_document('remote')['text']
        self.assertIn('Install BCM Remote and enable access', guide)
        self.assertIn('Tailscale HTTPS', guide)
        self.assertIn('Let’s Encrypt limits and renewals', guide)
        self.assertIn('Search Actions', guide)
        bundle = self.payload/'BCM-Remote'
        self.assertEqual((bundle/'guide.txt').read_text(encoding='utf-8'),guide)

    def test_bundled_component_imports_local_tls_and_preserves_original(self):
        access = self.access
        access.SETTINGS.unlink()
        live = Path.home() / 'certbot-live'
        lineage = live / 'pc.example.net'
        lineage.mkdir(parents=True)
        original_chain, original_key = lineage/'fullchain.pem', lineage/'privkey.pem'
        original_chain.write_bytes(self.certificate.read_bytes())
        original_key.write_bytes(self.key.read_bytes())
        original_key.chmod(0o600)
        bundled = self.payload/'BCM-Remote'
        core = runpy.run_path(str(self.manager.CORE_INSTALLER))
        steps, choice = self.manager.plan_install(['bcm-remote'],'none')
        self.assertEqual(choice, 'none')
        self.assertEqual(core['expand'](steps), ['bcm-remote','clipboard','remote-desktop','remote-input'])
        with patch.object(access, 'LETS_ENCRYPT_LIVE', live):
            self.assertTrue(access.install_addon(bundled))
        self.assertTrue(access.addon_installed())
        self.assertEqual((access.app_directory()/'sw.js').read_bytes(), (bundled/'sw.js').read_bytes())
        copied_key = access.ROOT/'remote-tls/imported/privkey.pem'
        self.assertEqual(copied_key.read_bytes(), original_key.read_bytes())
        self.assertEqual(copied_key.stat().st_mode & 0o777, 0o600)
        self.assertTrue(original_chain.is_file() and original_key.is_file())
        self.assertFalse(access.SETTINGS.exists())

    def test_clean_remote_service_preserves_connected_configuration_on_update(self):
        manager, access = self.manager, self.access
        setup = runpy.run_path(str(manager.CORE_INSTALLER))['setup_remote_service']
        home = Path.home()
        access.SETTINGS.unlink()
        network = {'address':'192.168.10.2','interface':'fixture','prefix':24}
        with patch.dict(setup.__globals__,{'HOME':home,'run':lambda *_:None}), \
             patch.object(access,'network_for',return_value=network):
            setup()
            unit = home/'.config/systemd/user'/access.UNIT
            self.assertIn('remote_server.py',unit.read_text())
            self.assertTrue(importlib.import_module('selective_uninstall').unit_identity(unit))
            self.assertEqual(access.connection('http')['endpoint'],'http://192.168.10.2:8765')
            self.assertFalse(access.connection('http')['enabled'])
            self.assertFalse(access.DEVICES.exists())
            _, auth = self._device(self.config)
            setup()
            self.assertEqual(access.connection('https'),self.config)
            self.assertIn('configuration',access.authorize(auth)[1])

    def test_certificate_setup_checks_provider_and_local_address(self):
        acme = self.acme
        request = {'provider':'duckdns','hostname':'PC.DuckDNS.org.','token':'fixture-api-token-123','confirmed':True}
        self.assertEqual(acme.request(request),('duckdns','pc.duckdns.org',request['token']))
        self.assertEqual(acme.request({**request,'hostname':'  PC '}),('duckdns','pc.duckdns.org',request['token']))
        for provider in ('cloudflare','desec','digitalocean'):
            self.assertEqual(acme.request({**request,'provider':provider,'hostname':'pc.example.net'})[0],provider)
        self.assertEqual(acme.request({**request,'hostname':'https://PC.DuckDNS.org:8766/'})[1],'pc.duckdns.org')
        self.assertEqual(acme.request({**request,'provider':'desec','hostname':'PC','suffix':'dedyn.io'})[1],'pc.dedyn.io')
        self.assertEqual(acme.request({**request,'provider':'desec','hostname':'http://pc.example.net/','suffix':''})[1],'pc.example.net')
        self.assertEqual(acme.request({**request,'provider':'desec','hostname':'https://pc.dedyn.io/'})[1],'pc.dedyn.io')
        for change in ({'hostname':'pc.example.net'}, {'hostname':'pc.duckdns.org.duckdns.org'},
                       {'hostname':'https://pc.duckdns.org/path'}, {'provider':'unsupported'},
                       {'hostname':'https://user@pc.duckdns.org'}, {'hostname':'https://pc.duckdns.org?token=no'},
                       {'hostname':'pc.duckdns.org:65536'}, {'provider':'cloudflare','hostname':'pc'},
                       {'token':'fixture\ninvalid'}, {'confirmed':False}):
            with self.assertRaises(acme.SetupError):
                acme.request({**request,**change})
        address = '192.168.10.15'
        with patch.object(acme.socket,'getaddrinfo',return_value=[(None,None,None,None,(address,0))]), \
             patch.object(acme.socket,'socket') as sock:
            bind = sock.return_value.__enter__.return_value.bind
            self.assertEqual(acme.local_address('pc.example.net'),address)
            bind.assert_called_once_with((address,0))
            bind.side_effect = OSError('not a local interface')
            with self.assertRaisesRegex(acme.SetupError,'on this PC'):
                acme.local_address('pc.example.net')

    def start_manager(self):
        manager = self.manager
        server = manager.LocalServer(('127.0.0.1',0),manager.Handler)
        server.secret = 'fixture-local-session'
        worker = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        return server

    def test_manager_dns_completion_through_local_http(self):
        server = self.start_manager()

        def preview(provider, hostname, suffix, token=server.secret):
            with closing(HTTPConnection('127.0.0.1',server.server_port,timeout=3)) as connection:
                data = {'provider':provider,'hostname':hostname,'suffix':suffix,'infer':True}
                connection.request('POST','/api/lan/remote/hostname',json.dumps(data),
                    {'X-Bazzite-Token':token,'Content-Type':'application/json'})
                reply = connection.getresponse()
                return reply.status,json.load(reply)

        for provider, address, suffix, expected, chosen in (
            ('duckdns','Example','duckdns.org','example.duckdns.org','duckdns.org'),
            ('duckdns','https://Example.DuckDNS.org:8766/','duckdns.org','example.duckdns.org','duckdns.org'),
            ('desec','Example','dedyn.io','example.dedyn.io','dedyn.io'),
            ('desec','https://Example.Dedyn.io/','', 'example.dedyn.io','dedyn.io'),
            ('desec','https://pc.example.net/','dedyn.io','pc.example.net',''),
            ('cloudflare','pc.example.net','','pc.example.net',''),
            ('digitalocean','pc.example.net','','pc.example.net',''),
            ('duckdns','example.duckdns.org.duckdns.org','duckdns.org','',None),
        ):
            with self.subTest(provider=provider,address=address):
                self.assertEqual(preview(provider,address,suffix),(200,{'hostname':expected,'suffix':chosen}))
        self.assertEqual(preview('duckdns','example','duckdns.org',token='wrong')[0],403)

    def test_manager_enables_https_after_certificate_issuance_without_wake_settings(self):
        manager, access = self.manager, self.access
        server = self.start_manager()
        app = access.app_directory()
        app.mkdir(parents=True)
        for name in ('index.html','manifest.webmanifest','sw.js'):
            (app/name).touch()
        unit = manager.HOME/'.config/systemd/user'/access.UNIT
        unit.parent.mkdir(parents=True)
        unit.touch()
        access.save_connections({'https':{'enabled':False,'name':'Saved PC name'}})
        pem = manager.HOME/'issued.pem'
        pem.write_bytes(self.certificate.read_bytes()+self.key.read_bytes())
        pem.chmod(0o600)

        def call(method, path, body=None):
            headers = {'X-Bazzite-Token':server.secret,'Content-Type':'application/json'}
            with closing(HTTPConnection('127.0.0.1',server.server_port,timeout=3)) as connection:
                connection.request(method,path,json.dumps(body) if body else None,headers)
                reply = connection.getresponse()
                return reply.status,json.load(reply)

        with closing(self.acme.socket.socket()) as probe:
            probe.bind(('127.0.0.1',0))
            test_port = probe.getsockname()[1]
        with patch.object(manager,'_REMOTE_SETUP',{}), patch.object(access,'DEFAULT_PORT',test_port), \
             patch.object(access,'private_ipv4',return_value=True), \
             patch.object(self.acme,'status',return_value={'available':True}), \
             patch.object(self.acme,'resolve_address',return_value='127.0.0.1'), \
             patch.object(self.acme,'provision',return_value=pem) as issue, \
             patch.object(manager,'script_check',return_value={'code':0,'output':'disabled'}) as systemd, \
             patch.object(manager,'verify_remote_https') as verify:
            status, state = call('POST','/api/lan/remote',{'operation':'provision','provider':'duckdns',
                'hostname':'example','suffix':'duckdns.org','token':'fixture-api-token-123','confirmed':True})
            self.assertEqual(status,200,state)
            for _ in range(50):
                status, state = call('GET','/api/lan/remote/setup')
                if not state['running']:
                    break
                time.sleep(.02)
            self.assertEqual((status,state['running'],state['success']),(200,False,True),state)
            config = access.connection('https')
            self.assertEqual(config['endpoint'],f'https://example.duckdns.org:{test_port}')
            self.assertEqual(config['name'],'Saved PC name')
            self.assertEqual(config['certificate'],str(pem))
            self.assertEqual(config['key'],str(pem))
            self.assertEqual(config['acmeProvider'],'duckdns')
            self.assertNotIn('mac',config)
            self.assertEqual(issue.call_args.args,('duckdns','example.duckdns.org','fixture-api-token-123'))
            self.assertTrue(callable(issue.call_args.kwargs['progress']))
            systemd.assert_any_call(['systemctl','--user','enable','--now',access.UNIT],12)
            verify.assert_called_once_with(config)

    def test_manager_opens_only_the_official_agreement(self):
        manager = self.manager
        server = self.start_manager()

        def send(token):
            connection = HTTPConnection('127.0.0.1',server.server_port,timeout=3)
            try:
                body = json.dumps({'url':'https://example.test/ignored'})
                connection.request('POST','/api/lan/remote/agreement',body,
                    {'X-Bazzite-Token':token,'Content-Type':'application/json'})
                reply = connection.getresponse()
                reply.read()
                return reply.status
            finally:
                connection.close()

        with patch.object(manager.webbrowser,'open',return_value=True) as launch:
            self.assertEqual(send('wrong'),403)
            launch.assert_not_called()
            self.assertEqual(send(server.secret),200)
            launch.assert_called_once_with('https://letsencrypt.org/repository/#let-s-encrypt-subscriber-agreement',new=2)

    def test_certificate_support_distinguishes_staged_and_active_packages(self):
        acme = self.acme
        booted = {'booted':True,'requested-packages':[]}
        staged = {'booted':False,'staged':True,'requested-packages':['lego']}
        executables = {'rpm-ostree':'/usr/bin/rpm-ostree'}

        def commands(deployments):
            output = json.dumps({'deployments':deployments})
            return subprocess.CompletedProcess(['rpm-ostree','status','--json'],0,stdout=output)

        with patch.object(acme.shutil,'which',side_effect=executables.get), \
             patch.object(acme.subprocess,'run',return_value=commands([booted,staged])) as run:
            missing = acme.status()
            self.assertEqual((missing['state'],missing['available']),('missing',False))
            run.return_value = commands([staged,booted])
            pending = acme.status()
            self.assertEqual((pending['state'],pending['available']),('restart',False))
            self.assertIn('Restart Bazzite',pending['message'])
            with patch.object(acme.access,'addon_installed',return_value=True), \
                 self.assertRaisesRegex(ValueError,'Restart Bazzite'):
                self.manager.start_remote_setup({'provider':'duckdns','hostname':'fixture.duckdns.org',
                                                 'token':'fixture-api-token-123','confirmed':True})

            executables['lego'] = '/usr/bin/lego'
            run.reset_mock()
            run.return_value = subprocess.CompletedProcess(['lego','--version'],0,stdout='lego version v5.5.1')
            active = acme.status()
            self.assertEqual((active['state'],active['available']),('ready',True))
            self.assertEqual(run.call_args.args[0],['/usr/bin/lego','--version'])
            self.assertEqual(run.call_count,1)

            run.side_effect = [subprocess.CompletedProcess([],0,stdout='lego version v4.35.2'),commands([booted])]
            unsupported = acme.status()
            self.assertEqual((unsupported['state'],unsupported['available']),('update',False))

    def test_automatic_certificate_is_verified_private_and_preserved_on_update(self):
        access, acme = self.access, self.acme
        host, token = 'pc.example.net','fixture-api-token-123'
        fixture_dir = Path.home()
        cert, key = fixture_dir/'tls-test.pem', fixture_dir/'tls-test.key'
        certificate_command = ['openssl','req','-x509','-newkey','rsa:2048','-nodes',
                               '-keyout',str(key),'-out',str(cert),'-days','1',
                               '-subj','/CN='+host,'-addext','subjectAltName=DNS:'+host]
        subprocess.run(certificate_command,check=True,capture_output=True)
        real_run = subprocess.run
        directory = acme.profile_dir('cloudflare',host)
        calls = []

        def fake_resolver(args, **opts):
            if args[0] != '/bin/mock-lego':
                return real_run(args,**opts)
            self.assertEqual(args[1],'--version')
            return subprocess.CompletedProcess(args,0,stdout='lego version v5.5.1 linux/amd64')

        def fake_issue(args, env, _directory, _progress):
            self.assertEqual(args[1],'run')
            self.assertIn(host,args)
            self.assertEqual(args[args.index('--http-timeout')+1],str(acme.HTTP_TIMEOUT))
            secret = Path(env['CF_DNS_API_TOKEN_FILE'])
            calls.append(secret)
            self.assertNotIn(token,' '.join(args))
            self.assertNotIn(token,env.values())
            self.assertEqual(secret.read_text(),token)
            self.assertEqual(secret.stat().st_mode & 0o777,0o600)
            files = directory/'lego/certificates'
            files.mkdir(exist_ok=True)
            (files/(host+'.crt')).write_bytes(cert.read_bytes())
            (files/(host+'.key')).write_bytes(key.read_bytes())
            (files/(host+'.json')).write_text('{}')

        with patch.dict(os.environ,{'SSL_CERT_FILE':str(cert),'CF_DNS_API_TOKEN':'ignore-other-token'}), \
             patch.object(acme.shutil,'which',return_value='/bin/mock-lego'), \
             patch.object(subprocess,'run',side_effect=fake_resolver), \
             patch.object(acme,'_run_lego',side_effect=fake_issue):
            pem = acme.provision('cloudflare',host,token)
        self.assertEqual(len(calls),1)
        self.assertFalse(calls[0].exists())
        self.assertEqual(pem.stat().st_mode & 0o777,0o600)
        self.assertEqual(pem.read_bytes(),cert.read_bytes()+key.read_bytes())
        self.assertEqual((directory/'dns-token').read_text(),token)
        self.assertEqual((directory/'dns-token').stat().st_mode & 0o777,0o600)

        managed = {**self.config,'endpoint':f'https://{host}:8766',
                   'acmeProvider':'cloudflare','certificate':str(pem),'key':str(pem)}
        access.save_connections({'https':managed})
        old_pem = pem.read_bytes()
        subprocess.run(certificate_command,check=True,capture_output=True)
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(cert)}), \
             patch.object(acme.shutil,'which',return_value='/bin/mock-lego'), \
             patch.object(subprocess,'run',side_effect=fake_resolver), \
             patch.object(acme,'_run_lego',side_effect=fake_issue):
            self.assertTrue(acme.renew(managed))
        self.assertEqual(calls[-1],directory/'dns-token')
        self.assertNotEqual(pem.read_bytes(),old_pem)
        self.assertEqual(pem.read_bytes(),cert.read_bytes()+key.read_bytes())

        bundled = self.payload/'BCM-Remote'
        with patch.object(access,'import_addon_tls') as manual:
            self.assertTrue(access.install_addon(bundled))
        manual.assert_not_called()
        self.assertEqual(access.connection('https'),managed)

    def test_acme_progress_and_provider_error_never_expose_credential(self):
        acme = self.acme
        token = 'fixture-token-kept-out-of-status'
        output = ("dns01: preparing to solve the challenge.\n"
                  "dns01: cleaning DNS-01 challenge.\n"
                  "DuckDNS returned result (KO) at https://www.duckdns.org/update?token=" + token)
        messages = []
        args = [sys.executable,'-c','import sys; sys.stderr.write(sys.argv[1]); sys.exit(1)',output]
        with self.assertRaisesRegex(acme.SetupError,'token belongs to this DuckDNS subdomain') as error:
            acme._run_lego(args,dict(os.environ),Path.home(),messages.append)
        self.assertEqual(messages,[acme.CONTACTING,acme.PUBLISHING])
        self.assertNotIn(token,str(error.exception))

    def test_acme_timeout_reports_the_dns_stage_and_releases_the_process(self):
        acme = self.acme
        directory = Path.home()/'acme'
        directory.mkdir()
        script = ("import subprocess, sys, time; "
                  "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                  "open('pid','w').write(str(child.pid)); "
                  "print('dns01: waiting for record propagation',flush=True); time.sleep(30)")
        with patch.object(acme,'REQUEST_TIMEOUT',.5), self.assertRaisesRegex(acme.SetupError,'did not propagate'):
            acme._run_lego([sys.executable,'-c',script],dict(os.environ),directory,None)
        self.assertGreater(self.access.read(directory/'interrupted.json',{})['until'],time.time())
        pid = (directory/'pid').read_text()
        status = Path('/proc')/pid/'status'
        for _ in range(50):
            try:
                if '\nState:\tZ' in status.read_text():
                    break
            except FileNotFoundError:
                break
            time.sleep(.02)
        else:
            self.fail('Certificate request left its child running')

    def test_acme_phase_timeout_and_retry_after(self):
        acme = self.acme
        directory = Path.home()/'acme'
        directory.mkdir()
        command = [sys.executable,'-c',
                   "import time; print('dns01: preparing to solve the challenge.',flush=True); time.sleep(30)"]
        with patch.dict(acme.PHASE_TIMEOUTS,{acme.PUBLISHING:.2}), \
                self.assertRaisesRegex(acme.SetupError,'DNS provider did not respond'):
            acme._run_lego(command,dict(os.environ),directory,None)
        with patch.object(acme,'_lego_supported',return_value=True), patch.object(acme,'_run_lego') as run:
            with self.assertRaisesRegex(acme.SetupError,'interrupted certificate order'):
                acme._lego_certificate('lego','duckdns','test.duckdns.org',directory,directory/'token')
            run.assert_not_called()
        command[-1] = "import sys; print('rateLimited\\nRetry-After: 500'); sys.exit(1)"
        with self.assertRaisesRegex(acme.SetupError,'request limit'):
            acme._run_lego(command,dict(os.environ),directory,None)
        self.assertGreater(self.access.read(directory/'retry-after.json',{})['until'],time.time()+495)
        command[-1] = "import sys; print('urn:ietf:params:acme:error:unauthorized'); sys.exit(1)"
        with self.assertRaisesRegex(acme.SetupError,'could not verify the DNS'):
            acme._run_lego(command,dict(os.environ),directory,None)


    def test_full_uninstall_removes_bundled_app_tls_copies_and_pairing_state(self):
        reset = importlib.import_module('reset_tool')
        home = Path.home()
        user_config = home/'.config/bazzite-companion-manager'
        data_dir = self.access.app_directory()
        permanent = home/'.local/opt/bazzite-companion-manager/Bazzite-Companion-Manager.pyz'
        unit = home/'.config/systemd/user/bcm-remote.service'
        for path in (data_dir/'index.html',user_config/'remote-devices.json',
                     user_config/'remote-acme/cloudflare/pc.example.net/dns-token',
                     user_config/'lan-http-component',
                     user_config/'remote-tls/imported/privkey.pem',user_config/'remote-last-backup.json',
                     home/'.cache/bazzite-companion-manager/payload/web',unit,permanent):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
        unit.write_text('[Unit]\nDescription=Bazzite Companion Manager - BCM Remote\n')
        with ZipFile(permanent, 'w') as archive:
            archive.writestr('release.json',json.dumps({'app_id':reset.APP_ID}))
        original = home/'untouched-original-key.pem'
        original.touch()
        reset.host_dependencies.write(home,{'packages':['lego']})
        with patch.object(reset,'admin_removals',return_value=[]), \
             patch.object(reset,'execute',return_value=True) as command, \
             patch.object(reset.wake_on_controller,'cleanup'), \
             patch.object(reset.host_dependencies,'remove') as external:
            with patch.object(reset,'remaining_managed_units',return_value=[]):
                self.assertEqual(reset.apply('complete',home,'example'),0)
                self.assertEqual(reset.apply('complete',home,'example'),0)
        external.assert_not_called()
        command.assert_any_call('systemctl','--user','disable','--now',unit.name)
        for path in (data_dir,user_config,permanent,unit,home/'.cache/bazzite-companion-manager'):
            self.assertFalse(path.exists(),path)
        self.assertTrue(original.is_file())
        self.assertTrue(reset.host_dependencies.ledger_path(home).exists())

    def test_standard_uninstall_keeps_user_configuration_and_certificate(self):
        reset = importlib.import_module('reset_tool')
        home = Path.home()
        config = home/'.config/bazzite-companion-manager'
        data = home/'.local/share/bazzite-companion-manager'
        saved = (config/'remote-acme/certificate.pem',data/'actions/imported.sh')
        runtime = data/'remote-app/index.html'
        for path in (*saved,runtime):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('fixture')
        with patch.object(reset,'admin_removals',return_value=[]), \
             patch.object(reset,'execute',return_value=True), \
             patch.object(reset.wake_on_controller,'cleanup'):
            self.assertEqual(reset.apply('uninstall',home,'example'),0)
            self.assertEqual(reset.apply('uninstall',home,'example'),0)
        self.assertTrue(all(path.is_file() for path in saved))
        self.assertFalse(runtime.exists())

    def test_rate_limit_retry_after_and_certificate_reuse(self):
        acme = self.acme
        now = 1760000000
        self.assertEqual(acme._retry_after(['rateLimited','Retry-After: 500'],now),now+500)
        self.assertGreater(acme._retry_after(['rateLimited, retry after 2030-01-02 12:00:00 UTC.'],now),now)
        with patch.object(acme,'_valid_certificate',return_value=True), \
             patch.object(acme,'_lego_certificate') as issue:
            self.assertEqual(acme.provision('cloudflare','pc.example.net','fixture-token'),
                             acme.profile_dir('cloudflare','pc.example.net')/'server.pem')
            issue.assert_not_called()

    def test_dns_cleanup_restores_only_an_unchanged_owned_record(self):
        dns = self.acme.remote_dns
        prior = {'id':'fixture','address':'192.168.10.1','proxied':True}
        current = {'id':'fixture','address':'192.168.10.2','proxied':False}
        with patch.object(dns,'_json'), patch('builtins.print'):
            writes, deletes = [], []
            def write(value,existing):
                writes.append((value,existing))
                return {**value,'id':'fixture'}
            record = dns._reconcile_record(prior,current['address'],None,write=write,delete=deletes.append)
            self.assertEqual(record,{'previous':prior,'applied':current})
            dns._reconcile_record({**current,'address':'192.168.10.3'},None,record,write=write,delete=deletes.append)
            self.assertEqual(len(writes),1)
            dns._reconcile_record(current,None,record,write=write,delete=deletes.append)
            self.assertEqual(writes[-1],(prior,current))
            dns._reconcile_record(current,None,{'previous':None,'applied':current},write=write,delete=deletes.append)
            self.assertEqual(deletes,[current])

    def test_staged_uninstaller_contains_the_streaming_import_chain(self):
        with tempfile.TemporaryDirectory() as work:
            staged = Path(work)
            self.manager.stage_cleanup_modules(staged)
            script = (
                'import sys; sys.path.insert(0,sys.argv[1]); '
                'import remote_desktop, remote_tailscale; '
                'assert remote_desktop.remote_layout.discovery.__file__.startswith(sys.argv[1])'
            )
            result = subprocess.run([sys.executable,'-I','-c',script,str(staged)],
                                    text=True,capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_external_failure_leaves_retry_ledger_but_removes_app_data(self):
        reset = importlib.import_module('reset_tool')
        home = Path.home()
        data = home/'.local/share/bazzite-companion-manager'
        data.mkdir(parents=True,exist_ok=True)
        reset.host_dependencies.write(home,{'packages':['lego']})
        with (patch.object(reset,'admin_removals',return_value=[]),
              patch.object(reset,'execute',return_value=True),
              patch.object(reset.wake_on_controller,'cleanup'),
              patch.object(reset.host_dependencies,'remove',side_effect=ValueError('External removal failed')) as external):
            with patch.object(reset,'remaining_managed_units',return_value=[]):
                self.assertEqual(reset.apply('complete',home,'example',dependencies={}),1)
        external.assert_called_once()
        self.assertFalse(data.exists())
        self.assertTrue(reset.host_dependencies.ledger_path(home).is_file())

    def test_clipboard_and_operational_scope_uses_fixed_interfaces(self):
        port = self.start_https()
        for name in ('clipboard-ssh','clipboard_bridge.py','power-ssh'):
            (self.manager.BIN/name).touch()
        auth, _ = self.pair(port,clipboard=True,control=True)
        with patch.object(self.backend,'clipboard',return_value={'text':'Über\nhttps://example.test'}) as bridge:
            reply = self.send(port,'clipboard',{'operation':'read'},auth=auth)
            self.assertEqual(reply[:2],(200,{'text':'Über\nhttps://example.test'}))
            bridge.assert_called_once_with({'operation':'read'})
        action = {'id':'power-fixture','component':'power','runnable':True,'custom':False,'confirm':'EXECUTE'}
        with patch.object(self.sync,'catalog',return_value={'groups':[{'entries':[action]}]}), \
             patch.object(self.manager,'run_test_action',return_value={'message':'simulated'}) as runner:
            self.assertEqual(self.send(port,'action',{'action':action['id']},auth=auth)[0],422)
            self.assertEqual(self.send(port,'action',{'action':'unknown'},auth=auth)[0],403)
            runner.assert_not_called()
            self.assertEqual(self.send(port,'action',{'action':action['id'],'confirmation':'EXECUTE'},auth=auth)[0],200)
            runner.assert_called_once()


if __name__ == '__main__':
    unittest.main()
