import {KINDS, equal, merge, request, connectionAddress, localId, validateConfig, backup, backupPreferences,
  importBackup, favoriteEntries, favoriteMap} from './model.js';
import {pcs, putPC, removePC, getSetting, putSetting} from './storage.js';
import {node, SECTIONS, chrome, dashboard, mappings, actionPage, fileTransferPage, displaysPage, connectedDisplays, canApplyDisplay,
  settingsPage, settingsHaveDrafts, refreshSettingsHost, actionSearch, conflictPage, desktopPage, wakeInfo, permittedSection,
  clipboardPage, remoteInputPage, hasSearchableActions} from './ui.js';
import {referencePDF} from './pdf.js';
import {attachDesktopViewer, desktopPan, exitDesktopFullscreen, toggleDesktopFullscreen,
  trackDesktopControls, trackDesktopViewport} from './desktop-viewer.js';
import {DesktopAudio} from './desktop-audio.js';
import {scanInvitation} from './scanner.js';
import {appUpdates} from './app-update.js';
import {RemoteInputSession} from './remote-input.js';

const view = document.getElementById('view');
const banner = document.getElementById('banner');
const menu = document.getElementById('mobile-menu');
const wideNavigation = matchMedia('(min-width: 1000px)');
const states = new Map();
const inFlight = new Set();
const formRoutes = new Set(['clipboard','remote-input','file-transfer','controllers','keyboard','displays','settings','conflict']);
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
let installPrompt;
let foregroundPending;
let foregroundAgain;
let viewChanged = false;
let editingForm = false;
let updateHolds = 0;
let renderedFileTransferPC;
let renderedRemoteInputPC;
let renderedActionsKey;
let renderedRemoteInputKey;
let remoteInputSession;
let pollTimer;
let pollDue;
let noticeTimer;
let pageRevision = 0;
let changeMonitor;
const followupSync = new Set();
const current = () => paired.find(pc => pc.id === selected);
const hasEditorChanges = () => route === 'settings' ? settingsHaveDrafts(view) : editingForm;
let desktopStream;
let desktopClosing;
let desktopStatus = '';
let renderedRecovery;
const updates = appUpdates(() => !desktopStream && !desktopClosing && !updateHolds && !inFlight.size &&
  !remoteInputSession?.desired && !pairing && !scanner && !invitation && !newMapping && !newDisplay && !document.querySelector('dialog[open]') &&
  (route === 'clipboard' ? !document.getElementById('clipboard-text')?.value :
    route === 'file-transfer' ? !document.getElementById('file-transfer-panel')?.hasSelectedFiles :
    !hasEditorChanges() && !(formRoutes.has(route) && view.querySelector('details[open]'))),
  () => { if (!offlineReady) { offlineReady = true; draw(); } });

function holdUpdate() {
  updateHolds++;
  updates.changed();
  return () => { updateHolds--; updates.changed(); };
}

const recoveryMessages = {
  pending:'BCM saved a layout from a previous stream. Retry it or keep the layout you use now.',
  unavailable:'Open a KDE Wayland desktop to check or restore the saved layout.',
  restoring:'Checking the saved display layout…',
  failed:'KDE could not verify the saved layout. Retry when the original displays are available, or keep the current layout.',
};

function closeMobileMenu() {
  menu.open = wideNavigation.matches;
}

function updateRemoteInputUI(inputState,message='') {
  const badge=document.getElementById('remote-input-status');
  if (!badge) return;
  badge.textContent=inputState;
  badge.classList.toggle('online',inputState==='Connected');
  badge.classList.toggle('warn',inputState!=='Connected');
  const detail=document.getElementById('remote-input-detail');
  if (detail) {
    detail.textContent=message;
    detail.hidden=!message || message==='Connected securely to this PC.' || message==='Input stopped.';
  }
  const connected=inputState==='Connected';
  const connect=document.getElementById('remote-input-connect');
  const disconnect=document.getElementById('remote-input-disconnect');
  if (connect) connect.disabled=connected||inputState==='Connecting'||inputState==='Reconnecting'||state().connection!=='Online'||state().remoteInputReady!==true;
  if (disconnect) disconnect.disabled=!remoteInputSession?.desired;
  const pad = document.getElementById('remote-touchpad');
  if (pad && pad.classList.contains('connected') !== connected) {
    pad.classList.toggle('connected',connected);
    document.querySelector('.remote-input-page')?.dispatchEvent(
      new CustomEvent('inputconnection',{detail:connected}));
  }
  if (inputState==='Disconnected') {
    if (!remoteInputSession?.desired) updates.changed();
  }
}

function stopRemoteInput() {
  const session=remoteInputSession;
  remoteInputSession=null;
  if (session) session.disconnect();
  if (state().inputState!=='Disconnected') state().inputState='Disconnected';
  updateRemoteInputUI('Disconnected','Input stopped.');
}

function startRemoteInput() {
  const pc=current();
  if (!pc||route!=='remote-input') return;
  if (remoteInputSession?.desired && remoteInputSession.pc.id===pc.id) {
    void remoteInputSession.resume().catch(()=>{});
    return;
  }
  stopRemoteInput();
  const session=new RemoteInputSession(pc,(inputState,message)=>{
    if (remoteInputSession!==session||pc.id!==selected) return;
    state(pc.id).inputState=inputState;
    updateRemoteInputUI(inputState,message);
  });
  remoteInputSession=session;
  void session.connect().catch(()=>{});
}

function hasDesktop(pc) {
  return !!pc && pc.endpoint === location.origin && state(pc.id).desktop === true;
}

function learnHost(pc, data, recoveryGeneration) {
  updates.backend(pc.endpoint,data.manager);
  const runtime = state(pc.id);
  if (typeof data.displayRecovery === 'string' && recoveryGeneration === runtime.recoveryGeneration) {
    runtime.displayRecovery = data.displayRecovery;
    runtime.recoveryGeneration = (runtime.recoveryGeneration || 0)+1;
    if (data.displayRecovery === 'clear') runtime.recoveryError = '';
  }
  if (['http','https','tailscale'].includes(data.mode) && data.mode !== runtime.mode) {
    runtime.mode = data.mode;
    void putSetting('connection-mode:' + pc.id,data.mode).catch(() => {});
  }
  if (data.components && typeof data.components === 'object') runtime.components = data.components;
  if (data.componentEnabled && typeof data.componentEnabled === 'object') runtime.componentEnabled = data.componentEnabled;
  if (runtime.componentEnabled?.['remote-input'] === false && remoteInputSession?.pc?.id === pc.id)
    stopRemoteInput();
  if (typeof data.clipboard === 'boolean') runtime.clipboard = data.clipboard;
  if (Array.isArray(data.catalog?.groups)) {
    runtime.actionGroups = data.catalog.groups;
    runtime.actionCatalog = data.catalog;
    runtime.actionCatalogKey = catalogKey(pc,data);
  }
  if (typeof data.fileTransfer === 'boolean') runtime.fileTransfer = data.fileTransfer;
  if (typeof data.remoteInputReady === 'boolean') runtime.remoteInputReady = data.remoteInputReady;
  if (typeof data.incomingCount === 'number') runtime.incomingCount = data.incomingCount;
  if (data.session !== undefined) runtime.session = data.session;
  if (data.cursor !== undefined) runtime.cursor = data.cursor;
  if (typeof data.desktop !== 'boolean') return;
  const enabled = pc.endpoint === location.origin && data.desktop;
  if (runtime.desktop === enabled) return;
  runtime.desktop = enabled;
  void putSetting('desktop:' + pc.id, enabled);
  if (!enabled && desktopStream?.pc.id === pc.id) stopDesktop();
}

function renderCaptureDisplays() {
  const picker = document.getElementById('desktop-display');
  if (!picker) return;
  const displays = state().captureDisplays || [];
  const active = desktopStream?.display?.id;
  const selectedDisplay = desktopStream ? (active || '') : picker.value;
  picker.replaceChildren(...displays.map(display => node('option',{value:display.id,selected:selectedDisplay===display.id},
      [display.label, display.connector !== display.label && display.connector, display.mode,
       ['left','right'].includes(display.orientation) && 'Portrait',
       display.primary && 'Primary', active===display.id && 'Streaming'].filter(Boolean).join(' · '))));
  document.getElementById('desktop-display-label').hidden = !desktopStream ||
    desktopStream.options?.configuration === 'adaptive' || displays.length < 2;
}

function showDisplayConfiguration() {
  const selector = document.getElementById('desktop-configuration');
  if (!selector) return;
  const preference = state().layoutPreference || {configuration:'adaptive',profile:''};
  const layouts = state().streamLayouts;
  const recovering = !!recoveryMessages[state().displayRecovery];
  const profiles = recovering ? [] : layouts?.profiles || [];
  const profile = document.getElementById('desktop-profile');
  selector.value = preference.configuration === 'profile' && !profiles.length && layouts ? 'adaptive' : preference.configuration;
  selector.querySelector('option[value=profile]').disabled = !profiles.length;
  profile.replaceChildren(node('option',{value:''},'Select a profile'),...profiles.map(name =>
    node('option',{value:name,selected:name===preference.profile},name)));
  document.getElementById('desktop-profile-label').hidden = selector.value !== 'profile';
  document.getElementById('desktop-layout-note').textContent = selector.value === 'adaptive' && (recovering || (layouts && !layouts.adaptive))
    ? 'Temporary display changes are unavailable. Adaptive Streaming will use the current layout.'
    : '';
}

function selectDisplayConfiguration() {
  const pc = current();
  if (!pc) return;
  const configuration = document.getElementById('desktop-configuration').value;
  const profile = document.getElementById('desktop-profile').value;
  state().layoutPreference = {configuration,profile};
  showDisplayConfiguration();
  updateDesktop();
}

async function loadCaptureDisplays(pc) {
  const runtime = state(pc.id);
  if (runtime.capturePending) return;
  runtime.capturePending = true;
  const generation = runtime.recoveryGeneration;
  try {
    const data = await request(pc,'desktop-displays');
    if (route !== 'desktop' || pc.id !== selected || !Array.isArray(data.displays)) return;
    if (!desktopStream && data.layouts) {
      state(pc.id).streamLayouts = data.layouts;
      if (runtime.recoveryGeneration === generation && !runtime.recoveryBusy)
        runtime.displayRecovery = data.displayRecovery || (data.recoveryPending ? 'pending' : 'clear');
      showDisplayConfiguration();
      updateDesktop();
    }
    if (desktopStream?.pc.id === pc.id) desktopStream.displayCursor = data.cursor;
    if (!equal(state(pc.id).captureDisplays || [],data.displays)) {
      state(pc.id).captureDisplays = data.displays;
      renderCaptureDisplays();
    }
  } catch {
    // Sunshine can still use its configured capture target.
  } finally { runtime.capturePending = false; }
}

function updateDesktop() {
  const page = document.getElementById('desktop-screen');
  if (!page) return;
  const available = hasDesktop(current());
  const online = state().connection === 'Online';
  const webRTC = typeof globalThis.RTCPeerConnection === 'function';
  const stream = desktopStream;
  const active = !!stream;
  const pending = active && !stream.ready;
  const runtime = state();
  const recoveryPending = !!recoveryMessages[runtime.displayRecovery];
  const description = desktopClosing ? 'Stopping the stream and checking the display layout…' :
    desktopStatus || (!available ? 'Remote Desktop is unavailable for this PC or device.' :
    !online ? 'The PC is unreachable.' : webRTC ? 'Ready to stream.' : 'This browser cannot open the WebRTC viewer.');
  page.querySelector('#desktop-status').textContent = description;
  page.querySelector('#desktop-setup').hidden = active;
  page.querySelector('#desktop-recovery').hidden = active || !online || !available || (!recoveryPending && !runtime.recoveryBusy);
  page.querySelector('#desktop-recovery-message').textContent = runtime.recoveryBusy ? 'Checking the display layout…' :
    runtime.recoveryError || recoveryMessages[runtime.displayRecovery] || '';
  const recoveryDisabled = !!desktopClosing || !!runtime.recoveryBusy ||
    ['unavailable','restoring'].includes(runtime.displayRecovery);
  page.querySelector('#desktop-recover').disabled = recoveryDisabled;
  page.querySelector('#desktop-keep-layout').disabled = recoveryDisabled;
  page.querySelector('#desktop-stage').hidden = !active;
  document.documentElement.classList.toggle('desktop-active',active);
  const needsProfile = page.querySelector('#desktop-configuration').value === 'profile' &&
    !page.querySelector('#desktop-profile').value;
  page.querySelector('#desktop-start').disabled = active || !!desktopClosing || !!runtime.recoveryBusy ||
    !online || !available || !webRTC || needsProfile ||
    (recoveryPending && page.querySelector('#desktop-configuration').value === 'profile');
  const quality = page.querySelector('#desktop-quality');
  const qualityParent = page.querySelector(active ? '#desktop-active-quality' : '#desktop-setup-quality');
  if (qualityParent !== quality.parentElement) qualityParent.append(quality);
  page.querySelector('#desktop-display').disabled = pending;
  page.querySelector('#desktop-keyboard').disabled = pending;
  page.querySelector('#desktop-move').disabled = pending;
  page.querySelector('#desktop-apply-quality').disabled = pending;
  page.querySelector('#desktop-apply-quality').hidden = !active;
  page.querySelector('#desktop-live-status').textContent = pending ? description : stream?.inputNotice || '';
  page.querySelector('#desktop-settings-status').textContent = pending ? '' :
    [stream?.captureNotice, stream?.inputNotice, desktopStatus === 'Streaming' ? '' : desktopStatus].filter(Boolean).join(' ');
}

async function resolveDisplayRecovery(keep = false) {
  const pc = current();
  const runtime = state();
  if (!pc || !recoveryMessages[runtime.displayRecovery] || desktopClosing || runtime.recoveryBusy) return;
  if (keep && !window.confirm('Keep the current display layout? BCM will stop trying to restore the previous saved layout.')) return;
  const release = holdUpdate();
  runtime.recoveryBusy = true;
  runtime.recoveryGeneration = (runtime.recoveryGeneration || 0)+1;
  runtime.recoveryError = '';
  desktopStatus = '';
  updateDesktop();
  try {
    const result = await request(pc,keep ? 'desktop-keep-layout' : 'desktop-recover',keep ? {confirmed:true} : {});
    runtime.recoveryGeneration++;
    runtime.displayRecovery = result.displayRecovery || (result.recoveryPending ? 'pending' : 'clear');
    runtime.streamLayouts = null;
    if (pc.id === selected && runtime.displayRecovery === 'clear')
      desktopStatus = keep ? 'Current display layout kept.' : 'Display recovery complete.';
  } catch (error) {
    runtime.recoveryError = message(error);
  } finally {
    runtime.recoveryBusy = false;
    release();
    if (pc.id === selected) {
      showDisplayConfiguration();
      updateDesktop();
      scheduleRefresh(pc.id);
    }
  }
}

function showKeyboardState(enabled) {
  const stage = document.getElementById('desktop-stage');
  if (stage?.classList.contains('desktop-keyboard-open') !== enabled && stage) {
    stage.classList.toggle('desktop-keyboard-open',enabled);
    stage.dispatchEvent(new Event('keyboard-visibility'));
  }
  const button = document.getElementById('desktop-keyboard');
  if (button) {
    const label = enabled ? 'Hide Keyboard' : 'Keyboard';
    button.title = label;
    button.setAttribute('aria-label',label);
    button.setAttribute('aria-pressed',String(enabled));
  }
}

function closeDesktopKeyboard() {
  return desktopStream?.keyboard?.close(true) || false;
}

function stopDesktop(message = '') {
  const stream = desktopStream;
  desktopStream = null;
  desktopStatus = message;
  if (stream) {
    stream.viewport.abort();
    stream.viewer?.abort();
    exitDesktopFullscreen(document.getElementById('desktop-stage'));
    showKeyboardState(false);
    clearTimeout(stream.timer);
    stream.frame?.remove();
    const stopping = (stream.opening || stream.lease) && (async () => {
      await stream.opening?.catch(() => {});
      if (stream.lease) return request(stream.pc,'desktop-stop',{lease:stream.lease});
    })();
    if (stopping) {
      desktopClosing = stream;
      void stopping.then(result => {
        if (result) {
          const runtime = state(stream.pc.id);
          runtime.recoveryGeneration = (runtime.recoveryGeneration || 0)+1;
          runtime.displayRecovery = result.displayRecovery || (result.recoveryPending ? 'pending' : 'clear');
        }
      }).catch(() => {
        if (route === 'desktop' && stream.pc.id === selected && !desktopStatus) {
          desktopStatus = 'Could not confirm the stop. The PC will recover the display layout when the session expires.';
        }
      }).finally(() => {
        if (desktopClosing === stream) desktopClosing = null;
        scheduleRefresh(stream.pc.id);
        updateDesktop();
        updates.changed();
      });
    }
  }
  updateDesktop();
  updates.changed();
}

function updateDesktopAudio() {
  desktopStream?.audio.toggle();
}

function desktopKeyboard() {
  const stream = desktopStream;
  if (!stream?.ready || !stream.keyboard) return;
  stream.controls.close();
  stream.inputNotice = stream.textAvailable && stream.inputId ? '' :
    'Install Clipboard and use KDE Wayland or a supported Game Mode session for the native keyboard.';
  if (!stream.inputNotice) stream.keyboard.toggle();
  updateDesktop();
}

function desktopQuality() {
  return {
    resolution:document.getElementById('desktop-size').value,
    fps:Number(document.getElementById('desktop-fps').value),
    bitrate:Number(document.getElementById('desktop-bitrate').value),
  };
}

function showDesktopQuality(quality) {
  if (!quality) return;
  for (const [id,value] of [['desktop-size',quality.resolution],['desktop-fps',quality.fps],['desktop-bitrate',quality.bitrate]]) {
    const picker = document.getElementById(id);
    if ([...picker.options].some(option=>option.value===String(value))) picker.value = String(value);
  }
}

function rememberDesktopQuality() {
  const pc = current();
  if (!pc) return;
  const quality = desktopQuality();
  state(pc.id).qualityPreference = quality;
  void putSetting('desktop-quality:'+pc.id,quality).catch(() => {});
}

async function keepDesktop(stream) {
  if (stream !== desktopStream || stream.switching || stream.refreshing) return;
  if (document.visibilityState === 'hidden') return;
  stream.refreshing = true;
  const lease = stream.lease;
  try {
    const result = await request(stream.pc,'desktop-refresh',{lease});
    if (stream !== desktopStream || lease !== stream.lease || stream.switching) return;
    stream.lastHeartbeat = Date.now();
    if (result.cursor && result.cursor !== stream.displayCursor) void loadCaptureDisplays(stream.pc);
    if (stream.frame.contentDocument?.querySelector('video')?.readyState >= 2 && result.active) {
      stream.ready = true;
      desktopStatus = 'Streaming';
      updateDesktop();
    } else if (Date.now() > stream.playbackDeadline) {
      stopDesktop('The viewer received no video. Check that the selected display is active and WebRTC can reach the PC.');
      return;
    }
    stream.timer = setTimeout(() => keepDesktop(stream),stream.ready ? 8500 : 1500);
  } catch (error) {
    if (stream !== desktopStream || lease !== stream.lease || stream.switching) return;
    if ((error.status && error.status < 500) || Date.now()-stream.lastHeartbeat >= 45_000) {
      stopDesktop('The stream ended or the PC became unreachable. Start Streaming to reconnect.');
    } else {
      desktopStatus = 'Reconnecting to the PC…';
      updateDesktop();
      stream.timer = setTimeout(() => keepDesktop(stream),2500);
    }
  } finally {
    stream.refreshing = false;
  }
}

function desktopFullscreen() {
  const stage = document.getElementById('desktop-stage');
  if (!desktopStream || !stage) return;
  desktopStream.controls.close();
  toggleDesktopFullscreen(stage);
}

function closeDesktopOverlay() {
  return desktopStream?.controls.close() || closeDesktopKeyboard();
}

async function openDesktop(stream, options) {
  const result = await request(stream.pc,'desktop-start',options);
  if (typeof result.path !== 'string' || !result.path.startsWith('/bcm-desktop/stream.html?') ||
      typeof result.lease !== 'string') throw Error('The streaming service returned an invalid session.');
  stream.lease = result.lease;
  if (stream !== desktopStream) return;
  stream.display = result.display;
  stream.captureNotice = result.captureNotice || '';
  stream.textAvailable = result.textAvailable === true;
  stream.inputId = result.inputId;
  stream.inputNotice = '';
  stream.keyboard = null;
  stream.options = {...options,display:result.display?.id || options.display};
  delete stream.options.replaceLease;
  stream.viewer?.abort();
  stream.viewer = new AbortController();
  const panel = document.getElementById('desktop-remote-tools');
  panel.hidden = true;
  const frame = stream.frame = node('iframe',{class:'desktop-stream',title:'Remote desktop viewer',src:result.path,
    allow:'autoplay; fullscreen; gamepad', allowfullscreen:''});
  stream.lastHeartbeat = Date.now();
  stream.playbackDeadline = Date.now()+30_000;
  frame.addEventListener('load',() => {
    if (stream !== desktopStream || stream.frame !== frame) return;
    const signal = stream.viewer.signal;
    const inputId = stream.inputId;
    stream.keyboard = attachDesktopViewer(frame,{
      keyboard:desktopKeyboard,escape:closeDesktopOverlay,keyboardState:showKeyboardState,
      controls:stream.controls,
      canType:() => stream.ready && stream.textAvailable && !!inputId,
      send:edits => request(stream.pc,'desktop-text',{lease:stream.lease,inputId,edits},fetch,signal),
      keyboardError:notice => { if (stream === desktopStream) { stream.inputNotice = notice; updateDesktop(); } },
      statistics:document.getElementById('desktop-statistics'),panel,signal,
    });
    stream.pan.attach(frame,signal);
    stream.audio.attach(frame,signal);
  });
  document.getElementById('desktop-viewer').append(frame);
  renderCaptureDisplays();
  void loadCaptureDisplays(stream.pc);
  desktopStatus = 'Connecting to the desktop…';
  updateDesktop();
  stream.timer = setTimeout(() => keepDesktop(stream),1600);
}

function desktopViewport() {
  const width = window.visualViewport?.width || innerWidth;
  const height = window.visualViewport?.height || innerHeight;
  const screenWidth = screen.availWidth || screen.width || width;
  const screenHeight = screen.availHeight || screen.height || height;
  const coarse = matchMedia('(pointer:coarse)').matches;
  const touch = navigator.maxTouchPoints > 0;
  return {width:coarse ? screenWidth : width,height:coarse ? screenHeight : height,screenWidth,screenHeight,
    dpr:devicePixelRatio || 1,coarse,touch};
}

async function startDesktop() {
  const pc = current();
  if (desktopStream || desktopClosing || !hasDesktop(pc) || state().connection !== 'Online' ||
      typeof globalThis.RTCPeerConnection !== 'function') return;
  const configuration = document.getElementById('desktop-configuration').value;
  const profile = document.getElementById('desktop-profile').value;
  if (configuration === 'profile' && !profile) return;
  const options = {...desktopQuality(),display:'',configuration,profile,viewport:desktopViewport()};
  const stage = document.getElementById('desktop-stage');
  const stream = {pc,viewport:new AbortController()};
  desktopStream = stream;
  updates.changed();
  desktopStatus = 'Starting Sunshine and opening the viewer…';
  updateDesktop();
  try {
    stream.audio = new DesktopAudio(stage,stream.viewport.signal);
    stream.controls = trackDesktopControls(stage,stream.viewport.signal);
    stream.pan = desktopPan(stage,stream.viewport.signal,stream.controls);
    trackDesktopViewport(stage,stream.viewport.signal,closeDesktopKeyboard);
    toggleDesktopFullscreen(stage);
    stream.opening = openDesktop(stream,options);
    await stream.opening;
    if (stream === desktopStream) {
      void putSetting('desktop-layout:'+pc.id,{configuration,profile}).catch(() => {});
    }
  } catch (error) {
    if (stream === desktopStream) stopDesktop(message(error));
  }
}

async function changeDesktop(kind) {
  const stream = desktopStream;
  if (!stream?.ready || stream.switching) return;
  const previous = stream.options;
  const options = kind === 'display' ? {...previous,display:document.getElementById('desktop-display').value} :
    {...previous,...desktopQuality()};
  if (equal(previous,options)) return;
  stream.switching = true;
  stream.ready = false;
  clearTimeout(stream.timer);
  closeDesktopOverlay();
  stream.controls.close();
  desktopStatus = kind === 'display' ? 'Switching display…' : 'Applying stream quality…';
  updateDesktop();
  try {
    await stream.keyboard?.flush();
    if (stream !== desktopStream) return;
    stream.viewer?.abort();
    stream.frame.remove();
    try {
      stream.opening = openDesktop(stream,{...options,replaceLease:stream.lease});
      await stream.opening;
      if (kind === 'quality' && stream === desktopStream) rememberDesktopQuality();
    } catch (error) {
      if (stream !== desktopStream) return;
      stream.opening = openDesktop(stream,{...previous,replaceLease:stream.lease});
      await stream.opening;
      if (stream !== desktopStream) return;
      showDesktopQuality(previous);
      stream.captureNotice = 'Restored the previous stream. '+message(error);
      updateDesktop();
    }
  } catch (error) {
    if (stream === desktopStream) stopDesktop(message(error));
  } finally {
    stream.switching = false;
  }
}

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
    if (returnToTop && route !== 'actions') {
      closeMobileMenu();
      for (const section of view.querySelectorAll('details[open]')) section.open = false;
    }
    show(message);
    if (returnToTop && route !== 'actions') window.scrollTo(0,0);
  };
}

function go(target) {
  if (location.hash === '#' + target) return;
  location.hash = target;
}

function readRoute() {
  const previous=route;
  pageRevision++;
  show('');
  closeMobileMenu();
  let hash = location.hash.slice(1);
  if (hash !== 'desktop') stopDesktop();
  viewChanged = true;
  editingForm = false;
  if (hash === 'tools' || hash.startsWith('pair=')) {
    if (hash.startsWith('pair=')) {
      try { invitation = decodeInvite(location.href); }
      catch (error) { show(error.message, true); }
    }
    history.replaceState(null, '', '#settings');
    route = 'settings';
  } else if (['audio','system','steam'].includes(hash)) {
    history.replaceState(null,'','#actions');
    route = 'actions';
  } else route = Object.hasOwn(SECTIONS, hash) || hash === 'conflict' ? hash : 'dashboard';
  if (previous==='remote-input'&&route!=='remote-input') stopRemoteInput();
  if (route !== 'settings') {
    scanner?.abort();
    invitation = null;
  }
}

function catalogKey(pc,status) {
  return JSON.stringify([status.catalogStamp,pc.scopes]);
}

async function refreshActionCatalog(pc,status) {
  if (typeof status.clipboard !== 'boolean' ||
      !pc.scopes.some(scope => ['clipboard','control','configuration'].includes(scope))) return;
  const runtime = state(pc.id);
  const key = catalogKey(pc,status);
  if (runtime.actionCatalogKey === key) return;
  const result = await request(pc,'catalog');
  if (paired.find(item => item.id === pc.id)?.device !== pc.device) return;
  runtime.actionGroups = result.groups;
  runtime.actionCatalog = result;
  runtime.actionCatalogKey = key;
}

async function refreshWakeInfo(pc) {
  if (!pc || !pc.scopes.includes('configuration')) return;
  const runtime = state(pc.id);
  if (runtime.connection !== 'Online' || runtime.wakePending || Date.now()-(runtime.wakeAttempt||0)<30000) return;
  runtime.wakePending = true;
  runtime.wakeAttempt = Date.now();
  try {
    const info = await request(pc,'wake-on-lan');
    const latest = paired.find(entry => entry.id === pc.id);
    if (!latest || latest.device !== pc.device || !info.observed || !Array.isArray(info.adapters)) return;
    await save({...latest,wakeOnLan:{checked:new Date().toISOString(),adapters:info.adapters}});
    runtime.wakeChecked = true;
    if (selected === pc.id && route === 'settings') {
      document.getElementById('wake-on-lan-info')?.replaceWith(wakeInfo(current(),runtime,handlers));
    }
  } catch {
    runtime.wakeChecked = false;
  } finally { runtime.wakePending = false; }
}

document.getElementById('search-actions').addEventListener('click',() => actionSearch(current,state,handlers));
const editorChanged = () => {
  if (formRoutes.has(route)) editingForm = true;
  updates.changed();
};
view.addEventListener('input',editorChanged);
view.addEventListener('change',editorChanged);
document.addEventListener('close',updates.changed,true);
view.addEventListener('toggle',updates.changed,true);

function draw(force = false) {
  updates.changed();
  const pc = current();
  const status = state();
  const offline = pc && !['Online','Connecting','Synchronizing'].includes(status.connection);
  const connectionNote = document.getElementById('connection-note');
  connectionNote.hidden = !offline;
  connectionNote.textContent = offline ? (status.connection === 'Authentication required'
    ? 'Authentication required. Check this pairing in Settings.'
    : !navigator.onLine ? 'This device is offline. Showing synchronized information where available.'
    : 'PC unreachable. Showing synchronized information while BCM reconnects.') : '';
  document.getElementById('action-search-dialog')?.dispatchEvent(new Event('actions-update'));
  if (route === 'settings') void refreshWakeInfo(pc);
  const local = {...status, invitation, pairing, theme, newMapping, newDisplay, offlineReady,
    install:!!installPrompt};
  if (route !== 'conflict' && !permittedSection(route,pc,status,hasDesktop(pc))) {
    // Defer deep-link decisions until the paired PC's first status is known.
    if (!pc || status.connection === 'Online') {
      if (hasEditorChanges() || view.querySelector('#clipboard-text')?.value ||
          view.querySelector('#file-transfer-panel')?.hasSelectedFiles)
        show('The selected feature is unavailable on the PC. Unsaved changes in this view were closed.',true);
      if (route === 'clipboard' && pc) {
        status.clipboardDraft = view.querySelector('#clipboard-text')?.value || status.clipboardDraft;
      }
      if (route === 'file-transfer' && pc) void refreshFiles(pc);
      if (route === 'remote-input') stopRemoteInput();
      route = 'dashboard';
      history.replaceState(null,'','#dashboard');
      viewChanged = true;
    }
  }
  if (route==='remote-input'&&!permittedSection('remote-input',pc,status,hasDesktop(pc))) stopRemoteInput();
  chrome(route, hasDesktop(pc),pc,status);
  document.getElementById('search-actions').hidden = !hasSearchableActions(pc,status);
  if (route === 'desktop') {
    if (viewChanged || !document.getElementById('desktop-screen')) {
      view.replaceChildren(desktopPage({start:startDesktop,stop:() => stopDesktop(),audio:updateDesktopAudio,
        recover:() => resolveDisplayRecovery(),keepLayout:() => resolveDisplayRecovery(true),
        closeControls:event => desktopStream?.controls.close(event.detail === 0),
        fullscreen:desktopFullscreen,configuration:selectDisplayConfiguration,display:() => void changeDesktop('display'),
        quality:() => void changeDesktop('quality'),qualityChanged:() => { if (!desktopStream) rememberDesktopQuality(); },
        keyboard:desktopKeyboard,move:() => desktopStream?.pan.toggle(),center:() => desktopStream?.pan.center()}));
      document.getElementById('desktop-stage').addEventListener('pointerdown',event => {
        if (desktopStream?.keyboard?.active && event.target.closest('.desktop-float-button,#desktop-settings-close,#desktop-move,#desktop-reset-view'))
          event.preventDefault();
      });
      showDesktopQuality(state().qualityPreference);
      showDisplayConfiguration();
      renderCaptureDisplays();
      if (hasDesktop(pc)) void loadCaptureDisplays(pc);
    }
    viewChanged = false;
    if (renderedRecovery !== status.displayRecovery) showDisplayConfiguration();
    renderedRecovery = status.displayRecovery;
    updateDesktop();
    return;
  }
  const remoteInputKey = route === 'remote-input' && JSON.stringify([
    selected,
    status.components?.['remote-input'],status.componentEnabled?.['remote-input'],
  ]);
  if (!force && !viewChanged && ((route==='remote-input'&&renderedRemoteInputPC===selected&&
      renderedRemoteInputKey===remoteInputKey) ||
      (route === 'file-transfer' && renderedFileTransferPC === selected) ||
      (formRoutes.has(route) && (hasEditorChanges() || view.contains(document.activeElement) ||
        view.querySelector('details[open]') || (route === 'settings' &&
          (invitation || view.querySelector('#alias-editor:not([hidden]),[data-host-command][aria-busy=true]'))))))) {
    if (route === 'file-transfer') void refreshFiles(pc);
    if (route === 'clipboard') document.getElementById('clipboard-panel')?.dispatchEvent(
      new CustomEvent('clipboardchange',{detail:status}));
    if (route === 'remote-input') updateRemoteInputUI(remoteInputSession?.state || 'Disconnected',
      remoteInputSession?.message || (status.remoteInputReady || status.connection !== 'Online' ? '' : 'PC input service unavailable.'));
    if (route === 'settings') refreshSettingsHost(pc,local,handlers);
    if (route === 'displays') {
      updateConnectedPanel();
      updateDisplayControls();
    }
    return;
  }
  const actionsKey = route === 'actions' && JSON.stringify([selected,pc?.scopes,pc?.draft?.favorites,pc?.favorites,
    status.connection,status.components || pc?.snapshot?.components,
    status.componentEnabled || pc?.snapshot?.componentEnabled,status.audio,
    status.actionGroups || pc?.snapshot?.catalog?.groups]);
  if (actionsKey && !force && !viewChanged && renderedActionsKey === actionsKey) return;
  renderedActionsKey = actionsKey;
  const actionSections = new Set(route === 'actions' && !viewChanged ?
    [...view.querySelectorAll('details[data-action-category][open]')].map(section => section.dataset.actionCategory) : []);
  viewChanged = false;
  editingForm = false;
  const screens = {
    dashboard: () => dashboard(pc, local, {...handlers,desktop:hasDesktop(pc)}),
    actions: () => actionPage(pc,local,handlers,actionSections),
    controllers: () => mappings(pc, local, handlers, currentController),
    keyboard: () => mappings(pc, local, handlers, 'keyboard'),
    'file-transfer': () => fileTransferPage(pc, local, handlers),
    clipboard: () => clipboardPage(pc,{...local,...status},handlers),
    'remote-input': () => remoteInputPage(pc,local,handlers),
    displays: () => displaysPage(pc, local, handlers),
    settings: () => settingsPage(pc, local, handlers, paired),
    conflict: () => status.conflict ? conflictPage(status.conflict.items, handlers) :
      dashboard(pc,local,{...handlers,desktop:hasDesktop(pc)}),
  };
  view.replaceChildren((screens[route] || screens.dashboard)());
  renderedFileTransferPC = route === 'file-transfer' ? selected : undefined;
  renderedRemoteInputPC = route === 'remote-input' ? selected : undefined;
  renderedRemoteInputKey = route === 'remote-input' ? remoteInputKey : undefined;
  if (route === 'remote-input' && remoteInputSession)
    updateRemoteInputUI(remoteInputSession.state,remoteInputSession.message);
  sizeInputSurface();
  if (route === 'clipboard') {
    if (view.querySelector('#clipboard-text')) delete status.clipboardDraft;
  }
  if (route === 'file-transfer') {
    void refreshFiles(pc);
  }
  if (route === 'settings') refreshSettingsHost(pc,local,handlers);
}

async function refreshFiles(pc, force = false) {
  if (!pc) return;
  const runtime = state(pc.id);
  document.getElementById('file-transfer-panel')?.dispatchEvent(new CustomEvent('filechange',{detail:runtime}));
  if (!runtime.fileTransfer) {
    runtime.incomingFiles = [];
    return;
  }
  if (runtime.connection !== 'Online' || runtime.fileRequest) return;
  const cursor = runtime.cursor;
  if (!force && runtime.filesCursor === cursor && runtime.incomingFiles?.filter(file => !file.delivered).length === runtime.incomingCount) return;
  runtime.fileRequest = true;
  try {
    const result = await request(pc,'files');
    if (paired.find(item => item.id === pc.id)?.device !== pc.device) return;
    runtime.incomingFiles = result.files;
    runtime.incomingCount = result.files.filter(file => !file.delivered).length;
    runtime.filesCursor = cursor;
    if (selected === pc.id) document.getElementById('file-transfer-panel')?.dispatchEvent(
      new CustomEvent('filechange',{detail:runtime}));
  } catch (error) {
    if (error.status === 403) scheduleRefresh(pc.id);
  } finally { runtime.fileRequest = false; }
}

function openFiles() {
  if (route !== 'file-transfer') {
    history.pushState(null,'','#file-transfer');
    readRoute();
    draw();
  }
  document.getElementById('incoming-files')?.focus();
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
  if (error instanceof TypeError || error.name === 'AbortError') return 'PC unreachable. Check Wi-Fi, local network access, DNS and HTTPS, then retry.';
  return error.message || 'Operation failed.';
}

async function attempt(operation, id) {
  const release = holdUpdate();
  try { return await operation(); }
  catch (error) {
    if (id && error.status === 426) updates.backend(paired.find(pc => pc.id === id)?.endpoint,undefined,true);
    if (id && (error instanceof TypeError || ['AbortError'].includes(error.name) || [401,426,503].includes(error.status))) {
      state(id).connection = 'Unreachable';
      if (id === selected) draw();
    }
    if (!id || id === selected) show(message(error), true);
    return undefined;
  } finally { release(); }
}

async function choose(id) {
  if (id === 'add') { go('settings'); draw(true); return; }
  if (!id) return;
  if (id !== selected) {
    stopDesktop();
    stopRemoteInput();
    pageRevision++;
    stopChangeMonitor();
    clearRefresh();
  }
  selected = id;
  newMapping = newDisplay = false;
  currentController = current()?.draft?.preferred ?? 'steam';
  await putSetting('selected', id);
  show('');
  draw(true);
  await foreground();
}

function decodeInvite(value) {
  let url;
  try { url = new URL(value); } catch { throw Error('Paste a pairing link created in the Manager.'); }
  const sameLocalPort = location.protocol === 'http:' && url.protocol === 'http:' && url.port && url.port === location.port;
  if ((url.origin !== location.origin && !sameLocalPort) || url.username || url.password ||
      url.pathname !== '/' || url.search || !/^#pair=[A-Za-z0-9_-]{1,2294}$/.test(url.hash)) {
    throw Error('Use a pairing link created for this BCM Remote address.');
  }
  const encoded = url.hash.slice(6).replaceAll('-', '+').replaceAll('_','/');
  try {
    const data = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Uint8Array.from(atob(encoded),char=>char.charCodeAt(0))));
    if (typeof data.name !== 'string' || !data.name.trim() || Array.from(data.name).length > 64 ||
        (data.code !== undefined && !/^[A-Za-z0-9_-]{43}$/.test(data.code))) throw Error();
    const endpoint = connectionAddress(data.endpoint,url.origin);
    if (endpoint !== url.origin) throw Error();
    return {name:data.name, endpoint:sameLocalPort ? location.origin : endpoint, code:data.code};
  } catch { throw Error('The pairing link is invalid. Create a fresh invitation in the Manager.'); }
}

async function pair(fields) {
  if (pairing) return;
  if (!fields.name || !fields.deviceName || !/^[A-Za-z0-9_-]{43}$/.test(fields.code)) {
    throw Error('Enter the PC name, device name and one-time code.');
  }
  const endpoint = connectionAddress(fields.endpoint);
  const old = paired.find(pc => pc.endpoint === endpoint);
  if (old && !confirm('Replace the pairing for this PC? Its local configuration and preferences will be kept.')) return;
  pairing = true;
  try {
    let reply;
    try { reply = await request({endpoint}, 'pair', {code:fields.code, deviceName:fields.deviceName}); }
    catch (error) {
      if (error.status === 403) throw Error('The pairing code is invalid, expired or already used. Create a new code in the Manager.');
      if (!error.status) throw Error('Could not reach this PC to pair. Check the connection and try again.');
      throw error;
    }
    if (!/^[0-9a-f]{32}$/.test(reply.device) || !/^[\w-]{43}$/.test(reply.token) || !Array.isArray(reply.scopes)) {
      throw Error('The Manager returned invalid pairing data.');
    }
    const saved = await save({...old, id:old?.id ?? localId(), name:fields.name, endpoint,
      device:reply.device, token:reply.token, scopes:reply.scopes,
      autoSync:old?.autoSync ?? true,
      ...(!reply.scopes.includes('configuration') ? {snapshot:undefined,base:undefined,draft:undefined,
        pendingPush:undefined,wakeOnLan:undefined,lastSync:undefined} : {})});
    invitation = null;
    selected = saved.id;
    await putSetting('selected', saved.id);
    go('dashboard');
    draw(true);
    if (saved.scopes.includes('configuration')) await synchronize(saved.id);
    else await foreground();
    scheduleRefresh(saved.id,45_000);
  } finally { pairing = false; }
}

function cacheSnapshot(snapshot) {
  const {protocol,manager,configuration,revision,catalogStamp,catalog,defaults,components,
    componentEnabled,controllers,glyphs} = snapshot;
  if (typeof revision !== 'string' || !revision || !Array.isArray(catalog?.groups) ||
      !Array.isArray(catalog.targets) || !Array.isArray(catalog.selectable) ||
      !glyphs || !KINDS.every(kind => Array.isArray(controllers?.[kind]?.buttons)))
    throw Error('Manager sent an incomplete snapshot. The previous information is still available.');
  validateConfig(configuration,snapshot,configuration);
  return {protocol,manager,configuration,revision,catalogStamp,catalog,defaults,components,
    componentEnabled,controllers,glyphs};
}

async function updateScopes(pc, scopes) {
  if (!Array.isArray(scopes) || scopes.some(scope => typeof scope !== 'string') || equal(pc.scopes,scopes)) return pc;
  const updated = {...pc,scopes};
  if (!scopes.includes('configuration')) {
    for (const field of ['snapshot','base','draft','pendingPush','restoreAll','wakeOnLan','lastSync'])
      delete updated[field];
  }
  const runtime = state(pc.id);
  runtime.actionCatalogKey = runtime.actionCatalog = runtime.actionGroups = undefined;
  if (!scopes.includes('remote-input') && remoteInputSession?.pc.id === pc.id) stopRemoteInput();
  return save(updated);
}

function accept(pc, snapshot, draft = snapshot.configuration) {
  const {configuration} = snapshot;
  if (configuration.favorites) {
    const {favorites, ...preferences} = pc;
    pc = preferences;
  }
  return save({...pc, snapshot:{...snapshot,scopes:pc.scopes},base:configuration,
    draft,pendingPush:null,lastSync:Date.now()});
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
  const device = pc.device;
  runtime.syncError = false;
  runtime.syncing = true;
  if (runtime.connection !== 'Online') runtime.connection = 'Connecting';
  let connected = false;
  if (id === selected && !automatic) { show(''); draw(); }
  try {
    if (automatic || !pc.scopes.includes('configuration')) {
      const generation = runtime.recoveryGeneration;
      const latest = await request(pc, 'status');
      pc = paired.find(item => item.id === id);
      if (pc?.device !== device) return;
      pc = await updateScopes(pc,latest.scopes);
      learnHost(pc, latest,generation);
      connected = true;
      runtime.connection = 'Online';
      if (!pc.scopes.includes('configuration')) {
        await refreshActionCatalog(pc,latest);
        runtime.checkedAt = Date.now();
        return;
      }
      if (pc.autoSync && runtime.conflict && latest.revision === runtime.conflict.revision) return;
      const needsPush = pc.autoSync && (pc.pendingPush || !equal(pc.base,pc.draft));
      if (!runtime.conflict && !needsPush && latest.revision && latest.revision === pc.snapshot?.revision &&
          latest.catalogStamp === pc.snapshot.catalogStamp && equal(pc.scopes,pc.snapshot.scopes)) {
        await refreshActionCatalog(pc,latest);
        runtime.checkedAt = Date.now();
        return;
      }
    }
    for (let tries = 0; tries < 3; tries++) {
      const generation = runtime.recoveryGeneration;
      const current = await request(pc,'snapshot');
      pc = paired.find(item => item.id === id);
      if (pc?.device !== device) return;
      const cached = cacheSnapshot(current);
      pc = await updateScopes(pc,current.scopes);
      if (!pc.scopes.includes('configuration')) return;
      learnHost(pc, current,generation);
      connected = true;
      if (!automatic) {
        runtime.connection = 'Synchronizing';
        if (id === selected) draw();
      }
      const remote = current.configuration;
      const migrating = remote.favorites && !pc.draft?.favorites && pc.favorites?.length;
      const local = migrating ? {...(pc.draft ?? remote),favorites:favoriteMap(pc.favorites)} : pc.draft;
      const acknowledged = pc.pendingPush && pc.pendingPush.id === current.receipt ? pc.pendingPush : null;
      if ((!migrating && !pc.base) || (acknowledged && equal(acknowledged.submitted,local))) {
        await accept(pc,cached);
        break;
      }
      const base = acknowledged ? acknowledged.submitted : pc.base ?? {...remote,favorites:{}};
      const result = merge(base, local, remote, current.revision === expectedRevision ? choices : {});
      if (automatic && !pc.autoSync) {
        if (result.conflicts.length || (pc.pendingPush && !acknowledged))
          await save({...pc,snapshot:{...cached,scopes:pc.scopes},lastSync:Date.now()});
        else await accept(pc,cached,result.config);
        break;
      }
      if (result.conflicts.length) {
        runtime.conflict = {revision:current.revision, items:result.conflicts};
        if (id === selected) show('Resolve the conflicting changes before synchronizing.', true);
        return;
      }
      runtime.conflict = null;
      if (equal(result.config, remote)) { await accept(pc,cached); break; }
      validateConfig(result.config, current, local);
      const kinds = KINDS.filter(kind => !equal(result.config.controllers[kind],remote.controllers[kind]));
      const syncSource = result.config.controllerSync && kinds.length === 1 && !pc.restoreAll &&
        equal(base.controllers, remote.controllers) ? kinds[0] : undefined;
      const transaction = localId().replaceAll('-','');
      pc = await save({...pc, pendingPush:{id:transaction, submitted:local}});
      try {
        const generation = runtime.recoveryGeneration;
        const updated = await request(pc,'sync',{transaction, revision:current.revision,
          configuration:result.config, ...(syncSource ? {syncSource} : {})});
        if (paired.find(item => item.id === id)?.device !== device) return;
        learnHost(pc,updated,generation);
        await accept({...pc,restoreAll:false},cacheSnapshot(updated));
        break;
      } catch (error) {
        if (error.status === 409 && tries < 2) continue;
        throw error;
      }
    }
    runtime.conflict = null;
    runtime.checkedAt = Date.now();
    if (id === selected && !automatic) done('Synchronization complete.');
  } catch (error) {
    if (error.name === 'StalePCError') {
      followupSync.add(id);
      return;
    }
    runtime.syncError = true;
    if (error.status === 401) {
      runtime.connection = 'Authentication required';
      const saved = paired.find(item => item.id === id);
      if (saved?.device === device) await updateScopes(saved,[]).catch(() => {});
    }
    else if (!connected || error instanceof TypeError || error.name === 'AbortError' ||
        [403,426,503].includes(error.status)) runtime.connection = 'Unreachable';
    throw error;
  } finally {
    inFlight.delete(id);
    runtime.syncing = false;
    updates.changed();
    const again = followupSync.delete(id);
    if (paired.find(item => item.id === id)?.device === device) {
      if (['Synchronizing','Connecting','Online'].includes(runtime.connection))
        runtime.connection = navigator.onLine && connected ? 'Online' : 'Unreachable';
      if (id === selected) draw();
      if (again) queueAutoSync(id,0);
      if (!foregroundPending) scheduleRefresh(id,runtime.syncError ? 4_000 : 45_000);
    }
  }
}

function stopChangeMonitor() {
  changeMonitor?.abort();
  changeMonitor = null;
}

function watchChanges(id, cursor) {
  const pc = current();
  const canWatch = pc?.scopes.some(scope => ['configuration','clipboard','control','remote-input','streaming','file-transfer'].includes(scope));
  if (id !== selected || !canWatch || !cursor || !navigator.onLine || document.visibilityState === 'hidden') return false;
  if (changeMonitor) return true;
  const controller = new AbortController();
  const opened = performance.now();
  changeMonitor = controller;
  request(pc,'changes?since='+encodeURIComponent(cursor),undefined,fetch,controller.signal).then(reply => {
    if (changeMonitor !== controller) return;
    changeMonitor = null;
    if (reply.cursor !== cursor && route === 'settings') state(id).wakeAttempt = 0;
    // An unchanged cursor is the long poll's heartbeat. Check reachability
    // and revisions before opening the next notification request.
    if (reply.cursor !== cursor) scheduleRefresh(id,180);
    else if (performance.now()-opened >= 1000) watchChanges(id,cursor);
    else scheduleRefresh(id,45_000);
  }).catch(error => {
    if (changeMonitor !== controller) return;
    changeMonitor = null;
    // Older servers and busy watcher slots still support lightweight status checks.
    scheduleRefresh(id,error.status && error.status < 500 && error.status !== 401 ? 45_000 : 3_000);
  });
  return true;
}

function clearRefresh() {
  clearTimeout(pollTimer);
  pollTimer = pollDue = undefined;
}

function scheduleRefresh(id = selected, delay = 0) {
  if (!id || id !== selected || document.visibilityState === 'hidden' || !navigator.onLine) return;
  const due = Date.now()+delay;
  if (pollTimer !== undefined && pollDue <= due) return;
  clearRefresh();
  pollDue = due;
  pollTimer = setTimeout(() => { clearRefresh(); void foreground(); },delay);
}

function queueAutoSync(id = selected, delay = 180) {
  scheduleRefresh(id,delay);
}

async function foreground() {
  const pc = current();
  if (!pc || document.visibilityState === 'hidden' || !navigator.onLine) return;
  if (foregroundPending) {
    foregroundAgain = pc.id;
    return;
  }
  clearRefresh();
  foregroundPending = pc.id;
  const runtime = state(pc.id);
  try {
    try { await synchronize(pc.id,undefined,undefined,true); }
    catch (error) {
      if (error.status === 426) updates.backend(pc.endpoint,undefined,true);
    }
    if (pc.id === selected && runtime.connection === 'Online') {
      if (route === 'desktop' && hasDesktop(pc)) void loadCaptureDisplays(pc);
      else if (route === 'displays') void refreshConnected(pc);
    }
  } finally {
    foregroundPending = undefined;
    const next = foregroundAgain;
    foregroundAgain = undefined;
    if (next) scheduleRefresh(next);
    if (pc.id === selected) {
      if (runtime.connection === 'Online') watchChanges(pc.id,runtime.cursor);
      runtime.failures = runtime.syncError ? (runtime.failures || 0)+1 : 0;
      scheduleRefresh(pc.id,runtime.failures
        ? Math.min(60_000,4_000*2**Math.min(runtime.failures-1,4)) : 45_000);
    }
  }
}

async function edit(mutator, close = false) {
  const page = pageRevision;
  const displayEdit = route === 'displays';
  const done = completionNotice({returnToTop:close || displayEdit});
  const pc = current();
  const config = structuredClone(pc.draft);
  mutator(config);
  const liveCatalog = state(pc.id).actionCatalog;
  const snapshot = liveCatalog?.selectable ? {...pc.snapshot,catalog:liveCatalog} : pc.snapshot;
  validateConfig(config, snapshot, pc.draft);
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

function showResult(title, text) {
  const dialog = node('dialog', {class:'card stack', 'aria-label':title},
    node('h2',{},title), node('pre',{},text),
    node('button',{class:'btn',type:'button',onclick:() => dialog.close()},'Close'));
  dialog.addEventListener('close',() => dialog.remove(),{once:true});
  document.body.append(dialog);
  dialog.showModal();
}

const handlers = {
  error: text => show(text,true),
  copy: safe(copy),
  pair: safe(pair),
  sync: safe(() => synchronize(selected)),
  edit: safe(edit),
  hostInfo: safe(() => online('host-info')),
  quick: safe(async quickAccess => {
    const pc = current();
    if (!pc) return;
    await save({...pc,quickAccess});
    draw(true);
    return true;
  }),
  diagnostics: safe(async () => showResult('Host diagnostics',(await online('diagnostics',{})).output)),
  aliases: safe(() => online('aliases')),
  saveAliases: safe(async (revision,changes) => {
    const done = completionNotice();
    const id = selected;
    const result = await online('aliases-update',{revision,changes});
    queueAutoSync(id,0);
    done('Aliases saved on the PC.');
    return result;
  }),
  profile: safe(async (section,file) => {
    const done = completionNotice();
    if (!file) {
      const profile = await online('profile-exchange',{section});
      download('bcm-'+section+'.json',JSON.stringify(profile,null,2),'application/json');
      return;
    }
    if (file.size > 490_000) throw Error('This profile file is too large.');
    const id = selected;
    const result = await online('profile-exchange',{section,document:JSON.parse(await file.text())});
    await synchronize(id);
    done(result.message);
    return true;
  }),
  previewAction: safe(async action => {
    const result = await online('action-preview',{action:action.id});
    showResult(action.name,result.command || result.preview || result.description || action.description);
  }),
  displayCheck: safe(async (name,test) => {
    const result = await online(test?'display-audio-test':'display-preview',{name});
    showResult(test?'Audio test':'Display preview',result.command || result.message || result.status);
  }),
  controller: kind => { currentController = kind; newMapping = false; draw(true); },
  keyboardDefaults: safe(async () => {
    if (!confirm('Restore the default keyboard shortcuts on the PC?')) return;
    const id = selected;
    const result = await online('keyboard-defaults',{confirmed:true});
    await synchronize(id);
    if (id === selected) completionNotice({returnToTop:true})(result.message);
  }),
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
    if (pc.id !== selected || route !== 'actions') return;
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
      local.recoveryGeneration = (local.recoveryGeneration || 0)+1;
      scheduleRefresh(pc.id);
    } finally {
      local.applyingProfile = null;
      if (pc.id === selected && route === 'displays') updateDisplayControls();
    }
  }),
  holdUpdate,
  editorChanged,
  openFiles,
  filesChanged: async () => { await refreshFiles(current(),true); scheduleRefresh(); },
  clipboard: (pc, operation, text) => {
    if (state(pc.id).connection !== 'Online') throw Error('Connect to the PC to exchange clipboard text.');
    return request(pc,'clipboard',{operation,...(text === undefined ? {} : {text})});
  },
  connect: startRemoteInput,
  disconnect: stopRemoteInput,
  send: event => remoteInputSession?.state==='Connected'&&remoteInputSession.send(event),
  pointerSensitivity: (pc, value, commit) => {
    state(pc.id).pointerSensitivity = value;
    if (commit) return attempt(() => putSetting('pointer-sensitivity:'+pc.id,value));
  },
  choose: id => attempt(() => choose(id)),
  action: safe(async action => {
    if (!action) return;
    const done = completionNotice({returnToTop:true});
    const pc = current();
    if (action.clipboard === 'insert' || action.clipboard === 'read') {
      if (route !== 'clipboard') {
        history.pushState(null,'','#clipboard');
        readRoute();
        draw();
      }
      const target = document.getElementById(action.clipboard === 'read' ? 'clipboard-read' : 'clipboard-text');
      if (action.clipboard === 'read') target?.click();
      else target?.focus({preventScroll:true});
      return;
    }
    const response = action.clipboard
      ? await handlers.clipboard(pc,action.clipboard)
      : await online('action',{action:action.id, confirmation:action.confirm || undefined});
    if (pc.id !== selected) return;
    done(response.message);
    if (action.component === 'audio' && route === 'actions') await handlers.audio();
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
  toggleFavorite: safe(async (action, enabled) => {
    const id = selected;
    for (let tries = 0; ; tries++) {
      const pc = current();
      if (pc?.id !== id) return;
      const entries = favoriteEntries(pc).filter(item => item.id !== action);
      if (enabled) entries.push({id:action,label:''});
      if (entries.length > 256) throw Error('Remove a favorite before adding another.');
      const changes = pc.draft?.favorites
        ? {draft:{...pc.draft,favorites:favoriteMap(entries)}} : {favorites:entries};
      try { await save({...pc,...changes}); break; }
      catch (error) { if (error.name !== 'StalePCError' || tries >= 2) throw error; }
    }
    if (id === selected) draw();
    queueAutoSync(id,0);
  }),
  invitation: safe(value => {
    invitation = value ? decodeInvite(value) : null;
    show('');
    draw(true);
  }),
  scan: safe(async () => {
    if (scanner || location.protocol !== 'https:' || !globalThis.isSecureContext) return;
    scanner = new AbortController();
    try {
      const scanned = await scanInvitation(decodeInvite,scanner.signal);
      if (scanned && route === 'settings') {
        invitation = scanned;
        show('');
        draw(true);
      }
    } finally { scanner = null; }
  }),
  preferences: safe(async prefs => {
    const done = completionNotice();
    const pc = current();
    if (!prefs.name) throw Error('Enter a PC name.');
    await save({...pc,...prefs});
    queueAutoSync(pc.id);
    done('PC settings saved.');
    return true;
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
  backup: safe(() => {
    const {draft,autoSync,favorites,quickAccess} = current();
    download('bcm-remote-backup.json',JSON.stringify(backup(draft,{theme,autoSync,favorites,quickAccess}),null,2),'application/json');
  }),
  restore: safe(async file => {
    const done = completionNotice({returnToTop:true});
    const page = pageRevision;
    if (!file || file.size > 512_000) throw Error('Choose a BCM Remote JSON backup under 512 KB.');
    const pc = current();
    const data = JSON.parse(await file.text());
    const draft = importBackup(data,pc.draft,pc.snapshot);
    const prefs = backupPreferences(data.preferences);
    const {theme: restoredTheme, ...pcPrefs} = prefs;
    if (!confirm('Replace this PC’s local configuration with the imported backup?')) return;
    await save({...pc,...pcPrefs,draft,restoreAll:true});
    queueAutoSync(pc.id,0);
    if (restoredTheme) {
      theme = restoredTheme;
      document.documentElement.dataset.theme = theme;
      await putSetting('theme',theme);
    }
    if (page === pageRevision) {
      draw(true);
      done('Backup restored locally. Use Sync now to send changes to the PC.');
    }
  }),
  pdf: safe(sections => {
    if (!sections.length) throw Error('Choose at least one PDF section.');
    download('bcm-remote-reference.pdf', referencePDF(current(),sections),'application/pdf');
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
};

async function load() {
  readRoute();
  closeMobileMenu();
  const setting = key => getSetting(key).catch(() => undefined);
  [paired,selected,theme] = await Promise.all([pcs(),setting('selected'),setting('theme')]);
  await Promise.all(paired.map(async pc => {
    [state(pc.id).desktop,state(pc.id).layoutPreference,state(pc.id).qualityPreference,state(pc.id).mode,
      state(pc.id).pointerSensitivity] = await Promise.all([
      setting('desktop:'+pc.id),setting('desktop-layout:'+pc.id),setting('desktop-quality:'+pc.id),
      setting('connection-mode:'+pc.id),setting('pointer-sensitivity:'+pc.id)]);
  }));
  selected = current()?.id ?? paired[0]?.id ?? '';
  currentController = current()?.draft?.preferred ?? 'steam';
  theme ??= 'auto';
  document.documentElement.dataset.theme = theme;
  draw(true);
  window.visualViewport?.addEventListener('resize',sizeInputSurface);
  wideNavigation.addEventListener('change',closeMobileMenu);
  document.addEventListener('click', event => { if (!menu.contains(event.target)) closeMobileMenu(); });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menu.open && !wideNavigation.matches) {
      closeMobileMenu();
      menu.querySelector('summary').focus();
    }
  });
  window.addEventListener('hashchange', () => {
    newMapping = false; newDisplay = false;
    readRoute();
    draw(true);
    if (route === 'displays' || route === 'desktop') scheduleRefresh();
    else if (route === 'settings') {
      if (state().cursor) watchChanges(selected,state().cursor);
      else if (current() && !current().autoSync && !state().wakeChecked) void refreshWakeInfo(current());
    }
    window.scrollTo(0,0);
  });
  const refreshOnReturn = () => {
    scheduleRefresh(selected,80);
  };
  window.addEventListener('online',() => {
    scheduleRefresh();
    if (route==='remote-input') remoteInputSession?.resume().catch(()=>{});
  });
  window.addEventListener('offline',() => {
    clearRefresh();
    stopChangeMonitor();
    remoteInputSession?.suspend('Network unavailable. Reconnecting when this device is online…');
    state().connection = 'Unreachable';
    if (desktopStream) desktopStatus = 'Reconnecting to the PC…';
    draw();
  });
  window.addEventListener('pagehide',() => {
    stopDesktop(); remoteInputSession?.suspend('Paused while BCM Remote is in the background.'); scanner?.abort(); stopChangeMonitor(); clearRefresh();
  });
  window.addEventListener('pageshow',() => { refreshOnReturn(); if (route==='remote-input') remoteInputSession?.resume().catch(()=>{}); });
  window.addEventListener('focus',() => { refreshOnReturn(); if (route==='remote-input') remoteInputSession?.resume().catch(()=>{}); });
  document.addEventListener('visibilitychange',() => {
    if (document.visibilityState === 'hidden') {
      clearRefresh();
      stopChangeMonitor();
      remoteInputSession?.suspend('Paused while BCM Remote is in the background.');
      clearTimeout(desktopStream?.timer);
      return;
    }
    if (route==='remote-input') remoteInputSession?.resume().catch(()=>{});
    if (desktopStream && !desktopStream.refreshing) {
      clearTimeout(desktopStream.timer);
      void keepDesktop(desktopStream);
    }
    refreshOnReturn();
  });
  window.addEventListener('beforeinstallprompt', event => { event.preventDefault(); installPrompt = event; draw(); });
  void updates.start();
  await foreground();
}

function sizeInputSurface() {
  const surface = document.querySelector('.remote-input-page');
  if (!surface) return;
  const viewport = window.visualViewport;
  surface.style.setProperty('--input-height',`${Math.floor(viewport?.height || innerHeight)}px`);
}

load().catch(error => {
  view.replaceChildren(node('h1',{},'BCM Remote'),
    node('p',{role:'status'},'Could not open the saved information. '+message(error)),
    node('div',{class:'toolbar'},node('button',{class:'btn',type:'button',onclick:() => location.reload()},'Try again'),
      node('a',{class:'btn',href:'./guide.txt'},'Read the guide')));
});
