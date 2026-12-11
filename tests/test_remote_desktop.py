"""Regression tests for the local streaming lease and the optional component."""
from contextlib import contextmanager, nullcontext
from email.message import Message
from importlib import import_module
import io
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

class RemoteDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global desktop
        directory = str(Path(__file__).resolve().parents[1] / 'sources')
        sys.path.append(directory)
        cls.addClassCleanup(sys.path.remove,directory)
        desktop = import_module('remote_desktop')

    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(desktop.remote_layout,'journal_path',return_value=work/'layout.json'))
        self.preset = {'resolution':'720p', 'fps':30, 'bitrate':4000}
        self.config = {'kind':'native', 'managed':False, 'hostId':8, 'appId':30, 'sunshinePort':47989}
        self.remote = {'enabled':True, 'bind':'192.168.10.2', 'endpoint':'https://pc.example.test',
                       'origin':'https://pc.example.test', 'staticDirectory':'/local/app'}
        self.device = {'digest':'device-digest', 'scopes':['configuration','streaming']}
        self.sessions = desktop.Sessions(self.remote)
        self.peer_check = desktop.allowed_peer
        self.enterContext(patch.object(desktop.access,'devices',return_value={'device':self.device}))
        self.enterContext(patch.object(desktop.access,'settings',side_effect=lambda: {
            'connections':{desktop.access.mode(self.remote): self.remote}}))
        self.enterContext(patch.object(desktop,'settings',return_value=self.config))
        self.enterContext(patch.object(desktop,'allowed_peer',return_value=True))
        self.enterContext(patch.object(desktop,'installed',return_value=True))
        self.enterContext(patch.object(desktop,'active',return_value=True))
        self.enterContext(patch.object(desktop,'session_kind',return_value='wayland'))
        self.enterContext(patch.object(desktop.release,'installation_lock',side_effect=nullcontext))
        self.enterContext(patch.object(desktop,'start_host'))
        self.enterContext(patch.object(desktop,'verify_host'))
        self.enterContext(patch.object(desktop,'capture_log',return_value=''))
        self.enterContext(patch.object(desktop,'desktop_entry'))
        self.enterContext(patch.object(desktop,'start_bridge'))
        self.enterContext(patch.object(desktop,'bridge_json',return_value={
            'host':{'paired':'Paired','current_game':0}}))
        self.stop = self.enterContext(patch.object(desktop,'stop',return_value=None))
        self.enterContext(patch.object(desktop,'remember_audio_output'))
        self.addCleanup(self.sessions.close)

    def test_virtual_audio_default_is_restored_only_when_sunshine_still_owns_it(self):
        with tempfile.TemporaryDirectory() as work, patch.object(desktop,'ROOT',Path(work)), \
                patch.object(desktop,'active',return_value=False), \
                patch.object(desktop,'default_audio_output',return_value='sink-sunshine-stereo') as selected, \
                patch.object(desktop,'successful',return_value='1\tphysical-sink\tdriver\n') as command:
            path = desktop.audio_recovery_path()
            path.write_text('{"sink":"physical-sink"}')
            path.chmod(0o600)
            desktop.restore_audio_output()
            command.assert_called_with('pactl','set-default-sink','physical-sink',timeout=3)
            self.assertFalse(path.exists())
            command.reset_mock()
            path.touch(mode=0o600)
            path.write_text('{"sink":"physical-sink"}')
            selected.return_value = 'user-selected-sink'
            desktop.restore_audio_output()
            command.assert_not_called()
            self.assertFalse(path.exists())

    def test_device_scope_and_lease_lifecycle(self):
        self.device['scopes'].remove('streaming')
        with self.assertRaises(PermissionError):
            self.sessions.begin('device','192.168.10.3',self.preset)
        self.device['scopes'].append('streaming')
        data, cookie = self.sessions.begin('device','192.168.10.3',self.preset)
        self.assertIn('hostId=8',data['path'])
        self.assertNotIn(cookie,data['path'])
        self.assertEqual(cookie,desktop.cookie_token('bcmDesktop='+cookie))
        self.assertIsNone(desktop.cookie_token(f'bcmDesktop={cookie}; bcmDesktop={cookie}'))
        with self.assertRaises(ValueError):
            self.sessions.begin('device','192.168.10.3',self.preset)
        with self.assertRaises(PermissionError):
            self.sessions.refresh('device','old-lease')
        self.sessions.end('device','old-lease')
        self.assertIsNotNone(self.sessions.current)
        self.sessions.end('device',data['lease'])
        self.assertIsNone(self.sessions.current)
        self.stop.assert_called_once()

    def test_explicit_display_recovery_retries_saved_snapshot_without_active_stream(self):
        layout = Mock()
        layout.retry_restore.return_value = True
        self.sessions.layout = layout
        with patch.object(desktop.remote_layout,'journal_path') as journal:
            journal.return_value.exists.return_value = True
            self.assertTrue(self.sessions.retry_layout_recovery())
            layout.retry_restore.assert_called_once()

    def test_disabled_listener_cannot_acquire_a_stream(self):
        with patch.object(desktop.access,'active_config',return_value=False):
            with self.assertRaises(PermissionError):
                self.sessions.begin('device','192.168.10.3',self.preset)
        desktop.start_bridge.assert_not_called()
        self.assertIsNone(self.sessions.current)
        self.stop.assert_not_called()

    def test_rejects_revoked_expired_cross_address_and_non_streaming_routes(self):
        data, cookie = self.sessions.begin('device','192.168.10.3',self.preset)
        for address, route in [
                ('192.168.10.4','/bcm-desktop/stream.js'),
                ('192.168.10.3','/bcm-desktop/api/host'),
                ('192.168.10.3','/bcm-desktop/api/settings/permissions?host_id=1')]:
            with self.assertRaises(PermissionError):
                self.sessions.forward(cookie,address,'GET',route,{},b'')
        self.device['scopes'].remove('streaming')
        with self.assertRaises(PermissionError):
            self.sessions.refresh('device',data['lease'])
        with self.assertRaises(PermissionError):
            self.sessions.forward(cookie,'192.168.10.3','GET','/bcm-desktop/stream.js',{},b'')
        self.device['scopes'].append('streaming')
        self.sessions.current['deadline'] = time.monotonic() - 1
        with self.assertRaises(PermissionError):
            self.sessions.refresh('device',data['lease'])

    def test_validates_offer_and_removes_nonlocal_media_candidates(self):
        _, cookie = self.sessions.begin('device','192.168.10.3',self.preset)
        offer = (b'a=x-moonlight-host-id:8\r\na=x-moonlight-app-id:30\r\n'
                 b'a=x-moonlight-mode:1280x720x30\r\na=x-moonlight-bitrate:4000\r\na=x-moonlight-hdr:0\r\n')
        local = b'a=candidate:1 1 udp 100 192.168.10.3 50000 typ host\r\n'
        elsewhere = b'a=candidate:2 1 udp 100 192.0.2.3 50000 typ host\r\n'

        @contextmanager
        def bridge(_config, method, route, *, body=None, **_kwargs):
            if method == 'POST':
                self.assertEqual(desktop.WEBRTC,route)
                self.assertEqual(offer + local,body)
                response = io.BytesIO(b'v=0\r\n')
                response.status = 201
                response.getheader = lambda key, default=None: {
                    'Location':'/bcm-desktop/api/host/stream/webrtc/12', 'Content-Type':'application/sdp'
                }.get(key,default)
                response.headers = Message()
                yield response

        route = desktop.PREFIX + desktop.WEBRTC
        headers = {'Content-Type':'application/sdp'}
        with patch.object(desktop,'bridge',side_effect=bridge):
            for forged in (offer.replace(b'app-id:30',b'app-id:31'),offer + b'a=x-moonlight-hdr:1\r\n'):
                with self.assertRaises(PermissionError):
                    self.sessions.forward(cookie,'192.168.10.3','POST',route,headers,forged)
            code, _, _, extra = self.sessions.forward(cookie,'192.168.10.3','POST',route,headers,offer+local+elsewhere)
            self.assertEqual(201,code)
            self.assertEqual(route+'/12',extra['Location'])
            with self.assertRaises(PermissionError):
                self.sessions.forward(cookie,'192.168.10.3','POST',route,headers,offer)
        self.sessions.current['resource'] = None

    def test_capture_display_is_scoped_to_the_active_outputs_of_a_managed_host(self):
        display = {'label':'TV','enabled':True,'output':'HDMI-A-1','mode':'1920x1080@60'}
        self.sessions.inventory = lambda: {'connected':[display,{**display,'output':'DP-1','enabled':False}]}
        with self.assertRaises(ValueError):
            self.sessions.begin('device','192.168.10.3',{**self.preset,'display':'HDMI-A-1'})
        self.config['managed'] = True
        with self.assertRaises(ValueError):
            self.sessions.begin('device','192.168.10.3',{**self.preset,'display':'DP-1'})
        self.sessions.begin('device','192.168.10.3',{**self.preset,'display':'HDMI-A-1'})
        desktop.start_host.assert_called_once_with(self.config,'wayland','HDMI-A-1')

    def test_primary_capture_and_rotated_video_dimensions(self):
        landscape = {'enabled':True,'output':'DP-1','mode':'3440x1440@60'}
        portrait = {'enabled':True,'output':'DP-2','mode':'1920x1080@60','orientation':'left','primary':True}
        self.sessions.inventory = lambda: {'connected':[landscape,portrait]}
        self.config['managed'] = True
        data,_ = self.sessions.begin('device','192.168.10.3',self.preset)
        self.assertEqual(data['display']['id'],'DP-2')
        self.assertIn('videoSizeCustom.width=720&videoSizeCustom.height=1280',data['path'])
        desktop.start_host.assert_called_once_with(self.config,'wayland','DP-2')
        width,height = desktop.display_dimensions('720p',landscape)
        self.assertEqual((width,height),(1280,536))
        self.assertEqual(desktop.display_dimensions('1080p'),(1920,1080))
        self.sessions.end('device',data['lease'])
        data,_ = self.sessions.begin('device','192.168.10.3',{**self.preset,'display':'DP-1'})
        self.assertEqual(self.sessions.current['dimensions'],(1280,536))
        self.assertEqual(data['display']['id'],'DP-1')

    def test_primary_capture_falls_back_to_another_managed_output(self):
        self.config['managed'] = True
        output = {'enabled':True,'output':'DP-1','mode':'1920x1080@60'}
        self.sessions.inventory = lambda: {'connected':[output,{**output,'output':'DP-2','primary':True}]}
        desktop.verify_host.side_effect = [ValueError('Capture failed'),None]
        with patch.object(desktop,'stop_unit') as stop_unit:
            data,_ = self.sessions.begin('device','192.168.10.3',self.preset)
        self.assertEqual(data['display']['id'],'DP-1')
        self.assertIn('primary display could not be captured',data['captureNotice'])
        self.assertEqual([call.args[-1] for call in desktop.start_host.call_args_list],['DP-2','DP-1'])
        stop_unit.assert_called_once_with(desktop.HOST_UNIT)

    def test_text_insertion_requires_an_authorized_live_stream_and_matching_peer(self):
        address = '192.168.10.3'
        data,_ = self.sessions.begin('device',address,self.preset)
        with self.assertRaises(PermissionError):
            self.sessions.insert_text('device',address,data['lease'],lambda: self.fail('Unconnected stream'))
        self.sessions.current['resource'] = desktop.WEBRTC+'/9'
        try:
            self.assertEqual(self.sessions.insert_text('device',address,data['lease'],lambda: 'sent'),'sent')
            self.assertEqual(self.sessions.insert_text('device',address,data['lease'],lambda: 'sent',
                                                       input_id=data['inputId']),'sent')
            with self.assertRaises(PermissionError):
                self.sessions.insert_text('device',address,data['lease'],lambda: self.fail('Destroyed viewer'),
                                          input_id='older-viewer')
            for device,peer,lease in [('other',address,data['lease']),('device','192.168.10.4',data['lease']),
                                      ('device',address,'old-lease')]:
                with self.assertRaises(PermissionError):
                    self.sessions.insert_text(device,peer,lease,lambda: self.fail('Unauthorized text'))
            self.device['scopes'].remove('streaming')
            with self.assertRaises(PermissionError):
                self.sessions.insert_text('device',address,data['lease'],lambda: self.fail('Revoked access'))
        finally:
            self.sessions.current['resource'] = None

    def test_quality_reconnect_preserves_the_layout_lease(self):
        self.config['managed'] = True
        self.sessions.inventory = lambda: {'connected':[
            {'enabled':True,'output':'DP-1','primary':True,'mode':'1920x1080@60'}]}
        manager = self.sessions.layout = Mock()
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal'
            manager.apply.side_effect = lambda *_: path.touch() or ''
            manager.restore.side_effect = lambda release_capture: release_capture() or path.unlink() or True
            with patch.object(desktop.remote_layout,'journal_path',return_value=path):
                address = '192.168.10.3'
                initial,token = self.sessions.begin('device',address,{**self.preset,'configuration':'adaptive'})
                replacement = {**self.preset,'resolution':'1080p','replaceLease':initial['lease']}
                with self.assertRaises(PermissionError):
                    self.sessions.begin('device','192.168.10.8',replacement)
                data,new_token = self.sessions.begin('device',address,replacement)
                self.assertEqual(data['lease'],initial['lease'])
                self.assertNotEqual(token,new_token)
                self.assertTrue(path.exists())
                manager.restore.assert_not_called()
                manager.apply.assert_called_once()
                self.sessions.end('device',data['lease'])
                manager.restore.assert_called_once()
                self.assertFalse(path.exists())

    def test_pending_recovery_allows_streaming_without_display_changes(self):
        self.sessions.layout = Mock()
        self.sessions.layout.restore.return_value = False
        self.sessions.layout.apply.return_value = ''
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal'
            path.touch()
            with patch.object(desktop.remote_layout,'journal_path',return_value=path):
                with self.assertRaisesRegex(ValueError,'Resolve display recovery'):
                    self.sessions.begin('device','192.168.10.3',{**self.preset,'configuration':'profile'})
                self.sessions.layout.apply.assert_not_called()
                self.assertIsNone(self.sessions.current)
                reply,_ = self.sessions.begin('device','192.168.10.3',{**self.preset,'configuration':'adaptive'})
                self.assertEqual(self.sessions.layout.apply.call_args.args[0],'current')
                self.assertIn('Streaming with the current layout',reply['captureNotice'])
                self.assertEqual(self.sessions.recovery_status(),'pending')
                self.sessions.end('device',reply['lease'])
                self.sessions.layout.restore.assert_not_called()
                self.assertTrue(path.is_file())

    def test_exhausted_recovery_still_reconciles_a_verified_layout(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal'
            path.touch()
            self.sessions.layout = Mock()
            self.sessions.layout.restore.return_value = True
            self.sessions.recovery_budget_blocked = True
            with patch.object(desktop.remote_layout,'journal_path',return_value=path):
                self.assertTrue(self.sessions.recover_layout())
                self.sessions.layout.restore.assert_called_once_with(desktop.require_capture_idle)
                self.stop.assert_not_called()

    def test_recovery_waits_for_desktop_and_retries_readiness_without_a_client(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal'
            path.touch()
            self.sessions.layout = Mock()
            self.sessions.layout.restore.side_effect = [
                ValueError('KScreen is still loading'),ValueError('KScreen is still loading'),
                ValueError('KScreen is still loading'),True]
            with (patch.object(desktop.remote_layout,'journal_path',return_value=path),
                  patch.object(desktop,'session_kind',side_effect=['game','wayland','wayland','wayland','wayland']),
                  patch.object(desktop.time,'monotonic',side_effect=[0,15,30,60,120])):
                self.assertFalse(self.sessions.recover_layout())
                self.sessions.layout.restore.assert_not_called()
                for _ in range(3):
                    self.assertFalse(self.sessions.recover_layout())
                self.assertTrue(self.sessions.recover_layout())
                self.assertEqual(self.sessions.layout.restore.call_count,4)
                self.assertFalse(self.sessions.recovery_budget_blocked)

    def test_twenty_stream_cycles_recover_layout_across_connection_modes(self):
        self.config['managed'] = True
        self.sessions.inventory = lambda: {'connected':[
            {'enabled':True,'output':'DP-1','primary':True,'mode':'1920x1080@60'}]}
        layout = self.sessions.layout = Mock()
        original = b'original layout'
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'journal'
            def apply(selection, _):
                if selection != 'current':
                    path.write_bytes(original)
                return ''
            layout.apply.side_effect = apply
            def restore(release_capture):
                release_capture()
                self.assertEqual(path.read_bytes(),original)
                path.unlink()
                return True
            layout.restore.side_effect = restore
            with patch.object(desktop.remote_layout,'journal_path',return_value=path):
                previous = None
                for cycle in range(20):
                    config = ('adaptive','profile','current')[cycle%3]
                    mode = ('https','tailscale','http')[(cycle//3)%3]
                    bind, peer, endpoint = {
                        'https':('192.168.10.2','192.168.10.3','https://pc.example.test'),
                        'tailscale':('100.100.10.2','100.100.10.3','https://pc.fixture.ts.net:8766'),
                        'http':('192.168.10.2','192.168.10.3','http://192.168.10.2:8765'),
                    }[mode]
                    self.remote.update(mode=mode,bind=bind,endpoint=endpoint,origin=endpoint,prefix=24)
                    data = {**self.preset,'configuration':config,'profile':'Fixture'}
                    with self.subTest(cycle=cycle,mode=mode,configuration=config):
                        if cycle%5 == 4:
                            with patch.object(desktop,'start_bridge',side_effect=ValueError('bridge failed')), \
                                    self.assertRaisesRegex(ValueError,'bridge failed'):
                                self.sessions.begin('device',peer,data)
                        else:
                            reply,_ = self.sessions.begin('device',peer,data)
                            self.assertEqual(path.exists(),config != 'current')
                            if previous is not None:
                                self.sessions.end('device',previous)
                                self.assertIsNotNone(self.sessions.current)
                            previous = reply['lease']
                            if cycle%5 == 3:
                                self.sessions.close()
                                self.sessions = desktop.Sessions(self.remote,self.sessions.inventory,layout)
                                self.addCleanup(self.sessions.close)
                            else:
                                self.sessions.end('device',previous)
                        self.assertIsNone(self.sessions.current)
                        self.assertFalse(path.exists())

    def test_disabling_another_connection_preserves_the_active_stream(self):
        https = self.remote
        http = {'mode':'http','enabled':True,'prefix':24,'bind':'192.168.10.2',
                'endpoint':'http://192.168.10.2:8765','origin':'http://192.168.10.2:8765',
                'staticDirectory':'/local/app'}
        entries = {'https':https,'http':http}
        with patch.object(desktop.access,'settings',return_value={'connections':entries}):
            reply,_ = self.sessions.begin('device','192.168.10.3',self.preset,remote=https)
            lease = reply['lease']
            entries['http'] = {**http,'enabled':False}
            self.sessions.end('device',lease,remote=http)
            self.assertEqual(self.sessions.current['id'],lease)
            self.assertTrue(self.sessions.authorized(self.sessions.current))
            with self.assertRaises(PermissionError):
                self.sessions.refresh('device',lease,remote=http)
            self.stop.assert_not_called()
            self.sessions.end(remote=https)
            self.stop.assert_called_once()

    def test_tailnet_peer_and_media_candidates_are_separate_from_https_proxy(self):
        config = {**self.remote,'mode':'tailscale','bind':'100.100.10.2',
                  'endpoint':'https://pc.fixture.ts.net:8443','origin':'https://pc.fixture.ts.net:8443'}
        self.assertTrue(desktop.local_app(config))
        self.assertTrue(desktop.access.tail_ipv4('100.100.10.3'))
        self.assertFalse(desktop.access.tail_ipv4('127.0.0.1'))
        self.assertFalse(desktop.local_app({**config,'mode':'http'}))
        self.enterContext(patch.object(desktop.access,'settings',return_value={'connections':{'tailscale':config}}))
        _, cookie = self.sessions.begin('device','100.100.10.3',self.preset,remote=config)
        fr = (b'a=x-moonlight-host-id:8\r\na=x-moonlight-app-id:30\r\n'
              b'a=x-moonlight-mode:1280x720x30\r\na=x-moonlight-bitrate:4000\r\na=x-moonlight-hdr:0\r\n')
        peer = b'a=candidate:1 1 udp 100 100.100.10.3 50000 typ host\r\n'
        host = b'a=candidate:1 1 udp 100 100.100.10.2 48950 typ host\r\n'
        lan = b'a=candidate:2 1 udp 100 192.168.10.3 50000 typ host\r\n'
        mdns = b'a=candidate:3 1 udp 100 6b21b649-7759-4973-89a8-88dbb5d174f6.local 50000 typ host\r\n'

        @contextmanager
        def bridge(_config, method, route, *, body=None, **_kwargs):
            self.assertEqual((method,route,body),('POST',desktop.WEBRTC,fr+peer))
            response = io.BytesIO(b'v=0\r\n'+lan+host)
            response.status = 201
            response.getheader = lambda key, default=None: {
                'Location':'/bcm-desktop/api/host/stream/webrtc/12', 'Content-Type':'application/sdp'
            }.get(key,default)
            response.headers = Message()
            yield response

        with patch.object(desktop,'bridge',side_effect=bridge):
            code, answer, _, _ = self.sessions.forward(cookie,'100.100.10.3','POST',
                desktop.PREFIX+desktop.WEBRTC,{'Content-Type':'application/sdp'},fr+lan+mdns+peer,remote=config)
        self.assertEqual((201,b'v=0\r\n'+host),(code,answer))
        self.sessions.current['resource'] = None

    def test_lan_signaling_maps_browser_mdns_candidates_to_the_approved_client(self):
        offer = (b'a=x-moonlight-host-id:8\r\na=x-moonlight-app-id:30\r\n'
                 b'a=x-moonlight-mode:1280x720x30\r\na=x-moonlight-bitrate:4000\r\na=x-moonlight-hdr:0\r\n')
        host = b'a=candidate:1 1 udp 100 192.168.10.2 48950 typ host\r\n'
        mdns = b'a=candidate:2 1 udp 100 6b21b649-7759-4973-89a8-88dbb5d174f6.local 50000 typ host\r\n'
        mapped = b'a=candidate:2 1 udp 100 192.168.10.3 50000 typ host\r\n'
        ignored = (b'a=candidate:3 1 udp 100 192.168.10.4 50000 typ host\r\n'
                   + mdns.replace(b'50000',b'65536')
                   + mdns.replace(b'typ host',b'typ relay')
                   + mdns.replace(b'udp',b'tcp')
                   + mdns.replace(b'.local',b'.example'))
        end = b'a=end-of-candidates\r\n'

        @contextmanager
        def bridge(_config, method, route, *, body=None, **_kwargs):
            if method == 'POST':
                self.assertEqual((route,body),(desktop.WEBRTC,offer+mapped+end))
                response = io.BytesIO(host+mdns)
            elif method == 'PATCH':
                self.assertEqual((route,body),(desktop.WEBRTC+'/12',mapped+end))
                response = io.BytesIO()
            else:
                self.assertEqual((method,route,body),('DELETE',desktop.WEBRTC+'/12',None))
                response = io.BytesIO()
            response.status = 201 if method == 'POST' else 204
            response.getheader = lambda key, default=None: {
                'Location':'/bcm-desktop/api/host/stream/webrtc/12', 'Content-Type':'application/sdp'
            }.get(key,default)
            response.headers = Message()
            yield response

        for mode, origin in [('http','http://192.168.10.2:8765'),
                             ('https','https://pc.example.test')]:
            with self.subTest(mode=mode):
                config = {**self.remote, 'mode':mode, 'prefix':24, 'endpoint':origin, 'origin':origin}
                with (patch.object(desktop.access,'settings',return_value={'connections':{mode:config}}),
                      patch.object(desktop,'bridge',side_effect=bridge)):
                    _, cookie = self.sessions.begin('device','192.168.10.3',self.preset,remote=config)
                    with self.assertRaises(PermissionError):
                        self.sessions.forward(cookie,'192.168.10.4','POST',desktop.PREFIX+desktop.WEBRTC,
                                              {'Content-Type':'application/sdp'},offer+mdns,remote=config)
                    code, answer, _, _ = self.sessions.forward(
                        cookie,'192.168.10.3','POST',desktop.PREFIX+desktop.WEBRTC,
                        {'Content-Type':'application/sdp'},offer+mdns+ignored+end,remote=config)
                    self.assertEqual((201,host),(code,answer))
                    code, _, _, _ = self.sessions.forward(
                        cookie,'192.168.10.3','PATCH',desktop.PREFIX+desktop.WEBRTC+'/12',
                        {'Content-Type':'application/trickle-ice-sdpfrag'},mdns+ignored+end,remote=config)
                    self.assertEqual(code,204)
                    self.sessions.end(remote=config)

    def test_local_http_enforces_lan_and_keeps_its_cookie_separate(self):
        url = 'http://192.168.10.2:8765'
        config = {**self.remote,'mode':'http','prefix':24,'endpoint':url,'origin':url}
        self.assertTrue(desktop.local_app(config))
        self.assertFalse(desktop.local_app({**config,'origin':'http://elsewhere.test:8765'}))
        self.assertFalse(desktop.local_app({**config,'staticDirectory':None}))
        self.assertTrue(self.peer_check(config,'192.168.10.3'))
        self.assertFalse(self.peer_check(config,'192.168.11.3'))
        token = 'a'*43
        self.assertEqual(desktop.cookie_token('bcmDesktopHttp='+token,'http'),token)
        self.assertIsNone(desktop.cookie_token('bcmDesktop='+token,'http'))
        self.assertIsNone(desktop.cookie_token('bcmDesktopHttp='+token))

    def test_streaming_removal_keeps_data_when_display_recovery_fails(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            settings = root/'settings.json'
            settings.touch()
            with (patch.object(desktop,'ROOT',root),
                  patch.object(desktop,'stop_and_restore',side_effect=ValueError('Reconnect displays')),
                  patch.object(desktop,'remove_capture_permissions') as remove_permissions):
                with self.assertRaisesRegex(ValueError,'Reconnect displays'):
                    desktop.remove()
            self.assertTrue(settings.is_file())
            remove_permissions.assert_not_called()

    def test_removal_preserves_existing_sunshine_data(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            config = root/'configuration'
            package = root/'bridge'/'version'
            existing = root/'sunshine'
            config.mkdir()
            package.mkdir(parents=True)
            existing.mkdir()
            preferences = existing/'sunshine.conf'
            preferences.write_text('existing installation')
            with (patch.object(desktop,'ROOT',config), patch.object(desktop,'ARTIFACTS',package.parent),
                  patch.object(desktop.access,'clear_streaming_permissions') as clear):
                desktop.remove()
            self.assertFalse(config.exists())
            self.assertFalse(package.parent.exists())
            self.assertEqual(preferences.read_text(),'existing installation')
            clear.assert_called_once()
