import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync} from 'node:fs';
import {KINDS, merge, mergeDisplayEdit, equal, backup, importBackup, validateConfig, request, httpsAddress, connectionAddress, quickAccess, searchActions, backupPreferences} from '../public/model.js';
import {clampView} from '../public/desktop-viewer.js';
import {referencePDF} from '../public/pdf.js';
import '../public/display-layout.js';

test('uses fractional scaled portrait geometry, negative coordinates and directional edge snapping', () => {
  const {geometry,snap} = globalThis.BSMDisplayLayout;
  const portrait = geometry('DP-1',{mode:'2560x1440@60',orientation:'left',scale:1.5,position:'-960,0'});
  const landscape = geometry('DP-2',{mode:'1920x1080@60',scale:1,position:'0,0',primary:true});
  const third = geometry('DP-3',{mode:'1920x1080@60',position:'1920,-100'});
  assert.equal(portrait.x,-960);
  assert.equal(portrait.w,960);
  assert.equal(portrait.h,1707);
  assert.equal(landscape.primary,true);
  assert.equal(snap(portrait,[portrait,landscape,third],-963,5,12).join(','),'-960,0');
  assert.equal(snap(landscape,[portrait,landscape,third],3,-102,12).join(','),'0,-100');
});

const id = 'a'.repeat(32);
const action = 'target:builtin:AudioCycle';
const binding = {name:'Audio', buttons:['VIEW','A'], action, hold_ms:1800, cooldown_ms:1000, enabled:true};
const config = {
  preferred:'steam',controllerSync:false,
  controllers:Object.fromEntries(KINDS.map(kind => [kind,kind === 'steam' ? {[id]:binding} : {}])),
  keyboard:{a:{id:'a',name:'Volume',key:'A',modifiers:['CTRL','ALT'],action,enabled:true}},
  displays:{desk:{outputs:{'DP-1':{enabled:true,mode:'1920x1080@60',primary:true}},audio:{mode:'auto'}}},
};
const snapshot = {
  controllers:Object.fromEntries(KINDS.map(kind => [kind,{buttons:['VIEW','A','B']}])) ,
  catalog:{selectable:[action],targets:[{target:'builtin:AudioCycle',minHoldMs:100}],groups:[]},
  glyphs:{steam:{A:[['c',16,16,11],['t','A']], VIEW:[['r',6,10,15,14]]}},
};
const copy = () => structuredClone(config);

test('merges independent configuration changes', () => {
  const phone = copy(), pc = copy();
  phone.controllers.steam[id].hold_ms = 2700;
  pc.keyboard.a.key = 'B';
  const result = merge(config,phone,pc);
  assert.equal(result.conflicts.length,0);
  assert.equal(result.config.controllers.steam[id].hold_ms,2700);
  assert.equal(result.config.keyboard.a.key,'B');
});

test('exposes an edit/delete conflict and applies the chosen version', () => {
  const phone = copy(), pc = copy();
  delete phone.controllers.steam[id];
  pc.controllers.steam[id].hold_ms = 3800;
  const result = merge(config,phone,pc);
  assert.equal(result.conflicts.length,1);
  const key = 'controllers/steam/' + id;
  assert.equal(result.conflicts[0].local,undefined);
  assert.ok(equal(merge(config,phone,pc,{[key]:'pc'}).config,pc));
  assert.ok(equal(merge(config,phone,pc,{[key]:'phone'}).config,phone));
});

test('recognizes the same applied changes after reconnecting', () => {
  const changed = copy();
  changed.preferred = 'xbox';
  assert.ok(equal(merge(config,changed,changed).config,changed));
});

test('keeps logical portrait centering across repeated moves and config reload', () => {
  const {geometry,snap} = globalThis.BSMDisplayLayout;
  const display = {enabled:true,mode:'2560x1440@60',orientation:'right',scale:1.5,position:'-960,-314'};
  const wide = geometry('DP-2',{mode:'1920x1080@60',position:'0,0',primary:true});
  const third = geometry('DP-3',{mode:'3840x2160@60',scale:2,position:'1920,200'});
  for (let i=0; i<10; i++) {
    const portrait = geometry('DP-1',JSON.parse(JSON.stringify(display)));
    assert.deepEqual(snap(portrait,[portrait,wide,third],portrait.x-2,portrait.y+3,12),[-960,-314]);
    assert.equal(portrait.x+portrait.w,wide.x);
    assert.ok(Math.abs((portrait.y+portrait.h/2)-(wide.y+wide.h/2)) <= 0.5);
    assert.deepEqual([portrait.w,portrait.h],[960,1707]);
  }
});

test('preserves audio and differing display edits when background sync updates an open profile', () => {
  const base = copy().displays.desk;
  const local = structuredClone(base);
  local.outputs['DP-1'].position = '-960,-314';
  const latest = structuredClone(base);
  latest.audio = {mode:'device',move_streams:true,target:{sink_name:'fixture'}};
  latest.outputs['DP-2'] = {enabled:true,position:'0,0'};
  const merged = mergeDisplayEdit(base,local,latest);
  assert.deepEqual(merged.audio,latest.audio);
  assert.equal(merged.outputs['DP-1'].position,'-960,-314');
  assert.equal(merged.outputs['DP-2'].position,'0,0');
  latest.outputs['DP-1'].position = '-960,-500';
  assert.throws(() => mergeDisplayEdit(base,local,latest),/edits are still open/);
  const next = copy();
  next.displays['Living Room'] = merged;
  assert.ok(validateConfig(next,snapshot,config));
  next.displays['living room'] = merged;
  assert.throws(() => validateConfig(next,snapshot,config),/already uses this name/);
});

test('blocks local duplicate shortcuts and validates backups without credentials', () => {
  const duplicate = copy();
  duplicate.keyboard.b = {...duplicate.keyboard.a,id:'b'};
  assert.throws(() => validateConfig(duplicate,snapshot,config),/Duplicate key/);
  const archive = backup(config);
  assert.equal(archive.configuration.displays.desk.audio,undefined);
  assert.ok(equal(importBackup(archive,config,snapshot),config));
  assert.throws(() => importBackup({...archive,token:'secret'},config,snapshot),/Invalid configuration format/);
  assert.throws(() => importBackup({...archive,schema:2},config,snapshot),/Unsupported/);
  const manager = {format:'bazzite-shortcuts-manager-profile',schema:1,section:'keyboard',
    data:{version:2,bindings:[{...config.keyboard.a,key:'B'}]}};
  assert.equal(importBackup(manager,config,snapshot).keyboard.a.key,'B');
});

test('enforces HTTPS origins and handles authentication or version rejection', async () => {
  assert.throws(() => httpsAddress('http://pc.example.org'));
  assert.throws(() => httpsAddress('https://user:pw@pc.example.org'));
  assert.throws(() => httpsAddress('https://192.168.0.10'));
  const pc = {endpoint:'https://pc.example.org:8766',device:id,token:'dedicated-token'};
  const ok = await request(pc,'status',undefined,async (url, options) => {
    assert.equal(url,'https://pc.example.org:8766/remote/v1/status');
    assert.equal(options.headers.Authorization,'Bearer ' + id + '.dedicated-token');
    assert.equal(options.credentials,'omit');
    assert.equal(options.redirect,'error');
    return {ok:true,status:200,json:async () => ({protocol:1})};
  });
  assert.equal(ok.protocol,1);
  await assert.rejects(() => request(pc,'status',undefined,async () =>
    ({ok:false,status:401,json:async () => ({error:'revoked'})})),{status:401});
  await assert.rejects(() => request(pc,'status',undefined,async () =>
    ({ok:true,status:200,json:async () => ({protocol:9})})),{status:426});
});

test('limits Local HTTP to the current app origin and rejects paths and credentials', () => {
  const local = 'http://192.168.10.2:8765';
  assert.equal(connectionAddress(local,local),local);
  assert.equal(connectionAddress('https://pc.example.org:8766',local),'https://pc.example.org:8766');
  for (const [url, origin] of [
    [local, 'https://pc.example.org:8766'],
    [local, 'http://192.168.10.3:8765'],
    [local+'/other', local],
    [local+'?other', local],
    ['http://name@192.168.10.2:8765',local],
  ]) assert.throws(() => connectionAddress(url,origin));
});

test('builds a searchable PDF with controller vectors and correct cross-reference positions', () => {
  const pdf = referencePDF({name:'Test PC',snapshot,draft:config}, ['steam','keyboard']);
  assert.ok(pdf.startsWith('%PDF-1.4'));
  assert.match(pdf,/BAZZITE SHORTCUTS/);
  assert.match(pdf,/Steam Controller/);
  assert.match(pdf,/\(Audio\)/);
  assert.match(pdf,/ re S/);
  const xref = Number(pdf.match(/startxref\n(\d+)/)[1]);
  assert.equal(pdf.slice(xref,xref+4),'xref');
  if (process.env.BSM_PDF_TEST_OUTPUT) writeFileSync(process.env.BSM_PDF_TEST_OUTPUT,pdf);
});

test('installs, updates and serves only the allowlisted offline shell', async () => {
  const events = {};
  const removed = [];
  let installed, update, claimed;
  const self = {registration:{scope:'https://app.example.org/remote/'}, clients:{claim:async () => {claimed = true;}},
    addEventListener:(name,handler) => {events[name] = handler;}, skipWaiting:async () => {update = true;}};
  const cache = {addAll:async requests => {installed = requests;}, match:async key => 'cached ' + key};
  const caches = {open:async () => cache, keys:async () => ['other-site','bsm-remote:/remote/:old'],
    delete:async key => {removed.push(key);}};
  const LocalRequest = class { constructor(url, options) {this.url = String(url); this.options = options;} };
  const LocalURL = URL;
  const source = readFileSync(new URL('../public/sw.js',import.meta.url),'utf8');
  Function('self','caches','Request','URL',source)(self,caches,LocalRequest,LocalURL);
  await new Promise(resolve => events.install({waitUntil:value => value.then(resolve)}));
  assert.ok(installed.some(asset => asset.url.endsWith('/index.html')));
  assert.ok(installed.some(asset => asset.url.endsWith('/scanner.js')));
  assert.ok(installed.some(asset => asset.url.endsWith('/guide.txt')));
  assert.ok(installed.some(asset => asset.url.endsWith('/vendor/jsQR-1.4.0.js')));
  assert.ok(installed.every(asset => asset.options.cache === 'reload' && !asset.url.includes('/remote/v1/')));
  await new Promise(resolve => events.activate({waitUntil:value => value.then(resolve)}));
  assert.ok(claimed);
  assert.equal(removed.join(','),'bsm-remote:/remote/:old');
  await new Promise(resolve => events.message({data:'apply-update',waitUntil:value => value.then(resolve)}));
  assert.ok(update);
  let reply;
  events.fetch({request:{mode:'navigate',method:'GET',url:self.registration.scope},respondWith:value => {reply = value;}});
  assert.equal(await reply,'cached https://app.example.org/remote/index.html');
  reply = undefined;
  events.fetch({request:{mode:'cors',method:'POST',url:'https://app.example.org/remote/v1/clipboard'},respondWith:value => {reply = value;}});
  assert.equal(reply,undefined);
});


test('migrates a local PC draft without losing changes or device preferences', async () => {
  const snapshot = {controllers:{}};
  const previous = {id:'pc1',draft:snapshot,token:'device-token',autoSync:false,mac:'obsolete',wake:{relayToken:'obsolete'},favorites:[{id:'one'},{id:'wake'}]};
  let updated;
  const cursor = {value:previous, update:value => {updated = value;}, continue() {}};
  const cursorRequest = {result:cursor};
  const db = {result:cursor, close() {}};
  const openRequest = {result:db, transaction:{objectStore:() => ({openCursor:() => cursorRequest})}};
  const indexedDB = {open(name,version) {
    assert.equal(name,'bsm-remote');
    assert.equal(version,3);
    Promise.resolve().then(() => {
      openRequest.onupgradeneeded({oldVersion:1});
      cursorRequest.onsuccess();
      openRequest.onsuccess();
    });
    return openRequest;
  }};
  const source = readFileSync(new URL('../public/storage.js',import.meta.url),'utf8').replace(/^export /gm,'');
  const connect = Function('indexedDB',source + '\nreturn connect;')(indexedDB);
  await connect();
  assert.equal(updated.draft,snapshot);
  assert.equal(updated.token,previous.token);
  assert.equal(updated.autoSync,false);
  assert.deepEqual(updated.favorites,[{id:'one'}]);
  assert.equal(updated.mac,undefined);
  assert.equal(updated.wake,undefined);
  assert.equal(updated.serial,0);
});

test('keeps Quick Access ordering and hidden links independently from Favorites', () => {
  const favorites = [{id:'volume',label:''}];
  assert.deepEqual(quickAccess(['audio','obsolete','audio','controllers']),['audio','controllers']);
  assert.deepEqual(quickAccess([]),[]);
  assert.deepEqual(backupPreferences({quickAccess:[],favorites}),{quickAccess:[],favorites});
});

test('searches actions by alias, category, description and permission', () => {
  const groups = [{id:'audio',title:'Playback',entries:[
    {id:'play',name:'Resume music',description:'Toggle media',shortCommand:'bsm playnow',runnable:true},
    {id:'custom',name:'Resume custom music',custom:true,shortCommand:'ResumeCustom',runnable:true},
    {id:'disabled',name:'Resume unused',installed:false,shortCommand:'Unused',runnable:true},
  ]}];
  assert.deepEqual(searchActions(groups,'playback playnow',['control']).map(entry=>entry.action.id),['play']);
  assert.deepEqual(searchActions(groups,'toggle',['control']).map(entry=>entry.action.id),['play']);
  assert.deepEqual(searchActions(groups,'resume',['control','custom']).map(entry=>entry.action.id),['play','custom']);
  assert.deepEqual(searchActions(groups,'playback',['configuration']),[]);
});

test('searches Clipboard aliases with Clipboard permission and omits actions without an alias', () => {
  const groups = [{id:'clipboard',title:'Clipboard',entries:[
    {id:'read',name:'Read PC Clipboard',shortCommand:'ClipRead',clipboard:'read',runnable:false},
    {id:'no-alias',name:'Send text',clipboard:'insert'},
  ]}];
  assert.deepEqual(searchActions(groups,'clipread',['clipboard']).map(item=>item.action.id),['read']);
  assert.deepEqual(searchActions(groups,'clipboard',['control']),[]);
  assert.deepEqual(searchActions(groups,'send',['clipboard']),[]);
});

test('bounds panning for portrait, super ultrawide and keyboard-covered viewports', () => {
  const vertical = clampView({x:10000,y:-10000},400,800,1080,1920,0,350);
  assert.equal(vertical.x,336);
  assert.ok(vertical.y < -600 && vertical.y > -800);
  const ultrawide = clampView({x:10000,y:-10000},1000,800,5120,1440,100,310);
  assert.equal(ultrawide.x,936);
  assert.ok(ultrawide.y <= 0);
  assert.deepEqual(clampView({x:0,y:0},1200,600,1900,900,0,600),{x:0,y:0});
});
