"""Render the shared Manager page in WebKit with isolated API responses."""
from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import selectors
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.request import Request, urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'remote/tests'))
from webkit_smoke import wait_for, GLib, Gtk, WebKit


FIXTURE = """
<script>
const requests = [];
let fixtureCursor = 1, fixtureKeys = ['*'], fixtureResolve;
let pairedExtra = [];
let preferences = {theme:'system',startMaximized:true};
let serviceActive = true;
let clipboardActive = true;
let fixtureModules = {'bcm-remote':true,audio:true,clipboard:true,displays:true,keyboard:true,ssh:true};
let fixtureControllers = true;
let fixtureTransfer = true;
let fixtureDownAlias = '';
let retainSeconds = 604800;
let activity = [];
const waitingFiles = Array.from({length:5},(_,i)=>({id:String(i),name:'Waiting '+i,size:0,
 bytes:0,direction:'sent',state:'ready',device:'recipient',created:1700000000}));
window.pushLocalChange = keys => {
  fixtureCursor++;
  fixtureKeys = keys;
  if(fixtureResolve)fixtureResolve(Response.json({cursor:String(fixtureCursor),keys:fixtureKeys}));
  fixtureResolve = null;
};
function pairedDevices(){
 return [{id:'http-phone',name:'Paired phone',realm:'http',
   scopes:['configuration',...(desktopAccess?['streaming']:[]),...(fileAccess?['file-transfer']:[])]},...pairedExtra];
}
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
let fileAccess = false;
let invitePermission;
let finishDesktopCheck;
const managerFetch = window.fetch.bind(window);
window.fetch = async (path, opts = {}) => {
  const operation = JSON.parse(opts.body || '{}').operation;
  requests.push(operation || path);
  if (path.startsWith('/api/manager/changes')) {
    if (!path.includes('since=') || !path.endsWith('='+fixtureCursor)) {
      return Response.json({cursor:String(fixtureCursor),keys:fixtureKeys});
    }
    return new Promise(resolve=>{fixtureResolve=resolve;});
  }
  if (path === '/api/manager/devices') return Response.json({fileTransfer:true,devices:pairedDevices()});
  if (path === '/api/manager/guides') return managerFetch(path,opts);
  if (path === '/api/aliases/save') {
    fixtureDownAlias=JSON.parse(opts.body).doc.overrides['builtin:VolumeDown'];
    return Response.json({message:'Aliases saved.'});
  }
  if (path === '/api/aliases?commands=1') return Response.json({
    preferences:{version:1,overrides:{'builtin:VolumeDown':fixtureDownAlias,'builtin:VolumeUp':'VolumeUp'},extra:{}},
    targets:[
      {target:'builtin:VolumeUp',label:'Volume up',category:'audio',aliases:['VolumeUp'],
       command:'~/.local/share/bazzite-companion-manager/bin/audio-control volume-up'},
      {target:'builtin:VolumeDown',label:'Volume down',category:'audio',aliases:fixtureDownAlias?[fixtureDownAlias]:[],
       command:'~/.local/share/bazzite-companion-manager/bin/audio-control volume-down'},
    ],
  });
  if (path === '/api/manager/settings') {
    if(opts.body)preferences=JSON.parse(opts.body);
    return Response.json(preferences);
  }
  if (path === '/api/components/activation') {
    const body=JSON.parse(opts.body);
    if(body.feature==='bcm-remote')serviceActive=body.enabled;
    if(body.feature==='clipboard')clipboardActive=body.enabled;
    return Response.json({feature:body.feature,enabled:body.enabled});
  }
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
    installed:{core:true,controllers:fixtureControllers}, components:fixtureModules, fileTransfer:fixtureTransfer,
    application:{installed:true}, interfaces:{'bcm-remote':serviceActive?'Running':'Disabled'},
    componentState:{
      'bcm-remote':{installed:true,enabled:serviceActive,desired:serviceActive,health:'healthy'},
      clipboard:{installed:true,enabled:clipboardActive,desired:clipboardActive,health:'healthy'},
      'remote-input':{installed:true,enabled:serviceActive,desired:true,health:'healthy'},
    },
    packages:{'bcm-remote':{installed:true,enabled:serviceActive}},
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
    invitePermission = JSON.parse(opts.body);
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
  if (path === '/api/file-transfer') {
    if (operation === 'choose') return Response.json({files:[{id:'one', name:'Résumé.pdf',size:1024}]});
    if (operation === 'clear-activity') activity=[];
    if (operation === 'retention') retainSeconds=JSON.parse(opts.body).seconds;
    if (operation) return Response.json({});
    return Response.json({available:true,folder:'/fixture/Downloads/BCM',warning:'',
      recipients:[{id:'recipient',name:'Fixture phone',realm:'https'}],recent:activity.slice(0,3),
      pending:waitingFiles,names:{recipient:'Fixture phone'},retention:retainSeconds,stagedBytes:0});
  }
  if (operation === 'file-transfer-permission') {
    fileAccess = JSON.parse(opts.body).enabled;
    return Response.json({});
  }
  if (operation === 'streaming-permission') {
    desktopAccess = JSON.parse(opts.body).enabled;
    return Response.json({});
  }
  if (path.startsWith('/api/lan/remote/status')) return Response.json({installed:true,status:remoteStates,backend:'active'});
  if (path === '/api/lan/remote') return Response.json({
    connections:{http:{interface:'fixture'}},status:remoteStates,backend:'active',fileTransfer:true,
    httpsConfig:{endpoint:'https://fixture.duckdns.org:8766',app:'https://fixture.duckdns.org:8766/'},
    networks:[{interface:'fixture',address:'192.168.10.2'}],service:'Running',
    installed:true,qrAvailable:true,streaming,
    tailscale:{running:true,magicDNS:true,certificates:false,message:'Approve HTTPS for the tailnet.'},
    devices:pairedDevices(),
    automaticSetup:{providers:{duckdns:'DuckDNS',desec:'deSEC',cloudflare:'Cloudflare',digitalocean:'DigitalOcean'},
      domains:{duckdns:{suffixes:['duckdns.org'],custom:false},desec:{suffixes:['dedyn.io'],custom:true},
        cloudflare:{suffixes:[],custom:true},digitalocean:{suffixes:[],custom:true}},available:true}});
  return Response.json({});
};
</script>
"""


def browser_script(view):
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
    return run


def exercise(html, origin, width):
    session = WebKit.NetworkSession.new_ephemeral()
    view = WebKit.WebView(network_session=session)
    window = Gtk.Window(default_width=width, default_height=760)
    window.set_child(view)
    window.present()
    view.load_html(html.replace('__SESSION_TOKEN__','fixture')
                   .replace('__CONTROLLER_GLYPHS__','{}').replace('<head>','<head>'+FIXTURE,1),
                   origin)
    run = browser_script(view)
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
    run("document.querySelector('[data-tab=install]').click();return true;")
    assert run("return !document.querySelector('#install [data-package]:checked')") == 'true'
    run("document.querySelector('[data-select-group=system]').click();return true;")
    assert run("return [...document.querySelectorAll('#install [data-package]:checked')].map(box=>box.dataset.package).join()") == 'system-features'
    assert run("return document.querySelectorAll('#install [data-package]').length") == '6'
    assert run("return document.querySelector('#installPreview').disabled===false") == 'true'
    run("document.querySelector('#selectAllPackages').click();return true;")
    assert run("return document.querySelectorAll('#install [data-package]:checked').length") == '6'
    run("document.querySelector('#clearPackages').click();return true;")
    assert run("return document.querySelector('#installPreview').disabled") == 'true'
    run(open_remote)
    assert run("return [...document.querySelectorAll('#remotePairDevice input[type=checkbox]')].every(box=>box.checked)") == 'true'
    wait_for(lambda: run("return document.querySelector('#remoteInvite').disabled") == 'false')
    assert run("return document.querySelector('#remoteFileScope').hidden") == 'false'
    assert run("return !document.querySelector('#remoteDevices [type=checkbox]').checked") == 'true'
    run("document.querySelector('#remoteDevices [type=checkbox]').click();return true;")
    wait_for(lambda: run("return fileAccess && document.querySelector('#remoteDevices [type=checkbox]').checked") == 'true')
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
    assert run("return document.querySelector('#remoteDevices label:last-of-type input').checked") == 'false'
    run("window.confirm=()=>true;document.querySelector('#remoteDevices label:last-of-type input').click();return true;")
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
    run("document.querySelector('#remoteAdvanced').open=true;document.querySelector('#remoteCustom').checked=false;document.querySelector('#remoteInvite').click();return true;")
    wait_for(lambda: run("return document.querySelector('#remoteCode').value.length") == '43')
    assert run("return invitePermission.configuration && invitePermission['file-transfer'] && !invitePermission.custom") == 'true'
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
      document.querySelector('#removeDependencies').checked = true;
      document.querySelector('#resetCheck').click();
      document.querySelector('#resetNow').click();
      return true;
    """)
    wait_for(lambda: run("return cleanupRequest?.confirmed && cleanupRequest.removeDependencies") == 'true')
    wait_for(lambda: run("return document.querySelector('#operationLog').textContent") == 'FULL UNINSTALL COMPLETE')
    run("document.querySelector('[data-tab=clipboard]').click();return true;")
    assert run("""const page = document.querySelector('#clipboard.visible');
    return page.querySelector('h2').textContent === 'File Transfer' &&
        document.querySelector('[data-tab=clipboard]').textContent.trim() === 'File Transfer' &&
        !page.querySelector('[data-clipboard], #actionTestText');""") == 'true'
    wait_for(lambda: run("return document.querySelector('#transferRecipient').value") == 'recipient')
    run("document.querySelector('#transferChoose').click();return true;")
    wait_for(lambda: 'Résumé.pdf' in run("return document.querySelector('#transferSelection').textContent"))
    run("document.querySelector('#transferSend').click();return true;")
    wait_for(lambda: 'ready for the selected device' in run("return document.querySelector('#transferStatus').textContent"))
    wait_for(lambda: run("return document.querySelectorAll('#transferPending .transfer-row').length") == '5')
    run("""
      activity=waitingFiles.map(row=>({...row, name:'Recent '+row.id}));
      pushLocalChange(['file-transfer-changes.json']);
      document.querySelector('#transferRecipient').focus();
      return true;
    """)
    wait_for(lambda: run("return document.querySelectorAll('#transferActivity .transfer-row').length") == '3')
    assert run("return document.activeElement.id+' '+document.activeElement.value") == 'transferRecipient recipient'
    run("document.querySelector('#clipboard [data-clear-activity]').click();return true;")
    wait_for(lambda: run("return document.querySelectorAll('#transferActivity .transfer-row').length") == '0')
    assert run("return document.querySelectorAll('#transferPending .transfer-row').length") == '5'

    run("""
      document.querySelector('[data-tab=overview]').click();
      pairedExtra=[{id:'new-device',name:'New paired tablet',scopes:['file-transfer'],realm:'https'}];
      pushLocalChange(['remote-devices.json']);
      return true;
    """)
    wait_for(lambda: 'New paired tablet' in run("return document.querySelector('#dashboardDevices').textContent"))
    run("document.querySelector('[data-tab=manager-settings]').click();return true;")
    wait_for(lambda: run("""return !!document.querySelector('[data-feature="bcm-remote"]:checked')""") == 'true')
    run("""
      window.confirm=()=>true;
      const theme=document.querySelector('#managerTheme');
      theme.value='dark';theme.dispatchEvent(new Event('change'));
      const expiry=document.querySelector('#transferRetention');
      expiry.value='3600';expiry.dispatchEvent(new Event('change'));
      document.querySelector('[data-feature="bcm-remote"]').click();
      return true;
    """)
    wait_for(lambda: run("return preferences.theme+' '+document.documentElement.dataset.theme+' '+retainSeconds") == 'dark dark 3600')
    wait_for(lambda: run("""return !document.querySelector('[data-feature="bcm-remote"]').checked &&
        document.querySelector('#interfaceSettings').textContent.includes('Disabled')""") == 'true')
    assert run("""return !!document.querySelector('[data-feature="remote-input"]:checked') &&
        document.querySelector('#remoteFeatureSettings').textContent.includes('Unavailable')""") == 'true'
    run("""window.confirm=()=>false;
      document.querySelector('[data-feature="clipboard"]').click();return true;""")
    wait_for(lambda: run("""return !clipboardActive && !document.querySelector('[data-feature="clipboard"]').disabled""") == 'true')
    run("window.confirm=()=>true;return true;")
    run("document.querySelector('#resetAppearance').click();return true;")
    wait_for(lambda: run("return preferences.theme") == 'system')
    run("document.querySelector('[data-tab=guides]').click();return true;")
    wait_for(lambda: run("return document.querySelector('#guideTopics').childElementCount>15") == 'true')
    run("""
      const search=document.querySelector('#guideSearch');
      search.value='KScreen';search.dispatchEvent(new Event('input'));
      return true;
    """)
    assert run("return document.querySelector('#guideTopics').textContent.includes('KScreen')") == 'true'
    run("""
      const article = document.querySelector('#guideContent');
      article.style.minHeight = '175vh';
      window.scrollTo(0,document.documentElement.scrollHeight);
      document.querySelector('#guideTopics button').click();
      return true;
    """)
    wait_for(lambda: run("return Math.abs(document.querySelector('#guideContent').getBoundingClientRect().top) < 2") == 'true')
    run("""
      window.scrollTo(0,document.documentElement.scrollHeight);
      document.querySelector('#guideTopics button[aria-current=page]').click();
      return true;
    """)
    wait_for(lambda: run("return Math.abs(document.querySelector('#guideContent').getBoundingClientRect().top) < 2") == 'true')
    assert run("""
      const topics = [...document.querySelectorAll('nav [data-tab]')].map(button=>button.dataset.tab);
      return topics.every(id=>document.querySelectorAll('#'+id+' [data-context-guide]').length===1) &&
        !document.querySelector('#diagnostics [data-doc], [data-tab=ssh]');
    """) == 'true'
    assert run("""
      for (const [id,[topic,anchor]] of Object.entries(contextualGuides)) {
        document.querySelector('#'+id+' [data-context-guide]').click();
        const article=document.querySelector('#guideContent');
        if (currentTab!=='guides'||article.dataset.guide!==topic||
            (anchor&&!article.querySelector('#guide-'+anchor))) throw Error('Missing context for '+id);
      }
      return true;
    """) == 'true'
    assert run("""
      const navigate = id => document.querySelector('[data-tab="'+id+'"]').click();
      const ids = ['install','bcm-remote','guides'];
      const pages = ids.map(id=>document.getElementById(id));
      for (const page of pages) page.style.minHeight = '175vh';
      try {
        for (const id of ids) {
          window.scrollTo(0,400);
          if (window.scrollY < 200) throw Error('Expected to start partway down the previous section.');
          navigate(id);
          await new Promise(resolve=>requestAnimationFrame(resolve));
          if (currentTab !== id || window.scrollY !== 0) throw Error('Section did not start at the top: '+id);
        }
        window.scrollTo(0,400);
        const previous = window.scrollY;
        navigate('guides');
        return previous > 0 && window.scrollY === previous;
      } finally {
        for (const page of pages) page.style.minHeight = '';
      }
    """) == 'true'
    run("document.querySelector('[data-tab=aliases]').click();return true;")
    wait_for(lambda: run("return document.querySelectorAll('#aliasActionRows [data-copy-ssh]').length") == '2')
    assert run("""return [...document.querySelectorAll('#aliasActionRows [data-copy-ssh]')]
      .map(item=>item.dataset.copySsh).sort().join(' ').includes('/bin/VolumeUp') &&
      [...document.querySelectorAll('#aliasActionRows [data-copy-ssh]')]
      .some(item=>item.dataset.copySsh.endsWith('audio-control volume-down'));""") == 'true'
    run("""
      Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copiedCommand=text;}},configurable:true});
      [...document.querySelectorAll('#aliasActionRows [data-copy-ssh]')]
        .find(item=>item.dataset.copySsh.endsWith(' volume-down')).click();
      const field=document.querySelector('[data-alias-primary="builtin:VolumeDown"]');
      field.value='VolumeLower';field.dispatchEvent(new Event('input',{bubbles:true}));
      document.querySelector('#aliasSave').click();
      return true;
    """)
    wait_for(lambda: run("return fixtureDownAlias") == 'VolumeLower')
    assert run("return window.copiedCommand") == '~/.local/share/bazzite-companion-manager/bin/audio-control volume-down'
    wait_for(lambda: run("""return [...document.querySelectorAll('#aliasActionRows [data-copy-ssh]')]
      .some(item=>item.dataset.copySsh.endsWith('/VolumeLower'));""") == 'true')
    run("""
      document.querySelector('[data-tab=clipboard]').click();
      fixtureModules={};fixtureControllers=false;fixtureTransfer=false;
      pushLocalChange(['components.json']);
      return true;
    """)
    wait_for(lambda: run("return currentTab") == 'overview')
    assert run("""return ['clipboard','bcm-remote','screens','keyboard','controllers','aliases','reference','steam']
      .every(id=>document.querySelector('[data-tab="'+id+'"]').hidden) &&
      document.querySelector('#dashboardTransfers').closest('.panel').hidden &&
      document.querySelector('#manager-settings #lanWakePanel') !== null;""") == 'true'
    run("""
      fixtureModules={'bcm-remote':true,audio:true,displays:true,clipboard:true,keyboard:true,ssh:true};
      fixtureControllers=true;fixtureTransfer=true;
      pushLocalChange(['components.json']);
      return true;
    """)
    wait_for(lambda: run("return !document.querySelector('[data-tab=clipboard]').hidden") == 'true')
    for section, selector in (('manager-settings', '#managerTheme'), ('screens', '#screenSelect')):
        assert run(f"""
          tab('{section}');
          const field=document.querySelector('{selector}');
          field.dispatchEvent(new PointerEvent('pointerdown', {{bubbles:true, pointerType:'mouse'}}));
          field.focus({{preventScroll:true}});
          return document.activeElement===field && getComputedStyle(field).outlineStyle==='none';
        """) == 'true', selector
        assert run(f"""
          const field=document.querySelector('{selector}');
          field.dispatchEvent(new KeyboardEvent('keydown', {{bubbles:true, key:'ArrowDown'}}));
          const style=getComputedStyle(field);
          const hasInsetOutline=style.outlineStyle==='solid' && parseFloat(style.outlineOffset)<0;
          field.blur();
          return hasInsetOutline;
        """) == 'true', selector
    run("document.querySelector('[data-tab=clipboard]').click();return true;")
    for width,height in ((620,480),(620,900),(860,600),(1024,768),(1180,760),(1440,900),(1920,1080),(2560,1440),(3840,2160)):
        window.set_default_size(width,height)
        wait_for(lambda: int(run("return innerWidth")) == width)
        overflow = run("""
          const views=[...document.querySelectorAll('.view')], current=document.querySelector('.view.visible');
          current.classList.remove('visible');
          const overflow=views.filter(view=>{view.classList.add('visible');
            const tooWide=document.documentElement.scrollWidth>innerWidth;
            view.classList.remove('visible');return tooWide;});
          current.classList.add('visible');
          return overflow.map(view=>view.id).join(',');
        """)
        assert not overflow,(width,overflow)
        assert run("""
          const view=document.querySelector('#screens');
          view.classList.add('visible');
          const select=document.querySelector('#screenSelect');
          select.replaceChildren(new Option('A'.repeat(140),'long'));
          const field=select.getBoundingClientRect();
          const button=document.querySelector('#screenNew').getBoundingClientRect();
          view.classList.remove('visible');
          return field.right<=innerWidth && (field.right<=button.left||field.bottom<=button.top);
        """) == 'true'
    for theme in ('light','dark','system'):
        selected = repr(theme)
        run(f"""
          const field=document.querySelector('#managerTheme');
          field.value={selected};field.dispatchEvent(new Event('change'));
          document.querySelector('#guideSearch').value='Requirements';
          tab('guides','docs-dependencies');
          return true;
        """)
        wait_for(lambda: run(f"return preferences.theme==={selected}") == 'true')
        for width in (860,1440):
            window.set_default_size(width,760)
            wait_for(lambda: int(run("return innerWidth")) == width)
            assert run("""
              const article=document.querySelector('#guideContent');
              return article.dataset.guide==='docs-dependencies' &&
                article.querySelectorAll('.guide-table[tabindex="0"]').length>=2 &&
                [...article.querySelectorAll('.guide-table')].every(table=>table.getBoundingClientRect().right<=innerWidth) &&
                document.documentElement.scrollWidth<=innerWidth;
            """) == 'true'
    run("tab('clipboard');return true;")
    for zoom in (1.25,1.5,2):
        view.set_zoom_level(zoom)
        run("await new Promise(resolve=>requestAnimationFrame(resolve));return true;")
        assert run("return document.documentElement.scrollWidth <= innerWidth") == 'true'
    window.destroy()


def exercise_packaged_live_transfer(pyz, profile):
    from file_transfer import Transfers, access
    profile.mkdir()
    app = profile/'.local/share/bazzite-companion-manager'
    from zipfile import ZipFile
    with ZipFile(pyz) as package:
        for path,member in (('backend/release.json','release.json'),('backend/file_transfer.py','file_transfer.py'),
                            *((f'remote-app/{name}',f'BCM-Remote/{name}') for name in ('index.html','sw.js','file-transfer.js'))):
            output = app/path
            output.parent.mkdir(parents=True,exist_ok=True)
            output.write_bytes(package.read(member))
    token = secrets.token_urlsafe(32)
    read_fd, write_fd = os.pipe()
    with os.fdopen(write_fd,'wb') as pipe:
        pipe.write(token.encode('ascii'))
    code = """
import runpy, sys
from pathlib import Path
home = Path(sys.argv.pop(1))
Path.home = classmethod(lambda cls: home)
sys.argv = sys.argv[1:]
sys.path.insert(0, sys.argv[0])
runpy.run_path(sys.argv[0], run_name='test_bootstrap')['launch'](Path(sys.argv[0]))
"""
    try:
        manager = subprocess.Popen([sys.executable,'-c',code,str(profile),str(pyz),
                                    '--no-browser','--restart-fd',str(read_fd)],
                                   pass_fds=(read_fd,),stdout=subprocess.PIPE,text=True)
    finally:
        os.close(read_fd)
    view = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral())
    window = Gtk.Window(default_width=1180,default_height=760,child=view)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(manager.stdout,selectors.EVENT_READ)
            assert selector.select(10), 'Packaged Manager did not start'
            address = re.search(r'127\.0\.0\.1:\d+',manager.stdout.readline())
        assert address, 'Packaged Manager did not report its loopback address'
        origin = 'http://' + address[0]
        with urlopen(Request(origin+'/api/manager/changes', headers={'X-Bazzite-Token':token}),timeout=5) as response:
            assert response.status == 200
        window.present()
        view.load_uri(origin+'/?token='+token)
        run = browser_script(view)
        wait_for(lambda: not view.is_loading())
        wait_for(lambda: run("return currentTab") == 'install')
        run("document.querySelector('[data-tab=clipboard]').click();return true;")
        wait_for(lambda: 'No recent transfers' in run("return document.querySelector('#transferActivity').textContent"))

        spool = Transfers(profile/'.config/bazzite-companion-manager')
        inbox = profile/'inbox'
        inbox.mkdir()
        with patch.object(Path,'home',return_value=profile), patch.object(access,'ROOT',spool.base):
            spool.set_folder(inbox)
        wait_for(lambda: 'inbox' in run("return document.querySelector('#transferFolder').textContent"),seconds=5)
        for index, name, panel in (('1','From Remote.txt','transferActivity'),('2','New on Dashboard.txt','dashboardTransfers')):
            with patch.object(Path,'home',return_value=profile), patch.object(access,'ROOT',spool.base):
                spool.receive(index*32,'a'*32,name,7,BytesIO(b'fixture'),lambda: None)
            wait_for(lambda: run(f"""
              const panel = document.getElementById('{panel}');
              const row = panel.querySelector('[data-id="{index*32}"]');
              return !!row && row.querySelector('small').textContent.includes('Saved on this PC');
            """) == 'true',seconds=5)
            assert run(f"""return document.querySelector('#{panel} [data-id="{index*32}"] strong').textContent""") == name
            run("document.querySelector('[data-tab=overview]').click();return true;")
    finally:
        window.destroy()
        manager.terminate()
        manager.communicate(timeout=10)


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
        exercise_packaged_live_transfer(pyz,staging/'live-profile')
    print('WebKitGTK verified Manager layouts, live packaged File Transfer, controller wake, pairing, DNS and uninstall feedback.')
