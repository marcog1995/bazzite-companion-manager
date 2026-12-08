import {DesktopKeyboard} from './desktop-keyboard.js';

function fullscreenElement() {
  return document.fullscreenElement || document.webkitFullscreenElement || document.webkitCurrentFullScreenElement;
}

function immersive(stage, enabled) {
  stage.classList.toggle('desktop-immersive',enabled);
  updateFullscreenLabel(stage);
}

function updateFullscreenLabel(stage) {
  const button = stage.querySelector('#desktop-fullscreen');
  if (!button) return;
  const active = fullscreenElement() === stage || stage.classList.contains('desktop-immersive');
  button.lastChild.textContent = active ? 'Exit Fullscreen' : 'Fullscreen';
  button.setAttribute('aria-pressed',String(active));
}

export function exitDesktopFullscreen(stage) {
  if (!stage) return;
  immersive(stage,false);
  if (fullscreenElement() !== stage) return;
  const exit = document.exitFullscreen || document.webkitExitFullscreen || document.webkitCancelFullScreen;
  if (exit) Promise.resolve(exit.call(document)).catch(() => {});
}

export function toggleDesktopFullscreen(stage) {
  if (fullscreenElement() === stage || stage.classList.contains('desktop-immersive')) {
    exitDesktopFullscreen(stage);
    return;
  }
  const enter = (document.fullscreenEnabled !== false && stage.requestFullscreen) ||
    (document.webkitFullscreenEnabled !== false && (stage.webkitRequestFullscreen || stage.webkitRequestFullScreen));
  const fallback = () => {
    if (stage.isConnected && !stage.hidden && fullscreenElement() !== stage) immersive(stage,true);
  };
  if (!enter) {
    fallback();
    return;
  }
  try {
    const result = enter.call(stage);
    if (result?.then) result.catch(fallback);
    else setTimeout(fallback,300);
  } catch {
    fallback();
  }
}

export function trackDesktopViewport(stage, signal, keyboardDismissed) {
  const viewport = window.visualViewport;
  const keyboard = navigator.virtualKeyboard;
  const previous = keyboard?.overlaysContent;
  if (typeof previous === 'boolean') keyboard.overlaysContent = true;
  let fullHeight = 0, lastWidth = 0, covered = false, frame, settle;
  const update = () => {
    const width = document.documentElement.clientWidth;
    const layoutHeight = document.documentElement.clientHeight;
    const visibleHeight = viewport?.height || layoutHeight;
    const visibleTop = viewport?.offsetTop || 0;
    const orientationChanged = Math.abs(width-lastWidth) > 40;
    const active = stage.classList.contains('desktop-keyboard-open');
    const overlayHeight = keyboard?.boundingRect?.height || 0;
    if (!active || !fullHeight) {
      fullHeight = visibleHeight;
      covered = false;
    } else if (orientationChanged) {
      // On resize-content browsers the layout height may already exclude the
      // keyboard. The previous width approximates the new unoccluded height.
      const resizedLayout = covered && !overlayHeight && layoutHeight <= visibleHeight+1;
      fullHeight = Math.max(layoutHeight,visibleHeight,resizedLayout ? lastWidth : 0);
    }
    lastWidth = width;
    if (active && (overlayHeight > 0 || fullHeight-visibleHeight > 75)) covered = true;
    else if (active && covered && !orientationChanged && visibleHeight >= fullHeight-42) {
      covered = false;
      keyboardDismissed();
      fullHeight = visibleHeight;
    }
    const stageTop = stage.getBoundingClientRect().top;
    stage.style.setProperty('--desktop-height', Math.round(fullHeight) + 'px');
    stage.style.setProperty('--desktop-overlay-top', Math.max(0,visibleTop-stageTop) + 'px');
    stage.style.setProperty('--desktop-overlay-height',
      Math.max(0,Math.round(visibleTop+visibleHeight-overlayHeight-Math.max(stageTop,visibleTop))) + 'px');
    stage.dispatchEvent(new Event('desktop-viewport'));
  };
  const resize = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(update);
  };
  const rotate = () => {
    resize();
    clearTimeout(settle);
    settle = setTimeout(resize,160);
  };
  const full = () => { updateFullscreenLabel(stage); rotate(); };
  viewport?.addEventListener('resize',resize,{signal});
  viewport?.addEventListener('scroll',resize,{signal});
  window.addEventListener('resize',resize,{signal});
  window.addEventListener('orientationchange',rotate,{signal});
  keyboard?.addEventListener('geometrychange',resize,{signal});
  document.addEventListener('fullscreenchange',full,{signal});
  document.addEventListener('webkitfullscreenchange',full,{signal});
  stage.addEventListener('keyboard-visibility',resize,{signal});
  signal.addEventListener('abort',() => {
    if (typeof previous === 'boolean') keyboard.overlaysContent = previous;
    cancelAnimationFrame(frame);
    clearTimeout(settle);
  },{once:true});
  update();
}

function controlsShortcut(event) {
  return event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code === 'F10';
}

const CONTROLS_POSITION = 'bcm-stream-tools-position';
const EDGES = ['left','right','top','bottom'];
const clamp = (value, min, max) => Math.min(Math.max(value,min),max);

function controlsPosition() {
  try {
    const saved = JSON.parse(localStorage.getItem(CONTROLS_POSITION));
    if (EDGES.includes(saved?.edge) && Number.isFinite(saved.offset))
      return {edge:saved.edge,offset:clamp(saved.offset,0,1)};
  } catch { /* Local storage may be unavailable in the browser. */ }
  return {edge:'left',offset:.5};
}

function snapControls({width,height}, x, y) {
  const distances = [x,width-x,y,height-y];
  const edge = EDGES[distances.indexOf(Math.min(...distances))];
  const side = edge === 'left' || edge === 'right';
  return {edge,offset:clamp((side ? y/height : x/width) || 0,0,1)};
}

function shortcutPositions(width,height,x,y,edge) {
  const inset = 24, step = 49;
  const room = [width-inset-x,x-inset,height-inset-y,y-inset];
  const inward = EDGES.indexOf(edge);
  const direction = room[inward] >= 3*step ? inward : room.indexOf(Math.max(...room));
  const [dx,dy] = [[1,0],[-1,0],[0,1],[0,-1]][direction];
  if (room[direction] >= 3*step) return [1,2,3].map(index => [dx*step*index,dy*step*index]);
  // When the remaining viewport is short, use an adjacent row or column.
  const horizontal = width >= height;
  const along = horizontal ? width : height;
  const across = horizontal ? height : width;
  const gap = Math.min(step,Math.max(0,(along-2*inset)/2));
  const start = clamp((horizontal ? x : y)-gap,inset,Math.max(inset,along-inset-2*gap));
  const cross = horizontal ? y : x;
  const delta = cross <= across/2 ? Math.min(step,across-inset-cross) : -Math.min(step,cross-inset);
  return [0,1,2].map(index => horizontal ? [start+index*gap-x,delta] : [delta,start+index*gap-y]);
}

export function trackDesktopControls(stage, signal) {
  const area = stage.querySelector('#desktop-controls-area');
  const panel = stage.querySelector('#desktop-controls');
  const trigger = stage.querySelector('#desktop-controls-toggle');
  const shortcuts = stage.querySelector('#desktop-shortcuts');
  const settings = stage.querySelector('#desktop-settings');
  const shield = stage.querySelector('#desktop-controls-shield');
  let press, holdTimer, suppressClick = false;
  let position = controlsPosition();
  const place = (bounds=area.getBoundingClientRect(), point) => {
    const {edge,offset} = position;
    const {width,height} = bounds;
    const insetX = Math.min(24,width/2), insetY = Math.min(24,height/2);
    const side = edge === 'left' || edge === 'right';
    const x = clamp(point?.[0] ?? (side ? (edge === 'left' ? insetX : width-insetX) : width*offset),insetX,width-insetX);
    const y = clamp(point?.[1] ?? (side ? height*offset : edge === 'top' ? insetY : height-insetY),insetY,height-insetY);
    area.dataset.edge = edge;
    area.style.setProperty('--control-x',x+'px');
    area.style.setProperty('--control-y',y+'px');
    shortcutPositions(width,height,x,y,edge).forEach(([dx,dy],index) => {
      shortcuts.children[index].style.setProperty('--control-dx',dx+'px');
      shortcuts.children[index].style.setProperty('--control-dy',dy+'px');
    });
    if (!panel.hidden) {
      const {width:panelWidth,height:panelHeight} = panel.getBoundingClientRect();
      const beside = width-x > x ? x+30 : x-30-panelWidth;
      panel.style.left = clamp(beside,4,Math.max(4,width-panelWidth-4))+'px';
      panel.style.top = clamp(y-panelHeight/2,4,Math.max(4,height-panelHeight-4))+'px';
    }
  };
  const show = (view, focus = false) => {
    const expanded = view === 'shortcuts';
    const opened = view !== '';
    const viewer = stage.querySelector('iframe')?.contentDocument;
    if (opened && viewer?.pointerLockElement) viewer.exitPointerLock();
    area.dataset.view = view;
    shortcuts.inert = !expanded;
    shortcuts.setAttribute('aria-hidden',String(!expanded));
    panel.hidden = view !== 'settings';
    shield.hidden = !opened;
    trigger.setAttribute('aria-expanded',String(expanded));
    settings.setAttribute('aria-expanded',String(view === 'settings'));
    place();
    if (focus) (expanded ? settings : opened ? panel.querySelector('#desktop-settings-close') : trigger)
      .focus({preventScroll:true});
  };
  const close = (focus = false) => {
    if (!area.dataset.view) return false;
    show('',focus);
    return true;
  };
  const toggle = (focus = false) => { if (!close(focus)) show('shortcuts',focus); };
  const listen = (element, event, callback) => element.addEventListener(event,callback,{signal});
  listen(settings,'click',event => show('settings',event.detail === 0));
  listen(shield,'pointerdown',event => event.preventDefault());
  listen(shield,'click',() => close());
  listen(trigger,'click',event => {
    if (!suppressClick || (event.detail === 0 && !event.pointerType)) toggle(event.detail === 0);
    suppressClick = false;
  });
  listen(trigger,'contextmenu',event => event.preventDefault());
  listen(trigger,'pointerdown',event => {
    if (event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    suppressClick = false;
    press = {id:event.pointerId,x:event.clientX,y:event.clientY,held:false,moved:false};
    holdTimer = setTimeout(() => {
      press.held = true;
      suppressClick = true;
      close();
      trigger.dataset.held = '';
    },350);
    try { trigger.setPointerCapture(event.pointerId); } catch { /* The pointer may already be gone. */ }
  });
  listen(trigger,'pointermove',event => {
    if (press?.id !== event.pointerId) return;
    if (Math.hypot(event.clientX-press.x,event.clientY-press.y) < 7 && !press.moved) return;
    suppressClick = true;
    if (!press.held) { clearTimeout(holdTimer); return; }
    press.moved = true;
    const bounds = area.getBoundingClientRect();
    place(bounds,[event.clientX-bounds.left,event.clientY-bounds.top]);
  });
  const end = event => {
    if (press?.id !== event.pointerId) return;
    clearTimeout(holdTimer);
    if (event.type === 'pointerup' && press.moved) {
      const bounds = area.getBoundingClientRect();
      position = snapControls(bounds,event.clientX-bounds.left,event.clientY-bounds.top);
      try { localStorage.setItem(CONTROLS_POSITION,JSON.stringify(position)); }
      catch { /* The current session can still keep the position. */ }
    }
    if (event.type !== 'pointerup') suppressClick = true;
    press = null;
    delete trigger.dataset.held;
    place();
  };
  for (const event of ['pointerup','pointercancel','lostpointercapture']) listen(trigger,event,end);
  listen(stage,'desktop-viewport',() => { if (!press?.moved) place(); });
  const resize = new ResizeObserver(() => { if (!panel.hidden) place(); });
  resize.observe(panel);
  listen(document,'keydown',event => {
    if (event.key === 'Escape' && close(true)) {
      event.preventDefault();
      return;
    }
    if (!controlsShortcut(event)) return;
    event.preventDefault();
    if (!event.repeat) toggle(true);
  });
  signal.addEventListener('abort',() => {
    clearTimeout(holdTimer);
    delete trigger.dataset.held;
    resize.disconnect();
    close();
  },{once:true});
  place();
  return {toggle,close};
}

export function clampView(position, width, height, imageWidth, imageHeight, visibleTop, visibleHeight) {
  const scale = Math.min(width/(imageWidth||width),height/(imageHeight||height));
  const fittedWidth = (imageWidth||width)*scale;
  const fittedHeight = (imageHeight||height)*scale;
  const margin = Math.min(64,fittedWidth/2,fittedHeight/2,visibleHeight/2);
  const x = (width-fittedWidth)/2, y = (height-fittedHeight)/2;
  const clamp = (value,min,max) => Math.min(max,Math.max(min,value));
  return {x:clamp(position.x,margin-x-fittedWidth,width-margin-x),
    y:clamp(position.y,visibleTop+margin-y-fittedHeight,visibleTop+visibleHeight-margin-y)};
}

export function desktopPan(stage, signal, controls) {
  const pad = stage.querySelector('#desktop-pan');
  const button = stage.querySelector('#desktop-move');
  const reset = stage.querySelector('#desktop-reset-view');
  let frame, video, active = false, drag, x = 0, y = 0, whileKeyboard = false;
  function fit() {
    if (!frame?.contentDocument) return;
    if (x || y) {
      const area = frame.getBoundingClientRect();
      if (!area.width || !area.height) return;
      const visible = stage.querySelector('#desktop-controls-area').getBoundingClientRect();
      const top = Math.max(0,visible.top-area.top);
      const height = Math.min(area.height-top,visible.height);
      if (height <= 0) return;
      ({x,y} = clampView({x,y},area.width,area.height,video?.videoWidth,video?.videoHeight,top,height));
    }
    const root = frame.contentDocument.documentElement;
    root.style.setProperty('--view-x',x+'px');
    root.style.setProperty('--view-y',y+'px');
    reset.hidden = !x && !y;
  }
  function toggle() {
    active = !active;
    pad.hidden = !active;
    drag = undefined;
    button.setAttribute('aria-pressed',String(active));
    button.dataset.active = String(active);
    if (active) controls.close();
  }
  function center() { x = y = 0; drag = undefined; whileKeyboard = false; fit(); }
  pad.addEventListener('pointerdown',event => {
    if (!event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    drag = {id:event.pointerId,x:event.clientX-x,y:event.clientY-y};
    pad.setPointerCapture(event.pointerId);
  },{signal});
  pad.addEventListener('pointermove',event => {
    if (drag?.id !== event.pointerId) return;
    x = event.clientX-drag.x; y = event.clientY-drag.y;
    if (stage.classList.contains('desktop-keyboard-open')) whileKeyboard = true;
    fit();
  },{signal});
  for (const type of ['pointerup','pointercancel','lostpointercapture']) {
    pad.addEventListener(type,() => drag = undefined,{signal});
  }
  pad.addEventListener('contextmenu',event => event.preventDefault(),{signal});
  stage.addEventListener('desktop-viewport',fit,{signal});
  stage.addEventListener('keyboard-visibility',() => {
    if (whileKeyboard && !stage.classList.contains('desktop-keyboard-open')) center();
  },{signal});
  signal.addEventListener('abort',() => {
    if (active) toggle();
    center();
  },{once:true});
  return {toggle,center,attach(viewer, viewerSignal) {
    frame = viewer;
    const doc = frame.contentDocument;
    const readVideo = () => {
      const next = doc.querySelector('video.video-stream');
      if (next !== video) {
        video?.removeEventListener('resize',fit);
        video = next;
        video?.addEventListener('resize',fit,{signal:viewerSignal});
      }
      fit();
    };
    const observer = new MutationObserver(readVideo);
    observer.observe(doc.body,{subtree:true,childList:true});
    viewerSignal.addEventListener('abort',() => observer.disconnect(),{once:true});
    readVideo();
  }};
}

function mirrorStatistics(doc, output, signal) {
  const source = doc.querySelector('.video-stats');
  if (!source || !output) return;
  const update = () => {
    output.hidden = source.hidden;
    if (!source.hidden) output.textContent = source.textContent;
  };
  const observer = new MutationObserver(update);
  observer.observe(source,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['hidden']});
  signal.addEventListener('abort',() => { observer.disconnect(); output.hidden = true; },{once:true});
  update();
}

function bindViewerTools(frame, panel, controls, signal) {
  const doc = frame.contentDocument;
  const source = doc.getElementById('sidebar-parent');
  if (!source || !panel) return;
  const buttons = panel.querySelector('[data-viewer-buttons]');
  const modes = panel.querySelector('[data-viewer-modes]');
  const availableButtons = {'Send Keycode':'Send Keycode','Lock Mouse':'Lock Mouse','Stats':'Statistics'};
  const render = () => {
    const actions = [...source.querySelectorAll('.sidebar-stream-buttons button')].map(button => {
      const name = button.textContent.trim();
      if (!Object.hasOwn(availableButtons,name)) return null;
      const control = document.createElement('button');
      control.className = 'btn';
      control.type = 'button';
      control.textContent = availableButtons[name];
      control.onclick = () => {
        controls.close();
        button.click();
      };
      return control;
    }).filter(Boolean);
    const selectors = ['mouseMode','touchMode'].map(id => {
      const sourceLabel = source.querySelector('label[for="'+id+'"]');
      if (!sourceLabel) return null;
      const native = doc.getElementById(id);
      const rows = native ? [...native.options] : [...sourceLabel.parentElement.querySelectorAll('.select-polyfill-list > p')];
      const label = document.createElement('label');
      label.className = 'field';
      const select = document.createElement('select');
      for (const row of rows) {
        const selected = native ? row.selected : row.classList.contains('select-polyfill-selected');
        const option = new Option(row.textContent,row.value,selected,selected);
        option.disabled = native ? row.disabled : row.classList.contains('select-polyfill-option-disabled');
        select.append(option);
      }
      select.onchange = () => {
        if (native) {
          native.value = select.value;
          native.dispatchEvent(new frame.contentWindow.Event('change',{bubbles:true}));
        } else {
          rows.find(row=>row.value===select.value)?.click();
        }
      };
      label.append(sourceLabel.textContent,select);
      return label;
    }).filter(Boolean);
    buttons.replaceChildren(...actions);
    modes.replaceChildren(...selectors);
    panel.hidden = !actions.length && !selectors.length;
  };
  const observer = new MutationObserver(render);
  observer.observe(source,{subtree:true,childList:true,attributeFilter:['disabled','class'],characterData:true});
  signal.addEventListener('abort',() => observer.disconnect(),{once:true});
  render();
}

export function attachDesktopViewer(frame, handlers) {
  const doc = frame.contentDocument;
  if (!doc?.getElementById('root')) return;
  const style = doc.createElement('style');
  // Moonlight calculates absolute pointer and touch coordinates from this
  // element's rectangle corrected for the decoded track's actual aspect ratio.
  style.textContent = `
    html,body {overflow:hidden;overscroll-behavior:none;background:#000;touch-action:none}
    .video-stream,canvas.video-stream {
      position:fixed;inset:0;transform:translate(var(--view-x,0px),var(--view-y,0px));width:100%;height:100%;
      max-width:none;max-height:none;object-fit:contain;
    }
    #sidebar-root,.video-stats {display:none!important}
    .stream-keyboard-native button {display:none!important}
    .bcm-keyboard-proxy {
      position:fixed;top:8px;left:8px;width:2px;height:2px;margin:0;padding:0;
      min-width:0;min-height:0;font-size:16px;opacity:.01;pointer-events:none;
    }
  `;
  doc.head.append(style);
  bindViewerTools(frame,handlers.panel,handlers.controls,handlers.signal);
  const locateStats = new MutationObserver(() => {
    if (!doc.querySelector('.video-stats')) return;
    locateStats.disconnect();
    mirrorStatistics(doc,handlers.statistics,handlers.signal);
  });
  if (doc.querySelector('.video-stats')) mirrorStatistics(doc,handlers.statistics,handlers.signal);
  else locateStats.observe(doc.body,{subtree:true,childList:true});
  handlers.signal.addEventListener('abort',() => locateStats.disconnect(),{once:true});
  const take = event => {
    event.preventDefault();
    event.stopImmediatePropagation();
  };
  const keyboard = new DesktopKeyboard(doc,{
    send:handlers.send, state:handlers.keyboardState, error:handlers.keyboardError, signal:handlers.signal,
    forward:event => {
      doc.getElementById('input')?.dispatchEvent(new frame.contentWindow.KeyboardEvent(event.type,{
        key:event.key,code:event.code,bubbles:true,cancelable:true,altKey:event.altKey,ctrlKey:event.ctrlKey,
        shiftKey:event.shiftKey,metaKey:event.metaKey,
      }));
    },
  });
  doc.addEventListener('focusin',event => {
    if (!event.target.matches('.stream-keyboard-native textarea')) return;
    doc.querySelector('.stream-keyboard-native button')?.click();
    if (!keyboard.active) handlers.keyboard();
  },true);
  for (const name of ['beforeinput','input','compositionend']) {
    doc.addEventListener(name,event => {
      if (event.target.matches('.stream-keyboard-native textarea')) take(event);
    },true);
  }
  doc.addEventListener('paste',event => {
    const text = event.clipboardData?.getData('text/plain');
    if (event.target === keyboard.input && !text) return;
    take(event);
    if (text && handlers.canType()) keyboard.paste(text);
  },true);
  let controlsKey = false, overlayEscape = false;
  for (const type of ['keydown','keyup']) {
    doc.addEventListener(type,event => {
      if (controlsShortcut(event) || (controlsKey && event.code === 'F10')) {
        controlsKey = type === 'keydown';
        take(event);
        if (type === 'keydown' && !event.repeat) handlers.controls.toggle(true);
      } else if (event.code === 'Escape' && (overlayEscape || (type === 'keydown' && handlers.escape()))) {
        overlayEscape = type === 'keydown';
        take(event);
      } else if (event.code === 'F11') {
        // Upstream reserves physical F11 for browser fullscreen. Its normal
        // key lookup accepts the key name when no physical code is specified.
        take(event);
        doc.getElementById('input')?.dispatchEvent(new frame.contentWindow.KeyboardEvent(type,{
          key:'F11',bubbles:true,cancelable:true,altKey:event.altKey,ctrlKey:event.ctrlKey,
          shiftKey:event.shiftKey,metaKey:event.metaKey,
        }));
      }
    },true);
  }
  const overlayPointers = new Set();
  for (const type of ['pointerdown','pointermove','pointerup','pointercancel']) {
    doc.addEventListener(type,event => {
      if (type === 'pointerdown' && handlers.controls.close()) overlayPointers.add(event.pointerId);
      if (!overlayPointers.has(event.pointerId)) return;
      if (type === 'pointerup' || type === 'pointercancel') overlayPointers.delete(event.pointerId);
      take(event);
    },{capture:true,signal:handlers.signal});
  }
  return keyboard;
}
