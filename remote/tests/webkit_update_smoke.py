"""Exercise a same-origin PWA upgrade in one isolated WebKitGTK profile."""
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from zipfile import ZipFile

from webkit_smoke import Gio, GLib, Gtk, WebKit, wait_for

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'sources')]
from remote.build import VERSION, site_files
from release_manager import REMOTE_ASSETS
from remote_access import authorize, digest
import remote_access

MAJOR, MINOR, PATCH = map(int, VERSION.split('.'))
PREVIOUS = f'{MAJOR}.{MINOR}.{max(0,PATCH-1)}'


class Fixture:
    def __init__(self, bundle):
        self.bundle = bundle
        self.manager = PREVIOUS
        self.counts = Counter()
        self.stopping = threading.Event()
        self.stopped = threading.Event()
        self.replacing = threading.Event()
        self.replaced = threading.Event()
        self.offline = False
        self.recovery = 'clear'
        self.device = '1'*32
        self.token = 'a'*43
        self.scopes = ['control','streaming','clipboard']
        self.record = {self.device:{'name':'Fixture browser','digest':digest(self.token),
                                    'scopes':self.scopes,'realm':'https'}}

    def publish(self, bundle):
        self.bundle = bundle
        self.manager = VERSION

    def handler(self):
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def reply(self, body, mime='application/json', code=200):
                if isinstance(body, dict):
                    body = json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if fixture.offline:
                    return self.reply({'error':'Fixture host unavailable'}, code=503)
                path = urlsplit(self.path).path.removeprefix('/') or 'index.html'
                fixture.counts[path] += 1
                if path in fixture.bundle and path in REMOTE_ASSETS:
                    return self.reply(fixture.bundle[path], REMOTE_ASSETS[path])
                if path == 'bcm-desktop/stream.html':
                    return self.reply(b'<title>Viewer fixture</title><video></video>', 'text/html')
                self.api(path)

            def do_POST(self):
                path = self.path.removeprefix('/')
                fixture.counts[path] += 1
                self.api(path, json.loads(self.rfile.read(int(self.headers['Content-Length']))))

            def api(self, path, body=None):
                try:
                    authorize(self.headers.get('Authorization',''))
                except PermissionError:
                    return self.reply({'error':'Denied'}, code=401)
                if path == 'bcm/v1/status':
                    return self.reply({'protocol':1,'manager':fixture.manager,'desktop':True,
                                       'scopes':fixture.scopes,'session':'wayland','mode':'https',
                                       'displayRecovery':fixture.recovery})
                if path == 'bcm/v1/desktop-displays':
                    return self.reply({'displays':[],'layouts':{'adaptive':True,'profiles':['Fixture']},
                                       'displayRecovery':fixture.recovery,'recoveryPending':fixture.recovery!='clear'})
                if path == 'bcm/v1/desktop-recover':
                    return self.reply({'error':'Fixture could not verify the display layout'},code=422)
                if path == 'bcm/v1/desktop-keep-layout':
                    if body.get('confirmed') is not True:
                        return self.reply({'error':'Expected confirmation'},code=422)
                    fixture.recovery = 'clear'
                    return self.reply({'displayRecovery':'clear','recoveryPending':False})
                if path == 'bcm/v1/desktop-start':
                    if body.get('replaceLease'):
                        fixture.replacing.set()
                        if not fixture.replaced.wait(8):
                            return self.reply({'error':'Replacement timed out'},code=503)
                    return self.reply({'path':'/bcm-desktop/stream.html?fixture=1','lease':'fixture'})
                if path == 'bcm/v1/desktop-refresh':
                    return self.reply({'active':True})
                if path == 'bcm/v1/desktop-stop':
                    fixture.stopping.set()
                    if fixture.stopped.wait(8):
                        return self.reply({'active':False,'recoveryPending':False})
                    return self.reply({'error':'Stop timed out'},code=503)
                return self.reply({'error':'Not found'},code=404)

        return Handler

    @contextmanager
    def server(self, directory):
        class LocalTLS(ThreadingHTTPServer):
            address_family = socket.AF_INET6
        cert, key = directory/'fixture.crt', directory/'fixture.key'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                        '-subj','/CN=localhost.localdomain','-addext','subjectAltName=DNS:localhost.localdomain',
                        '-out',str(cert),'-keyout',str(key)],check=True,capture_output=True)
        with LocalTLS(('::1',0), self.handler()) as server:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert,key)
            server.socket = tls.wrap_socket(server.socket,server_side=True)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            session = WebKit.NetworkSession.new(str(directory/'data'),str(directory/'cache'))
            session.allow_tls_certificate_for_host(Gio.TlsCertificate.new_from_file(str(cert)),'localhost.localdomain')
            try:
                yield f'https://localhost.localdomain:{server.server_port}/', session
            finally:
                self.stopped.set()
                self.replaced.set()
                server.shutdown()


class Browser:
    def __init__(self, session, url):
        self.view = WebKit.WebView(network_session=session)
        self.window = Gtk.Window(default_width=390, default_height=760)
        self.window.set_child(self.view)
        self.window.present()
        self.view.load_uri(url)

    def js(self, script):
        result = []
        def complete(widget, reply):
            try:
                result.append(widget.call_async_javascript_function_finish(reply).to_string())
            except GLib.Error as error:
                result.append(error)
        self.view.call_async_javascript_function(script,-1,None,None,None,None,complete)
        wait_for(lambda: result)
        if isinstance(result[0],Exception):
            raise result[0]
        return result[0]

    def loaded(self):
        wait_for(lambda: self.js('return !!navigator.serviceWorker?.controller && document.querySelector("#view h1")?.textContent === "Dashboard"') == 'true')

    def version(self):
        return self.js('return document.querySelector(\'meta[name="bcm-remote-version"]\')?.content')

    def page(self, route, heading):
        self.js(f'location.hash={json.dumps(route)}; return true')
        wait_for(lambda: self.js('return document.querySelector("#view h1")?.textContent') == heading)


def run(legacy=None):
    first, second = site_files(PREVIOUS), site_files(VERSION)
    if legacy:
        with ZipFile(legacy) as package:
            pyz = next(name for name in package.namelist() if name.endswith('.pyz'))
            with ZipFile(io.BytesIO(package.read(pyz))) as release:
                first = {name.removeprefix('BCM-Remote/'):release.read(name)
                         for name in release.namelist() if name.startswith('BCM-Remote/')}
    identity = {'id':'./bcm-remote','start_url':'./','scope':'./'}
    for bundle in (first,second):
        manifest = json.loads(bundle['manifest.webmanifest'])
        assert {key:manifest[key] for key in identity} == identity
    fixture = Fixture(first)
    if legacy:
        fixture.manager = re.search(rb'name="bcm-remote-version" content="([^"]+)"',first['index.html'])[1].decode()
    previous_version = fixture.manager
    expected_build = re.search(rb'name="bcm-remote-build" content="([^"]+)"',second['index.html'])[1].decode()
    read_build = 'return document.querySelector(\'meta[name="bcm-remote-build"]\')?.content'
    # WebKit's network process can still close cache files as the views exit.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        remote_access.DEVICES = Path(work)/'remote-devices.json'
        remote_access.DEVICES.write_text(json.dumps(fixture.record))
        remote_access.DEVICES.chmod(0o600)
        with fixture.server(Path(work)) as (url, session):
            web = Browser(session,url)
            web.loaded()
            settings = {'name':'Paired fixture','device':fixture.device,'token':fixture.token,
                        'scopes':fixture.scopes,'autoSync':False,'quickAccess':['clipboard','desktop'],
                        'draft':{'favorites':{'action:test':True}}}
            web.js('const pc = '+json.dumps(settings)+''';
                const build = document.querySelector('meta[name="bcm-remote-build"]')?.content;
                const storage = await import('./storage.js' + (build ? '?b=' + build : ''));
                await storage.putPC({...pc,id:'fixture',endpoint:location.origin});
                await storage.putSetting('theme','dark');
                await storage.putSetting('selected','fixture');
                await storage.putSetting('pointer-sensitivity:fixture',2.75);
                localStorage.setItem('bcm-stream-tools-position','fixture');
                await caches.open('another-application');
                return true;
            ''')
            web.view.reload()
            wait_for(lambda: fixture.counts['bcm/v1/status'] >= 1)
            if legacy:
                fixture.publish(second)
                web.view.reload()
                wait_for(lambda: web.js(read_build) == expected_build or web.js(
                    'return !!(await navigator.serviceWorker?.getRegistration())?.waiting') == 'true')
                if web.js(read_build) != expected_build:
                    web.view.load_uri('about:blank')
                    wait_for(lambda: not web.view.is_loading() and web.view.get_uri() == 'about:blank')
                    web.window.close()
                    web = Browser(session,url)
            else:
                editor = Browser(session,url)
                editor.loaded()
                editor.page('#clipboard','Clipboard')
                editor.js("""const input = document.getElementById('clipboard-text');
                    input.value = 'draft survives the update';
                    input.dispatchEvent(new Event('input',{bubbles:true}));
                    return true;""")
                web.js('globalThis.RTCPeerConnection ??= class {}; return true')
                web.page('#desktop','Remote Desktop')
                wait_for(lambda: web.js('return document.getElementById("desktop-start").disabled') == 'false')
                web.js('document.getElementById("desktop-start").click(); return true')
                video = 'document.querySelector("iframe.desktop-stream")?.contentDocument?.querySelector("video")'
                wait_for(lambda: web.js(f'return !!({video})') == 'true')
                web.js(f'Object.defineProperty({video},"readyState",{{value:2}}); return true')
                wait_for(lambda: web.js('return !document.getElementById("desktop-apply-quality").disabled') == 'true')
                web.js('document.getElementById("desktop-fps").value = "60";'
                       'document.getElementById("desktop-apply-quality").click(); return true')
                wait_for(fixture.replacing.is_set)
                fixture.publish(second)
                web.js("""Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
                    document.dispatchEvent(new Event('visibilitychange'));
                    delete document.visibilityState;
                    document.dispatchEvent(new Event('visibilitychange'));
                    return true;""")
                wait_for(lambda: web.js('return !!(await navigator.serviceWorker.getRegistration()).waiting') == 'true')
                assert web.version() == editor.version() == PREVIOUS
                assert editor.js('return document.getElementById("clipboard-text").value') == 'draft survives the update'
                assert fixture.counts['bcm/v1/desktop-stop'] == 0
                web.js('document.getElementById("desktop-stop").click(); return true')
                assert not fixture.stopping.is_set()
                assert web.js('return document.getElementById("desktop-start").disabled') == 'true'
                fixture.replaced.set()
                wait_for(fixture.stopping.is_set)
                assert web.version() == PREVIOUS
                fixture.stopped.set()
                wait_for(lambda: web.js('return document.getElementById("desktop-start").disabled') == 'false')
                assert web.version() == editor.version() == PREVIOUS
                assert fixture.counts['bcm/v1/desktop-stop'] == 1
                # Clear is a programmatic edit, so the app must reevaluate when it completes.
                editor.js('document.querySelector(\'[aria-label="Clear text"]\').click(); return true')
                wait_for(lambda: editor.version() == VERSION)
                editor.window.close()
            wait_for(lambda: web.version() == VERSION)
            wait_for(lambda: web.js(read_build) == expected_build)
            wait_for(lambda: web.js('return !!document.querySelector("#view h1")') == 'true')
            state = json.loads(web.js("""const build = document.querySelector('meta[name="bcm-remote-build"]').content;
                const storage = await import('./storage.js?b=' + build);
                const [pc] = await storage.pcs();
                const response = await fetch('/bcm/v1/status',{headers:{Authorization:'Bearer '+pc.device+'.'+pc.token}});
                return JSON.stringify({authenticated:response.ok, pc, selected:await storage.getSetting('selected'),
                    theme:await storage.getSetting('theme'), sensitivity:await storage.getSetting('pointer-sensitivity:fixture'),
                    dock:localStorage.getItem('bcm-stream-tools-position'),
                    caches:await caches.keys()});"""))
            assert state['authenticated'], state
            assert {key:state['pc'][key] for key in settings} == settings
            assert (state['selected'],state['theme'],state['dock']) == ('fixture','dark','fixture')
            assert state['sensitivity'] == 2.75
            assert 'another-application' in state['caches'], state['caches']
            assert 'bcm-shell-version:/' in state['caches'], state['caches']
            assert len([name for name in state['caches'] if name.startswith('bcm-remote:/:')]) <= 2
            assert any(cache.startswith(f'bcm-remote:/:{VERSION}-') for cache in state['caches'])
            assert fixture.counts['bcm/v1/pair'] == 0
            assert fixture.counts['sw.js'] < 14, fixture.counts
            web.page('#desktop','Remote Desktop')
            fixture.recovery = 'pending'
            web.js("for (const event of ['focus','pageshow','online']) window.dispatchEvent(new Event(event)); return true;")
            wait_for(lambda: web.js('return !document.getElementById("desktop-recovery").hidden') == 'true')
            web.js('document.getElementById("desktop-recover").click(); return true;')
            wait_for(lambda: 'could not verify' in web.js('return document.getElementById("desktop-recovery-message").textContent'))
            assert web.js('return !document.getElementById("desktop-recover").disabled') == 'true'
            fixture.recovery = 'clear'
            web.js("window.dispatchEvent(new Event('focus')); return true;")
            wait_for(lambda: web.js('return document.getElementById("desktop-recovery").hidden') == 'true')
            fixture.recovery = 'pending'
            web.js("window.dispatchEvent(new Event('pageshow')); return true;")
            wait_for(lambda: web.js('return !document.getElementById("desktop-recovery").hidden') == 'true')
            web.js('window.confirm=()=>true; document.getElementById("desktop-keep-layout").click(); return true;')
            wait_for(lambda: web.js('return document.getElementById("desktop-recovery").hidden') == 'true')

            def reopen(loaded=True):
                web.view.load_uri('about:blank')
                wait_for(lambda: not web.view.is_loading() and web.view.get_uri() == 'about:blank')
                web.window.close()
                fresh = Browser(session,url)
                if loaded:
                    fresh.loaded()
                return fresh

            fixture.offline = True
            web = reopen()
            wait_for(lambda: 'unreachable' in web.js('return document.getElementById("connection-note").textContent').lower())
            assert web.js("""const build = document.querySelector('meta[name="bcm-remote-build"]').content;
                const name = (await caches.keys()).find(key => key.endsWith(build));
                const cache = await caches.open(name);
                return await cache.delete(new URL('./app.js?b='+build,location.href));""") == 'true'
            web = reopen(loaded=False)
            wait_for(lambda: 'installed app files are unavailable' in web.js('return document.body?.textContent || ""'))
            assert web.version() not in (previous_version,VERSION)
            fixture.offline = False
            web = reopen()
            assert web.version() == VERSION
            assert web.js('return document.getElementById("view").innerText.includes("Paired fixture")') == 'true'
            # A serving PC reverting to an old package cannot roll the
            # browser registration back to the legacy worker.
            fixture.bundle = {key:value for key,value in first.items() if key != 'remote-worker.js'}
            fixture.manager = previous_version
            web.js('try { await (await navigator.serviceWorker.getRegistration()).update(); } catch {} return true;')
            web = reopen()
            assert web.version() == VERSION
            assert web.js('return navigator.serviceWorker.controller.scriptURL.endsWith("/remote-worker.js")') == 'true'
            web.window.close()


if __name__ == '__main__':
    Gtk.init()
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(f'BCM Remote → {VERSION} preserved pairing, configuration and the browser profile.')
