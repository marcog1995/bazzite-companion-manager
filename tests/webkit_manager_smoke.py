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
let cleanupRequest;
let wakeGameMode = true;
let wakeEnabled = true;
let wakeGameModeResult = 'confirmed';
let wakeRemoved = false;
let wakeAlias = '';
let wakeTest = null;
let delayInvitation = false;
let failHostnamePreview = false;
let certificateRunning = false;
let certificateRequested = false;
const remoteStates = {
  http:{enabled:true,configured:true,state:'Active',interface:'fixture',address:'http://192.168.10.2:8765/'},
  https:{enabled:true,configured:true,state:'Active',address:'https://fixture.duckdns.org:8766/'},
  tailscale:{enabled:false,configured:false,state:'Not Configured'},
};
let desktopConfigured = false;
let managedSunshineRunning = true;
let desktopFailure = false;
let desktopAccess = false;
let finishDesktopCheck;
const managerFetch = window.fetch.bind(window);
window.fetch = async (path, opts = {}) => {
  const operation = JSON.parse(opts.body || '{}').operation;
  requests.push(operation || path);
  if (path === '/api/reset/preview') return Response.json({output:'Fixture uninstall preview',resetToken:'fixture-preview'});
  if (path === '/api/reset/start') {
    cleanupRequest = JSON.parse(opts.body);
    return Response.json({message:'Cleanup started.',jobToken:'fixture-job'});
  }
  if (path === '/api/controller/wake/changes') return new Promise(() => {});
  if (operation === 'connection-tailscale' || operation === 'reconfigure-tailscale')
    return Response.json({jobToken:'tailnet-job'});
  if (path === '/api/install/job?token=tailnet-job')
    return Response.json({finished:true,success:false,exitCode:1,
      output:'Tailscale HTTPS approval was not detected.'});
  if (path === '/api/install/job?token=fixture-job')
    return Response.json({finished:true,success:true,output:'FULL UNINSTALL COMPLETE'});
  if (path === '/api/lan/wake') {
    if (opts.body) return Response.json({message:'Ethernet wake setting saved.'});
    return Response.json({adapters:[{id:'profile-fixture',interface:'Ethernet fixture',
      mac:'02:00:00:00:00:01',state:'System default',canEnable:true}],diagnostics:[]});
  }
  if (path === '/api/controller/wake' || path === '/api/controller/wake?rescan=1') {
    if (opts.body) {
      const body = JSON.parse(opts.body);
      wakeRequests.push(body);
      wakeEnabled = body.action === 'enable';
      return Response.json({message:'Wake setting saved.'});
    }
    return Response.json({
    sessionSwitch:{enabled:true,available:true,canTest:true},
    sleep:{states:['mem'],modes:['deep'],active:'deep'},diagnostics:[],packages:[],
    adapters:[],
    devices:[{id:'usb-fixture',name:'Fixture wireless controller',state:wakeEnabled?'Via USB hub':'Disabled for this controller',connection:'USB',location:'1-2.4.3',
      present:true,classification:'Controller',names:[],enabled:wakeEnabled,canToggle:true,canRetry:true,
      diagnostic:wakeEnabled?'Wake uses the shared USB hub.':'The hub may still wake the PC, but BCM ignores this receiver.',
      hubWake:{id:'hub-fixture',name:'USB hub fixture',location:'1-2.4',enabled:true,shared:true,canChange:true},
      canTest:wakeEnabled,wakeVerified:wakeTest==='verified',lastWake:{observed:1796580000,gameMode:wakeGameModeResult},
      gameModeEnabled:wakeGameMode,testStatus:wakeTest},
      {id:'bt-fixture',name:wakeAlias||'Wireless Controller',originalName:'Wireless Controller',alias:wakeAlias,
        state:'Enabled',connection:'Bluetooth',present:true,names:[],canTest:true,gameModeEnabled:true,
        classification:'Controller'},
      {id:'generic-fixture',name:'Fixture keyboard',state:'Disabled',connection:'USB',present:true,names:[],
        classification:'Generic Device',canClassify:true},
      {id:'unknown-fixture',name:'Fixture receiver',state:'Disabled',connection:'USB',present:true,names:[],
        classification:'Unclassified',canClassify:true}].filter(device=>!wakeRemoved||device.id!=='usb-fixture')
  });
  }
  if (path === '/api/controller/wake/device') {
    const body = JSON.parse(opts.body);
    wakeRequests.push(body);
    if (body.action === 'session') wakeGameMode = body.enabled;
    if (body.action === 'test') wakeTest = 'pending';
    if (body.action === 'rename') wakeAlias = body.name;
    if (body.action === 'remove') wakeRemoved = body.confirmed;
    return Response.json({message:'Wake setting saved.'});
  }
  if (path === '/api/state') return Response.json({
    installed:{core:true,controllers:true}, components:{'bcm-remote':true},
    application:{installed:true}, interfaces:{'bcm-remote':'Running'},
    services:{managed:[],dependencies:[]}, dependencies:{}});
  if (path === '/api/lan/remote/hostname') {
    if (failHostnamePreview) return Response.json({}, {status:500});
    return managerFetch(path, opts);
  }
  if (operation === 'provision') {
    certificateRequested = certificateRunning = true;
    return Response.json({operation:'fixture-certificate',running:true,timeout:540,message:'Contacting Let’s Encrypt…',
      output:'Contacting Let’s Encrypt…'});
  }
  if (path === '/api/lan/remote/setup') {
    if (!certificateRequested) return Response.json({});
    return Response.json({operation:'fixture-certificate',running:certificateRunning,success:false,timeout:540,
      message:certificateRunning?'Waiting for DNS propagation…':'The certificate request timed out.',
      output:certificateRunning?'Waiting for DNS propagation…':'Waiting for DNS propagation…\\nThe certificate request timed out.'});
  }
  if (operation === 'invite') {
    if (delayInvitation) await new Promise(resolve => setTimeout(resolve,300));
    return Response.json({code:'a'.repeat(43), link:'https://fixture.example.test/#pair=fixture', qr:[[1]]});
  }
  const streaming = {installed:true,managed:true,configured:desktopConfigured,
    available:desktopConfigured,session:'wayland',sunshinePort:47989,
    canStop:managedSunshineRunning,bridgeActive:false,managedSunshineActive:managedSunshineRunning};
  if (operation === 'desktop-stop') {
    managedSunshineRunning = false;
    return Response.json({bridgeActive:false,managedSunshineActive:false,canStop:false});
  }
  if (operation === 'desktop-configure') {
    await new Promise(resolve => {finishDesktopCheck = resolve;});
    if (desktopFailure) return Response.json({error:'Sunshine screen capture was denied.'}, {status:400});
    desktopConfigured = true;
    return Response.json({...streaming,configured:true,available:true});
  }
  if (operation === 'streaming-permission') {
    desktopAccess = JSON.parse(opts.body).enabled;
    return Response.json({});
  }
  if (path.startsWith('/api/lan/remote/status')) return Response.json({installed:true,status:remoteStates,backend:'active'});
  if (path === '/api/lan/remote') return Response.json({
    connections:{http:{interface:'fixture'}},status:remoteStates,backend:'active',
    httpsConfig:{endpoint:'https://fixture.duckdns.org:8766',app:'https://fixture.duckdns.org:8766/'},
    networks:[{interface:'fixture',address:'192.168.10.2'}],service:'Running',
    installed:true,qrAvailable:true,streaming,
    tailscale:{running:true,magicDNS:true,certificates:false,message:'Approve HTTPS for the tailnet.'},
    devices:[{id:'http-phone',name:'Paired phone',realm:'http',
      scopes:desktopAccess?['configuration','streaming']:['configuration']}],
    automaticSetup:{providers:{duckdns:'DuckDNS',desec:'deSEC',cloudflare:'Cloudflare',digitalocean:'DigitalOcean'},
      domains:{duckdns:{suffixes:['duckdns.org'],custom:false},desec:{suffixes:['dedyn.io'],custom:true},
        cloudflare:{suffixes:[],custom:true},digitalocean:{suffixes:[],custom:true}},available:true}});
  return Response.json({});
};
</script>
"""


def exercise(html, origin, width):
    session = WebKit.NetworkSession.new_ephemeral()
    view = WebKit.WebView(network_session=session)
    window = Gtk.Window(default_width=width, default_height=760)
    window.set_child(view)
    window.present()
    view.load_html(html.replace('__SESSION_TOKEN__','fixture')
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
    wait_for(lambda: run("return document.querySelector('#overviewRemoteStatus')?.textContent") == 'Backend · active')
    assert run("return !document.querySelector('#overviewLanStatus')") == 'true'
    assert run("return !!document.querySelector('#installAll') && !document.querySelector('#uninstallDecky')") == 'true'
    wait_for(lambda: 'Local HTTP · Active' in run(
        "return document.querySelector('#overviewRemoteConnections').textContent"))
    assert run("return document.querySelectorAll('#overviewRemoteConnections .chip').length") == '3'
    assert run("return !document.querySelector('#installRemoteConnections') && !document.querySelector('#overview [data-goto=screens]')") == 'true'
    open_remote = "document.querySelector('[data-tab=bcm-remote]').click();return true;"
    leave = "document.querySelector('[data-tab=overview]').click();return true;"
    run(open_remote)
    wait_for(lambda: run("return document.querySelector('#remoteInvite').disabled") == 'false')
    wait_for(lambda: run("return document.querySelector('#lanWakeAdapters code')?.textContent") == '02:00:00:00:00:01')
    run("document.querySelector('[data-lan-wake-action=enable]').click();return true;")
    wait_for(lambda: 'Ethernet wake setting saved' in run("return document.querySelector('#lanWakeMessage').textContent"))

    run("""
      document.querySelector('[data-connection-action=connection-tailscale]').click();
      return true;
    """)
    wait_for(lambda: run("return document.querySelector('#remoteConnectionError').textContent") ==
             'Tailscale HTTPS approval was not detected.')
    assert run("return document.querySelector('[data-connection-action=connection-https]').disabled") == 'true'
    assert run("return document.querySelector('[data-connection-action=connection-http]').disabled") == 'true'
    assert run("return document.querySelector('#remotePairConnection').options.length") == '2'
    assert run("return document.querySelector('[data-connection-action=disable-https]').disabled") == 'false'
    run("""
      remoteStates.https.state='Unavailable';
      await refreshConnectionStatus();
      return true;
    """)
    assert run("return document.querySelector('#remotePairConnection').options.length") == '1'
    assert run("return document.querySelector('[data-connection-action=connection-https]').disabled") == 'false'
    run("remoteStates.https.state='Active';await refreshConnectionStatus();return true;")
    assert run("return document.querySelector('#remotePairConnection').options.length") == '2'
    assert run("return !document.querySelector('#remoteTailnetDns').hidden") == 'true'
    run("document.querySelector('#remoteTailnetDns').click();return true;")
    assert run("return requests.includes('/api/lan/remote/tailnet-dns')") == 'true'

    run("document.querySelector('#remoteDesktopStop').click();return true;")
    wait_for(lambda: run("return document.querySelector('#remoteDesktopStop').disabled") == 'true')
    assert run("return requests.includes('desktop-stop')") == 'true'
    assert run("return document.querySelector('#operationResult').parentElement.tagName") == 'MAIN'
    assert run("return document.querySelector('#bcm-remote').classList.contains('visible')") == 'true'

    run("""
      await refreshRemote();
      desktopFailure=true;
      document.querySelector('#remoteDesktopConfig').open=true;
      document.querySelector('#remoteDesktopSetup').click();
      return true;
    """)
    assert run("return document.querySelector('#remoteDesktopSetup').textContent") == 'Configuring…'
    assert run("return document.querySelector('#remoteDesktopSetup').disabled") == 'true'
    assert run("return requests.filter(item=>item==='desktop-configure').length") == '1'
    run("document.querySelector('#operationClose').click();return true;")
    assert run("return document.querySelector('#operationResult').hidden") == 'true'
    run("finishDesktopCheck();return true;")
    wait_for(lambda: run("return document.querySelector('#remoteDesktopStatus').textContent") == 'Sunshine screen capture was denied.')
    assert run("return !document.querySelector('#remoteDesktopSetup').disabled") == 'true'
    assert run("return document.querySelector('#operationResult').hidden") == 'true'
    assert run("return !document.querySelector('#remotePairDevice').open") == 'true'
    run("desktopFailure=false;document.querySelector('#remoteDesktopSetup').click();finishDesktopCheck();return true;")
    wait_for(lambda: 'enable Desktop access for your paired device' in run(
        "return document.querySelector('#remoteDesktopStatus').textContent"))
    assert run("return document.querySelector('#remotePairDevice').open") == 'true'
    assert run("return document.querySelector('#remoteQr').hidden && !document.querySelector('#remoteCode').value && !document.querySelector('#remoteLink').value && document.querySelector('#remoteCopyLink').disabled") == 'true'
    assert run("return document.querySelector('#toast').textContent") == 'Sunshine pairing verified.'
    assert run("return document.querySelector('#remoteDevices input').checked") == 'false'
    run("window.confirm=()=>true;document.querySelector('#remoteDevices input').click();return true;")
    wait_for(lambda: 'open Remote Desktop and select Start Streaming' in run(
        "return document.querySelector('#remoteDesktopStatus').textContent"))
    run("document.querySelector('#remoteConfigureHttps').click();return true;")
    assert run("return document.querySelector('#remoteAutomatic').open") == 'true'
    assert run("return document.querySelector('#remoteDnsName').value") == 'fixture'
    wait_for(lambda: run("return document.querySelector('#remoteGeneratedUrl').textContent") == 'https://fixture.duckdns.org:8766')
    assert run("return document.querySelector('#remoteProvision').disabled") == 'true'
    run("document.querySelector('#remoteAgreement').click();document.querySelector('#remoteAgreementLink').click();return true;")
    assert run("return document.querySelector('#remoteProvision').disabled") == 'false'
    assert run("return requests.includes('/api/lan/remote/agreement')") == 'true'
    run("""
      document.querySelector('#remoteDnsToken').value = 'fixture-token-not-in-operation-log';
      document.querySelector('#remoteDnsToken').dispatchEvent(new Event('input'));
      document.querySelector('#remoteProvision').click();
      return true;
    """)
    wait_for(lambda: 'Waiting for DNS propagation' in run("return document.querySelector('#operationLog').textContent"))
    assert run("return document.querySelector('#remoteProvision').disabled") == 'true'
    run("certificateRunning=false;return true;")
    wait_for(lambda: 'timed out' in run("return document.querySelector('#remoteProvisionStatus').textContent"))
    assert 'fixture-token' not in run("return document.querySelector('#operationLog').textContent")
    run("document.querySelector('#remoteAgreement').click();return true;")
    assert run("return !document.querySelector('#remoteProvision').disabled") == 'true'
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
    assert run("const qr=document.querySelector('#remoteQr');return qr.getContext('2d').getImageData(25,25,1,1).data[0]") == '0'
    run('window.confirm=()=>true;' + leave)
    assert run("return document.querySelector('#remoteCode').value.length") == '0'
    assert run("return document.querySelector('#remoteQr').hidden") == 'true'
    assert run("return document.querySelector('#remoteAdvanced').open") == 'false'
    assert run("return requests.filter(item=>item==='cancel-invite').length") == '1'
    run(open_remote)
    assert run("return document.querySelector('#remoteAutomatic').open === false && !document.querySelector('#remoteAgreement').checked") == 'true'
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
    assert 'USB hub · USB hub fixture · 1-2.4' in run("return document.querySelector('#wakeControllerRows').innerText")
    assert run("return !document.querySelector('#wakeOtherDevices').open") == 'true'
    assert 'Fixture keyboard' not in run("return document.querySelector('#wakeDevices').innerText")
    run("document.querySelector('#wakeOtherDevices summary').click();return true;")
    other = run("return document.querySelector('#wakeOtherDevices').innerText")
    assert all(label in other for label in ('Fixture keyboard','Fixture receiver','Disabled'))
    assert run("return document.querySelectorAll('#wakeOtherDevices [data-wake-toggle],#wakeOtherDevices [data-wake-session]').length") == '0'
    run("document.querySelector('[data-wake-session]').click();return true;")
    wait_for(lambda: run("return wakeRequests.length === 1 && !document.querySelector('[data-wake-session]').checked") == 'true')
    assert 'Via USB hub' in run("return document.querySelector('#wakeControllerRows').innerText")
    assert run("return wakeRequests[0].id === 'usb-fixture' && wakeRequests[0].enabled === false") == 'true'
    assert run("return document.querySelector('#wakeAdapters').hidden && !document.querySelector('[data-adapter-enable]')") == 'true'
    run("document.querySelector('[data-wake-toggle=usb-fixture]').click();return true;")
    wait_for(lambda: 'Disabled for this controller' in run("return document.querySelector('#wakeControllerRows').innerText"))
    assert run("return wakeRequests[1].id === 'usb-fixture' && wakeRequests[1].action === 'disable'") == 'true'
    assert 'hub may still wake the PC' in run("return document.querySelector('#wakeControllerRows').innerText")
    run("document.querySelector('[data-wake-toggle=usb-fixture]').click();return true;")
    wait_for(lambda: run("return document.querySelector('[data-wake-toggle=usb-fixture]').checked") == 'true')
    assert run("return !document.querySelector('[data-wake-session=usb-fixture]').checked") == 'true'
    run("document.querySelector('[data-wake-test]').click();return true;")
    wait_for(lambda: 'Test ready' in run("return document.querySelector('#wakeDevices').textContent"))
    assert run("return document.querySelector('#wakeOtherDevices').open") == 'true'
    assert run("return wakeRequests[3].action") == 'test'
    run("wakeTest='verified';document.querySelector('#wakeRefresh').click();return true;")
    wait_for(lambda: 'Game Mode confirmed' in run("return document.querySelector('#wakeDevices').textContent"))
    run("wakeGameModeResult='returned';document.querySelector('#wakeRefresh').click();return true;")
    wait_for(lambda: 'Returned to Desktop Mode during startup' in run(
        "return document.querySelector('#wakeDevices').textContent"))
    run("""
      window.prompt = () => 'Living Room DS4';
      document.querySelector('[data-wake-rename="bt-fixture"]').click();
      return true;
    """)
    wait_for(lambda: 'Living Room DS4' in run("return document.querySelector('#wakeDevices').textContent"))
    assert run("return !!document.querySelector('[data-wake-reconnect]')") == 'false'
    run("document.querySelector('[data-wake-retry=usb-fixture]').click();return true;")
    wait_for(lambda: run("return wakeRequests.some(request=>request.action==='retry')") == 'true')
    wait_for(lambda: run("return !document.querySelector('[data-wake-remove=usb-fixture]').disabled") == 'true')
    run("document.querySelector('[data-wake-remove=usb-fixture]').click();return true;")
    wait_for(lambda: run("return wakeRemoved&&!document.querySelector('[data-wake-retry=usb-fixture]')") == 'true')
    run("document.querySelector('#operationClose').click();return true;")
    assert run("return document.querySelector('#operationResult').hidden") == 'true'
    run("""
      document.querySelector('#overviewReset').click();
      document.querySelector('#completeCleanupPreview').click();
      return true;
    """)
    wait_for(lambda: run("return !document.querySelector('#resetConfirmArea').hidden") == 'true')
    run("""
      const word = document.querySelector('#resetWord');
      word.value = 'CLEANUP';
      word.dispatchEvent(new Event('input'));
      document.querySelector('#resetCheck').click();
      document.querySelector('#resetNow').click();
      return true;
    """)
    wait_for(lambda: run("return cleanupRequest?.confirmed && cleanupRequest.removeDependencies") == 'true')
    wait_for(lambda: run("return document.querySelector('#operationLog').textContent") == 'FULL UNINSTALL COMPLETE')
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
                exercise(html,origin,1180)
            finally:
                server.shutdown()
                worker.join()
    print('WebKitGTK verified controller wake, desktop pairing, DNS completion, invitations and full uninstall feedback.')
