"""Render the shared Manager page in WebKit with isolated API responses."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'remote/tests'))
from webkit_smoke import wait_for, GLib, Gtk, WebKit


FIXTURE = """
<script>
const requests = [];
const wakeRequests = [];
let wakeGameMode = true;
let wakeTest = null;
let delayInvitation = false;
let failHostnamePreview = false;
const managerFetch = window.fetch.bind(window);
window.fetch = async (path, opts = {}) => {
  const operation = JSON.parse(opts.body || '{}').operation;
  requests.push(operation || path);
  if (path === '/api/controller/wake') return Response.json({
    sessionSwitch:{enabled:true,available:true,canTest:true},
    sleep:{states:['mem'],modes:['deep'],active:'deep'},diagnostics:[],packages:[],
    adapters:[{id:'hub-fixture',name:'USB hub fixture',state:'Enabled',location:'1-2.4',diagnostic:'Shared hub'}],
    devices:[{id:'usb-fixture',name:'GameSir Nova Lite',state:'Via USB hub',connection:'USB',location:'1-2.4.3',
      present:true,names:[],diagnostic:'Wake is available through the shared USB hub.',hub:'hub-fixture',
      canTest:true,wakeVerified:wakeTest==='verified',lastWake:{observed:1796580000,gameMode:'confirmed'},
      gameModeEnabled:wakeGameMode,testStatus:wakeTest}]
  });
  if (path === '/api/controller/wake/device') {
    const body = JSON.parse(opts.body);
    wakeRequests.push(body);
    if (body.action === 'session') wakeGameMode = body.enabled;
    if (body.action === 'test') wakeTest = 'pending';
    return Response.json({message:'Wake setting saved.'});
  }
  if (path === '/api/state') return Response.json({
    installed:{core:true,controllers:true}, components:{'bsm-remote':true},
    application:{installed:true}, interfaces:{'lan-web':'Disabled','bsm-remote':'Running'},
    services:{managed:[],dependencies:[]}, dependencies:{}});
  if (path === '/api/lan/remote/hostname') {
    if (failHostnamePreview) return Response.json({}, {status:500});
    return managerFetch(path, opts);
  }
  if (operation === 'invite') {
    if (delayInvitation) await new Promise(resolve => setTimeout(resolve,300));
    return Response.json({code:'a'.repeat(43), link:'https://fixture.example.test/#pair=fixture', qr:[[1]]});
  }
  if (path === '/api/lan/remote') return Response.json({
    config:{enabled:true,endpoint:'https://fixture.duckdns.org:8766',app:'https://fixture.duckdns.org:8766/'},
    installed:true,qrAvailable:true, devices:[],automaticSetup:{providers:{duckdns:'DuckDNS',desec:'deSEC',cloudflare:'Cloudflare',digitalocean:'DigitalOcean'},
      domains:{duckdns:{suffixes:['duckdns.org'],custom:false},desec:{suffixes:['dedyn.io'],custom:true},
        cloudflare:{suffixes:[],custom:true},digitalocean:{suffixes:[],custom:true}},available:true}});
  return Response.json({});
};
</script>
"""


def exercise(html, origin, width, lan):
    session = WebKit.NetworkSession.new_ephemeral()
    view = WebKit.WebView(network_session=session)
    window = Gtk.Window(default_width=width, default_height=760)
    window.set_child(view)
    window.present()
    view.load_html(html.replace('__SESSION_TOKEN__','lan' if lan else 'fixture')
                   .replace('__CONTROLLER_GLYPHS__','{}').replace('<head>','<head>'+FIXTURE,1),
                   origin)

    def run(script):
        result = []
        def complete(widget, reply):
            try:
                result.append(widget.call_async_javascript_function_finish(reply).to_string())
            except GLib.Error as error:
                result.append(error)
        view.call_async_javascript_function(script,-1,None,None,None,None,complete)
        wait_for(lambda: result)
        if isinstance(result[0],Exception):
            raise result[0]
        return result[0]

    wait_for(lambda: not view.is_loading())
    wait_for(lambda: run("return document.querySelector('#overviewRemoteStatus')?.textContent") == 'Running')
    assert run("return document.querySelector('#overviewLanStatus').textContent") == 'Disabled'
    if lan:
        assert run("return document.body.classList.contains('lan-mode')") == 'true'
        viewport, scroll_width = map(int, run("return [innerWidth,document.documentElement.scrollWidth].join(',')").split(','))
        assert viewport == scroll_width, (viewport, scroll_width)
        assert viewport >= 900 if width > 800 else 350 <= viewport <= 480, viewport
        assert run('return !!document.querySelector(\'[data-tab="overview"]\').getClientRects().length') == 'true'
    else:
        open_remote = "document.querySelector('[data-tab=bsm-remote]').click();return true;"
        leave = "document.querySelector('[data-tab=overview]').click();return true;"
        run(open_remote)
        wait_for(lambda: run("return document.querySelector('#remoteInvite').disabled") == 'false')
        assert run("return document.querySelector('#remoteAutomatic').open") == 'true'
        assert run("return document.querySelector('#remoteDnsName').value") == 'fixture'
        wait_for(lambda: run("return document.querySelector('#remoteGeneratedUrl').textContent") == 'https://fixture.duckdns.org:8766')
        assert run("return document.querySelector('#remoteProvision').disabled") == 'true'
        run("document.querySelector('#remoteAgreement').click();document.querySelector('#remoteAgreementLink').click();return true;")
        assert run("return document.querySelector('#remoteProvision').disabled") == 'false'
        assert run("return requests.includes('/api/lan/remote/agreement')") == 'true'
        run("""
          const provider = document.querySelector('#remoteProvider');
          const domain = document.querySelector('#remoteDnsName');
          provider.value = 'desec';
          provider.dispatchEvent(new Event('change'));
          domain.value = 'fixture';
          domain.dispatchEvent(new Event('input'));
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#remoteGeneratedUrl').textContent") == 'https://fixture.dedyn.io:8766')
        assert run("return document.querySelector('#remoteSuffixField').hidden") == 'false'
        run("""
          const domain = document.querySelector('#remoteDnsName');
          domain.value = 'https://Staging.Example.NET:443/';
          domain.dispatchEvent(new Event('input'));
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#remoteGeneratedUrl').textContent") == 'https://staging.example.net:8766')
        assert run("return document.querySelector('#remoteSuffix').value") == ''
        run("""
          failHostnamePreview = true;
          document.querySelector('#remoteDnsName').dispatchEvent(new Event('input'));
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#remoteDnsPreviewError').hidden") == 'false')
        assert run("return document.querySelector('#remoteProvision').disabled") == 'true'
        run("""
          failHostnamePreview = false;
          document.querySelector('#remoteDnsName').dispatchEvent(new Event('input'));
          return true;
        """)
        wait_for(lambda: run("return document.querySelector('#remoteGeneratedUrl').textContent") == 'https://staging.example.net:8766')
        assert run("return document.querySelector('#remoteDnsPreviewError').hidden") == 'true'
        run("document.querySelector('#remoteAdvanced').open=true;document.querySelector('#remoteInvite').click();return true;")
        wait_for(lambda: run("return document.querySelector('#remoteCode').value.length") == '43')
        assert run("return document.querySelector('#remoteQr').hidden") == 'false'
        run('window.confirm=()=>true;' + leave)
        assert run("return document.querySelector('#remoteCode').value.length") == '0'
        assert run("return document.querySelector('#remoteQr').hidden") == 'true'
        assert run("return document.querySelector('#remoteAdvanced').open") == 'false'
        assert run("return requests.filter(item=>item==='cancel-invite').length") == '1'
        run(open_remote)
        assert run("return document.querySelector('#remoteAutomatic').open && !document.querySelector('#remoteAgreement').checked") == 'true'
        run("delayInvitation=true;document.querySelector('#remoteInvite').click();return true;")
        run(leave)
        wait_for(lambda: run("return requests.filter(item=>item==='cancel-invite').length") == '2')
        assert run("return document.querySelector('#remoteCode').value.length") == '0'
        run("""
          document.querySelector('[data-tab=controllers]').click();
          document.querySelector('#controllerWake').open = true;
          return true;
        """)
        wait_for(lambda: 'Via USB hub' in run("return document.querySelector('#wakeDevices').textContent"))
        run("document.querySelector('[data-wake-session]').click();return true;")
        wait_for(lambda: run("return wakeRequests.length === 1 && !document.querySelector('[data-wake-session]').checked") == 'true')
        assert run("return wakeRequests[0].id === 'usb-fixture' && wakeRequests[0].enabled === false") == 'true'
        run("document.querySelector('[data-wake-test]').click();return true;")
        wait_for(lambda: 'Test ready' in run("return document.querySelector('#wakeDevices').textContent"))
        assert run("return wakeRequests[1].action") == 'test'
        run("wakeTest='verified';document.querySelector('#wakeRefresh').click();return true;")
        wait_for(lambda: 'Game Mode confirmed' in run("return document.querySelector('#wakeDevices').textContent"))
    window.destroy()


if __name__ == '__main__':
    Gtk.init()
    root = Path(__file__).resolve().parents[1]
    html = (root/'sources/ui.html').read_text(encoding='utf-8').replace('__DISPLAY_LAYOUT__',
        (root/'remote/public/display-layout.js').read_text(encoding='utf-8'))
    sys.path.insert(0,str(root))
    from build_release import build_pyz, current_version

    with TemporaryDirectory() as work:
        staging = Path(work)
        pyz = build_pyz(current_version(),staging)
        payload = staging/'payload'
        sys.path.insert(0,str(root/'sources'))
        from release_manager import extract_payload
        extract_payload(pyz,payload)
        sys.path.insert(0,str(payload))
        from manager import Handler, LocalServer

        class PreviewHandler(Handler):
            def do_POST(self):
                if self.path == '/api/lan/remote/hostname':
                    return super().do_POST()
                self.send_error(404)

        with LocalServer(('127.0.0.1',0),PreviewHandler) as server:
            server.secret = 'fixture'
            origin = f'http://127.0.0.1:{server.server_port}/'
            worker = Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
            worker.start()
            try:
                exercise(html,origin,1180,False)
                exercise(html,origin,1180,True)
                exercise(html,origin,390,True)
            finally:
                server.shutdown()
                worker.join()
    print('WebKitGTK verified per-controller wake controls, DNS completion, invitation lifecycle and the shared LAN layout.')
