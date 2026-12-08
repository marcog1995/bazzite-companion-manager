"""Exercise a same-origin PWA upgrade in one isolated WebKitGTK profile."""
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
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
from remote.build import site_files
from release_manager import REMOTE_ASSETS
from remote_access import authorize, digest
import remote_access


class Fixture:
    def __init__(self, bundle):
        self.bundle = bundle
        self.manager = '1.0.1'
        self.counts = Counter()
        self.stopping = threading.Event()
        self.stopped = threading.Event()
        self.device = '1'*32
        self.token = 'a'*43
        self.scopes = ['control','streaming','clipboard']
        self.record = {self.device:{'name':'Fixture browser','digest':digest(self.token),
                                    'scopes':self.scopes,'realm':'https'}}

    def publish(self, bundle):
        self.bundle = bundle
        self.manager = '1.0.2'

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
                self.rfile.read(int(self.headers['Content-Length']))
                self.api(path)

            def api(self, path):
                try:
                    authorize(self.headers.get('Authorization',''))
                except PermissionError:
                    return self.reply({'error':'Denied'}, code=401)
                if path == 'bcm/v1/status':
                    return self.reply({'protocol':1,'manager':fixture.manager,'desktop':True,
                                       'scopes':fixture.scopes,'session':'wayland','mode':'https'})
                if path == 'bcm/v1/desktop-displays':
                    return self.reply({'displays':[],'layouts':[]})
                if path == 'bcm/v1/desktop-start':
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
    first, second = site_files('1.0.1'), site_files('1.0.2')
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
                localStorage.setItem('bcm-stream-tools-position','fixture');
                await caches.open('another-application');
                return true;
            ''')
            web.view.reload()
            wait_for(lambda: fixture.counts['bcm/v1/status'] >= 1)
            if legacy:
                fixture.publish(second)
                web.view.reload()
                wait_for(lambda: web.version() == '1.0.2' or web.js(
                    'return !!(await navigator.serviceWorker?.getRegistration())?.waiting') == 'true')
                if web.version() != '1.0.2':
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
                wait_for(lambda: web.js('return !!document.querySelector("iframe.desktop-stream")') == 'true')
                fixture.publish(second)
                web.js("""Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
                    document.dispatchEvent(new Event('visibilitychange'));
                    delete document.visibilityState;
                    document.dispatchEvent(new Event('visibilitychange'));
                    return true;""")
                wait_for(lambda: web.js('return !!(await navigator.serviceWorker.getRegistration()).waiting') == 'true')
                assert web.version() == editor.version() == '1.0.1'
                assert editor.js('return document.getElementById("clipboard-text").value') == 'draft survives the update'
                assert fixture.counts['bcm/v1/desktop-stop'] == 0
                web.js('document.getElementById("desktop-stop").click(); return true')
                wait_for(fixture.stopping.is_set)
                assert web.version() == '1.0.1'
                fixture.stopped.set()
                wait_for(lambda: web.js('return document.getElementById("desktop-start").disabled') == 'false')
                assert web.version() == editor.version() == '1.0.1'
                # Clear is a programmatic edit, so the app must reevaluate when it completes.
                editor.js('document.querySelector(\'[aria-label="Clear text"]\').click(); return true')
                wait_for(lambda: editor.version() == '1.0.2')
                editor.window.close()
            wait_for(lambda: web.version() == '1.0.2')
            wait_for(lambda: web.js('return !!document.querySelector("#view h1")') == 'true')
            state = json.loads(web.js("""const build = document.querySelector('meta[name="bcm-remote-build"]').content;
                const storage = await import('./storage.js?b=' + build);
                const [pc] = await storage.pcs();
                const response = await fetch('/bcm/v1/status',{headers:{Authorization:'Bearer '+pc.device+'.'+pc.token}});
                return JSON.stringify({authenticated:response.ok, pc, selected:await storage.getSetting('selected'),
                    theme:await storage.getSetting('theme'), dock:localStorage.getItem('bcm-stream-tools-position'),
                    caches:await caches.keys()});"""))
            assert state['authenticated'], state
            assert {key:state['pc'][key] for key in settings} == settings
            assert (state['selected'],state['theme'],state['dock']) == ('fixture','dark','fixture')
            assert len(state['caches']) == 2 and 'another-application' in state['caches'], state['caches']
            assert any(cache.startswith('bcm-remote:/:1.0.2-') for cache in state['caches'])
            assert fixture.counts['bcm/v1/pair'] == 0
            assert fixture.counts['sw.js'] < 14, fixture.counts
            web.window.close()


if __name__ == '__main__':
    Gtk.init()
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print('BCM Remote 1.0.1 → 1.0.2 preserved pairing, configuration and the browser profile.')
