"""Desktop WebKitGTK integration smoke test with real IndexedDB and Service Worker."""
from functools import partial
from base64 import urlsafe_b64encode
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import sys
import ssl
import subprocess

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('WebKit', '6.0')
from gi.repository import Gio, GLib, Gtk, WebKit


class StaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def wait_for(predicate, seconds=17):
    deadline = time.monotonic() + seconds
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError('Timed out waiting for browser state')


def main():
    directory = Path(__file__).resolve().parents[1] / 'dist/site'
    assert directory.is_dir(), 'Run python3 build.py'
    try:
        http = ThreadingHTTPServer(('127.0.0.1', 0), partial(StaticHandler, directory=directory))
    except PermissionError as error:
        raise SystemExit('WebKitGTK smoke test requires permission to listen on loopback.') from error
    threading.Thread(target=http.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{http.server_port}/'
    with tempfile.TemporaryDirectory() as work:
        Gtk.init()
        session = WebKit.NetworkSession.new(str(Path(work)/'data'),str(Path(work)/'cache'))
        view = WebKit.WebView(network_session=session)
        page = Gtk.Window(default_width=390, default_height=760)
        page.set_child(view)
        page.present()

        def run(script):
            result = []
            def complete(widget, reply):
                try:
                    value = widget.call_async_javascript_function_finish(reply)
                    result.append(value.to_string())
                except GLib.Error as error:
                    result.append(error)
            view.call_async_javascript_function(script, -1, None, None, None, None, complete)
            wait_for(lambda: result)
            if isinstance(result[0], Exception):
                raise result[0]
            return result[0]

        def loaded():
            wait_for(lambda: not view.is_loading())
            wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Dashboard')

        view.load_uri(url)
        loaded()
        assert run('await navigator.serviceWorker.ready; return "ready"') == 'ready'
        wait_for(lambda: run('return !!navigator.serviceWorker.controller') == 'true')
        root = Path(__file__).resolve().parents[2]
        sys.path.insert(0,str(root/'sources'))
        from remote_access import qr_matrix

        cert, key = Path(work)/'fixture.crt', Path(work)/'fixture.key'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                        '-subj','/CN=localhost.localdomain','-addext','subjectAltName=DNS:localhost.localdomain',
                        '-out',str(cert),'-keyout',str(key)],check=True,capture_output=True)
        class LocalTLS(ThreadingHTTPServer):
            address_family = __import__('socket').AF_INET6
        https = LocalTLS(('::1',0),partial(StaticHandler,directory=directory))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert,key)
        https.socket = tls.wrap_socket(https.socket,server_side=True)
        worker = threading.Thread(target=https.serve_forever,daemon=True)
        worker.start()
        session.allow_tls_certificate_for_host(Gio.TlsCertificate.new_from_file(str(cert)),'localhost.localdomain')
        tls_url = f'https://localhost.localdomain:{https.server_port}/'
        view.load_uri(tls_url)
        loaded()
        payload = {'endpoint':tls_url.rstrip('/'),'name':'QR Fixture',
                   'mac':'','code':'a'*43}
        fragment = urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        matrix = qr_matrix(tls_url + '#pair=' + fragment)
        assert matrix, 'libqrencode is required for the camera fixture'
        run("location.hash='#settings';return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Settings')
        assert run("""return document.querySelectorAll('#navigation a[href="#settings"]').length === 1 &&
          !document.querySelector('#navigation a[href="#tools"], #wake-on-lan-info') &&
          !document.querySelector('#settings-host').children.length""") == 'true'
        run('const matrix = ' + json.dumps(matrix) + '''
          const camera = document.createElement('canvas');
          camera.style.cssText = 'position:fixed;left:0;top:0;width:8px;height:8px;pointer-events:none';
          document.body.append(camera);
          const size = camera.width = camera.height = (matrix.length + 8) * 7;
          const draw = camera.getContext('2d');
          const frame = () => {
            draw.fillStyle = '#fff';
            draw.fillRect(0,0,size,size);
            draw.fillStyle = '#000';
            matrix.forEach((row,y) => row.forEach((bit,x) => {
              if (bit) draw.fillRect((x+4)*7,(y+4)*7,7,7);
            }));
          };
          frame();
          await new Promise(resolve=>requestAnimationFrame(resolve));
          const stream = camera.captureStream(12);
          const track = stream.getVideoTracks()[0];
          const timer = setInterval(() => {
            if (!stream.active) { clearInterval(timer); camera.remove(); return; }
            frame();
            track.requestFrame?.();
          },90);
          window.cameraFixture = stream;
          window.qrImageFixture = camera;
          Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async () => stream},configurable:true});
          [...document.querySelectorAll('button')].find(button => button.textContent === 'Scan QR code').click();
          return true;
        ''')
        try:
            wait_for(lambda: 'Pair with QR Fixture' in run('return document.querySelector("main").innerText'))
        except AssertionError as error:
            raise AssertionError(run("""const v=document.querySelector('.scanner video');
              return JSON.stringify({message:document.querySelector('.scanner [role=status]')?.textContent,
              ready:v?.readyState,width:v?.videoWidth,playing:!v?.paused,
              active:window.cameraFixture?.active,banner:document.querySelector('#banner').textContent});""")) from error
        assert run('return window.cameraFixture.active') == 'false'
        assert 'Pairing code' not in run('return document.querySelector("main").innerText')
        run("""
          const button = text => [...document.querySelectorAll('button')].find(item => item.textContent === text);
          button('Use another invitation').click();
          navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('Denied', 'NotAllowedError'); };
          button('Scan QR code').click();
          return true;
        """)
        wait_for(lambda: 'Camera access was denied.' in run('return document.querySelector(".scanner").innerText'))
        assert run('return document.querySelector("input[data-qr-image=photo]").getAttribute("capture")') == 'environment'
        run("""
          const blob = await new Promise(resolve => window.qrImageFixture.toBlob(resolve));
          const files = new DataTransfer();
          files.items.add(new File([blob],'pairing.png',{type:'image/png'}));
          const picker = document.querySelector('input[data-qr-image=file]');
          picker.files = files.files;
          picker.dispatchEvent(new Event('change'));
          return true;
        """)
        wait_for(lambda: 'Pair with QR Fixture' in run('return document.querySelector("main").innerText'))
        assert run('return !document.querySelector(".scanner")') == 'true'
        run("""
          const button = text => [...document.querySelectorAll('button')].find(item => item.textContent === text);
          button('Use another invitation').click();
          button('Scan QR code').click();
          const photo = document.createElement('canvas');
          photo.width = 4480; photo.height = 2900;
          const draw = photo.getContext('2d');
          draw.fillStyle = '#aaa'; draw.fillRect(0,0,4480,2900);
          draw.translate(4070,280); draw.rotate(Math.PI/2);
          draw.imageSmoothingEnabled = false;
          draw.drawImage(window.qrImageFixture,0,0,172,172);
          const blob = await new Promise(resolve => photo.toBlob(resolve,'image/jpeg',.84));
          const files = new DataTransfer();
          files.items.add(new File([blob],'photo.jpg',{type:'image/jpeg'}));
          const picker = document.querySelector('input[data-qr-image=photo]');
          picker.files = files.files;
          picker.dispatchEvent(new Event('change'));
          return true;
        """)
        wait_for(lambda: 'Pair with QR Fixture' in run('return document.querySelector("main").innerText'))
        view.load_uri(url)
        loaded()
        https.shutdown()
        worker.join(timeout=3)
        https.server_close()
        run("location.hash='#settings';return true;")
        wait_for(lambda: 'Scan the Manager QR with your device camera' in run('return document.querySelector("main").innerText'))
        assert run('return ![...document.querySelectorAll("button")].some(b=>b.textContent==="Scan QR code")') == 'true'
        payload['endpoint'] = url.rstrip('/')
        external = urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        run(f"location.hash={json.dumps('pair=' + external)};return true;")
        wait_for(lambda: 'Pair with QR Fixture' in run('return document.querySelector("main").innerText'))
        assert 'Pairing code' not in run('return document.querySelector("main").innerText')
        del payload['code']
        manual = urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        run(f"location.hash={json.dumps('pair=' + manual)};return true;")
        wait_for(lambda: 'Pairing code' in run('return document.querySelector("main").innerText'))
        assert run('return location.hash') == '#settings'
        run("location.hash='#dashboard';return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Dashboard')
        seeded = '''
          const store = await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const model = await import('./model.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const cfg = {preferred:'steam',controllerSync:false,
              controllers:Object.fromEntries(model.KINDS.map(kind => [kind,{}])), keyboard:{}, displays:{}};
          const snap = {manager:'fixture', glyphs:{}, defaults:cfg.controllers,
            catalog:{selectable:['target:builtin:AudioCycle','target:builtin:VolumeUp'],
              targets:[{target:'builtin:AudioCycle',label:'Cycle audio output'},
                {target:'builtin:VolumeUp',label:'Volume up'}],groups:[]},
            controllers:Object.fromEntries(model.KINDS.map(kind => [kind,{buttons:['VIEW','A']}]))};
          await store.putPC({id:'alpha',name:'Alpha',endpoint:'https://alpha.example.test:8766',
              base:cfg,draft:cfg,snapshot:snap,autoSync:false,favorites:[],scopes:['clipboard','control','configuration'],
              displayInventory:[
                {name:'DP-1',enabled:true,primary:true,position:'0,0',currentMode:'2560x1440@60',scale:1.5},
                {name:'DP-2',enabled:true,position:'1707,0',currentMode:'1920x1080@60',scale:1,orientation:'left'},
                {name:'DP-3',enabled:false,position:'0,0',currentMode:'1920x1080@60'}]});
          await store.putPC({id:'beta',name:'Beta',endpoint:'https://beta.example.test:8766',
              base:cfg,draft:cfg,snapshot:snap,autoSync:false,favorites:[],scopes:[]});
          await store.putSetting('selected','alpha');
          return 'seeded';
        '''
        assert run(seeded) == 'seeded'
        # Stop the HTTP origin before opening the app again.
        http.shutdown()
        http.server_close()
        view.load_uri(url)
        loaded()
        assert run("return document.querySelector('.pc-summary h2')?.textContent") == 'Alpha'
        assert run("return [...document.querySelectorAll('.quick a')].every(link=>link.querySelector('svg') && link.textContent.trim())") == 'true'
        run("""
          document.querySelector('.quick').closest('.card').querySelector('button').click();
          const quick = document.querySelector('dialog[aria-label="Edit Quick Access"]');
          quick.querySelector('button[aria-label="Move Keyboard shortcuts up"]').click();
          const clipboard = quick.querySelector('[data-quick-choice="clipboard"] input');
          clipboard?.click();
          [...quick.querySelectorAll('button')].find(button=>button.textContent==='Save').click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('.quick a').textContent") == 'Keyboard shortcuts')
        assert run("return !document.querySelector('.quick a[href=\"#clipboard\"]')") == 'true'
        assert run("""const store=await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          return (await store.pcs()).find(pc=>pc.id==='alpha').quickAccess[0]""") == 'keyboard'
        run("document.querySelector('#mobile-menu summary').click();return true;")
        assert run("return document.querySelector('#mobile-menu').open") == 'true'
        run("document.querySelector('#navigation a[href=\"#displays\"]').click();return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Displays')
        assert run("return !document.querySelector('#mobile-menu').open") == 'true'
        assert run("return document.querySelector('#navigation [aria-current=page]').textContent") == 'Displays'
        assert run("return document.documentElement.scrollWidth === innerWidth") == 'true'
        run("[...document.querySelectorAll('button')].find(b=>b.textContent==='New profile').click();return true;")
        assert run("return document.querySelectorAll('.layout-output').length") == '2'
        run("""
          const target = document.querySelector('[data-layout-output="DP-1"]');
          target.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true}));
          return true;
        """)
        assert run("return document.querySelector('[data-layout-output=DP-1]').getAttribute('aria-label').endsWith('-10, 0')") == 'true'
        run("""
          const target = document.querySelector('[data-layout-output="DP-1"]');
          const stage = target.ownerSVGElement;
          const before = target.getAttribute('aria-label');
          stage.style.maxWidth = '75%';
          if (target.getAttribute('aria-label') !== before) throw Error('Resizing changed the display position');
          stage.style.maxWidth = '';
          [...document.querySelectorAll('label.check')].find(label => label.textContent === 'Snap to edges')
            .querySelector('input').checked = false;
          const scale = target.querySelector('rect').getBoundingClientRect().width / 1707;
          target.setPointerCapture = () => {};
          const start = target.getBoundingClientRect();
          const point = {pointerId:5,pointerType:'touch',clientX:start.x + 5,clientY:start.y + 5,button:0};
          target.dispatchEvent(new PointerEvent('pointerdown',point));
          target.dispatchEvent(new PointerEvent('pointermove',{...point,clientX:point.clientX - 100*scale}));
          target.dispatchEvent(new PointerEvent('pointerup',point));
          return true;
        """)
        drag_position = run("return document.querySelector('[data-layout-output=DP-1]').getAttribute('aria-label')").split('position ')[-1]
        touch_x, touch_y = map(int,drag_position.split(','))
        assert abs(touch_x + 110) <= 8 and abs(touch_y) <= 8, drag_position
        run("""
          const store = await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const [pc] = await store.pcs();
          window.clipboardRequests = [];
          const original = window.fetch;
          window.fetch = (url, opts) => {
            if (url === pc.endpoint+'/bcm/v1/status') return Promise.resolve(Response.json({
              protocol:1,scopes:pc.scopes,clipboard:true,revision:'clipboard-fixture',catalogStamp:'clipboard-fixture',
            }));
            if (url === pc.endpoint+'/bcm/v1/snapshot') return Promise.resolve(Response.json({
              ...pc.snapshot,configuration:pc.base,protocol:1,scopes:pc.scopes,clipboard:true,
              revision:'clipboard-fixture',catalogStamp:'clipboard-fixture',
            }));
            if (url === pc.endpoint+'/bcm/v1/catalog') return Promise.resolve(Response.json(pc.snapshot.catalog));
            if (!url.endsWith('/bcm/v1/clipboard')) return original(url, opts);
            const body = JSON.parse(opts.body);
            window.clipboardRequests.push(body);
            return Promise.resolve(new Response(JSON.stringify(body.operation === 'read' ?
              {text:'PC text ✓'} : {message:'Text received.'})));
          };
          Object.defineProperty(navigator,'clipboard',{value:{
            readText:() => {
              window.clipboardReadStarted = true;
              return new Promise(resolve => { window.allowPhoneClipboard = resolve; });
            },
            writeText:async text => { window.phoneClipboard = text; },
          }});
          location.hash = '#clipboard';
          window.dispatchEvent(new Event('online'));
          return true;
        """)
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Clipboard')
        wait_for(lambda: run('return !document.querySelector("#clipboard-read").disabled') == 'true')
        assert run("return !document.querySelector('#file-transfer-panel')") == 'true'
        assert run("return document.querySelector('#clipboard-text').value") == ''
        assert run("return parseFloat(getComputedStyle(document.querySelector('#clipboard-text')).fontSize) >= 16") == 'true'
        assert 'viewport-fit=cover' in run("return document.querySelector('meta[name=viewport]').content")
        assert 'user-scalable=no' not in run("return document.querySelector('meta[name=viewport]').content")
        run("""
          const phone = [...document.querySelectorAll('button')].find(b => b.textContent === 'Send Phone Clipboard');
          phone.click();
          if (!window.clipboardReadStarted) throw Error('Clipboard API must start in the button gesture.');
          if (phone.disabled || window.clipboardRequests.length) throw Error('Wait for native clipboard permission.');
          window.allowPhoneClipboard('Phone text');
          return true;
        """)
        wait_for(lambda: run("return window.clipboardRequests.at(-1)?.text") == 'Phone text')
        assert run("return window.clipboardRequests.at(-1).operation") == 'insert'
        assert run("return document.querySelector('#clipboard-text').value") == ''
        run("[...document.querySelectorAll('button')].find(b => b.textContent === 'Read PC Clipboard').click();return true;")
        wait_for(lambda: run("return document.querySelector('#clipboard-text').value") == 'PC text ✓')
        run("""
          navigator.clipboard.readText = undefined;
          navigator.clipboard.read = () => Promise.resolve([{
            types:['text/plain'],
            getType:() => Promise.resolve(new Blob(['Second phone clipboard ✓']))
          }]);
          [...document.querySelectorAll('button')].find(b => b.textContent === 'Send Phone Clipboard').click();
          return true;
        """)
        wait_for(lambda: run("return window.clipboardRequests.at(-1)?.text") == 'Second phone clipboard ✓')
        assert run("return document.querySelector('#clipboard-text').value") == 'PC text ✓'
        run("[...document.querySelectorAll('button')].find(b => b.textContent === 'Send Text to PC').click();return true;")
        wait_for(lambda: run("return window.clipboardRequests.at(-1)?.text") == 'PC text ✓')
        assert run("return window.clipboardRequests.at(-1).operation") == 'insert'
        run("[...document.querySelectorAll('button')].find(b => b.textContent === 'Copy to Phone Clipboard').click();return true;")
        wait_for(lambda: run("return window.phoneClipboard") == 'PC text ✓')
        run("""
          navigator.clipboard.readText = () => Promise.reject(new DOMException('Denied','NotAllowedError'));
          [...document.querySelectorAll('button')].find(b => b.textContent === 'Send Phone Clipboard').click();
          return true;
        """)
        wait_for(lambda: 'Clipboard access was denied' in run('return document.querySelector("main output").textContent'))
        assert run("return window.clipboardRequests.length.toString()") == '4'
        assert 'Create iOS Shortcut' not in run('return document.querySelector("main").innerText')
        run("location.hash='#settings'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Settings')
        guide = run("return (await fetch(document.querySelector('main a[href=\"./guide.txt\"]').href)).text()")
        assert 'Pair and install the app on your device' in guide
        assert 'Send Phone Clipboard' in guide
        run("location.hash='#controllers'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Controllers')
        run('''
            [...document.querySelectorAll('button')].find(b => b.textContent === 'Add shortcut').click();
            const editor = document.querySelector('main details');
            const action = editor.querySelector('select');
            const name = editor.querySelector('input');
            if (name.value !== 'Cycle audio output') throw Error('Missing suggested name');
            action.selectedIndex = 1;
            action.dispatchEvent(new Event('change'));
            if (name.value !== 'Volume up') throw Error('Stale suggested name');
            name.value = 'Offline mapping';
            name.dispatchEvent(new Event('input'));
            action.selectedIndex = 0;
            action.dispatchEvent(new Event('change'));
            if (name.value !== 'Offline mapping') throw Error('Custom name was overwritten');
            const selects = editor.querySelectorAll('select');
            selects[1].value = 'VIEW'; selects[2].value = 'A';
            document.querySelector('#mobile-menu').open = true;
            window.scrollTo(0,document.body.scrollHeight);
            if (scrollY <= 0) throw Error('Expected to scroll down to the controller editor.');
            [...editor.querySelectorAll('button')].find(b => b.textContent === 'Save locally').click();
            return true;
        ''')
        wait_for(lambda: run("return document.querySelector('main summary')?.textContent") == 'Offline mapping')
        assert run("return !document.querySelector('details[open]') && scrollY === 0") == 'true'
        assert run("return document.querySelector('#banner').textContent") == 'Changes saved on this device.'
        run("location.hash='#keyboard'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Keyboard shortcuts')
        run("""
          [...document.querySelectorAll('button')].find(b => b.textContent === 'Add shortcut').click();
          const editor = document.querySelector('main details');
          editor.querySelector('input').value = 'Keyboard fixture';
          window.scrollTo(0,document.body.scrollHeight);
          [...editor.querySelectorAll('button')].find(b => b.textContent === 'Save locally').click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('main summary')?.textContent") == 'Keyboard fixture')
        assert run("return !document.querySelector('details[open]') && scrollY === 0") == 'true'
        run("""
          const editor = document.querySelector('main details');
          editor.open = true;
          window.scrollTo(0,document.body.scrollHeight);
          window.confirm = () => true;
          [...editor.querySelectorAll('button')].find(b => b.textContent === 'Delete').click();
          return true;
        """)
        wait_for(lambda: run("return !document.querySelector('main details')") == 'true')
        assert run("return scrollY === 0 && document.querySelector('#banner').textContent === 'Changes saved on this device.'") == 'true'
        run("location.hash='#dashboard';return true;")
        view.load_uri(url)
        loaded()
        wait_for(lambda: 'Pending changes' in run("return document.body.innerText"))
        rows = run("""
            const store = await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
            return JSON.stringify((await store.pcs()).map(pc => [pc.name,Object.keys(pc.draft.controllers.steam).length]));
        """)
        assert json.loads(rows) == [['Alpha', 1], ['Beta', 0]]
        run("""
          const store = await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const [pc] = await store.pcs();
          let cfg = {...pc.base,favorites:{}}, rev = 'revision-before', cursor = 1;
          const waiters = new Set();
          const publish = () => {
            cursor++;
            for (const resolve of waiters) resolve(Response.json({cursor:String(cursor)}));
            waiters.clear();
          };
          window.publishRemoteChange = (favorite = true) => {
            cfg = {...cfg, preferred:cfg.preferred === 'xbox' ? 'steam' : 'xbox',
              favorites:favorite ? {...cfg.favorites,'power-0123456789ab':'Fixture power action'} : cfg.favorites};
            rev = 'manager-' + cursor;
            publish();
          };
          window.publishCapabilities = capabilities => {
            window.fixtureCapabilities = capabilities;
            publish();
          };
          window.restartRemoteFixture = () => {
            for (const resolve of waiters) resolve(Response.json({error:'Restarting'},{status:503}));
            publish();
          };
          window.syncRequests = [];
          const outputs = [
            {id:'card0-DP-1',output:'DP-1',name:'DP-1',label:'Fixture monitor',enabled:true,primary:true,mode:'2560x1440@60'},
            {id:'card0-DP-2',output:'DP-2',name:'DP-2',label:'Fixture TV',enabled:false,mode:'1920x1080@60'}];
          const playback = {id:'fixture_sink',label:'Fixture speakers',available:true,
                            target:{sink_name:'fixture_sink',label:'Fixture speakers'}};
          const inventory = {available:true,outputs:[playback],current:playback,message:'Fixture output detected'};
          const power = {id:'power-0123456789ab',name:'Fixture power action',component:'power',runnable:true,confirm:'EXECUTE',shortCommand:'FixturePower'};
          const clipboard = {id:'clipboard-0123456789ab',name:'Send clipboard text',component:'clipboard',clipboard:'insert',shortCommand:'ClipboardSend'};
          const steam = {id:'steam-0123456789ab',name:'Fixture Steam action',component:'steam',runnable:true};
          const components = {audio:true,power:true,steam:true,keyboard:true,displays:true,clipboard:true};
          const catalog = {...pc.snapshot.catalog,groups:[
            {id:'audio',title:'Audio actions',entries:[{id:'audio-fixture',name:'Volume up',component:'audio'}]},
            {id:'displays',title:'Display profiles and HDR',entries:[{id:'displays-fixture',name:'Display status',component:'displays'}]},
            {id:'steam',title:'Steam management',entries:[steam]},
            {id:'system',title:'System actions',entries:[{id:'system-fixture',name:'Screen Lock',component:'steam'}]},
            {id:'power',title:'Power management',entries:[power]},
            {id:'clipboard',title:'Clipboard / mobile text',entries:[clipboard]},
            {id:'aliases',title:'Action aliases',entries:[{...power,id:'alias-fixture',name:'FixtureLegacyAlias',shortCommand:'FixtureLegacyAlias'}]}]};
          const original = window.fetch;
          window.fetch = (url, opts) => {
            if (!url.startsWith(pc.endpoint + '/bcm/v1/')) return original(url, opts);
            const route = url.split('/').at(-1).split('?')[0];
            if (route === 'changes') {
              window.changeSubscriptions = (window.changeSubscriptions || 0) + 1;
              if (Number(new URL(url).searchParams.get('since')) !== cursor) return Promise.resolve(Response.json({cursor:String(cursor)}));
              return new Promise((resolve,reject) => {
                waiters.add(resolve);
                opts.signal.addEventListener('abort',() => { waiters.delete(resolve); reject(new DOMException('Aborted','AbortError')); },{once:true});
              });
            }
            if (route === 'wake-on-lan') return Promise.resolve(Response.json({observed:true,adapters:[
              {interface:'eno1',mac:'02:00:00:00:00:07',supported:true,enabled:true}
            ]}));
            if (route === 'aliases') return Promise.resolve(Response.json({revision:'fixture',
              targets:[{id:'builtin:AudioCycle',label:'Fixture alias',aliases:['Cycle'],defaultAlias:'AudioCycle'}]}));
            if (route === 'host-info') {
              window.hostChecks = (window.hostChecks || 0) + 1;
              return Promise.resolve(Response.json({controllers:true,components,componentEnabled:{'controller-input':true},
                services:{managed:[{unit:'bcm-controller-gamepads.service',scope:'user',state:'active'}],
                  dependencies:[{unit:'pipewire.service',scope:'user',state:'inactive'}]},
                controllerWake:{devices:[{name:'Fixture controller',state:'Unsupported'}]}}));
            }
            window.syncRequests.push(route);
            if (route === 'connected-displays') return Promise.resolve(Response.json({canSelect:true,connected:outputs}));
            if (route === 'select-display') {
              window.displaySelection = JSON.parse(opts.body).id;
              for (const display of outputs) display.enabled = display.primary = display.id === window.displaySelection;
              return Promise.resolve(Response.json({canSelect:true,connected:outputs}));
            }
            if (route === 'action') {
              window.lastAction = JSON.parse(opts.body);
              return Promise.resolve(Response.json({message:'Action accepted'}));
            }
            if (route === 'audio') return Promise.resolve(Response.json({inventory}));
            if (route === 'audio-outputs') return Promise.resolve(Response.json(inventory));
            if (route === 'select-audio-output') {
              window.audioSelection = JSON.parse(opts.body).id;
              return Promise.resolve(Response.json({message:'Live audio switched.'}));
            }
            if (route === 'apply-display') {
              window.appliedDisplay = JSON.parse(opts.body);
              if (window.rejectDisplayApply) {
                return Promise.resolve(Response.json({error:'Fixture apply failed.'},{status:400}));
              }
              if (window.holdDisplayApply) {
                return new Promise(resolve => {
                  window.finishDisplayApply = () => resolve(Response.json({message:'Profile applied.'}));
                });
              }
              return Promise.resolve(Response.json({message:'Profile applied.'}));
            }
            if (route === 'sync') {
              const priorAudio = JSON.stringify(cfg.displays['Living Room']?.audio);
              cfg = JSON.parse(opts.body).configuration;
              rev = 'revision-after-' + cursor;
              window.savedFavorite = Object.hasOwn(cfg.favorites,'power-0123456789ab');
              publish();
              window.syncedAudio = cfg.displays['Living Room']?.audio;
              if (window.syncedAudio && priorAudio !== JSON.stringify(window.syncedAudio)) {
                window.profileSaves = (window.profileSaves || 0) + 1;
                return new Promise(resolve => {
                  window.finishProfileSync = () => resolve(Response.json({
                    ...pc.snapshot,configuration:cfg,catalog,protocol:1,revision:rev,catalogStamp:'catalog'}));
                });
              }
            }
            const info = route === 'status' ? {} : {...pc.snapshot,configuration:cfg,catalog};
            return Promise.resolve(new Response(JSON.stringify({...info,components,...window.fixtureCapabilities,
              ...(route === 'catalog' ? catalog : {}),protocol:1,revision:rev,catalogStamp:'catalog',
              mode:'https',session:'wayland',cursor:String(cursor)})));
          };
          const timer = window.setTimeout;
          window.setTimeout = (fn, delay) => timer(fn, delay === 45_000 ? 300 : delay === 4000 ? 500 : delay);
          location.hash = '#tools';
          return true;
        """)
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Settings')
        assert run("return location.hash") == '#settings'
        assert run("""const headings = [...document.querySelectorAll('main h2')].map(item => item.textContent);
          return ['Paired PCs','Appearance','Backup & reference','Host status','Action aliases','Individual profiles']
            .every(title => headings.includes(title));""") == 'true'
        run("""
          window.publishRemoteChange(false);
          for (const event of ['focus','pageshow','online']) window.dispatchEvent(new Event(event));
          return true;
        """)
        wait_for(lambda: run("""
          const store = await import('./storage.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const [pc] = await store.pcs();
          return pc.snapshot.revision?.startsWith('manager-') &&
            pc.snapshot.configuration.preferred === 'xbox' && pc.draft.preferred === 'xbox' &&
            Object.keys(pc.draft.controllers.steam).length === 1 && !pc.autoSync;
        """) == 'true')
        assert run("return !window.syncRequests.includes('sync')") == 'true'
        run("""
          [...document.querySelectorAll('label')].find(label => label.textContent.includes('Send saved edits automatically')).querySelector('input').checked = true;
          [...document.querySelectorAll('button')].find(button => button.textContent === 'Save PC settings').click();
          return true;
        """)
        wait_for(lambda: run('return window.changeSubscriptions > 0') == 'true')
        wait_for(lambda: run("return window.syncRequests.includes('sync')") == 'true')
        requests = json.loads(run('return JSON.stringify(window.syncRequests)'))
        assert requests.index('status') < requests.index('snapshot') < requests.index('sync'), requests
        wait_for(lambda: '02:00:00:00:00:07' in run('return document.querySelector("#wake-on-lan-info").textContent'))
        assert run("""const card = [...document.querySelectorAll('main h2')].find(h => h.textContent === 'Host status').parentElement;
          return !window.hostChecks && !document.querySelector('#host-status-report') &&
            !card.textContent.includes('Controller Input') && !card.querySelector('dl,pre');
        """) == 'true'
        run("[...document.querySelectorAll('button')].find(b => b.textContent === 'Check components and services').click();return true;")
        wait_for(lambda: run("return !!document.querySelector('#host-status-report[open]')") == 'true')
        assert run("""const report = document.querySelector('#host-status-report');
          const rows = [...report.querySelectorAll('dl > div')];
          return window.hostChecks === 1 &&
            [...report.querySelectorAll('h3')].map(h => h.textContent).join(',') === 'Components,BCM services,System dependencies,Wake on Controller' &&
            rows.find(r => r.querySelector('dt').textContent === 'Controller Input').querySelector('dd').textContent === 'Installed · Enabled' &&
            rows.find(r => r.querySelector('dt').textContent.startsWith('bcm-controller-gamepads.service')).querySelector('dd').textContent === 'Running' &&
            rows.find(r => r.querySelector('dt').textContent.startsWith('pipewire.service')).querySelector('dd').textContent === 'Stopped' &&
            rows.find(r => r.querySelector('dt').textContent === 'Fixture controller').querySelector('dd').textContent === 'Unsupported';
        """) == 'true'
        page.set_default_size(760,390)
        wait_for(lambda: run("return innerWidth > innerHeight") == 'true')
        assert run("""const report = document.querySelector('#host-status-report');
          const detail = report.querySelector('.host-status-details');
          return report.getBoundingClientRect().height <= innerHeight && detail.scrollHeight > detail.clientHeight &&
            detail.scrollWidth === detail.clientWidth;
        """) == 'true'
        page.set_default_size(390,760)
        wait_for(lambda: run("return innerWidth < innerHeight") == 'true')
        run("document.querySelector('#host-status-report button').click();return true;")
        wait_for(lambda: run("return !document.querySelector('#host-status-report')") == 'true')
        run("[...document.querySelectorAll('button')].find(button => button.textContent === 'Check aliases').click();return true;")
        wait_for(lambda: run("return document.querySelector('.alias-fields input')?.value") == 'Cycle')
        run("""
          const alias = document.querySelector('.alias-fields input');
          alias.value = 'Draft alias';
          alias.dispatchEvent(new Event('input',{bubbles:true}));
          [...document.querySelectorAll('button')].find(button => button.textContent === 'Save PC settings').click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#banner').textContent") == 'PC settings saved.')
        assert run("return document.querySelector('.alias-fields input')?.value") == 'Draft alias'
        assert run("""const editor = document.querySelector('#alias-editor');
          const close = [...editor.querySelectorAll('button')].find(b => b.textContent === 'Close');
          window.confirm = () => false;
          close.click();
          const preserved = !editor.hidden && editor.querySelector('input').value === 'Draft alias';
          window.confirm = () => true;
          close.click();
          return preserved && editor.hidden && !editor.firstChild && !document.querySelector('#host-status-report');
        """) == 'true'
        run("location.hash='#audio'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Actions')
        assert run("""const sections = [...document.querySelectorAll('details[data-action-category]')];
            return sections.map(section=>section.dataset.actionCategory).join(',') === 'audio,displays,steam,system,power,clipboard' &&
              sections.find(section=>section.dataset.actionCategory==='system').textContent.includes('Screen Lock') &&
              sections.find(section=>section.dataset.actionCategory==='displays').querySelector('summary').textContent === 'Display profiles and HDR' &&
              sections.every(section=>!section.open) &&
              new Set(sections.map(section=>section.querySelector('summary svg path').getAttribute('d'))).size === sections.length &&
              !document.querySelector('#navigation a[href="#audio"],#navigation a[href="#system"],#navigation a[href="#steam"]');
        """) == 'true'
        run("""document.querySelector('#search-actions').click();
          const search = document.querySelector('#action-search-dialog input');
          search.value = 'FixtureLegacyAlias';
          search.dispatchEvent(new Event('input'));
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#action-search-dialog .search-alias')?.textContent") == 'FixtureLegacyAlias')
        run("document.querySelector('#action-search-dialog .search-close').click();return true;")
        wait_for(lambda: run("return !document.querySelector('#action-search-dialog')") == 'true')
        run("""document.querySelector('[data-action-category=audio] summary').click();
            document.querySelector('[data-action-category=steam] summary').click();
            [...document.querySelectorAll('button')].find(b=>b.textContent === 'Scan audio outputs').click();
            return true;""")
        wait_for(lambda: run('return document.querySelector("main select option")?.textContent') == 'Fixture speakers')
        run("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch output').click();return true;")
        wait_for(lambda: run('return window.audioSelection') == 'fixture_sink')
        assert run("return document.querySelectorAll('.action-category[open]').length") == '2'
        run("publishCapabilities({componentEnabled:{steam:false}}); return true;")
        wait_for(lambda: run("return !document.querySelector('[data-action-category=steam]')") == 'true')
        assert run("return document.querySelector('[data-action-category=audio]').open") == 'true'
        run("publishCapabilities({componentEnabled:{steam:true}}); return true;")
        wait_for(lambda: run("return !!document.querySelector('[data-action-category=steam]:not([open])')") == 'true')
        run("location.hash='#displays'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Displays')
        assert run("""return [...document.querySelectorAll('#view h2')].slice(0,2).map(heading=>heading.textContent)
            .join(',') === 'Display Profiles,Connected Displays';""") == 'true'
        wait_for(lambda: 'Fixture TV' in run('return document.querySelector("#connected-displays")?.innerText'))
        run("""
          window.confirm = window.prompt = window.alert = () => { throw Error('Actions must not open a confirmation'); };
          [...document.querySelectorAll('#connected-displays button')].at(-1).click();
          return true;
        """)
        wait_for(lambda: run('return window.displaySelection') == 'card0-DP-2')
        wait_for(lambda: run('return document.querySelector("#connected-displays .item:last-child")?.innerText.includes("Primary")') == 'true')
        run("""
          [...document.querySelectorAll('button')].find(b => b.textContent === 'New profile').click();
          const editor = document.querySelector('main details');
          editor.querySelector('input').value = 'Living Room';
          const sound = [...editor.querySelectorAll('details')].find(d => d.querySelector('summary').textContent === 'Audio output');
          sound.open = true;
          const [behavior,device] = sound.querySelectorAll('select');
          behavior.value = 'device';
          behavior.dispatchEvent(new Event('change'));
          device.value = 'fixture_sink';
          device.dispatchEvent(new Event('change'));
          window.scrollTo(0,document.body.scrollHeight);
          if (scrollY <= 0) throw Error('Expected to scroll down to the profile editor.');
          [...editor.querySelectorAll('button')].find(b => b.textContent === 'Save profile').click();
          return true;
        """)
        wait_for(lambda: run('return window.syncedAudio?.target.sink_name') == 'fixture_sink')
        assert run("return window.profileSaves.toString()") == '1'
        assert run("return !document.querySelector('main details[open]') && scrollY === 0") == 'true'
        assert run("return document.querySelector('#banner').textContent") == 'Changes saved on this device.'
        assert run("return document.querySelector('[data-apply-profile]').disabled") == 'true'
        run("window.finishProfileSync();return true;")
        wait_for(lambda: run("return document.querySelector('[data-apply-profile]').disabled") == 'false')
        run("""
          window.rejectDisplayApply = true;
          const apply = document.querySelector('[data-apply-profile]');
          const profile = apply.closest('details');
          profile.open = true;
          profile.querySelector('details').open = true;
          window.scrollTo(0,document.body.scrollHeight);
          apply.click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#banner').textContent") == 'Fixture apply failed.')
        assert run("return document.querySelectorAll('main details[open]').length === 2 && scrollY > 0") == 'true'
        run("window.rejectDisplayApply = false;return true;")
        run("document.querySelector('[data-apply-profile]').click();return true;")
        wait_for(lambda: run("return window.appliedDisplay?.name") == 'Living Room')
        wait_for(lambda: run("return document.querySelector('#banner').textContent") == 'Profile applied.')
        assert run("return !document.querySelector('main details[open]') && scrollY === 0") == 'true'
        wait_for(lambda: run("return document.querySelector('#banner').textContent") == '')
        run("""
          window.holdDisplayApply = true;
          const apply = document.querySelector('[data-apply-profile]');
          const profile = apply.closest('details');
          if (apply.parentElement.tagName !== 'SUMMARY' || apply.getAttribute('aria-label') !== 'Apply Living Room')
            throw Error('Apply must remain next to the saved profile name.');
          if (profile.open) throw Error('Expected the editor to be closed.');
          apply.click();
          if (profile.open) throw Error('Apply opened the profile editor.');
          return true;
        """)
        wait_for(lambda: run("return typeof window.finishDisplayApply === 'function'") == 'true')
        run("location.hash='#system'; return true;")
        wait_for(lambda: run('return !!document.querySelector("[data-action-category=power] summary")') == 'true')
        run("document.querySelector('[data-action-category=power] summary').click(); window.finishDisplayApply();return true;")
        assert run("return document.querySelector('#banner').textContent") == ''
        run("[...document.querySelectorAll('[data-action-category=power] button')].find(b => b.textContent === 'Run').click();return true;")
        wait_for(lambda: run('return window.lastAction?.action') == 'power-0123456789ab')
        run("""
          location.hash = '#actions';
          return true;
        """)
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Actions')
        run("""
          document.querySelector('.masthead #search-actions').click();
          const search = document.querySelector('dialog input[type=search]');
          search.value = 'fixture power';
          search.dispatchEvent(new Event('input'));
          return true;
        """)
        assert 'Fixture power action' in run('return document.querySelector("dialog").innerText')
        run("""
          window.lastAction = null;
          document.querySelector('dialog [data-favorite]').click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('dialog [data-favorite]')?.getAttribute('aria-pressed')") == 'true')
        wait_for(lambda: run("return window.savedFavorite === true") == 'true')
        assert run("return window.lastAction === null && !!document.querySelector('dialog[open]')") == 'true'
        run("document.querySelector('dialog [data-favorite]').click();return true;")
        wait_for(lambda: run("return window.savedFavorite === false") == 'true')
        run("window.publishRemoteChange();return true;")
        wait_for(lambda: run("return document.querySelector('dialog [data-favorite]')?.getAttribute('aria-pressed')") == 'true')
        assert run("return document.querySelector('dialog input').value") == 'fixture power'
        page.set_default_size(760,390)
        wait_for(lambda: run("return innerWidth > innerHeight") == 'true')
        assert run("""
          const dialog = document.querySelector('#action-search-dialog');
          return dialog.clientWidth > innerWidth * .65 && dialog.scrollWidth === dialog.clientWidth;
        """) == 'true'
        page.set_default_size(390,760)
        wait_for(lambda: run("return innerWidth < innerHeight") == 'true')
        run("""
          window.restartRemoteFixture();
          window.dispatchEvent(new Event('online'));
          window.dispatchEvent(new Event('pageshow'));
          return true;
        """)
        run("""
          window.lastAction = null;
          [...document.querySelectorAll('dialog button')].find(button => button.textContent === 'Run').click();
          return true;
        """)
        wait_for(lambda: run('return window.lastAction?.action') == 'power-0123456789ab')
        run("""
          document.querySelector('#search-actions').click();
          const search = document.querySelector('dialog input[type=search]');
          search.value = 'clipboardsend';
          search.dispatchEvent(new Event('input'));
          [...document.querySelectorAll('dialog button')].find(button => button.textContent === 'Open Clipboard').click();
          const field = document.querySelector('#clipboard-text');
          field.value = 'Local draft';
          field.dispatchEvent(new Event('input'));
          document.querySelector('[aria-label="Clear text"]').click();
          return true;
        """)
        assert run("return document.querySelector('#clipboard-text').value") == ''
        assert run("return document.querySelector('[aria-label=\"Clear text\"]').disabled") == 'true'
        assert run("return !!document.querySelector('.masthead #pc-picker')") == 'false'
        run("location.hash='#dashboard';return true;")
        wait_for(lambda: 'Desktop Mode' in run("return document.querySelector('.pc-summary')?.innerText || ''"))
        assert 'Local HTTPS' in run("return document.querySelector('.pc-summary').innerText")
        assert run("return !document.querySelector('.metrics') && !!document.querySelector('.quick')") == 'true'
        run("location.hash='#displays'; return true;")
        wait_for(lambda: run('return document.querySelector("main h1")?.textContent') == 'Displays')
        run("""
          window.confirm = () => true;
          const profile = document.querySelector('[data-apply-profile]').closest('details');
          profile.open = true;
          profile.querySelector('details').open = true;
          window.scrollTo(0,document.body.scrollHeight);
          [...profile.querySelectorAll('button')].find(b => b.textContent === 'Delete').click();
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#banner').textContent") == 'Changes saved on this device.')
        assert run("return !document.querySelector('main details[open], [data-apply-profile]') && scrollY === 0") == 'true'
        keyboard_batches = json.loads(run(r"""
          const {DesktopKeyboard} = await import('./desktop-keyboard.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const batches = [], controller = new AbortController();
          const keyboard = new DesktopKeyboard(document,{
            send:async edits => batches.push(edits), state:()=>{}, forward:()=>{},
            error:message => {throw Error(message);}, signal:controller.signal,
          });
          if (!keyboard.toggle() || document.activeElement !== keyboard.input) throw Error('Proxy did not get focus');
          const type = (text,inputType='insertText',isComposing=false) => {
            keyboard.input.value = '\u200b'+text;
            keyboard.input.dispatchEvent(new InputEvent('input',{inputType,isComposing,bubbles:true}));
          };
          type('C');type('Ca');type('Caf');type('Cafe 42');
          await keyboard.flush();
          type('Café 42','insertReplacementText');
          await keyboard.flush();
          keyboard.input.dispatchEvent(new CompositionEvent('compositionstart'));
          type('Café 42 日','insertCompositionText',true);
          await keyboard.flush();
          if (batches.length !== 2) throw Error('Forwarded unfinished composition');
          keyboard.input.dispatchEvent(new CompositionEvent('compositionend'));
          type('Café 42 日本','insertCompositionText');
          await keyboard.flush();
          keyboard.input.dispatchEvent(new InputEvent('beforeinput',{inputType:'insertLineBreak',cancelable:true}));
          await keyboard.flush();
          type('x');type('','deleteContentBackward');
          await keyboard.flush();
          keyboard.input.dispatchEvent(new InputEvent('beforeinput',{inputType:'deleteContentBackward',cancelable:true}));
          await keyboard.flush();
          type('Voce: sì!','insertReplacementText');
          await keyboard.flush();
          keyboard.paste('\n--copy 😀');
          await keyboard.flush();
          keyboard.toggle();
          if (keyboard.active || document.activeElement === keyboard.input) throw Error('Proxy was not closed');
          controller.abort();
          return JSON.stringify(batches);
        """))
        assert keyboard_batches == [
            [{'erase':0,'text':'Cafe 42'}], [{'erase':4,'text':'é 42'}],
            [{'erase':0,'text':' 日本'}], [{'key':'Enter'}], [{'erase':1}],
            [{'erase':0,'text':'Voce: sì!'}], [{'erase':0,'text':'\n--copy 😀'}],
        ], keyboard_batches
        assert run("""
          const {playbackState} = await import('./desktop-audio.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          return playbackState({packets:10,samples:480,time:1},{packets:30,samples:1440,time:2}) === 'playing' &&
            playbackState({packets:10,samples:480,time:1},{packets:30,samples:480,time:2}) === 'stalled' &&
            playbackState({packets:10,samples:480,time:1},{packets:10,samples:480,time:1}) === 'waiting';
        """) == 'true'
        assert run("""
          const {desktopPage} = await import('./ui.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const {trackDesktopControls} = await import('./desktop-viewer.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          let stops = 0, keyboards = 0, recoveries = 0;
          const element = desktopPage({stop:() => stops++,keyboard:() => keyboards++,recover:() => recoveries++});
          document.body.append(element);
          element.querySelector('#desktop-recover').click();
          if (recoveries !== 1) throw Error('Saved display recovery action is unavailable');
          const stage = element.querySelector('#desktop-stage'); stage.hidden = false;
          const panel = stage.querySelector('#desktop-controls');
          const tab = stage.querySelector('#desktop-controls-toggle');
          const shield = stage.querySelector('#desktop-controls-shield');
          const shortcuts = stage.querySelector('#desktop-shortcuts');
          const area = stage.querySelector('#desktop-controls-area');
          area.getBoundingClientRect = () => ({left:0,top:0,width:400,height:700});
          localStorage.removeItem('bcm-stream-tools-position');
          const aborter = new AbortController();
          trackDesktopControls(stage,aborter.signal);
          const emit = (type,x,y,pointerType='touch') => tab.dispatchEvent(new PointerEvent(type,{
            bubbles:true,cancelable:true,pointerId:8,isPrimary:true,clientX:x,clientY:y,pointerType,
          }));
          const click = () => tab.dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1}));
          const open = () => area.dataset.view === 'shortcuts';
          if (area.dataset.edge !== 'left' || area.style.getPropertyValue('--control-y') !== '350px')
            throw Error('Unexpected default controls position');
          emit('pointerdown',24,350); emit('pointerup',24,350); click();
          if (!open() || shortcuts.children.length !== 3 || shortcuts.inert || shield.hidden) throw Error('Tap did not open three controls');
          click();
          if (open() || !shortcuts.inert) throw Error('Second tap did not close the controls');
          click(); shield.click();
          if (open() || !shield.hidden) throw Error('Outside tap did not close the controls');
          emit('pointerdown',24,350); emit('pointercancel',24,350); click();
          if (open()) throw Error('A cancelled drag opened the controls');
          emit('pointerdown',24,350);
          await new Promise(resolve=>setTimeout(resolve,370));
          emit('pointerup',24,350); click();
          if (open()) throw Error('A stationary long press opened the controls');
          emit('pointerdown',24,350);
          await new Promise(resolve=>setTimeout(resolve,370));
          emit('pointermove',380,240); emit('pointerup',380,240); click();
          if (open() || area.dataset.edge !== 'right' || stops || keyboards) throw Error('Touch drag activated a shortcut or missed the edge');
          emit('pointerdown',376,240,'mouse');
          await new Promise(resolve=>setTimeout(resolve,370));
          emit('pointermove',210,15,'mouse'); emit('pointerup',210,15); click();
          if (open() || area.dataset.edge !== 'top') throw Error('Mouse drag did not dock on top');
          aborter.abort();
          const resumed = new AbortController();
          trackDesktopControls(stage,resumed.signal);
          if (area.dataset.edge !== 'top' || area.style.getPropertyValue('--control-x') !== '210px') throw Error('Position was not restored');
          area.getBoundingClientRect = () => ({left:0,top:0,width:700,height:290});
          stage.dispatchEvent(new Event('desktop-viewport'));
          if (area.style.getPropertyValue('--control-x') !== '367.5px') throw Error('Rotation did not preserve the position on the edge');
          document.dispatchEvent(new KeyboardEvent('keydown',{code:'F10',ctrlKey:true,shiftKey:true}));
          if (!open()) throw Error('Keyboard shortcut did not open the controls');
          stage.querySelector('#desktop-settings').click();
          if (panel.hidden || panel.querySelector('#desktop-stop,#desktop-keyboard') || !panel.querySelector('#desktop-fullscreen'))
            throw Error('Streaming Settings lost tools or duplicated a shortcut');
          shield.click(); click(); stage.querySelector('#desktop-keyboard').click();
          stage.querySelector('#desktop-stop').click();
          if (keyboards !== 1 || stops !== 1) throw Error('Floating buttons did not use the existing handlers');
          resumed.abort();
          const closed = panel.hidden && shortcuts.inert && shield.hidden;
          element.remove();
          return closed;
        """) == 'true'
        assert run("""
          const {desktopPage} = await import('./ui.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const {desktopPan} = await import('./desktop-viewer.js?b=' + document.querySelector('meta[name="bcm-remote-build"]').content);
          const element = desktopPage({});
          document.body.append(element);
          const stage = element.querySelector('#desktop-stage'); stage.hidden = false;
          stage.querySelector('#desktop-controls-area').getBoundingClientRect = () => ({top:0,height:350});
          const pan = stage.querySelector('#desktop-pan');
          pan.setPointerCapture = () => {};
          const iframe = document.createElement('iframe');
          stage.querySelector('#desktop-viewer').append(iframe);
          iframe.getBoundingClientRect = () => ({top:0,width:400,height:750});
          const controller = new AbortController();
          const move = desktopPan(stage,controller.signal,{close(){}});
          move.attach(iframe,controller.signal);
          stage.classList.add('desktop-keyboard-open');
          move.toggle();
          const emit = (type,x,y) => pan.dispatchEvent(new PointerEvent(type,{
            bubbles:true,cancelable:true,isPrimary:true,pointerId:4,button:0,clientX:x,clientY:y,
          }));
          emit('pointerdown',180,300); emit('pointermove',250,180); emit('pointerup',250,180);
          const css = iframe.contentDocument.documentElement.style;
          if (css.getPropertyValue('--view-x') !== '70px' || css.getPropertyValue('--view-y') !== '-120px')
            throw Error('Move View did not translate the viewer');
          if (stage.querySelector('#desktop-reset-view').hidden) throw Error('No reset for shifted viewer');
          stage.classList.remove('desktop-keyboard-open');
          stage.dispatchEvent(new Event('keyboard-visibility'));
          if (css.getPropertyValue('--view-y') !== '0px') throw Error('Keyboard dismissal did not restore the view');
          move.toggle();
          if (!pan.hidden) throw Error('Local drag layer blocked remote inputs after leaving Move View');
          controller.abort();
          element.remove();
          return true;
        """) == 'true'
        assert run("""
          const build = document.querySelector('meta[name="bcm-remote-build"]').content;
          const {fileTransferPage} = await import('./ui.js?b=' + build);
          const endpoint = location.origin;
          const pc = {endpoint,device:'a'.repeat(32),token:'z'.repeat(43),scopes:['clipboard','file-transfer']};
          const file = {id:'b'.repeat(32), name:'Résumé.pdf', size:4, created:1700000000};
          let declined = false, holds = 0, uploaded = '';
          const originalFetch = window.fetch;
          const originalXHR = window.XMLHttpRequest;
          window.fetch = (url, opts) => {
            if (url === endpoint+'/bcm/v1/file-decline') {
              declined = JSON.parse(opts.body).id === file.id;
              return Promise.resolve(Response.json({state:'declined'}));
            }
            return originalFetch(url,opts);
          };
          window.XMLHttpRequest = class extends EventTarget {
            upload = new EventTarget();
            open(method,url) { this.url = url; }
            setRequestHeader() {}
            async send(file) {
              uploaded = await file.text();
              this.response = {state:'completed',name:file.name};
              this.status = 200;
              this.dispatchEvent(new Event('load'));
            }
          };
          const element = fileTransferPage(pc,{connection:'Online',fileTransfer:true,incomingFiles:[file]},{
            holdUpdate:()=>{holds++; return ()=>holds--;},
            filesChanged:()=>element.querySelector('#file-transfer-panel').dispatchEvent(
              new CustomEvent('filechange',{detail:{connection:'Online',fileTransfer:true,incomingFiles:[]}})),
          });
          document.body.append(element);
          try {
            const panel = element.querySelector('#file-transfer-panel');
            if (!panel.querySelector('#incoming-files').textContent.includes('Résumé.pdf')) return false;
            const button = name => [...panel.querySelectorAll('button')].find(item => item.textContent === name);
            button('Decline').click();
            await Promise.resolve();
            await Promise.resolve();
            const files = new DataTransfer();
            files.items.add(new File(['sample'],'selected.txt'));
            const chooser = panel.querySelector('#transfer-files');
            chooser.files = files.files;
            chooser.dispatchEvent(new Event('change'));
            if (!panel.hasSelectedFiles || button('Send Files').disabled) return false;
            button('Send Files').click();
            for (let tries = 0; holds && tries < 15; tries++) await new Promise(resolve=>setTimeout(resolve,20));
            return declined && uploaded === 'sample' && !panel.hasSelectedFiles && holds === 0;
          } finally {
            element.remove();
            window.fetch = originalFetch;
            window.XMLHttpRequest = originalXHR;
          }
        """) == 'true'
        assert run("""
          const build = document.querySelector('meta[name="bcm-remote-build"]').content;
          const {fileTransferPage,permittedSection} = await import('./ui.js?b=' + build);
          const endpoint = location.origin;
          const original = window.fetch;
          const nativeClick = HTMLAnchorElement.prototype.click;
          const bytes = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aHs8AAAAASUVORK5CYII='), c=>c.charCodeAt(0));
          const id = 'c'.repeat(32);
          const path = '/bcm/v1/file-download/'+id;
          const url = location.href;
          let attachment;
          HTMLAnchorElement.prototype.click = function() { attachment = [this.pathname,this.target,this.download]; };
          window.fetch = async (target,options) => {
            if (target === endpoint+'/bcm/v1/file-ticket') return Response.json({path});
            if (target === path) return new Response(bytes);
            return original(target,options);
          };
          const element = fileTransferPage({endpoint,scopes:['file-transfer'],device:'a'.repeat(32),token:'z'.repeat(43)},
            {connection:'Online',fileTransfer:true,incomingFiles:[{id,name:'Photo.png',size:bytes.length,created:1700000000}]},{});
          document.body.append(element);
          try {
            const paired = {scopes:['clipboard','remote-input']};
            if (permittedSection('file-transfer',paired,{clipboard:false,fileTransfer:false},false)) return false;
            if (!permittedSection('clipboard',paired,{clipboard:true},false)) return false;
            if (element.querySelector('h1').textContent !== 'File Transfer' || element.querySelector('#clipboard-text')) return false;
            const download = [...element.querySelectorAll('button')].find(item=>item.textContent==='Download');
            download.click();
            const dialog = document.querySelector('.file-preview[open]');
            if (!dialog || location.href!==url) return false;
            for(let attempt=0;attempt<15&&!dialog.querySelector('img');attempt++)
              await new Promise(resolve=>setTimeout(resolve,20));
            if (!dialog.querySelector('img[src^="blob:"]')) return false;
            const buttons = [...dialog.querySelectorAll('button')];
            const save = buttons.find(item=>item.textContent==='Share or Save File');
            if (buttons.length !== 2 || !save) return false;
            save.click();
            for(let attempt=0;attempt<15&&!attachment;attempt++)
              await new Promise(resolve=>setTimeout(resolve,20));
            if (attachment?.join('|') !== path+'|bcm-file-download-frame|Photo.png' || dialog.querySelector('a')) return false;
            const back = [...dialog.querySelectorAll('button')].find(item=>item.textContent==='Back to BCM Remote');
            back.click();
            await new Promise(resolve=>setTimeout(resolve,50));
            return location.href===url&&!document.querySelector('.file-preview')&&document.activeElement===download;
          } finally {
            element.remove();
            window.fetch=original;
            HTMLAnchorElement.prototype.click=nativeClick;
          }
        """) == 'true'
        run("""
          publishCapabilities({clipboard:false,fileTransfer:true,incomingCount:0});
          return true;
        """)
        wait_for(lambda: run("""return !!document.querySelector('#navigation a[href="#file-transfer"]');""") == 'true')
        run("location.hash = '#file-transfer';return true;")
        wait_for(lambda: run("""return document.querySelector('#view h1')?.textContent === 'File Transfer' &&
          !!document.querySelector('#file-transfer-panel') && !document.querySelector('#clipboard-text');""") == 'true')
        run("publishCapabilities({clipboard:false,fileTransfer:false});return true;")
        wait_for(lambda: run("""return document.querySelector('#view h1')?.textContent === 'Dashboard' &&
          !document.querySelector('#navigation a[href="#file-transfer"]');""") == 'true')
        run("publishCapabilities({clipboard:true,fileTransfer:false});return true;")
        wait_for(lambda: run("""return document.querySelector('#navigation a[href="#clipboard"]')?.textContent""") == 'Clipboard')
        assert run("""
          const build=document.querySelector('meta[name="bcm-remote-build"]').content;
          const {clipboardPage,remoteInputPage}=await import('./ui.js?b='+build);
          const pc={endpoint:location.origin,device:'a'.repeat(32),token:'z'.repeat(43),scopes:['clipboard','remote-input']};
          const requests=[];
          const page=clipboardPage(pc,{connection:'Online',clipboard:true,
            components:{clipboard:true,'remote-input':true},remoteInputReady:true},
            {connect:()=>{},disconnect:()=>{},send:()=>true,
              clipboard:async(_pc,operation,text)=>(requests.push({operation,text}),{message:'sent'}),
              holdUpdate:()=>()=>{},editorChanged:()=>{}});
          document.body.append(page);
          page.querySelector('#clipboard-text').value='Keep Clipboard working';
          page.querySelector('#clipboard-text').dispatchEvent(new Event('input',{bubbles:true}));
          [...page.querySelectorAll('button')].find(button=>button.textContent==='Send Text to PC').click();
          for(let attempt=0;attempt<10&&!requests.length;attempt++) await Promise.resolve();
          const input=remoteInputPage(pc,{connection:'Online',components:{'remote-input':true},remoteInputReady:true},{});
          const okay=page.querySelector('#clipboard-text')&&!page.querySelector('#remote-touchpad')&&
            input.querySelector('#remote-touchpad')&&!input.querySelector('#clipboard-text')&&
            requests[0]?.operation==='insert'&&
            requests[0]?.text==='Keep Clipboard working'&&
            page.querySelector('h1').textContent==='Clipboard';
          page.remove();
          return okay;
        """) == 'true'
        assert run("""
          const build=document.querySelector('meta[name="bcm-remote-build"]').content;
          const {remoteInputPage}=await import('./ui.js?b='+build);
          const sent=[];
          const preferences=[];
          const pc={endpoint:location.origin,device:'a'.repeat(32),token:'z'.repeat(43),scopes:['remote-input']};
          const page=remoteInputPage(pc,{connection:'Online',components:{'remote-input':true},remoteInputReady:true},
            {connect:()=>{},disconnect:()=>{},send:event=>(sent.push(event),true),
              pointerSensitivity:(_pc,value,commit)=>preferences.push([value,commit])});
          document.body.append(page);
          const pad=page.querySelector('#remote-touchpad');
          pad.setPointerCapture=()=>{};pad.releasePointerCapture=()=>{};
          const pointer=(type,id,x,y)=>pad.dispatchEvent(new PointerEvent(type,{pointerId:id,pointerType:'touch',
            clientX:x,clientY:y,button:0,bubbles:true,cancelable:true}));
          pointer('pointerdown',1,20,20);pointer('pointermove',1,34,25);pointer('pointerup',1,34,25);
          const slider=page.querySelector('#remote-input-sensitivity');
          const setSensitivity=value=>{
            slider.value=value;
            slider.dispatchEvent(new Event('input'));
            slider.dispatchEvent(new Event('change'));
          };
          setSensitivity(3);
          pointer('pointerdown',5,20,20);pointer('pointermove',5,34,25);pointer('pointerup',5,34,25);
          if (getComputedStyle(slider).paddingInlineStart!=='0px' ||
              slider.style.getPropertyValue('--range-position')!=='1' ||
              page.querySelector('output').value!=='3×')return false;
          setSensitivity(.5);
          pointer('pointerdown',6,20,20);pointer('pointermove',6,34,26);pointer('pointerup',6,34,26);
          if (slider.style.getPropertyValue('--range-position')!=='0' ||
              slider.getAttribute('aria-valuetext')!=='0.5 times' ||
              JSON.stringify(preferences.filter(([,commit])=>commit))!=='[[3,true],[0.5,true]]')return false;
          pointer('pointerdown',2,45,45);pointer('pointerup',2,45,45);
          pointer('pointerdown',3,20,80);pointer('pointerdown',4,50,80);
          pointer('pointermove',4,50,20);pointer('pointerup',4,50,20);pointer('pointerup',3,20,80);
          page.querySelector('#remote-input-keyboard-toggle').click();
          if (page.querySelector('[data-key-group="Windows"]') ||
              page.querySelectorAll('[data-key-group="Function"] [data-key^="F"]').length!==12)return false;
          page.querySelector('[aria-label="Ctrl"]').click();page.querySelector('[aria-label="C"]').click();
          page.querySelector('[aria-label="Super"]').click();page.querySelector('[aria-label="E"]').click();
          page.querySelector('[aria-label="Ctrl"]').click();
          page.querySelector('[data-mode="device"]').click();
          if (page.querySelector('[aria-label="Ctrl"]').getAttribute('aria-pressed')!=='false')return false;
          const native=page.querySelector('#remote-device-keyboard');
          native.dispatchEvent(new CompositionEvent('compositionstart'));
          native.value='Éé';
          native.dispatchEvent(new InputEvent('input',{isComposing:true}));
          if (sent.some(event=>event.type==='text')) return false;
          native.dispatchEvent(new CompositionEvent('compositionend'));
          native.value='É';
          native.dispatchEvent(new InputEvent('input'));
          page.querySelector('[data-mode="system"]').click();
          const right=[...page.querySelectorAll('button')].find(button=>button.textContent==='Right click');right.click();
          const gestureOK=sent.some(event=>event.type==='move'&&event.dx===14&&event.dy===5)&&
            sent.some(event=>event.type==='move'&&event.dx===42&&event.dy===15)&&
            sent.some(event=>event.type==='move'&&event.dx===7&&event.dy===3)&&
            sent.some(event=>event.type==='click'&&event.button==='left')&&
            sent.some(event=>event.type==='scroll'&&event.delta===1)&&
            sent.some(event=>event.type==='key'&&event.keys.join(',')==='LEFTCTRL,C')&&
            sent.some(event=>event.type==='key'&&event.keys.join(',')==='LEFTMETA,E')&&
            sent.some(event=>event.type==='click'&&event.button==='right')&&
            sent.some(event=>event.type==='text'&&event.text==='Éé'&&event.erase===0)&&
            sent.some(event=>event.type==='text'&&event.text===''&&event.erase===1);
          page.remove();
          if(!gestureOK)return false;

          const {RemoteInputSession}=await import('./remote-input.js?b='+build);
          const nativeFetch=window.fetch,nativeWebSocket=window.WebSocket;
          let session;
          class FakeSocket extends EventTarget {
            static OPEN=1;static CLOSING=2;
            constructor(url,protocols){super();this.url=url;this.protocols=protocols;this.protocol=protocols[0];this.readyState=0;this.sent=[];
              queueMicrotask(()=>{this.readyState=1;this.dispatchEvent(new Event('open'));
                this.dispatchEvent(new MessageEvent('message',{data:'{\"type\":\"ready\"}'}));});}
            send(value){this.sent.push(value)}
            close(){this.readyState=3;this.dispatchEvent(new Event('close'))}
          }
          window.fetch=(url,options)=>url===pc.endpoint+'/bcm/v1/status' ?
            Promise.resolve(Response.json({protocol:1,components:{'remote-input':true},remoteInputReady:true,scopes:['remote-input']})) :
            nativeFetch(url,options);
          window.WebSocket=FakeSocket;
          try {
            session=new RemoteInputSession(pc,()=>{});
            await session.connect();
            if(session.state!=='Connected'||session.socket.protocols[0]!=='bcm-remote-input-v1'||
              !session.socket.protocols[1].startsWith('bcm-auth.')||session.socket.url.includes(pc.token))return false;
            if(!session.send({type:'click',button:'left'})||JSON.parse(session.socket.sent[0]).button!=='left')return false;
            const first=session.socket;
            first.close();
            if(session.state!=='Reconnecting'||session.send({type:'key',keys:['A']}))return false;
            for(let attempt=0;attempt<30&&session.state!=='Connected';attempt++)
              await new Promise(resolve=>setTimeout(resolve,35));
            if(session.state!=='Connected'||session.socket===first||session.socket.sent.length)return false;
            session.suspend();
            await Promise.all([session.resume(),session.resume()]);
            if(session.state!=='Connected'||session.socket.sent.length)return false;
            session.disconnect();
            return session.state==='Disconnected';
          } finally {session?.disconnect();window.fetch=nativeFetch;window.WebSocket=nativeWebSocket;}
        """) == 'true'
        run("""
          const storage=await import('./storage.js?b='+document.querySelector('meta[name="bcm-remote-build"]').content);
          const [pc]=await storage.pcs();
          const components={...pc.snapshot.components,'remote-input':true,clipboard:true};
          const scopes=[...new Set([...pc.scopes,'remote-input'])];
          await storage.putPC({...pc,scopes,snapshot:{...pc.snapshot,components}});
          publishCapabilities({components,scopes,remoteInputReady:true,clipboard:true});
          return true;
        """)
        wait_for(lambda: run("""return !!document.querySelector('#navigation a[href="#remote-input"]')""") == 'true')
        run("location.hash='#remote-input';return true;")
        wait_for(lambda: run("return document.querySelector('#remote-input-sensitivity')?.value") == '1')
        run("""
          const slider=document.querySelector('#remote-input-sensitivity');
          slider.value='2.25';slider.dispatchEvent(new Event('input'));slider.dispatchEvent(new Event('change'));
          return true;
        """)
        wait_for(lambda: run("""
          const storage=await import('./storage.js?b='+document.querySelector('meta[name="bcm-remote-build"]').content);
          return await storage.getSetting('pointer-sensitivity:'+(await storage.pcs())[0].id);
        """) == '2.25')
        for width,height,theme in [(390,760,'light'),(760,390,'dark'),(960,720,'light')]:
            page.set_default_size(width,height)
            wait_for(lambda: run(f"return (innerWidth > innerHeight)==={'true' if width>height else 'false'}") == 'true')
            assert run(f"""
              document.documentElement.dataset.theme={json.dumps(theme)};
              document.querySelector('.remote-pointer-settings').open=true;
              const slider=document.querySelector('#remote-input-sensitivity');
              return slider.value==='2.25' && slider.offsetWidth>150 &&
                document.documentElement.scrollWidth <= innerWidth &&
                document.querySelector('#remote-touchpad').getBoundingClientRect().bottom <= innerHeight &&
                document.querySelector('#remote-input-keyboard-toggle').getBoundingClientRect().bottom <= innerHeight &&
                document.querySelector('#remote-input-device-toggle').getBoundingClientRect().bottom <= innerHeight;
            """) == 'true'
        if os.name == 'posix' and os.environ.get('GDK_BACKEND') == 'x11' and shutil.which('xdotool'):
            wait_for(lambda: run('return innerWidth >= 940 && innerHeight >= 690') == 'true')
            gi.require_version('GdkX11','4.0')
            from gi.repository import GdkX11
            surface = page.get_surface()
            if isinstance(surface,GdkX11.X11Surface):
                view.grab_focus()
                left,right,y = json.loads(run("""
                  const slider=document.querySelector('#remote-input-sensitivity');
                  slider.scrollIntoView({block:'center',behavior:'instant'});
                  const {left,right,top,height}=slider.getBoundingClientRect();
                  return JSON.stringify([Math.ceil(left+2),Math.floor(right-2),Math.round(top+height/2)]);
                """))
                for position,value in [(left,'0.5'),(right,'3')]:
                    subprocess.run(['xdotool','mousemove','--window',str(surface.get_xid()),
                                    str(position),str(y),'click','1'],check=True,timeout=5)
                    wait_for(lambda: run("return document.querySelector('#remote-input-sensitivity')?.value") == value)
                run("""
                  const slider=document.querySelector('#remote-input-sensitivity');
                  slider.value='2.25';slider.dispatchEvent(new Event('input'));
                  slider.dispatchEvent(new Event('change'));
                  return true;
                """)
                print('WebKitGTK accepted native X11 pointer clicks at both ends of the sensitivity track.')
        run("location.hash='#dashboard';return true;")
        wait_for(lambda: run("return document.querySelector('#view h1')?.textContent") == 'Dashboard')
        run("location.hash='#remote-input';return true;")
        wait_for(lambda: run("return document.querySelector('#remote-input-sensitivity')?.value") == '2.25')
        view.reload()
        wait_for(lambda: run("return document.querySelector('#remote-input-sensitivity')?.value") == '2.25')
        print('WebKitGTK verified pointer sensitivity at both ends, real movement scaling and IndexedDB persistence.')
        print('WebKitGTK verified Remote Input touch gestures, modifier keyboard events and authenticated session lifecycle.')
        print('WebKitGTK verified live File Transfer and Clipboard availability, selection, upload state, incoming decline and the single save action.')
        print('WebKitGTK verified display profile confirmations, in-app QR scanning, clipboard controls, direct display, action and audio selection, offline launch and independent drafts.')
        print('WebKitGTK verified native keyboard editing, audio progress diagnostics, HTTPS QR photo recovery, floating streaming controls and local view panning.')
        page.destroy()


if __name__ == '__main__':
    main()
