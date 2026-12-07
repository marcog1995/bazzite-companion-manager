import {KINDS, equal, merge, request, endpointAddress, randomUuid, validateConfig, backup, importBackup} from './model.js';
import {pcs, putPC, removePC, getSetting, putSetting} from './storage.js';
import {node, SECTIONS, chrome, dashboard, mappings, actionPage, clipboardPage, displaysPage, connectedDisplays, canApplyDisplay,
  settingsPage, conflictPage} from './ui.js';
import {referencePDF} from './pdf.js';
import {scanInvitation} from './scanner.js';

const SECURE_CONTEXT = globalThis.isSecureContext === true;

const view = document.getElementById('view');
const banner = document.getElementById('banner');
const menu = document.getElementById('mobile-menu');
const states = new Map();
const inFlight = new Set();
const formRoutes = new Set(['clipboard','controllers','keyboard','displays','settings']);
let paired = [];
let selected = '';
let route = 'dashboard';
let currentController = 'steam';
let theme = 'auto';
let invitation = null;
let scanner;
let pairing = false;
let newMapping = false;
let newDisplay = false;
let offlineReady = false;
let workerUpdate;
let installPrompt;
let lastForeground = 0;
let foregroundPending = false;
let viewChanged = false;
let setApplyingUpdate = false;
let renderedClipboardPC;
let pollTimer;
let noticeTimer;
let pageRevision = 0;
let changeMonitor;
const followupSync = new Set();
const current = () => paired.find(pc => pc.id === selected);
function state(id = selected) {
  if (!states.has(id)) states.set(id, {connection:'Unreachable'});
  return states.get(id);
}

function show(message, error = false) {
  clearTimeout(noticeTimer);
  banner.replaceChildren(...(message ? [node('p', {class:'notice' + (error ? ' error' : '')}, message)] : []));
  if (message && !error) noticeTimer = setTimeout(() => banner.replaceChildren(), 4000);
}

function completionNotice({returnToTop = false} = {}) {
  const page = pageRevision;
  return message => {
    if (page !== pageRevision) return;
    if (returnToTop) {
      menu.open = false;
      for (const section of view.querySelectorAll('details[open]')) section.open = false;
    }
    show(message);
    if (returnToTop) window.scrollTo(0,0);
  };
}

function go(target) {
  if (location.hash === '#' + target) return;
  location.hash = target;
}

function readRoute() {
  pageRevision++;
  show('');
  menu.open = false;
  const hash = location.hash.slice(1);
  viewChanged = true;
  if (hash.startsWith('pair=')) {
    try { invitation = decodeInvite(location.href); }
    catch (error) { show(error.message, true); }
    history.replaceState(null, '', '#settings');
    route = 'settings';
  } else route = Object.hasOwn(SECTIONS, hash) || hash === 'conflict' ? hash : 'dashboard';
  if (route !== 'settings') {
    scanner?.abort();
    invitation = null;
  }
}

function draw(force = false) {
  const pc = current();
  const status = state();
  const local = {...status, invitation, pairing, theme, newMapping, newDisplay, offlineReady,
    secureContext:SECURE_CONTEXT, update:!!workerUpdate, install:!!installPrompt};
  chrome(paired, selected, route, id => attempt(() => choose(id)));
  if (!force && !viewChanged && ((route === 'clipboard' && renderedClipboardPC === selected) ||
      (formRoutes.has(route) && (view.contains(document.activeElement) ||
        view.querySelector('details[open]') || (route === 'settings' && invitation))))) {
    if (route === 'displays') {
      updateConnectedPanel();
      updateDisplayControls();
    }
    return;
  }
  viewChanged = false;
  const screens = {
    dashboard: () => dashboard(pc, local, handlers),
    controllers: () => mappings(pc, local, handlers, currentController),
    keyboard: () => mappings(pc, local, handlers, 'keyboard'),
    clipboard: () => clipboardPage(pc, local, handlers),
    displays: () => displaysPage(pc, local, handlers),
    settings: () => settingsPage(pc, local, handlers),
    conflict: () => status.conflict ? conflictPage(status.conflict.items, handlers) : dashboard(pc,local,handlers),
  };
  view.replaceChildren((screens[route] || (() => actionPage(pc,local,handlers,route)))());
  renderedClipboardPC = route === 'clipboard' ? selected : undefined;
}

function updateDisplayControls() {
  const pc = current();
  const status = state();
  for (const button of view.querySelectorAll('[data-apply-profile]')) {
    button.disabled = !canApplyDisplay(pc,status,button.dataset.applyProfile);
  }
}

function updateConnectedPanel() {
  const panel = document.getElementById('connected-displays');
  if (panel && route === 'displays') panel.replaceWith(connectedDisplays(current(), state(), handlers));
}

async function refreshConnected(pc = current()) {
  if (!pc?.draft || route !== 'displays' || pc.id !== selected || state(pc.id).connection !== 'Online') return;
  const local = state(pc.id);
  if (local.scanningDisplays || local.selectingDisplay) return;
  local.scanningDisplays = true;
  try {
    local.connected = await request(pc, 'connected-displays');
  } catch (error) {
    local.connected = {canSelect:false, connected:[], message:error.status === 426 ?
      'Update the Manager to use direct display selection.' : error.message};
  } finally {
    local.scanningDisplays = false;
    if (pc.id === selected) updateConnectedPanel();
  }
}

async function save(pc) {
  let saved;
  try { saved = await putPC(pc); }
  catch (error) { paired = await pcs(); throw error; }
  const i = paired.findIndex(p => p.id === saved.id);
  if (i === -1) paired.push(saved); else paired[i] = saved;
  return saved;
}

function message(error) {
  if (error instanceof TypeError || error.name === 'AbortError') {
    return SECURE_CONTEXT ?
      'PC unreachable. Check Wi-Fi, local network access, DNS and HTTPS, then retry.' :
      'PC unreachable. Check Wi-Fi, local network access and that BSM Remote is enabled on the PC, then retry.';
  }
  return error.message || 'Operation failed.';
}

async function attempt(operation, id) {
  try { return await operation(); }
  catch (error) {
    if (id && (error instanceof TypeError || ['AbortError'].includes(error.name) || [401,426,503].includes(error.status))) {
      state(id).connection = 'Unreachable';
      if (id === selected) draw();
    }
    if (!id || id === selected) show(message(error), true);
    return undefined;
  }
}

async function choose(id) {
  if (id === 'add') { go('settings'); draw(true); return; }
  if (!id) return;
  if (id !== selected) {
    pageRevision++;
    changeMonitor?.abort();
  }
  selected = id;
  newMapping = newDisplay = false;
  currentController = current()?.draft?.preferred ?? 'steam';
  await putSetting('selected', id);
  show('');
  draw(true);
  await foreground(true);
}

function decodeInvite(value) {
  let url;
  try { url = new URL(value); } catch { throw Error('Paste a pairing link created in the Manager.'); }
  if (url.origin !== location.origin || url.username || url.password ||
      !url.hash.startsWith('#pair=') || url.hash.length > 2300) {
    throw Error('Use a pairing link created for this BSM Remote address.');
  }
  const encoded = url.hash.slice(6).replaceAll('-', '+').replaceAll('_','/');
  try {
    const data = JSON.parse(atob(encoded));
    if (typeof data.name !== 'string' || !data.name.trim() || Array.from(data.name).length > 64 ||
        (data.code !== undefined && !/^[A-Za-z0-9_-]{43}$/.test(data.code))) throw Error();
    return {name:data.name, endpoint:endpointAddress(data.endpoint), code:data.code};
  } catch { throw Error('The pairing link is invalid. Create a fresh invitation in the Manager.'); }
}

async function pair(fields) {
  if (pairing) return;
  if (!fields.name || !fields.deviceName || !/^[A-Za-z0-9_-]{43}$/.test(fields.code)) {
    throw Error('Enter the PC name, device name and one-time code.');
  }
  const endpoint = endpointAddress(fields.endpoint);
  const old = paired.find(pc => pc.endpoint === endpoint);
  if (old && !confirm('Replace the pairing for this PC? Its local configuration and preferences will be kept.')) return;
  pairing = true;
  try {
    let reply;
    try { reply = await request({endpoint}, 'pair', {code:fields.code, deviceName:fields.deviceName}); }
    catch (error) {
      if (error.status === 403) throw Error('The pairing code is invalid, expired or already used. Create a new code in the Manager.');
      throw error;
    }
    if (!/^[0-9a-f]{32}$/.test(reply.device) || !/^[\w-]{43}$/.test(reply.token) || !Array.isArray(reply.scopes)) {
      throw Error('The Manager returned invalid pairing data.');
    }
    const saved = await save({...old, id:old?.id ?? randomUuid(), name:fields.name, endpoint,
      device:reply.device, token:reply.token, scopes:reply.scopes,
      autoSync:old?.autoSync ?? true, favorites:old?.favorites ?? []});
    invitation = null;
    selected = saved.id;
    await putSetting('selected', saved.id);
    go('dashboard');
    draw(true);
    await synchronize(saved.id);
    queueAutoSync(saved.id, 60_000);
  } finally { pairing = false; }
}

function accept(pc, snapshot, draft = snapshot.configuration, pendingPush = null) {
  return save({...pc, snapshot, base:snapshot.configuration, draft, pendingPush, lastSync:Date.now()});
}

async function synchronize(id, choices, expectedRevision, automatic = false) {
  const done = completionNotice({returnToTop:true});
  let pc = paired.find(item => item.id === id);
  if (!pc) return;
  if (inFlight.has(id)) {
    if (automatic) followupSync.add(id);
    return;
  }
  inFlight.add(id);
  const runtime = state(id);
  if (runtime.connection !== 'Online') runtime.connection = 'Connecting';
  let connected = false;
  if (id === selected && !automatic) { show(''); draw(); }
  try {
    if (automatic && pc.snapshot && !pc.pendingPush && (runtime.conflict || equal(pc.base, pc.draft))) {
      const latest = await request(pc, 'status');
      runtime.cursor = latest.cursor;
      connected = true;
      if (runtime.conflict && latest.revision === runtime.conflict.revision) return;
      if (!runtime.conflict && latest.revision && latest.revision === pc.snapshot.revision &&
          latest.catalogStamp === pc.snapshot.catalogStamp) {
        runtime.conflict = null;
        return;
      }
    }
    for (let tries = 0; tries < 3; tries++) {
      const current = await request(pc,'snapshot');
      runtime.cursor = current.cursor;
      pc = paired.find(item => item.id === id);
      if (!pc) return;
      connected = true;
      runtime.connection = 'Synchronizing';
      if (id === selected) draw();
      if (!current.configuration || !current.revision || !current.catalog) throw Error('Manager sent an incomplete snapshot.');
      const acknowledged = pc.pendingPush && pc.pendingPush.id === current.receipt ? pc.pendingPush : null;
      if (!pc.base || (acknowledged && equal(acknowledged.submitted, pc.draft))) {
        await accept(pc, current);
        break;
      }
      const base = acknowledged ? acknowledged.submitted : pc.base;
      const local = pc.draft;
      const remote = current.configuration;
      const result = merge(base, local, remote, current.revision === expectedRevision ? choices : {});
      if (result.conflicts.length) {
        runtime.conflict = {revision:current.revision, items:result.conflicts};
        if (id === selected) show('Resolve the conflicting changes before synchronizing.', true);
        return;
      }
      runtime.conflict = null;
      if (equal(result.config, remote)) { await accept(pc, current); break; }
      validateConfig(result.config, current, local);
      const kinds = KINDS.filter(kind => !equal(result.config.controllers[kind],remote.controllers[kind]));
      const syncSource = result.config.controllerSync && kinds.length === 1 && !pc.restoreAll &&
        equal(base.controllers, remote.controllers) ? kinds[0] : undefined;
      const transaction = randomUuid().replaceAll('-','');
      pc = await save({...pc, pendingPush:{id:transaction, submitted:local}});
      try {
        const updated = await request(pc,'sync',{transaction, revision:current.revision,
          configuration:result.config, ...(syncSource ? {syncSource} : {})});
        await accept({...pc, restoreAll:false},updated);
        break;
      } catch (error) {
        if (error.status === 409 && tries < 2) continue;
        throw error;
      }
    }
    runtime.conflict = null;
    if (id === selected && !automatic) done('Synchronization complete.');
  } catch (error) {
    if (error.name === 'StalePCError') {
      followupSync.add(id);
      return;
    }
    if (!connected || !error.status || [401,403,426,503].includes(error.status)) runtime.connection = 'Unreachable';
    throw error;
  } finally {
    inFlight.delete(id);
    if (runtime.connection !== 'Unreachable') runtime.connection = 'Online';
    if (id === selected) draw();
    if (followupSync.delete(id) && runtime.connection === 'Online') queueAutoSync(id);
    if (runtime.connection === 'Online') watchChanges(id,runtime.cursor);
  }
}

function watchChanges(id, cursor) {
  if (id !== selected || (!current()?.autoSync && route !== 'displays') || !cursor || changeMonitor ||
      document.visibilityState === 'hidden') return;
  const controller = new AbortController();
  changeMonitor = controller;
  request(current(), 'changes?since=' + encodeURIComponent(cursor), undefined, fetch, controller.signal)
    .then(reply => {
      if (controller.signal.aborted || id !== selected) return;
      if (current()?.autoSync) {
        if (reply.cursor !== cursor) queueAutoSync(id);
      } else if (route === 'displays') {
        return refreshConnected().finally(() => {
          if (changeMonitor === controller) changeMonitor = null;
          watchChanges(id,reply.cursor);
        });
      }
    })
    .catch(() => { /* The foreground timer remains the fallback. */ })
    .finally(() => { if (changeMonitor === controller) changeMonitor = null; });
}

function queueAutoSync(id = selected, delay = 350) {
  if (id !== selected || !current()?.autoSync || document.visibilityState === 'hidden') return;
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => { pollTimer = undefined; foreground(true); }, delay);
}

async function foreground(force = false) {
  if (!current() || document.visibilityState === 'hidden') return;
  if (foregroundPending) {
    if (force) queueAutoSync(selected, 1200);
    return;
  }
  if (!force && Date.now() - lastForeground < 4500) return;
  clearTimeout(pollTimer);
  pollTimer = undefined;
  foregroundPending = true;
  lastForeground = Date.now();
  const pc = current();
  try {
    await attempt(async () => {
      if (pc.autoSync && route !== 'conflict') return synchronize(pc.id, undefined, undefined, true);
      if (inFlight.has(pc.id)) return;
      state(pc.id).connection = 'Connecting';
      draw();
      try {
        const status = await request(pc,'status');
        state(pc.id).connection = 'Online';
        watchChanges(pc.id,status.cursor);
      } catch (error) {
        state(pc.id).connection = 'Unreachable';
        throw error;
      } finally { draw(); }
    },pc.id);
  } finally {
    foregroundPending = false;
    await refreshConnected(pc);
    const runtime = state(pc.id);
    runtime.failures = runtime.connection === 'Unreachable' ? (runtime.failures || 0) + 1 : 0;
    if (pollTimer === undefined) queueAutoSync(pc.id, 60_000 * Math.min(5, 2 ** Math.max(0, runtime.failures - 1)));
  }
}

async function edit(mutator, close = false) {
  const page = pageRevision;
  const displayEdit = route === 'displays';
  const done = completionNotice({returnToTop:close || displayEdit});
  const pc = current();
  const config = structuredClone(pc.draft);
  mutator(config);
  validateConfig(config, pc.snapshot, pc.draft);
  for (let tries = 0; ; tries++) {
    const latest = current();
    if (latest?.id !== pc.id) return;
    const result = merge(pc.draft, config, latest.draft);
    if (result.conflicts.length) throw Error('This shortcut changed while you were editing. Review the current version and try again.');
    try { await save({...latest, draft:result.config}); break; }
    catch (error) { if (error.name !== 'StalePCError' || tries >= 2) throw error; }
  }
  state(pc.id).conflict = null;
  if (page === pageRevision) {
    if (close) newMapping = false;
    if (displayEdit) newDisplay = false;
    draw(true);
    done('Changes saved on this device.');
  }
  if (displayEdit && pc.autoSync && state(pc.id).connection === 'Online') {
    void attempt(() => synchronize(pc.id, undefined, undefined, true), pc.id);
  } else queueAutoSync(pc.id);
}

function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], {type}));
  const anchor = node('a', {href:url, download:name});
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 15_000);
}

async function copy(text) {
  if (!text) throw Error('There is no text to copy.');
  const done = completionNotice();
  try { await navigator.clipboard.writeText(text); done('Copied.'); }
  catch { throw Error('Clipboard access is unavailable. Select the text and use the system Copy menu.'); }
}

async function online(route, body) {
  const pc = current();
  if (!pc || state(pc.id).connection !== 'Online') throw Error('This action requires an online PC.');
  return request(pc, route, body);
}

const safe = fn => (...args) => attempt(() => fn(...args),selected);

const handlers = {
  error: text => show(text,true),
  copy: safe(copy),
  pair: safe(pair),
  sync: safe(() => synchronize(selected)),
  edit: safe(edit),
  controller: kind => { currentController = kind; newMapping = false; draw(true); },
  defaults: safe(async () => {
    const page = pageRevision;
    const done = completionNotice({returnToTop:true});
    const pc = current();
    if (!confirm('Restore the default mappings for all controllers?')) return;
    const draft = {...pc.draft, controllers:structuredClone(pc.snapshot.defaults)};
    validateConfig(draft,pc.snapshot,pc.draft);
    await save({...pc, draft, restoreAll:true});
    queueAutoSync(pc.id);
    if (page === pageRevision) {
      newMapping = false;
      draw(true);
      done('Default controller mappings saved locally.');
    }
  }),
  addMapping: () => { newMapping = true; draw(true); },
  cancelMapping: () => { newMapping = false; draw(true); },
  addDisplay: () => { newDisplay = true; draw(true); },
  cancelDisplay: () => { newDisplay = false; draw(true); },
  audio: safe(async () => {
    const id = selected;
    state(id).audio = await online('audio');
    if (id === selected) draw(true);
  }),
  discover: safe(async () => {
    const pc = current();
    const response = await online('displays');
    if (!response.displays?.length) throw Error('No live displays were detected. Check Desktop Mode and KScreen.');
    const inventory = response.displays;
    state(pc.id).displays = inventory;
    await save({...pc, displayInventory:inventory});
    if (pc.id === selected) { draw(true); await refreshConnected(pc); }
  }),
  audioOutputs: pc => request(pc, 'audio-outputs'),
  selectAudio: safe(async id => {
    const done = completionNotice({returnToTop:true});
    const pc = current();
    const response = await online('select-audio-output', {id});
    if (pc.id !== selected || route !== 'audio') return;
    done(response.message);
    await handlers.audio();
  }),
  selectDisplay: safe(async id => {
    const done = completionNotice({returnToTop:true});
    const pc = current();
    const local = state(pc.id);
    if (local.selectingDisplay || local.scanningDisplays) return;
    local.selectingDisplay = true;
    updateConnectedPanel();
    try {
      local.connected = await online('select-display', {id});
      done('Display selection verified.');
    } catch (error) {
      local.selectingDisplay = false;
      await refreshConnected(pc);
      throw error;
    } finally {
      local.selectingDisplay = false;
      if (pc.id === selected) updateConnectedPanel();
    }
  }),
  apply: safe(async name => {
    const pc = current();
    const local = state(pc.id);
    if (!canApplyDisplay(pc,local,name)) throw Error('Sync the saved profile before applying it.');
    const done = completionNotice({returnToTop:true});
    local.applyingProfile = name;
    updateDisplayControls();
    try {
      const response = await online('apply-display',{name,profile:pc.draft.displays[name],confirmed:true});
      done(response.message || 'Profile applied.');
    } finally {
      local.applyingProfile = null;
      if (pc.id === selected && route === 'displays') updateDisplayControls();
    }
  }),
  clipboard: (pc, operation, text) => request(pc, 'clipboard', {
    operation, ...(text === undefined ? {} : {text})
  }),
  action: safe(async action => {
    if (!action) return;
    const done = completionNotice({returnToTop:true});
    const pc = current();
    const response = await online('action',{action:action.id, confirmation:action.confirm || undefined});
    if (pc.id !== selected) return;
    done(response.message);
    if (action.component === 'audio' && route === 'audio') await handlers.audio();
  }),
  details: safe(async action => {
    const pc = current();
    const result = await online('custom-details',{action:action.id});
    if (pc.id !== selected || route !== 'actions') return;
    const field = node('textarea', {readonly:'',autocomplete:'off',spellcheck:'false','aria-label':'Registered command'}, result.command);
    const dialog = node('dialog', {class:'card stack', 'aria-label':'Registered command and arguments'},
      node('h2', {}, action.name), field,
      node('div', {class:'toolbar'},
        node('button', {class:'btn', type:'button', onclick:() => attempt(() => copy(field.value))}, 'Copy command'),
        node('button', {class:'btn', type:'button', onclick:() => dialog.close()}, 'Close')));
    dialog.addEventListener('close', () => dialog.remove(), {once:true});
    document.body.append(dialog);
    dialog.showModal();
  }),
  toggleFavorite: safe(async id => {
    const done = completionNotice({returnToTop:true});
    const pc = current();
    const removing = pc.favorites.some(f => f.id === id);
    const favorites = removing ? pc.favorites.filter(f => f.id !== id) : [...pc.favorites,{id,label:''}];
    await save({...pc,favorites});
    draw();
    done(removing ? 'Favorite removed.' : 'Favorite saved.');
  }),
  invitation: safe(value => {
    invitation = value ? decodeInvite(value) : null;
    show('');
    draw(true);
  }),
  scan: safe(async () => {
    if (scanner) return;
    scanner = new AbortController();
    try {
      const scanned = await scanInvitation(value => {
        try { return decodeInvite(value); } catch { return null; }
      }, scanner.signal);
      if (scanned && route === 'settings') {
        invitation = scanned;
        show('');
        draw(true);
      }
    } finally { scanner = null; }
  }),
  preferences: safe(async prefs => {
    const done = completionNotice({returnToTop:true});
    const page = pageRevision;
    const pc = current();
    if (!prefs.name) throw Error('Enter a PC name.');
    await save({...pc,...prefs});
    queueAutoSync(pc.id);
    if (page === pageRevision) {
      draw(true);
      done('PC settings saved.');
    }
  }),
  remove: safe(async () => {
    const done = completionNotice({returnToTop:true});
    if (!confirm('Remove this PC and its stored configuration from this device? Revoke access in the Manager separately.')) return;
    const id = selected;
    await removePC(id);
    paired = paired.filter(pc => pc.id !== id);
    states.delete(id);
    const removingCurrent = selected === id;
    if (removingCurrent) {
      selected = paired[0]?.id || '';
      await putSetting('selected',selected);
    }
    draw(removingCurrent);
    done('PC removed from this device.');
  }),
  theme: safe(async value => {
    theme = value;
    document.documentElement.dataset.theme = theme;
    await putSetting('theme',theme);
  }),
  backup: safe(() => download('bsm-remote-backup.json', JSON.stringify(backup(current().draft),null,2),'application/json')),
  restore: safe(async file => {
    const done = completionNotice({returnToTop:true});
    const page = pageRevision;
    if (!file || file.size > 512_000) throw Error('Choose a BSM Remote JSON backup under 512 KB.');
    const pc = current();
    const draft = importBackup(JSON.parse(await file.text()),pc.draft,pc.snapshot);
    if (!confirm('Replace this PC’s local configuration with the imported backup?')) return;
    await save({...pc,draft,restoreAll:true});
    if (page === pageRevision) {
      draw(true);
      done('Backup restored locally. Use Sync now to send changes to the PC.');
    }
  }),
  pdf: safe(sections => {
    if (!sections.length) throw Error('Choose at least one PDF section.');
    download('bsm-remote-reference.pdf', referencePDF(current(),sections),'application/pdf');
  }),
  review: () => go('conflict'),
  resolve: safe(async choices => {
    const problem = state().conflict;
    if (problem.items.some(item => !choices[item.key])) throw Error('Choose a version for every conflict.');
    await synchronize(selected,choices,problem.revision);
    if (!state().conflict) go('dashboard');
  }),
  install: safe(async () => {
    const prompt = installPrompt;
    installPrompt = null;
    await prompt?.prompt();
    draw(true);
  }),
  update: () => { setApplyingUpdate = true; workerUpdate?.postMessage('apply-update'); },
};

function installHooks() {
  if (!SECURE_CONTEXT) return;
  window.addEventListener('beforeinstallprompt', event => { event.preventDefault(); installPrompt = event; draw(); });
  if (!('serviceWorker' in navigator)) return;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (setApplyingUpdate) location.reload();
  });
  attempt(async () => {
    const registration = await navigator.serviceWorker.register('./sw.js',{updateViaCache:'none'});
    function watch() {
      if (registration.waiting && navigator.serviceWorker.controller) { workerUpdate = registration.waiting; draw(); }
      registration.installing?.addEventListener('statechange', () => {
        if (registration.waiting && navigator.serviceWorker.controller) { workerUpdate = registration.waiting; draw(); }
      });
    }
    watch();
    registration.addEventListener('updatefound',watch);
    await navigator.serviceWorker.ready;
    offlineReady = true;
    draw();
  });
}

async function load() {
  readRoute();
  [paired,selected,theme] = await Promise.all([pcs(),getSetting('selected'),getSetting('theme')]);
  selected = current()?.id ?? paired[0]?.id ?? '';
  currentController = current()?.draft?.preferred ?? 'steam';
  theme ??= 'auto';
  document.documentElement.dataset.theme = theme;
  draw(true);
  document.addEventListener('click', event => { if (!menu.contains(event.target)) menu.open = false; });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
  });
  window.addEventListener('hashchange', () => {
    newMapping = false; newDisplay = false;
    readRoute();
    draw(true);
    if (route === 'displays') void foreground(true);
    else if (!current()?.autoSync && changeMonitor) {
      changeMonitor.abort();
      changeMonitor = null;
    }
    window.scrollTo(0,0);
  });
  window.addEventListener('online', () => foreground(true));
  window.addEventListener('pagehide', () => { scanner?.abort(); changeMonitor?.abort(); });
  window.addEventListener('pageshow', () => foreground());
  window.addEventListener('focus', () => foreground());
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      clearTimeout(pollTimer);
      pollTimer = undefined;
      changeMonitor?.abort();
      changeMonitor = null;
      document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
    } else attempt(async () => {
      paired = await pcs();
      draw();
      await foreground();
    });
  });
  installHooks();
  await foreground();
}

attempt(load);
