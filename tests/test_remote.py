"""Remote config transactions and authenticated HTTPS, with isolated state."""
from collections import deque
from base64 import urlsafe_b64decode
from contextlib import ExitStack, closing
from copy import deepcopy
from http.client import HTTPConnection, HTTPResponse
from io import BytesIO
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
from unittest.mock import patch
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
        sys.path.insert(0, str(payload))
        cls.addClassCleanup(sys.path.remove, str(payload))
        cls.backend = importlib.import_module('remote_server')
        cls.manager = cls.backend.bsm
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
        cfg = home / 'settings'
        cfg.mkdir()
        bin_dir = home / 'bin'
        bin_dir.mkdir()
        bsm, access, sync = self.manager, self.access, self.sync
        for obj, values in (
            (bsm, {'HOME': home, 'CONF': cfg, 'UNIVERSAL_CONF': cfg/'controllers', 'BIN': bin_dir,
                   'CUSTOM_BIN': home/'actions', 'PREFERRED_CONTROLLER_FILE': cfg/'preferences.json'}),
            (bsm.ALIASES, {'CONF': cfg, 'BIN': bin_dir, 'MANIFEST': cfg/'ssh-aliases.json',
                           'PREFERENCES': cfg/'action-aliases.json', 'DISPATCHER': bin_dir/'bsm-action'}),
            (access, {'ROOT': cfg, 'SETTINGS': cfg/'remote-settings.json', 'DEVICES': cfg/'remote-devices.json',
                      'INVITE': cfg/'remote-invite.json'}),
            (sync, {'JOURNAL': cfg/'remote-transaction.json', 'BACKUP': cfg/'remote-last-backup.json',
                    'PREFERENCE': cfg/'remote-controller-preference.json', 'RECEIPTS': cfg/'remote-receipts.json'}),
        ):
            for key, value in values.items():
                stack.enter_context(patch.object(obj, key, value))
        self.runtime = stack.enter_context(patch.object(bsm.release_manager, 'runtime_dir', return_value=home))
        self.status = stack.enter_context(patch.object(bsm, '_fresh_status', return_value='inactive'))
        self.detector = stack.enter_context(patch.object(bsm, 'detect_displays', return_value={'displays': []}))
        self.config = {'enabled': True, 'endpoint':'https://pc.example.test:8766',
                       'app':'https://app.example.test/', 'origin':'https://app.example.test',
                       'bind':'127.0.0.1', 'certificate':str(self.certificate), 'key':str(self.key),
                       'name':'Test PC'}
        access.write(access.SETTINGS, self.config)

    def start_https(self):
        # Exercise TLS and HTTP parsing without opening a listening socket.
        self.server = SimpleNamespace(config=self.config, attempts={'pair':deque(),'auth':deque()},
                                      session_lock=threading.RLock(), action_gate=threading.BoundedSemaphore(1))
        self.server.rate = lambda *args: self.backend.RemoteServer.rate(self.server, *args)
        return 8766

    def send(self, port, route, body=None, *, auth='', origin='https://app.example.test', **headers):
        values = {'Host': f'pc.example.test:{port}', 'X-BSM-Remote':'1'}
        if origin is not None:
            values['Origin'] = origin
        if auth:
            values['Authorization'] = auth
        payload = json.dumps(body).encode() if body is not None else b''
        if payload:
            values.update({'Content-Type':'application/json','Content-Length':len(payload)})
        values.update(headers)
        method = values.pop('method', 'GET' if body is None else 'POST')
        raw = f'{method} /remote/v1/{route} HTTP/1.1\r\n'
        raw += ''.join(f'{key}: {value}\r\n' for key, value in values.items()) + '\r\n'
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
        client.write(raw.encode() + payload)
        server_in.write(client_out.read())

        def received(peer):
            response = bytearray()
            while True:
                try:
                    response.extend(peer.read())
                except ssl.SSLWantReadError:
                    return bytes(response)

        class Streams(self.backend.RemoteHandler):
            def setup(handler):
                handler.rfile = BytesIO(received(server))
                handler.wfile = BytesIO()
            def finish(handler):
                server.write(handler.wfile.getvalue())
        Streams(None, ('127.0.0.1',12345), self.server)
        client_in.write(server_out.read())
        response = HTTPResponse(SimpleNamespace(makefile=lambda *_: BytesIO(received(client))))
        response.begin()
        raw = response.read()
        return response.status, json.loads(raw) if raw else {}, dict(response.getheaders())

    def pair(self, port, **scopes):
        code = self.access.invite(scopes)
        response, device, _ = self.send(port,'pair',{'code':code['code'],'deviceName':'Test Phone'})
        self.assertEqual(response, 200, device)
        return 'Bearer ' + device['device'] + '.' + device['token'], code

    def test_https_origin_auth_replay_revocation_and_cache_headers(self):
        port = self.start_https()
        auth, code = self.pair(port)
        self.assertEqual(self.send(port,'pair',{'code':code['code'],'deviceName':'Repeat'})[0],403)
        if self.access.qr_library():
            self.assertGreater(len(code['qr']), 20)
        self.assertEqual(self.send(port,'status',auth=auth,origin='https://other.example.test')[0],403)
        self.assertEqual(self.send(port,'status',auth=auth,Host='other.example.test')[0],403)
        self.assertEqual(self.send(port,'status',auth=auth,**{'X-BSM-Remote':'0'})[0],403)
        self.assertEqual(self.send(port,'status')[0],401)
        self.assertEqual(self.send(port,'clipboard',{'operation':'read'},auth=auth)[0],403)
        self.assertEqual(self.send(port,'status',method='OPTIONS',**{'Access-Control-Request-Method':'GET',
                         'Access-Control-Request-Headers':'authorization, x-bsm-remote'})[0],204)
        result, status, headers = self.send(port,'status',auth=auth)
        self.assertEqual((result,status['protocol']), (200,1))
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertEqual(headers['Access-Control-Allow-Origin'],'https://app.example.test')
        device_id, token = auth.removeprefix('Bearer ').split('.')
        self.assertNotIn(token,self.access.DEVICES.read_text())
        self.access.revoke(device_id)
        self.assertEqual(self.send(port,'status',auth=auth)[0],401)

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
            with self.assertRaises(PermissionError):
                self.access.redeem(expired['code'], 'Test phone')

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

    def test_overview_reports_bsm_remote_for_http_and_https(self):
        with (patch.object(self.access,'addon_installed',return_value=True),
              patch.object(self.manager,'status',return_value='active'),
              patch.object(self.manager,'listener_is_open',side_effect=lambda host, port: port == 8766)):
            self.access.write(self.access.SETTINGS,{**self.config,'transport':'https'})
            self.assertEqual(self.manager.interface_states(), {'bsm-remote':'Running'})
            http_cfg = {'enabled':True,'transport':'http','endpoint':'http://192.168.10.15:8766',
                        'app':'http://192.168.10.15:8766/','origin':'http://192.168.10.15:8766',
                        'bind':'192.168.10.15','name':'Test PC','certificate':'','key':'',
                        'staticDirectory':str(self.access.app_directory())}
            self.access.write(self.access.SETTINGS,http_cfg)
            self.assertEqual(self.manager.interface_states(), {'bsm-remote':'Running'})
            self.access.write(self.access.SETTINGS,{**http_cfg,'enabled':False})
            self.assertEqual(self.manager.interface_states(), {'bsm-remote':'Disabled'})

    def test_instant_lan_http_serves_app_and_enforces_private_lan_and_token_auth(self):
        app = self.access.app_directory()
        app.mkdir(parents=True, exist_ok=True)
        (app / 'index.html').write_text('<!doctype html><title>BSM Remote</title>', encoding='utf-8')
        (app / 'sw.js').write_text('// worker', encoding='utf-8')

        for bad in ('http://pc.example.test:8766', 'http://8.8.8.8:8766', 'http://192.168.1.50:80',
                    'https://192.168.1.50:8766', 'http://192.168.1.50:8766/extra'):
            with self.assertRaises(ValueError):
                self.access.http_url(bad, origin=True)
        self.assertEqual(self.access.http_url('http://192.168.1.50:8766', origin=True), 'http://192.168.1.50:8766')

        with patch.object(self.access.socket, 'socket'):
            cfg = self.access.configure({
                'transport':'http','bind':'192.168.1.50','name':'Living Room PC',
                'staticDirectory':str(app),
            })
        self.assertEqual(cfg['transport'], 'http')
        self.assertEqual(cfg['endpoint'], 'http://192.168.1.50:8766')
        self.assertEqual(cfg['app'], 'http://192.168.1.50:8766/')
        self.assertEqual(cfg['certificate'], '')
        self.assertEqual(cfg['key'], '')

        # Exercise a live HTTP RemoteServer bound to loopback.
        probe_cfg = {'enabled':True,'transport':'http','endpoint':'http://127.0.0.1:0',
                     'app':'http://127.0.0.1:0/','origin':'http://127.0.0.1:0',
                     'bind':'127.0.0.1','name':'Loopback PC','certificate':'','key':'',
                     'staticDirectory':str(app)}
        listener = self.backend.RemoteServer(probe_cfg)
        port = listener.server_port
        host = f'127.0.0.1:{port}'
        origin = 'http://' + host
        live_cfg = {**probe_cfg, 'endpoint':origin, 'app':origin + '/', 'origin':origin}
        listener.config = live_cfg
        self.access.write(self.access.SETTINGS, live_cfg)
        worker = threading.Thread(target=listener.serve_forever, kwargs={'poll_interval':.05}, daemon=True)
        worker.start()
        self.addCleanup(listener.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(listener.shutdown)

        def call(method, path, body=None, *, headers=None):
            req_headers = {'Host':host, 'Origin':origin, 'X-BSM-Remote':'1'}
            payload = json.dumps(body).encode() if body is not None else None
            if payload is not None:
                req_headers['Content-Type'] = 'application/json'
            if headers:
                for key, value in headers.items():
                    if value is None:
                        req_headers.pop(key, None)
                    else:
                        req_headers[key] = value
            conn = HTTPConnection(host, timeout=3)
            try:
                conn.request(method, path, payload, req_headers)
                response = conn.getresponse()
                return response.status, response.read(), dict(response.getheaders())
            finally:
                conn.close()

        code, body, hdrs = call('GET', '/', headers={'Origin':None, 'X-BSM-Remote':None})
        self.assertEqual(code, 200)
        self.assertIn(b'BSM Remote', body)
        self.assertEqual(hdrs['X-Frame-Options'], 'DENY')
        self.assertEqual(hdrs['Cache-Control'], 'no-store')
        self.assertEqual(call('GET', '/remote/v1/status')[0], 401)
        self.assertEqual(call('GET', '/remote/v1/status', headers={'Host':'elsewhere.example.test'})[0], 403)
        self.assertEqual(call('GET', '/remote/v1/status', headers={'Origin':'http://elsewhere.example.test'})[0], 403)
        self.assertEqual(call('GET', '/remote/v1/status', headers={'X-BSM-Remote':'0'})[0], 403)

        invite = self.access.invite({'control':True})
        self.assertTrue(invite['link'].startswith(origin + '/#pair='))
        code, raw, _ = call('POST', '/remote/v1/pair', {'code':invite['code'], 'deviceName':'Phone HTTP'})
        self.assertEqual(code, 200, raw)
        paired = json.loads(raw)
        auth = 'Bearer ' + paired['device'] + '.' + paired['token']

        code, raw, _ = call('GET', '/remote/v1/status', headers={'Authorization':auth})
        self.assertEqual(code, 200, raw)
        status = json.loads(raw)
        self.assertEqual((status['protocol'], status['transport']), (1, 'http'))
        self.assertEqual(call('GET', '/remote/v1/snapshot', headers={'Authorization':auth})[0], 200)

        # Verify non-private HTTP client IPv4 is rejected even with valid Host/Origin/token.
        handler_stub = SimpleNamespace(
            server=SimpleNamespace(config={**live_cfg, 'bind':'192.168.1.50'}),
            client_address=('8.8.8.8', 54321),
            connection=None,
        )
        self.assertFalse(self.backend.RemoteHandler.client_allowed(handler_stub))
        handler_stub.client_address = ('192.168.1.99', 54321)
        self.assertTrue(self.backend.RemoteHandler.client_allowed(handler_stub))

        self.access.revoke(paired['device'])
        self.assertEqual(call('GET', '/remote/v1/status', headers={'Authorization':auth})[0], 401)

    def test_clipboard_reads_and_sends_through_active_session(self):
        manager = self.manager
        bin_dir = manager.HOME/'.local/share/bazzite-shortcuts-manager/bin'
        bin_dir.mkdir(parents=True)
        toolkit = manager.BASE/'Bazzite-Toolkit/bin'
        command = bin_dir/'clipboard-ssh'
        command.write_bytes((toolkit/'clipboard-ssh').read_bytes())
        command.chmod(0o700)
        clipboard = manager.HOME/'selection'
        injected = manager.HOME/'injected'
        env = dict(os.environ, HOME=str(manager.HOME), PATH=f"{bin_dir}:{os.environ['PATH']}",
                   BSM_FIXTURE_MODE='plasma', BSM_FIXTURE_SELECTION=str(clipboard), BSM_FIXTURE_INPUT=str(injected))
        bridge = bin_dir/'clipboard_bridge.py'
        bridge.write_text(
            "import os, runpy\n"
            f"main = runpy.run_path({str(toolkit/'clipboard_bridge.py')!r})['main']\n"
            "main.__globals__.update(mode=lambda: os.environ['BSM_FIXTURE_MODE'], "
            "session_environment=lambda: dict(os.environ), plasma_wayland=lambda env=None: 'fixture')\n"
            "main()\n")
        for binary, code in {
            'wl-copy':'cat > "$BSM_FIXTURE_SELECTION"',
            'wl-paste':'cat "$BSM_FIXTURE_SELECTION"',
            'ydotool':'''
                test "${BSM_FIXTURE_FAIL:-0}" != 1 || exit 1
                if test "$1" = type; then
                    test "$2:$3" = --file:-
                    cat > "$BSM_FIXTURE_INPUT"
                else
                    test "$*" = "key 29:1 47:1 47:0 29:0"
                    cat "$BSM_FIXTURE_SELECTION" > "$BSM_FIXTURE_INPUT"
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
                env['BSM_FIXTURE_MODE'] = mode
                real_run([str(command)], input=value.encode(), env=env, check=True, capture_output=True)
                self.assertEqual(injected.read_bytes(), value.encode())
                injected.unlink()
                status, result, _ = self.send(port,'clipboard',{'operation':'insert','text':value},auth=auth)
                self.assertEqual((status,result['message']), (200,'Text sent to the focused field.'))
                self.assertEqual(forwarded[-1],value.encode())
                self.assertEqual(injected.read_bytes(),value.encode())
            self.assertEqual(self.send(port,'clipboard',{'operation':'insert','text':''},auth=auth)[0],422)
            env.update(BSM_FIXTURE_MODE='plasma', BSM_FIXTURE_FAIL='1')
            injected.unlink()
            status, result, _ = self.send(port,'clipboard',{'operation':'insert','text':'fixture'},auth=auth)
            self.assertEqual(status,422)
            self.assertIn('did not confirm text insertion',result['error'])
            self.assertFalse(injected.exists())

    def test_live_and_saved_audio_output_selection(self):
        bsm = self.manager
        target = {'sink_name':'fixture_sink','label':'Fixture output'}
        item = {'id':'fixture_sink','label':'Fixture output','available':True,'target':target}
        port = self.start_https()
        auth, _ = self.pair(port, control=True)
        edit_only, _ = self.pair(port)
        with patch.object(bsm.DISPLAY_AUDIO,'inventory',return_value={'outputs':[item]}), \
             patch.object(bsm.DISPLAY_AUDIO,'_activate_candidate',return_value={'message':'Switched'}) as activate:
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
        with patch.object(bsm,'script_check',return_value={'code':0,'output':'fixture'}) as run:
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':profile},auth=auth)[0],422)
            (bsm.BIN/'display-profiles').touch()
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':{}},auth=auth)[0],422)
            run.assert_not_called()
            self.assertEqual(self.send(port,'apply-display',{'name':label,'confirmed':True,'profile':profile},auth=auth)[0],200)
            run.assert_called_once_with([str(bsm.BIN/'display-profiles'),'apply',label],20)

    def test_direct_display_switch_is_scoped_verified_and_restores_on_error(self):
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
            (self.manager.BIN/'display-ssh').touch()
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
        self.access.write(self.access.SETTINGS,self.config)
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
        access.write(access.SETTINGS, saved | {'mac':'AA:BB:CC:DD:EE:FF'})
        with patch.object(access, 'setup_defaults') as detect:
            response = access.public_settings(lan_ip='192.168.10.15')
        detect.assert_not_called()
        self.assertEqual(response['config'], saved)
        bundled = Path(access.__file__).parent/'BSM-Remote'
        with patch.object(access,'import_addon_tls',return_value={}):
            access.install_addon(bundled)
        self.assertEqual(access.read(access.SETTINGS,{}),saved)

    def test_desktop_setup_guide_is_in_the_packaged_docs(self):
        guide = self.manager.open_document('remote')['text']
        self.assertIn('Prepare the PC', guide)
        self.assertIn('Install on the phone', guide)
        self.assertIn('getent ahostsv4', guide)
        self.assertIn('Send Phone Clipboard', guide)
        bundle = Path(self.access.__file__).parent/'BSM-Remote'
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
        bundled = Path(access.__file__).parent / 'BSM-Remote'
        core = runpy.run_path(str(self.manager.CORE_INSTALLER))
        self.assertEqual(self.manager.plan_install(['bsm-remote'],'none'), (['bsm-remote'],'none'))
        self.assertEqual(core['expand']({'bsm-remote'}), ['bsm-remote'])
        with patch.object(access, 'LETS_ENCRYPT_LIVE', live):
            self.assertTrue(access.install_addon(bundled))
        self.assertTrue(access.addon_installed())
        self.assertEqual((access.app_directory()/'sw.js').read_bytes(), (bundled/'sw.js').read_bytes())
        copied_key = access.ROOT/'remote-tls/imported/privkey.pem'
        self.assertEqual(copied_key.read_bytes(), original_key.read_bytes())
        self.assertEqual(copied_key.stat().st_mode & 0o777, 0o600)
        self.assertTrue(original_chain.is_file() and original_key.is_file())
        self.assertFalse(access.SETTINGS.exists())

    def test_bsm_remote_service_install_legacy_migration_and_manager_http_enable(self):
        manager, access = self.manager, self.access
        core = runpy.run_path(str(manager.CORE_INSTALLER))
        setup = core['setup_lan_service']
        home, command = Path.home(), ['systemctl','--user']
        app = home/'installed-payload'
        backend = app/'backend'
        backend.mkdir(parents=True)
        (backend/'lan_server.py').touch()
        access.SETTINGS.unlink()
        marker = manager.release_manager.lan_http_marker(home)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text('installed\n', encoding='ascii')

        # Pre-unification LAN Web installs migrate cleanly to BSM Remote on upgrade.
        unit = home/'.config/systemd/user'/access.UNIT
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text('Description=Bazzite Shortcuts Manager - LAN editor\n', encoding='utf-8')
        updater = importlib.import_module('update_install')
        with patch.object(updater, 'HOME', home), patch.object(updater, 'CONF', home/'.config/bazzite-shortcuts-manager'), \
             patch.object(updater, 'APP', home/'.local/share/bazzite-shortcuts-manager'):
            self.assertIn('bsm-remote', updater.installed_components())

        with patch.dict(setup.__globals__, {'APP':app,'HOME':home,'run':lambda *_: None}), \
             patch.object(subprocess,'run',return_value=subprocess.CompletedProcess(command,1)):
            setup()
            self.assertTrue(unit.is_file())
            self.assertIn('Bazzite Shortcuts Manager - BSM Remote', unit.read_text(encoding='utf-8'))
            self.assertFalse(marker.exists())

        # Manager API enables Instant LAN (HTTP) in one click without any TLS certificate.
        bundle = access.app_directory()
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle/'index.html').touch()
        (bundle/'sw.js').touch()
        server = self.start_manager()

        def call(method, path, body=None):
            headers = {'X-Bazzite-Token':server.secret,'Content-Type':'application/json'}
            with closing(HTTPConnection('127.0.0.1',server.server_port,timeout=3)) as connection:
                connection.request(method,path,json.dumps(body) if body else None,headers)
                reply = connection.getresponse()
                return reply.status,json.load(reply)

        with closing(self.acme.socket.socket()) as probe:
            probe.bind(('127.0.0.1', 0))
            test_port = probe.getsockname()[1]
        with patch.object(access, 'DEFAULT_PORT', test_port), \
             patch.object(manager, '_detect_lan_ip', return_value='127.0.0.1'), \
             patch.object(access, 'private_ipv4', return_value=True), \
             patch.object(manager, 'script_check', return_value={'code':0,'output':'disabled'}) as systemd:
            code, info = call('GET', '/api/lan/remote')
            self.assertEqual(code, 200)
            self.assertEqual(info['lanIp'], '127.0.0.1')
            self.assertEqual(info['httpApp'], f'http://127.0.0.1:{test_port}/')

            code, result = call('POST', '/api/lan/remote', {'operation':'enable-http','name':'Desk PC'})
            self.assertEqual(code, 200, result)
            self.assertEqual(result['config']['transport'], 'http')
            self.assertEqual(result['config']['endpoint'], f'http://127.0.0.1:{test_port}')
            self.assertEqual(result['config']['name'], 'Desk PC')
            self.assertTrue(result['config']['enabled'])
            systemd.assert_any_call(['systemctl','--user','enable','--now',access.UNIT],12)

    def test_detect_lan_ip_ignores_vpn_point_to_point_tunnels(self):
        sample = json.dumps([
            {'ifname': 'proton0', 'flags': ['POINTOPOINT', 'NOARP', 'UP', 'LOWER_UP'],
             'operstate': 'UNKNOWN',
             'addr_info': [{'family': 'inet', 'local': '10.2.0.2', 'prefixlen': 32}]},
            {'ifname': 'docker0', 'flags': ['BROADCAST', 'MULTICAST', 'UP'],
             'operstate': 'UP',
             'addr_info': [{'family': 'inet', 'local': '172.17.0.1', 'prefixlen': 16}]},
            {'ifname': 'enp37s0', 'flags': ['BROADCAST', 'MULTICAST', 'UP', 'LOWER_UP'],
             'operstate': 'UP',
             'addr_info': [{'family': 'inet', 'local': '192.168.1.12', 'prefixlen': 24}]},
        ])
        with patch.object(self.manager.shutil, 'which', return_value='/usr/sbin/ip'), \
             patch.object(self.manager.subprocess, 'run',
                          return_value=subprocess.CompletedProcess([], 0, stdout=sample)):
            self.assertEqual(self.manager._detect_lan_ip(), '192.168.1.12')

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
        access.write(access.SETTINGS,{'enabled':False,'name':'Saved PC name'})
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
             patch.object(self.acme,'local_address',return_value='127.0.0.1'), \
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
            config = access.settings()
            self.assertEqual(config['endpoint'],f'https://example.duckdns.org:{test_port}')
            self.assertEqual(config['name'],'Saved PC name')
            self.assertEqual(config['certificate'],str(pem))
            self.assertEqual(config['key'],str(pem))
            self.assertEqual(config['acmeProvider'],'duckdns')
            self.assertNotIn('mac',config)
            issue.assert_called_once_with('duckdns','example.duckdns.org','fixture-api-token-123')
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
            if args[1] == '--version':
                return subprocess.CompletedProcess(args,0,stdout='lego version v5.5.1 linux/amd64')
            self.assertEqual(args[1],'run')
            self.assertIn(host,args)
            secret = Path(opts['env']['CF_DNS_API_TOKEN_FILE'])
            calls.append(secret)
            self.assertNotIn(token,' '.join(args))
            self.assertNotIn(token,opts['env'].values())
            self.assertEqual(secret.read_text(),token)
            self.assertEqual(secret.stat().st_mode & 0o777,0o600)
            self.assertEqual(opts['stderr'],subprocess.DEVNULL)
            files = directory/'lego/certificates'
            files.mkdir(exist_ok=True)
            (files/(host+'.crt')).write_bytes(cert.read_bytes())
            (files/(host+'.key')).write_bytes(key.read_bytes())
            return subprocess.CompletedProcess(args,0)

        with patch.dict(os.environ,{'SSL_CERT_FILE':str(cert),'CF_DNS_API_TOKEN':'ignore-other-token'}), \
             patch.object(acme.shutil,'which',return_value='/bin/mock-lego'), \
             patch.object(subprocess,'run',side_effect=fake_resolver):
            pem = acme.provision('cloudflare',host,token)
        self.assertEqual(len(calls),1)
        self.assertFalse(calls[0].exists())
        self.assertEqual(pem.stat().st_mode & 0o777,0o600)
        self.assertEqual(pem.read_bytes(),cert.read_bytes()+key.read_bytes())
        self.assertEqual((directory/'dns-token').read_text(),token)
        self.assertEqual((directory/'dns-token').stat().st_mode & 0o777,0o600)

        managed = {**self.config,'endpoint':f'https://{host}:8766',
                   'acmeProvider':'cloudflare','certificate':str(pem),'key':str(pem)}
        access.write(access.SETTINGS,managed)
        old_pem = pem.read_bytes()
        subprocess.run(certificate_command,check=True,capture_output=True)
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(cert)}), \
             patch.object(acme.shutil,'which',return_value='/bin/mock-lego'), \
             patch.object(subprocess,'run',side_effect=fake_resolver):
            self.assertTrue(acme.renew(managed))
        self.assertEqual(calls[-1],directory/'dns-token')
        self.assertNotEqual(pem.read_bytes(),old_pem)
        self.assertEqual(pem.read_bytes(),cert.read_bytes()+key.read_bytes())

        bundled = Path(access.__file__).parent/'BSM-Remote'
        with patch.object(access,'import_addon_tls') as manual:
            self.assertTrue(access.install_addon(bundled))
        manual.assert_not_called()
        self.assertEqual(access.settings(),managed)

    def test_full_uninstall_removes_bundled_app_tls_copies_and_pairing_state(self):
        reset = importlib.import_module('reset_tool')
        home = Path.home()
        user_config = home/'.config/bazzite-shortcuts-manager'
        data_dir = self.access.app_directory()
        permanent = home/'.local/opt/bazzite-shortcuts-manager/Bazzite-Shortcuts-Manager.pyz'
        unit = home/'.config/systemd/user/bazzite-shortcuts-lan.service'
        for path in (data_dir/'index.html',user_config/'remote-devices.json',
                     user_config/'remote-acme/cloudflare/pc.example.net/dns-token',
                     user_config/'lan-http-component',
                     user_config/'remote-tls/imported/privkey.pem',user_config/'remote-last-backup.json',
                     home/'.cache/bazzite-shortcuts-manager/payload/web',unit,permanent):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
        with ZipFile(permanent, 'w') as archive:
            archive.writestr('release.json',json.dumps({'app_id':reset.APP_ID}))
        original = home/'untouched-original-key.pem'
        original.touch()
        with patch.object(reset,'admin_removals',return_value=[]), \
             patch.object(reset,'execute',return_value=True) as command, \
             patch.object(reset.wake_on_controller,'cleanup'),patch.object(reset.wake_on_lan,'cleanup'):
            self.assertEqual(reset.apply('uninstall',home,'example'),0)
        command.assert_any_call('systemctl','--user','disable','--now',unit.name)
        for path in (data_dir,user_config,permanent,unit,home/'.cache/bazzite-shortcuts-manager'):
            self.assertFalse(path.exists(),path)
        self.assertTrue(original.is_file())

    def test_clipboard_and_operational_scope_uses_fixed_interfaces(self):
        port = self.start_https()
        auth, _ = self.pair(port,clipboard=True,control=True)
        with patch.object(self.backend,'clipboard',return_value={'text':'Über\nhttps://example.test'}) as bridge:
            reply = self.send(port,'clipboard',{'operation':'read'},auth=auth)
            self.assertEqual(reply[:2],(200,{'text':'Über\nhttps://example.test'}))
            bridge.assert_called_once_with({'operation':'read'})
        action = {'id':'power-fixture','runnable':True,'custom':False,'confirm':'EXECUTE'}
        with patch.object(self.sync,'catalog',return_value={'groups':[{'entries':[action]}]}), \
             patch.object(self.manager,'run_test_action',return_value={'message':'simulated'}) as runner:
            self.assertEqual(self.send(port,'action',{'action':action['id']},auth=auth)[0],422)
            self.assertEqual(self.send(port,'action',{'action':'unknown'},auth=auth)[0],403)
            runner.assert_not_called()
            self.assertEqual(self.send(port,'action',{'action':action['id'],'confirmation':'EXECUTE'},auth=auth)[0],200)
            runner.assert_called_once()

    def test_auto_dns_publish_supports_all_four_providers_and_rejects_unsafe_inputs(self):
        acme = self.acme
        lan_ip = '192.168.1.40'
        token = 'super-secret-api-token-98765'

        with patch.object(acme, '_verify_local_private_ipv4', return_value=lan_ip):
            # 1. DuckDNS
            calls = []
            def duckdns_http(method, url, *, headers=None, json_body=None, timeout=10):
                calls.append((method, url, headers, json_body))
                return 200, b'OK'

            with patch.object(acme, '_https_request', side_effect=duckdns_http):
                self.assertEqual(acme.publish_private_ipv4('duckdns', 'my-pc.duckdns.org', token, lan_ip), lan_ip)
            self.assertEqual(calls[0][0], 'GET')
            self.assertIn('https://www.duckdns.org/update?', calls[0][1])
            self.assertIn('domains=my-pc', calls[0][1])
            self.assertIn('ip=192.168.1.40', calls[0][1])

            with patch.object(acme, '_https_request', return_value=(200, b'KO')):
                with self.assertRaises(acme.SetupError) as ctx:
                    acme.publish_private_ipv4('duckdns', 'my-pc.duckdns.org', token, lan_ip)
                self.assertNotIn(token, str(ctx.exception))

            # 2. deSEC (both apex dedyn.io with minimum_ttl=60 and custom subdomain with minimum_ttl=3600)
            calls.clear()
            def desec_http(method, url, *, headers=None, json_body=None, timeout=10):
                calls.append((method, url, headers, json_body))
                if method == 'GET' and url == 'https://desec.io/api/v1/domains/':
                    return 200, json.dumps([
                        {'name': 'my-pc.dedyn.io', 'minimum_ttl': 60},
                        {'name': 'example.net', 'minimum_ttl': 3600},
                    ]).encode()
                return 200, b'[]'

            with patch.object(acme, '_https_request', side_effect=desec_http):
                acme.publish_private_ipv4('desec', 'my-pc.dedyn.io', token, lan_ip)
                acme.publish_private_ipv4('desec', 'bazzite.example.net', token, lan_ip)
            self.assertEqual(calls[1][0], 'PUT')
            self.assertEqual(calls[1][1], 'https://desec.io/api/v1/domains/my-pc.dedyn.io/rrsets/')
            self.assertEqual(calls[1][2]['Authorization'], f'Token {token}')
            self.assertEqual(calls[1][3], [{'subname': '', 'type': 'A', 'ttl': 60, 'records': [lan_ip]}])
            self.assertEqual(calls[3][1], 'https://desec.io/api/v1/domains/example.net/rrsets/')
            self.assertEqual(calls[3][3], [{'subname': 'bazzite', 'type': 'A', 'ttl': 3600, 'records': [lan_ip]}])

            # 3. Cloudflare (create POST, update PUT, and reject multiple A records)
            cf_existing = []
            calls.clear()
            def cf_http(method, url, *, headers=None, json_body=None, timeout=10):
                calls.append((method, url, headers, json_body))
                if method == 'GET' and '/zones?' in url:
                    if 'name=example.net' in url:
                        return 200, json.dumps({'success': True, 'result': [{'id': 'a1b2c3d4e5f6a7b8', 'name': 'example.net'}]}).encode()
                    return 200, json.dumps({'success': True, 'result': []}).encode()
                if method == 'GET' and '/dns_records?' in url:
                    return 200, json.dumps({'success': True, 'result': cf_existing}).encode()
                return 200, json.dumps({'success': True, 'result': {'id': '1122334455667788'}}).encode()

            with patch.object(acme, '_https_request', side_effect=cf_http):
                acme.publish_private_ipv4('cloudflare', 'bazzite.example.net', token, lan_ip)
                self.assertEqual(calls[-1][0], 'POST')
                self.assertEqual(calls[-1][3], {'type': 'A', 'name': 'bazzite.example.net', 'content': lan_ip, 'ttl': 60, 'proxied': False})
                cf_existing = [{'id': '1122334455667788', 'type': 'A', 'name': 'bazzite.example.net', 'content': '192.168.1.9'}]
                acme.publish_private_ipv4('cloudflare', 'bazzite.example.net', token, lan_ip)
                self.assertEqual(calls[-1][0], 'PUT')
                self.assertTrue(calls[-1][1].endswith('/dns_records/1122334455667788'))
                cf_existing = [
                    {'id': '1122334455667788', 'type': 'A', 'name': 'bazzite.example.net'},
                    {'id': '8877665544332211', 'type': 'A', 'name': 'bazzite.example.net'},
                ]
                with self.assertRaisesRegex(acme.SetupError, 'Multiple A records'):
                    acme.publish_private_ipv4('cloudflare', 'bazzite.example.net', token, lan_ip)

            # 4. DigitalOcean (create POST for subdomain, update PUT for apex)
            do_existing = []
            calls.clear()
            def do_http(method, url, *, headers=None, json_body=None, timeout=10):
                calls.append((method, url, headers, json_body))
                if method == 'GET' and url.endswith('/v2/domains?per_page=200'):
                    return 200, json.dumps({'domains': [{'name': 'example.net'}]}).encode()
                if method == 'GET' and '/records?' in url:
                    return 200, json.dumps({'domain_records': do_existing}).encode()
                return 201 if method == 'POST' else 200, b'{"domain_record":{"id":42}}'

            with patch.object(acme, '_https_request', side_effect=do_http):
                acme.publish_private_ipv4('digitalocean', 'bazzite.example.net', token, lan_ip)
                self.assertEqual(calls[-1][0], 'POST')
                self.assertEqual(calls[-1][3], {'type': 'A', 'name': 'bazzite', 'data': lan_ip, 'ttl': 60})
                do_existing = [{'id': 42, 'type': 'A', 'name': '@', 'data': '192.168.1.9'}]
                acme.publish_private_ipv4('digitalocean', 'example.net', token, lan_ip)
                self.assertEqual(calls[-1][0], 'PUT')
                self.assertTrue(calls[-1][1].endswith('/v2/domains/example.net/records/42'))
                self.assertEqual(calls[-1][3], {'type': 'A', 'name': '@', 'data': lan_ip, 'ttl': 60})

        # Reject non-private IPv4, non-local IPv4, and non-HTTPS API URLs.
        with self.assertRaisesRegex(acme.SetupError, 'private LAN IPv4'):
            acme.publish_private_ipv4('duckdns', 'my-pc.duckdns.org', token, '8.8.8.8')
        with patch.object(acme.socket, 'socket') as mock_sock:
            mock_sock.return_value.__enter__.return_value.bind.side_effect = OSError('cannot bind')
            with self.assertRaisesRegex(acme.SetupError, 'not bound'):
                acme.publish_private_ipv4('duckdns', 'my-pc.duckdns.org', token, lan_ip)
        with self.assertRaisesRegex(acme.SetupError, 'non-HTTPS'):
            acme._https_request('GET', 'http://www.duckdns.org/update')

    def test_dns_rebinding_protection_detection_and_propagation_diagnosis(self):
        acme = self.acme
        host = 'my-pc.duckdns.org'
        lan_ip = '192.168.1.40'

        # Resolves cleanly on retry after publishing.
        with patch.object(acme, 'local_address', side_effect=[acme.SetupError('not yet'), lan_ip]):
            self.assertEqual(acme.resolve_or_diagnose(host, expected_ip=lan_ip, published=True, attempts=3, delay=0), lan_ip)

        # Case A: Public DNS (Cloudflare DoH) has lan_ip, but local resolver is blocked -> DNS Rebinding Protection!
        doh_ok = json.dumps({'Status': 0, 'Answer': [{'name': host, 'type': 1, 'data': lan_ip}]}).encode()
        with patch.object(acme, 'local_address', side_effect=acme.SetupError('NXDOMAIN')), \
             patch.object(acme, '_https_request', return_value=(200, doh_ok)):
            with self.assertRaisesRegex(acme.SetupError, 'DNS Rebinding Protection.*Tailscale HTTPS'):
                acme.resolve_or_diagnose(host, expected_ip=lan_ip, published=True, attempts=2, delay=0)

        # Case A fallback: Cloudflare DoH unreachable -> falls back to Google DoH cleanly.
        with patch.object(acme, 'local_address', side_effect=acme.SetupError('NXDOMAIN')), \
             patch.object(acme, '_https_request', side_effect=[(0, b''), (200, doh_ok)]):
            with self.assertRaisesRegex(acme.SetupError, 'DNS Rebinding Protection'):
                acme.resolve_or_diagnose(host, expected_ip=lan_ip, published=False, attempts=1, delay=0)

        # Case B: Public DNS does not have lan_ip yet -> propagation guidance.
        doh_empty = json.dumps({'Status': 0, 'Answer': []}).encode()
        with patch.object(acme, 'local_address', side_effect=acme.SetupError('NXDOMAIN')), \
             patch.object(acme, '_https_request', return_value=(200, doh_empty)):
            with self.assertRaisesRegex(acme.SetupError, 'has not propagated yet'):
                acme.resolve_or_diagnose(host, expected_ip=lan_ip, published=True, attempts=1, delay=0)

        # Case C: Both DoH endpoints unreachable -> generic local DNS guidance.
        with patch.object(acme, 'local_address', side_effect=acme.SetupError('NXDOMAIN')), \
             patch.object(acme, '_https_request', return_value=(0, b'')):
            with self.assertRaisesRegex(acme.SetupError, 'could not resolve it locally yet'):
                acme.resolve_or_diagnose(host, expected_ip=lan_ip, published=True, attempts=1, delay=0)

    def test_manager_zero_router_auto_dns_setup_and_rebinding_error(self):
        manager, access, acme = self.manager, self.access, self.acme
        server = self.start_manager()
        app = access.app_directory()
        app.mkdir(parents=True)
        for name in ('index.html', 'manifest.webmanifest', 'sw.js'):
            (app / name).touch()
        unit = manager.HOME / '.config/systemd/user' / access.UNIT
        unit.parent.mkdir(parents=True)
        unit.touch()
        pem = manager.HOME / 'issued-auto-dns.pem'
        pem.write_bytes(self.certificate.read_bytes() + self.key.read_bytes())
        pem.chmod(0o600)

        def call(method, path, body=None):
            headers = {'X-Bazzite-Token': server.secret, 'Content-Type': 'application/json'}
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=3)) as connection:
                connection.request(method, path, json.dumps(body) if body else None, headers)
                reply = connection.getresponse()
                return reply.status, json.load(reply)

        with closing(acme.socket.socket()) as probe:
            probe.bind(('127.0.0.1', 0))
            test_port = probe.getsockname()[1]

        # Happy path: initial local_address fails -> auto-publishes private LAN IP -> resolves -> succeeds.
        with patch.object(manager, '_REMOTE_SETUP', {}), patch.object(access, 'DEFAULT_PORT', test_port), \
             patch.object(access, 'private_ipv4', return_value=True), \
             patch.object(manager, '_detect_lan_ip', return_value='127.0.0.1'), \
             patch.object(acme, 'status', return_value={'available': True}), \
             patch.object(acme, 'local_address', side_effect=[acme.SetupError('not resolved yet'), '127.0.0.1']), \
             patch.object(acme, 'publish_private_ipv4', return_value='127.0.0.1') as publish, \
             patch.object(acme, 'provision', return_value=pem), \
             patch.object(manager, 'script_check', return_value={'code': 0, 'output': 'disabled'}), \
             patch.object(manager, 'verify_remote_https'):
            code, _ = call('POST', '/api/lan/remote', {
                'operation': 'provision', 'provider': 'duckdns', 'hostname': 'example',
                'suffix': 'duckdns.org', 'token': 'fixture-api-token-123',
                'confirmed': True, 'autoPublishDns': True,
            })
            self.assertEqual(code, 200)
            for _ in range(50):
                code, state = call('GET', '/api/lan/remote/setup')
                if not state['running']:
                    break
                time.sleep(0.02)
            self.assertEqual((code, state['running'], state['success']), (200, False, True), state)
            publish.assert_called_once_with('duckdns', 'example.duckdns.org', 'fixture-api-token-123', '127.0.0.1')
            self.assertTrue(access.settings().get('acmeAutoDns'))

        # Router DNS Rebinding Protection path: surfaces clear diagnosis through /api/lan/remote/setup.
        doh_ok = json.dumps({'Status': 0, 'Answer': [{'type': 1, 'data': '127.0.0.1'}]}).encode()
        with patch.object(manager, '_REMOTE_SETUP', {}), patch.object(access, 'private_ipv4', return_value=True), \
             patch.object(manager, '_detect_lan_ip', return_value='127.0.0.1'), \
             patch.object(acme, 'status', return_value={'available': True}), \
             patch.object(acme, 'local_address', side_effect=acme.SetupError('blocked')), \
             patch.object(acme, 'publish_private_ipv4', return_value='127.0.0.1'), \
             patch.object(acme, '_https_request', return_value=(200, doh_ok)), \
             patch.object(acme.time, 'sleep'):
            code, _ = call('POST', '/api/lan/remote', {
                'operation': 'provision', 'provider': 'duckdns', 'hostname': 'example',
                'suffix': 'duckdns.org', 'token': 'fixture-api-token-123',
                'confirmed': True, 'autoPublishDns': True,
            })
            self.assertEqual(code, 200)
            for _ in range(50):
                code, state = call('GET', '/api/lan/remote/setup')
                if not state['running']:
                    break
                time.sleep(0.02)
            self.assertEqual((code, state['running'], state['success']), (200, False, False))
            self.assertIn('DNS Rebinding Protection', state['message'])

    def test_lan_ip_drift_sync_and_server_rebind(self):
        access, acme, backend = self.access, self.acme, self.backend
        host = 'pc.duckdns.org'
        directory = acme.profile_dir('duckdns', host)
        directory.mkdir(parents=True, mode=0o700)
        token_file = directory / 'dns-token'
        token_file.write_text('fixture-api-token-123', encoding='ascii')
        token_file.chmod(0o600)
        pem = directory / 'server.pem'
        pem.write_bytes(self.certificate.read_bytes() + self.key.read_bytes())
        pem.chmod(0o600)

        with closing(acme.socket.socket()) as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]

        config = {
            'enabled': True, 'transport': 'https', 'name': 'Test PC',
            'bind': '192.168.1.12', 'endpoint': f'https://{host}:{port}',
            'app': f'https://{host}:{port}/', 'origin': f'https://{host}:{port}',
            'certificate': str(pem), 'key': str(pem),
            'staticDirectory': '', 'acmeProvider': 'duckdns', 'acmeAutoDns': True,
        }
        access.write(access.SETTINGS, config)

        # No-op when acmeAutoDns is False or IP unchanged.
        self.assertIsNone(acme.sync_private_ipv4({**config, 'acmeAutoDns': False}, '192.168.1.40'))
        self.assertIsNone(acme.sync_private_ipv4(config, '192.168.1.12'))

        # Drift updates DNS record and atomically updates saved bind IP.
        with patch.object(acme, 'publish_private_ipv4', return_value='192.168.1.40') as publish:
            updated = acme.sync_private_ipv4(config, '192.168.1.40')
        self.assertIsNotNone(updated)
        self.assertEqual(updated['bind'], '192.168.1.40')
        self.assertEqual(access.settings()['bind'], '192.168.1.40')
        publish.assert_called_once_with('duckdns', host, 'fixture-api-token-123', '192.168.1.40')

        # Startup drift sync in remote_server.start() updates bind before listening, and periodic drift requests rebind.
        access.write(access.SETTINGS, {**config, 'bind': '192.168.1.99'})
        ip_sequence = iter(['127.0.0.1', '127.0.0.2', '127.0.0.2'])
        with patch.object(access, 'private_ipv4', return_value=True), \
             patch.object(backend.bsm, '_detect_lan_ip', side_effect=lambda: next(ip_sequence, '127.0.0.2')), \
             patch.object(acme, 'publish_private_ipv4', side_effect=lambda _p, _h, _t, ip: ip), \
             patch.object(acme, 'renew', return_value=False), \
             patch.object(backend, 'DNS_SYNC_INTERVAL', 0.05), \
             patch.object(backend, 'RENEW_INTERVAL', 60):
            srv = backend.start()
            self.assertIsNotNone(srv)
            self.assertEqual(srv.config['bind'], '127.0.0.1')
            try:
                srv.listen_thread.join(timeout=3)
                self.assertTrue(srv.rebind_requested)
                self.assertEqual(access.settings()['bind'], '127.0.0.2')
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == '__main__':
    unittest.main()
