import {KINDS, LABELS, KEYS, MODIFIERS, equal, mergeDisplayEdit, localId, QUICK_ROUTES, quickAccess, searchActions, favoriteEntries} from './model.js';
import './display-layout.js';
import {filePanels} from './file-transfer.js';
import {textEdit} from './desktop-keyboard.js';

export const SECTIONS = {
  dashboard:'Dashboard', displays:'Displays', controllers:'Controllers', keyboard:'Keyboard shortcuts',
  'file-transfer':'File Transfer', desktop:'Remote Desktop',
  clipboard:'Clipboard', 'remote-input':'Remote Input', actions:'Actions', settings:'Settings',
};
const paths = {
  dashboard:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  'file-transfer':'M4 4h16v16H4z M8 8h8m-8 4h8m-8 4h5 M12 2v3m-2-2 2 2 2-2',
  controllers:'M7.5 7h9c2.4 0 4 2.2 4.7 5.2l.6 2.7c.5 2.3-2.2 3.8-3.8 2.1l-2.3-2.3H8.3L6 17c-1.6 1.7-4.3.2-3.8-2.1l.6-2.7C3.5 9.2 5.1 7 7.5 7Z M6 11h4m-2-2v4m7-2h.01m3 2h.01',
  keyboard:'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z M6 9h1m3 0h1m3 0h1m3 0h1M6 13h1m3 0h1m3 0h1m3 0h1M8 16h8',
  clipboard:'M9 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3 M10 3h4a1 1 0 0 1 1 1v3H9V4a1 1 0 0 1 1-1Z M8 12h8m-8 4h6',
  audio:'M3 9h4l5-4v14l-5-4H3z M16 9a4 4 0 0 1 0 6m2-8a7 7 0 0 1 0 10',
  displays:'M4 4h16a1 1 0 0 1 1 1v11H3V5a1 1 0 0 1 1-1Z M8 20h8m-4-4v4 M7 12h.01',
  desktop:'M4 4h16a1 1 0 0 1 1 1v11H3V5a1 1 0 0 1 1-1Z M8 20h8m-4-4v4 M8 9l2 2-2 2m4 0h4',
  'remote-input':'M5 5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2z M8 8h.01m4 0h.01m4 0h.01M8 12h.01m4 0h.01m4 0h.01',
  fullscreen:'M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6',
  steam:'M12 3h7a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3 M3 9V5a2 2 0 0 1 2-2h3 M18 9a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z M11 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z M10 14l3-3M7 15l-4-2',
  system:'M9 4H4v16h16V4h-5 M9 2h6v4H9z M7 11h10M7 15h10m-7-6v4m4 0v4',
  power:'M12 2v9m-5.3-6a8 8 0 1 0 10.6 0',
  sessions:'M4 8h15m-4-4 4 4-4 4M20 16H5m4-4-4 4 4 4',
  custom:'M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Z M7 9l3 3-3 3m6 0h4',
  actions:'m13 2-9 12h7l-1 8 10-12h-7z',
  settings:'M4 5h16M4 12h16M4 19h16 M8 3v4m8 3v4m-6 3v4',
  clear:'M6 6l12 12M18 6 6 18',
  gear:'M10 3h4l.6 2.4 1.5.9 2.4-.7 2 3.5-1.8 1.7v1.9l1.8 1.7-2 3.5-2.4-.7-1.5.9-.6 2.4h-4l-.6-2.4-1.5-.9-2.4.7-2-3.5 1.8-1.7v-1.9L3.5 9.1l2-3.5 2.4.7 1.5-.9L10 3Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  edit:'m4 16 11-11 4 4L8 20H4z M13 7l4 4',
  move:'M12 3v18M3 12h18 M9 6l3-3 3 3m-6 12 3 3 3-3 M6 9l-3 3 3 3m12-6 3 3-3 3',
  expand:'M12 5v14M5 12h14',
  sync:'M20 8a8 8 0 0 0-13-3L4 8m0-5v5h5m-5 8a8 8 0 0 0 13 3l3-3m0 5v-5h-5',
  star:'m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z',
};
const SVG = 'http://www.w3.org/2000/svg';

export function node(tag, attrs = {}, ...children) {
  const part = document.createElement(tag);
  for (const [key, val] of Object.entries(attrs)) {
    if (key.startsWith('on')) part.addEventListener(key.slice(2), val);
    else if (['checked','disabled','selected','open','value','required'].includes(key)) part[key] = val;
    else if (val != null && val !== false) part.setAttribute(key, val);
  }
  part.append(...children.flat(Infinity).filter(x => x != null && x !== false));
  return part;
}

function svg(tag, attrs) {
  const element = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function icon(section) {
  const pic = svg('svg', {viewBox:'0 0 24 24', class:'icon', fill:'none', stroke:'currentColor',
    'stroke-width':1.65, 'stroke-linecap':'round', 'stroke-linejoin':'round', 'aria-hidden':'true'});
  pic.append(svg('path', {d:paths[section]}));
  return pic;
}

function glyph(pc, kind, token) {
  const pic = svg('svg', {viewBox:'0 0 32 32', class:'glyph', fill:'none', stroke:'currentColor',
    'stroke-width':2, role:'img', 'aria-label':token});
  const shapes = pc.snapshot.glyphs[kind]?.[token] || [['t', token]];
  for (const [type, ...p] of shapes) {
    if (type === 'r') pic.append(svg('rect', {x:p[0], y:p[1], width:p[2], height:p[3], rx:2}));
    if (type === 'c') pic.append(svg('circle', {cx:p[0], cy:p[1], r:p[2]}));
    if (type === 'l') pic.append(svg('line', {x1:p[0], y1:p[1], x2:p[2], y2:p[3]}));
    if (type === 'p') pic.append(svg('polygon', {points:p.join(' ')}));
    if (type === 't') {
      const t = svg('text', {x:16, y:19, 'text-anchor':'middle', 'font-size':String(p[0]).length > 2 ? 8 : 13,
        stroke:'none', fill:'currentColor', 'font-weight':700});
      t.textContent = p[0]; pic.append(t);
    }
  }
  return pic;
}

function button(label, fn, options = {}) {
  const {kind = '', disabled = false, symbol, id} = options;
  return node('button', {id, class:'btn ' + kind, disabled, type:'button', onclick:fn}, symbol && icon(symbol), label);
}
function link(label, route) { return node('a', {class:'btn', href:'#' + route}, paths[route] && icon(route), label); }
function card(...children) { return node('section', {class:'card stack'}, children); }
function row(...children) { return node('div', {class:'toolbar'}, children); }
function grid(...children) { return node('div', {class:'grid'}, children); }
function field(label, control) { return node('label', {class:'field'}, label, control); }
function check(label, checked) {
  const input = node('input', {type:'checkbox', checked});
  return [node('label', {class:'check'}, input, label), input];
}
function input(value = '', props = {}) { return node('input', {value, autocomplete:'off', ...props}); }
function select(values, selected, attrs = {}) {
  return node('select', attrs, values.map(entry => {
    const [value, label] = Array.isArray(entry) ? entry : [entry, entry];
    return node('option', {value, selected:value === selected}, label);
  }));
}
function title(name, description) {
  return node('div', {class:'page-title'}, node('h1', {}, name), description && node('p', {}, description));
}
function notice(text) { return node('p', {class:'small muted'}, text); }
function stamp(value) { return value ? new Date(value).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'}) : 'Never'; }
function status(text, appearance = '') { return node('span', {class:'pill ' + appearance}, text); }

export function permittedSection(id,pc,state,desktop) {
  if (['dashboard','settings'].includes(id)) return true;
  if (!pc) return false;
  const scopes = pc.scopes;
  const components = state.components || pc.snapshot?.components;
  if (id === 'desktop') return desktop;
  if (id === 'clipboard') return clipboardAvailable(pc,state);
  if (id === 'remote-input') return remoteInputAvailable(pc,state);
  if (id === 'file-transfer') return state.fileTransfer === true;
  if (id === 'actions') return actionGroups(pc,state).some(group => group.id !== 'aliases');
  return scopes.includes('configuration') && (!components||components[id]||id==='controllers');
}

function clipboardAvailable(pc,state) {
  const components=state.components || pc?.snapshot?.components;
  return Boolean(pc?.scopes.includes('clipboard') &&
    (components?.clipboard ?? state.clipboard ?? true));
}

function remoteInputAvailable(pc,state) {
  return Boolean(pc?.scopes.includes('remote-input') &&
    (state.components || pc.snapshot?.components)?.['remote-input'] === true);
}

function actionGroups(pc,state) {
  if (!pc) return [];
  const components = state.components || pc.snapshot?.components;
  const enabled = state.componentEnabled || pc.snapshot?.componentEnabled;
  return (state.actionGroups || pc.snapshot?.catalog?.groups || []).map(group => ({...group,
    entries:group.entries.filter(action => action.installed !== false &&
      (!action.custom || pc.scopes.includes('custom')) &&
      enabled?.[action.component === 'clipboard' ? 'remote-clipboard' : action.component] !== false &&
      (action.clipboard || action.component === 'clipboard' ? clipboardAvailable(pc,state) :
        pc.scopes.includes('control') && components?.[action.component] !== false)),
  })).filter(group => group.entries.length);
}

export function hasSearchableActions(pc,state) {
  return actionGroups(pc,state).length > 0;
}

export function chrome(route, desktop, pc, state) {
  const navigation=document.getElementById('navigation');
  const sections=Object.entries(SECTIONS).filter(([id])=>permittedSection(id,pc,state,desktop));
  const key=JSON.stringify([route,sections]);
  if(navigation.dataset.key===key)return;
  navigation.dataset.key=key;
  navigation.replaceChildren(...sections.map(([id, name]) =>
    node('a', {href:'#' + id, 'aria-current':route === id ? 'page' : null,
      onclick:() => { if (!matchMedia('(min-width: 1000px)').matches) document.getElementById('mobile-menu').open = false; }}, icon(id), name)));

}

export function desktopPage(h) {
  const quality = node('fieldset', {id:'desktop-quality'}, node('legend',{},'Stream Quality'),
    node('div', {class:'desktop-options'},
      node('label', {}, 'Resolution', select([['720p','720p'],['1080p','1080p']], '720p', {id:'desktop-size',onchange:h.qualityChanged})),
      node('label', {}, 'Frame rate', select([['30','30 fps'],['60','60 fps']], '30', {id:'desktop-fps',onchange:h.qualityChanged})),
      node('label', {}, 'Bitrate', select([['2000','2 Mbps'],['4000','4 Mbps'],['8000','8 Mbps'],
        ['12000','12 Mbps'],['20000','20 Mbps']], '4000', {id:'desktop-bitrate',onchange:h.qualityChanged}))),
    button('Apply Quality',h.quality,{id:'desktop-apply-quality'}));
  const controls = node('section', {id:'desktop-controls',hidden:'','aria-label':'Streaming Settings'},
    node('div', {class:'desktop-control-panel'},
      node('div',{class:'toolbar spread'},node('h2',{},'Streaming Settings'),
        node('button',{id:'desktop-settings-close',class:'btn icon-only',type:'button',
          'aria-label':'Close streaming settings',onclick:h.closeControls},icon('clear'))),
      row(button('Fullscreen', h.fullscreen, {id:'desktop-fullscreen',symbol:'fullscreen'}),
        button('Move View', h.move, {id:'desktop-move',symbol:'move'}),
        node('button',{id:'desktop-reset-view',class:'btn',type:'button',onclick:h.center,hidden:''},'Reset View')),
      node('label', {class:'field',id:'desktop-display-label', hidden:''}, 'Switch Display',
        select([], '', {id:'desktop-display', onchange:h.display})),
      button('Mute Audio',h.audio,{id:'desktop-audio'}),
      node('p',{id:'desktop-audio-status',class:'small',role:'status'}),
      node('fieldset',{id:'desktop-remote-tools',hidden:''},node('legend',{},'Remote Commands'),
        node('div',{class:'toolbar','data-viewer-buttons':''}),node('div',{'data-viewer-modes':''})),
      node('div',{id:'desktop-active-quality'}),
      node('p',{id:'desktop-settings-status',class:'small',role:'status'})));
  const shortcut = (id,label,symbol,action) => node('button',{id,type:'button',class:'desktop-float-button',
    'aria-label':label,title:label,...(action ? {onclick:action} : {})},icon(symbol));
  return node('div', {id:'desktop-screen'}, title('Remote Desktop'),
    node('div', {id:'desktop-setup'}, card(node('p', {id:'desktop-status', class:'small muted', role:'status'}),
      node('section',{id:'desktop-recovery',class:'notice',hidden:'','aria-label':'Display Recovery'},
        node('p',{id:'desktop-recovery-message',role:'status'}),
        row(button('Retry Display Recovery',h.recover,{id:'desktop-recover'}),
          button('Keep Current Display Layout',h.keepLayout,{id:'desktop-keep-layout'}))),
      location.protocol === 'http:' && notice('Local HTTP leaves the page, pairing credentials and stream setup unencrypted. Use a trusted local network. The browser may limit physical gamepads or capture of keyboard shortcuts.'),
      node('label',{class:'field'},'Display Configuration',
        select([['adaptive','Adaptive Streaming'],['current','Current Configuration'],['profile','Display Profile']],
          'adaptive',{id:'desktop-configuration',onchange:h.configuration})),
      node('label',{class:'field',id:'desktop-profile-label',hidden:''},'Display Profile',
        select([['','Select a profile']],'',{id:'desktop-profile',onchange:h.configuration})),
      node('p',{id:'desktop-layout-note',class:'small muted',role:'status'}),
      node('div',{id:'desktop-setup-quality'},quality),
      row(button('Start Streaming', h.start, {id:'desktop-start'})))),
    node('section', {id:'desktop-stage', hidden:'', 'aria-label':'Remote desktop stream'},
      node('div', {id:'desktop-viewer'},
        node('div',{id:'desktop-pan',hidden:'','aria-label':'Drag to move the local view'})),
      node('pre',{id:'desktop-statistics',hidden:'','aria-label':'Statistics'}),
      node('p', {id:'desktop-live-status', class:'desktop-live-status', role:'status'}),
      node('div',{id:'desktop-controls-shield',hidden:'','aria-hidden':'true'}),
      node('div',{id:'desktop-controls-area'},
        node('div',{id:'desktop-shortcuts',inert:'','aria-hidden':'true','aria-label':'Streaming shortcuts'},
          shortcut('desktop-settings','Streaming Settings','gear'),
          shortcut('desktop-keyboard','Keyboard','keyboard',h.keyboard),
          shortcut('desktop-stop','Stop Streaming','clear',h.stop)),
        node('button',{id:'desktop-controls-toggle',class:'desktop-float-button',type:'button',
          'aria-label':'Streaming controls','aria-controls':'desktop-shortcuts','aria-expanded':'false'},icon('expand')),
        controls)));
}

export function dashboard(pc, state, h) {
  const syncing = state.syncing || ['Connecting','Synchronizing'].includes(state.connection);
  const pending = pc?.base && !equal(pc.base, pc.draft);
  const online = state.connection === 'Online';
  const method = {http:'Local HTTP',https:'Local HTTPS',tailscale:'Tailscale'}[state.mode];
  const session = {game:'Game Mode',wayland:'Desktop Mode',x11:'Desktop Mode'}[state.session];
  const meta = (label,value) => node('div',{},node('dt',{},label),node('dd',{},value));
  const hero = node('section', {class:'pc-summary'},
    node('div', {class:'pc-summary-head'},
      node('div',{class:'pc-identity'},node('span',{class:'pc-emblem'},icon('displays')),
        node('div',{},node('h2',{},pc?.name || 'Connect your Bazzite PC'),
          node('p',{},pc ? new URL(pc.endpoint).host : 'Pair a PC to use its shortcuts, profiles and actions.'))),
      pc ? status(online ? 'Connected' : state.connection === 'Authentication required' ? state.connection :
        syncing ? 'Reconnecting' : navigator.onLine ? 'PC unreachable' : 'Offline',online ? 'online' : '') :
        link('Pair a PC','settings')),
    pc && node('dl',{class:'pc-summary-details'},
      meta('Connection', method || (new URL(pc.endpoint).protocol === 'http:' ? 'Local HTTP' : 'HTTPS')),
      online && session && meta('Session',session),
      pc.scopes.includes('configuration') && meta('Last sync',stamp(Math.max(pc.lastSync || 0,state.checkedAt || 0))),
      pc.scopes.includes('configuration') && meta('Configuration',state.conflict ? 'Sync conflict' :
        syncing ? 'Synchronizing' : state.syncError && online ? 'Synchronization failed' :
        pending ? 'Pending changes' : !online && pc.lastSync ? 'Saved on this device' :
        online && state.checkedAt ? 'Synchronized' : 'Awaiting first sync')),
    pc && row(online && state.incomingCount > 0 && button(state.incomingCount === 1 ? '1 file ready to download' :
      state.incomingCount+' files ready to download', h.openFiles, {symbol:'clipboard'}),
      state.conflict && button('Review sync conflict',h.review,{kind:'primary'}),
      button('Sync now',h.sync,{disabled:syncing,symbol:'sync'})));
  const available = QUICK_ROUTES.filter(key => key === 'clipboard' ? clipboardAvailable(pc,state) :
    permittedSection(key,pc,state,h.desktop));
  const labels = {...SECTIONS,clipboard:'Clipboard'};
  const pinned = visibleFavorites(pc,state);
  const selected = quickAccess(pc?.quickAccess);
  const quick = card(node('div',{class:'toolbar spread'},node('h2',{},'Quick Access'),
    pc && button('Edit',() => editQuickAccess(selected,available,labels,h),{symbol:'edit'})),
    node('div',{class:'quick'},selected.filter(key => available.includes(key)).map(key =>
      node('a',{class:'quick-link',href:'#'+key},icon(key),node('span',{},labels[key])))));
  return node('div', {class:'stack dashboard'}, title('Dashboard'), hero,
    pinned.length > 0 && card(node('h2', {}, 'Favorites'), favorites(pc, state, h, pinned)),
    quick);
}

function editQuickAccess(selected, available, labels, h) {
  const order = [...selected,...QUICK_ROUTES.filter(key => !selected.includes(key))];
  const visible = new Set(selected);
  const list = node('div',{class:'stack'});
  const render = focusKey => {
    const choices = order.filter(key => available.includes(key));
    list.replaceChildren(...choices.map((key,index) => {
      const [label, toggle] = check(labels[key],visible.has(key));
      toggle.onchange = () => toggle.checked ? visible.add(key) : visible.delete(key);
      const move = direction => {
        const first = order.indexOf(key), second = order.indexOf(choices[index+direction]);
        [order[first],order[second]] = [order[second],order[first]];
        render(key);
      };
      return node('div',{class:'item toolbar spread','data-quick-choice':key},label,row(
        button('↑',() => move(-1),{disabled:index===0}),
        button('↓',() => move(1),{disabled:index===choices.length-1})));
    }));
    for (const [index,key] of choices.entries()) {
      list.children[index].querySelectorAll('button').forEach((item,position) =>
        item.setAttribute('aria-label','Move '+labels[key]+(position ? ' down' : ' up')));
    }
    if (focusKey) list.querySelector('[data-quick-choice="'+focusKey+'"] input')?.focus();
  };
  const editor = node('dialog',{class:'card','aria-label':'Edit Quick Access'},
    node('h2',{},'Edit Quick Access'),list,row(button('Save',async () => {
      if (await h.quick(order.filter(key => visible.has(key)))) editor.close();
    },{kind:'primary'}),button('Cancel',() => editor.close())));
  render();
  showDialog(editor);
}

function showDialog(dialog) {
  dialog.addEventListener('close',() => dialog.remove(),{once:true});
  document.body.append(dialog);
  dialog.showModal();
}

export function actionSearch(current,state,h) {
  if (document.getElementById('action-search-dialog')) return;
  const text = input('',{type:'search',placeholder:'Name, alias or category',autofocus:'','aria-label':'Search actions'});
  const list = node('div',{class:'action-search-results','aria-live':'polite'});
  const dialog = node('dialog',{id:'action-search-dialog',class:'card','aria-label':'Search Actions'},
    node('div',{class:'action-search-head'},
      node('h2',{},'Search Actions'),
      node('button',{class:'btn icon-only search-close',type:'button','aria-label':'Close search',
        onclick:() => dialog.close()},icon('clear')),text),
    list);
  let previous;
  const update = () => {
    const pc = current();
    const online = state().connection === 'Online';
    const favorites = new Set(favoriteEntries(pc).map(item => item.id));
    const matches = online && pc ? searchActions(actionGroups(pc,state()),text.value,pc.scopes) : [];
    const next = [pc?.id,online,text.value,matches.map(({action,category}) => [action,category,favorites.has(action.id)])];
    if (equal(previous,next)) return;
    previous = next;
    const focus = document.activeElement?.dataset.favorite;
    list.replaceChildren(...(matches.length ? matches.map(({action,category}) =>
      node('div',{class:'action-search-result'},
        node('div',{class:'search-action-copy'},node('strong',{},action.name),
          node('span',{class:'search-category'},category),node('code',{class:'search-alias'},action.shortCommand)),
        node('div',{class:'search-result-controls'},
          favoriteButton(action,favorites.has(action.id),h,true),
          button(action.clipboard === 'insert' ? 'Open Clipboard' : 'Run',
            () => { dialog.close(); h.action(action); },{kind:'search-run',symbol:actionIcon(action)})))) :
      [notice(!online ? 'Connect to the PC to search available actions.' :
        text.value.trim() ? 'No matching actions.' : 'Enter an action name, alias or category.')]));
    if (focus) [...list.querySelectorAll('[data-favorite]')].find(item => item.dataset.favorite === focus)?.focus({preventScroll:true});
  };
  const events = new AbortController();
  const viewport = window.visualViewport;
  const fit = () => {
    dialog.style.setProperty('--search-viewport-height',(viewport?.height || window.innerHeight)+'px');
    dialog.style.setProperty('--search-viewport-top',(viewport?.offsetTop || 0)+'px');
  };
  for (const event of ['resize','scroll']) viewport?.addEventListener(event,fit,{signal:events.signal});
  window.addEventListener('resize',fit,{signal:events.signal});
  dialog.addEventListener('close',() => events.abort(),{once:true});
  dialog.addEventListener('actions-update',update);
  text.addEventListener('input',() => { list.scrollTop = 0; update(); });
  fit();
  update();
  showDialog(dialog);
}

function favoriteButton(action,active,h,compact = false) {
  const label = active ? 'Remove favorite' : 'Add favorite';
  return node('button',{class:'btn favorite-toggle'+(compact ? ' icon-only' : ''),type:'button',
    'aria-label':label+': '+action.name,title:label,'aria-pressed':String(active),'data-favorite':action.id,
    onclick:async event => {
      const control = event.currentTarget;
      control.disabled = true;
      try { await h.toggleFavorite(action.id,!active); }
      finally { control.disabled = false; }
    }},icon('star'),compact ? null : label);
}

function visibleFavorites(pc,state) {
  const actions = new Map(actionGroups(pc,state).flatMap(group => group.entries.map(action => [action.id,action])));
  return favoriteEntries(pc).flatMap(fav => actions.has(fav.id) ? [{...fav,action:actions.get(fav.id)}] : []);
}

function favorites(pc, state, h, pinned) {
  return node('div', {class:'stack'}, pinned.map(({id,label,action}) => {
    const name = label || action.name;
    const available = action?.clipboard
      ? state.connection === 'Online' && pc.scopes.includes('clipboard') &&
        (!action.custom || pc.scopes.includes('custom'))
      : canRun(pc,state,action);
    return node('div', {class:'toolbar spread'},
      button(name, () => h.action(action), {symbol:actionIcon(action), disabled:!available}),
      favoriteButton({id,name},true,h,true));
  }));
}

export function mappings(pc, state, h, kind) {
  const keyboard = kind === 'keyboard';
  const page = title(keyboard ? 'Keyboard shortcuts' : 'Controllers',
    'Edits are saved on this device. Sync to validate and apply them on the PC.');
  if (!pc?.draft) return node('div', {}, page, card(notice('Pair a PC and complete the first sync.')));
  const config = pc.draft;
  const makeId = () => localId().replaceAll('-', '');
  const rows = keyboard ? config.keyboard : config.controllers[kind];
  const pending = !equal(rows, keyboard ? pc.base.keyboard : pc.base.controllers[kind]);
  const catalog = Array.isArray(state.actionCatalog?.selectable) ? state.actionCatalog : pc.snapshot.catalog;
  const actions = catalog.selectable.map(id => {
    const target = catalog.targets.find(t => 'target:' + t.target === id);
    return [id, target?.label || id];
  });
  const control = keyboard ? null : card(
    grid(field('Controller', select(KINDS.map(k => [k,LABELS[k]]), kind, {onchange:event => h.controller(event.target.value)})),
      field('Preferred controller', select(KINDS.map(k => [k,LABELS[k]]), config.preferred, {onchange:event =>
        h.edit(doc => { doc.preferred = event.target.value; })}))),
    node('label', {class:'check'}, node('input', {type:'checkbox', checked:config.controllerSync, onchange:event =>
      h.edit(doc => { doc.controllerSync = event.target.checked; })}), 'Synchronize mapping changes across controllers'),
    button('Restore default controller mappings', h.defaults));
  const editors = Object.entries(rows).map(([id, binding]) => editor(id, binding));
  if (state.newMapping) {
    const id = keyboard ? 'k-' + makeId() : makeId();
    const first = actions[0]?.[0] ?? '';
    editors.unshift(editor(id, keyboard ? {id, name:'', key:'A', modifiers:['CTRL','ALT'], action:first, enabled:true}
      : {name:'', buttons:[], action:first, hold_ms:1800, cooldown_ms:1500, enabled:true}, true));
  }
  return node('div', {class:'stack'}, page, control, card(
    node('div', {class:'toolbar spread'}, node('h2', {}, keyboard ? 'Saved shortcuts' : LABELS[kind]),
      row(keyboard && button('Restore default keyboard shortcuts',h.keyboardDefaults,{disabled:state.connection!=='Online'}),
        button('Add shortcut', h.addMapping, {kind:'primary', disabled:!actions.length || state.newMapping}))),
    pending && node('div', {}, status('Pending Changes','warn')),
    editors.length ? editors : notice('No mappings saved.')));

  function editor(id, binding, fresh = false) {
    const name = input(binding.name || '', {maxlength:70});
    const options = actions.some(([key]) => key === binding.action) ? actions : [[binding.action,binding.action], ...actions];
    const action = select(options, binding.action);
    if (fresh) {
      const suggestedName = () => (action.selectedOptions[0]?.textContent || '').slice(0, 70);
      let customized = false;
      name.value = suggestedName();
      name.addEventListener('input', () => { customized = Boolean(name.value.trim()) && name.value !== suggestedName(); });
      action.addEventListener('change', () => { if (!customized) name.value = suggestedName(); });
    }
    const [enabledLabel, enabled] = check('Enabled', binding.enabled !== false);
    let comboInput, getRow, summary, timing;
    if (keyboard) {
      const key = select(KEYS, binding.key);
      const mods = MODIFIERS.map(m => check(m, binding.modifiers.includes(m)));
      comboInput = grid(field('Key', key), row(mods.map(([label]) => label)));
      getRow = () => ({...binding, id, key:key.value, modifiers:MODIFIERS.filter((_, i) => mods[i][1].checked)});
      summary = [...binding.modifiers, binding.key].join(' + ');
    } else {
      const btns = pc.snapshot.controllers[kind].buttons;
      const inputs = [0,1,2].map(i => select([['',i === 2 ? 'None' : 'Choose'], ...btns], binding.buttons[i] ?? ''));
      comboInput = grid(inputs.map((control, i) => field(i === 2 ? 'Third button (optional)' : 'Button ' + (i + 1), control)));
      const hold = input(binding.hold_ms, {type:'number', min:100, max:15000});
      const cooldown = input(binding.cooldown_ms ?? 1000, {type:'number', min:0, max:60000});
      timing = grid(field('Hold (ms)', hold), field('Cooldown (ms)', cooldown));
      action.addEventListener('change', () => {
        const target = catalog.targets.find(target => 'target:' + target.target === action.value);
        if (target && Number(hold.value) < target.minHoldMs) hold.value = target.minHoldMs;
      });
      getRow = () => ({...binding, buttons:inputs.map(control => control.value).filter(Boolean),
        hold_ms:Number(hold.value), cooldown_ms:Number(cooldown.value)});
      summary = row(binding.buttons.map(b => glyph(pc, kind, b)));
    }
    const save = () => h.edit(doc => {
      const current = keyboard ? doc.keyboard : doc.controllers[kind];
      current[id] = {...getRow(), name:name.value.trim(), action:action.value, enabled:enabled.checked};
      if (!keyboard && !doc.controllerSync && current[id].action !== binding.action) delete current[id].sync_id;
    }, true);
    return node('details', {open:fresh}, node('summary', {}, binding.name || (fresh ? 'New shortcut' : binding.action),
      node('span', {class:'muted'}, binding.enabled === false ? ' · Disabled' : '')),
      node('div', {class:'stack'}, summary, grid(field('Name', name), field('Action', action)), comboInput, timing,
        enabledLabel, row(button('Save locally', save, {kind:'primary'}),
          button(fresh ? 'Cancel' : 'Delete', fresh ? h.cancelMapping : () => {
            if (confirm('Delete this shortcut?')) h.edit(doc => {
              delete (keyboard ? doc.keyboard : doc.controllers[kind])[id];
            }, true);
          }, {kind:'danger'}))));
  }
}

function actionIcon(action) {
  const component = action?.component;
  if (component === 'session') return 'sessions';
  if (component === 'display-manager') return 'system';
  return Object.hasOwn(paths,component) ? component : 'actions';
}
function canRun(pc, state, action) {
  return state.connection === 'Online' && pc.scopes.includes('control') && action?.runnable &&
    (!action.custom || pc.scopes.includes('custom'));
}

function audioControlsAvailable(pc,state) {
  const components = state.components || pc.snapshot?.components;
  const enabled = state.componentEnabled || pc.snapshot?.componentEnabled;
  return pc.scopes.includes('control') && components?.audio === true &&
    enabled?.audio !== false && enabled?.['system-audio'] !== false;
}

export function actionPage(pc,state,h,expanded) {
  const groups = actionGroups(pc,state).filter(group => group.id !== 'aliases');
  const audio = pc && audioControlsAvailable(pc,state);
  const online = state.connection === 'Online';
  const liveOutputs = online ? state.audio?.inventory?.outputs?.filter(output => output.available) ?? [] : [];
  const outputChoice = select(liveOutputs.map(output => [output.id,output.label]),state.audio?.inventory?.current?.id);
  const audioLabels = {output:'Output',volume:'Volume',mute:'Output mute',microphone:'Microphone',
    micMute:'Microphone mute',media:'Playback'};
  const audioState = audio && card(row(node('h3',{},'Live audio state'),button('Scan audio outputs',h.audio,{
    disabled:!online,symbol:'sync'})),liveOutputs.length ? row(field('Playback output',outputChoice),
    button('Switch output',() => h.selectAudio(outputChoice.value),{disabled:!online})) :
    notice(online ? state.audio?.inventory?.message || 'Scan to see the audio outputs currently available on the PC.' :
      'Connect to the PC to scan live audio outputs.'),
    online && state.audio && grid(Object.entries(audioLabels).map(([key,label]) =>
      node('div',{},node('h4',{},label),notice(state.audio[key] || 'Unavailable')))));
  const sections = groups.map(group => {
    const {id,title:label} = group;
    return node('details',{class:'action-category',open:expanded.has(id),'data-action-category':id},
      node('summary',{},icon(Object.hasOwn(paths,id) ? id : actionIcon(group.entries[0])),node('span',{},label)),
      node('div',{class:'stack'},id === 'audio' && audioState,card(group.entries.map(action => renderAction(group,action)))));
  });
  return node('div',{class:'stack'},title('Actions'),sections.length ? sections :
    card(notice('There are no actions available for this device.')));

  function renderAction(group,action) {
    const favorite = favoriteEntries(pc).some(fav => fav.id === action.id);
    const command = action.shortCommand || action.command;
    return node('article',{class:'item'},node('div',{class:'toolbar'},icon(actionIcon(action)),node('h4',{},action.name)),
      notice(action.description),action.input && notice(action.input),
      command && node('code',{class:'code'},command),
      action.custom && !command && notice('Fixed arguments are managed on the PC.'),
      row(action.runnable && button('Run',() => h.action(action),{disabled:!canRun(pc,state,action)}),
        action.runnable && button('Preview',() => h.previewAction(action),{disabled:!canRun(pc,state,action)}),
        command && button('Copy',() => h.copy(command)),
        group.id === 'custom' && button('View command and arguments',() => h.details(action),{
          disabled:!online || !pc.scopes.includes('custom')}),
        action.runnable && favoriteButton(action,favorite,h)));
  }
}

export function clipboardPanel(pc, state, h) {
  const allowed = clipboardAvailable(pc,state);
  if (!allowed) return null;
  const enabled = payload => payload.componentEnabled?.['remote-clipboard'] !== false &&
    payload.componentEnabled?.clipboard !== false && payload.clipboard !== false;
  let active = enabled(state);
  let online = state.connection === 'Online';
  const box = node('textarea', {id:'clipboard-text', rows:6, spellcheck:'false', autocomplete:'off',
    autocapitalize:'off', maxlength:32768, placeholder:'Type or paste text here',value:state.clipboardDraft || ''});
  const access = node('output', {'aria-live':'polite', class:'small'});
  let busy = false;
  let noticeTimer;
  const update = () => {
    read.disabled = phone.disabled = !online || !active || busy;
    send.disabled = !online || !active || busy || !box.value;
    copy.disabled = busy || !box.value;
    clear.disabled = busy || !box.value;
    box.readOnly = busy;
  };
  const report = (text, error = false, temporary = false) => {
    clearTimeout(noticeTimer);
    access.textContent = text;
    access.classList.toggle('bad', error);
    if (temporary) noticeTimer = setTimeout(() => { access.textContent = ''; }, 4000);
  };
  function readPhoneClipboard() {
    const clipboard = navigator.clipboard;
    if (typeof clipboard?.readText === 'function') return clipboard.readText();
    if (typeof clipboard?.read === 'function') {
      return clipboard.read().then(items => {
        const plain = items.find(item => item.types.includes('text/plain'));
        return plain ? plain.getType('text/plain').then(blob => blob.text()) : '';
      });
    }
    throw Error('This browser does not support direct clipboard access.');
  }
  async function transfer(operation, source, fromPhone = false) {
    if (busy) return;
    if (!active) { report('Clipboard is disabled in Manager Settings.',true); return; }
    if (!online) { report('Connect to the PC to exchange clipboard text.',true); return; }
    busy = true;
    const release = h.holdUpdate?.();
    try {
      // Start the clipboard read in the button gesture. Keep the button and
      // focus intact while Safari presents its native Paste permission.
      const pendingText = source?.();
      if (fromPhone) {
        phone.setAttribute('aria-busy', 'true');
        report('Choose Paste or Allow if your browser asks.');
      } else {
        update();
        report(operation === 'read' ? 'Reading the PC clipboard…' : 'Sending text to the PC…');
      }
      const text = await pendingText;
      if (!box.isConnected) return;
      if (operation !== 'read' && !text) { report('The clipboard has no text to send.'); return; }
      update();
      if (fromPhone) report('Sending text to the PC…');
      const result = await h.clipboard(pc, operation, text);
      if (operation === 'read') box.value = result.text;
      report(operation === 'read' ? (result.text ? 'PC clipboard loaded.' : 'The PC clipboard is empty.') :
        (result.message || 'Text sent.'), false, true);
    } catch (error) {
      if (fromPhone && ['NotAllowedError','SecurityError'].includes(error.name)) {
        report('Clipboard access was denied. Tap Send Phone Clipboard again and choose Paste or Allow when prompted.', true);
      } else report(error instanceof TypeError || error.name === 'AbortError' ?
        'Could not reach the PC. Check that it is on and connected to Wi-Fi.' : error.message, true);
    } finally { busy = false; phone.removeAttribute('aria-busy'); update(); release?.(); }
  }
  const read = button('Read PC Clipboard', () => transfer('read'), {symbol:'clipboard',id:'clipboard-read'});
  const send = button('Send Text to PC', () => transfer('insert', () => box.value), {kind:'primary'});
  const phone = button('Send Phone Clipboard', () => transfer('insert', readPhoneClipboard, true));
  const copy = button('Copy to Phone Clipboard', async () => {
    if (busy) return;
    try { await navigator.clipboard.writeText(box.value); report('Copied to this device.', false, true); }
    catch { box.focus(); box.select(); report('Use the phone’s Copy menu to copy the selected text.'); }
  });
  const clear = node('button',{class:'btn',type:'button','aria-label':'Clear text',title:'Clear text',
    onclick:() => { box.value = ''; update(); h.editorChanged?.(); }},icon('clear'));
  box.addEventListener('input', update);
  update();
  const panel = node('section',{id:'clipboard-panel',class:'card stack remote-clipboard-panel'},
    node('h2',{},'Clipboard'), row(read, globalThis.isSecureContext && phone), field('Text', box),
    row(send, copy, clear), access,
    notice(!active ? 'Clipboard is installed but disabled in Manager Settings. Enable it there to exchange text with the PC.' :
      globalThis.isSecureContext ? 'Select a text field on the PC. Send Phone Clipboard transfers the phone’s copied text directly.' :
      'Paste or type text in the box. Direct access to this device’s clipboard requires HTTPS.'));
  panel.addEventListener('clipboardchange',event => {
    active = enabled(event.detail);
    online = event.detail.connection === 'Online';
    if (!phone.hasAttribute('aria-busy') || !online || !active) update();
  });
  return panel;
}

export function fileTransferPage(pc,state,h) {
  return node('div',{class:'stack file-transfer-page'},title('File Transfer',
    'Send files to this PC and manage files waiting on this device.'),
    state.fileTransfer && pc && filePanels(pc,state,h,node));
}

export function clipboardPage(pc,state,h) {
  return node('div',{class:'stack clipboard-page'},title('Clipboard',
    'Exchange text between this device and the PC. Clipboard access is separate from Remote Input.'),
    clipboardPanel(pc,state,h));
}

export function remoteInputPage(pc,state,h) {
  const available = remoteInputAvailable(pc,state);
  const enabled = state.componentEnabled?.['remote-input'] !== false;
  const ready = state.connection === 'Online' && available && enabled && state.remoteInputReady === true;
  const status = node('span',{id:'remote-input-status',class:'pill warn'},!enabled?'Disabled':state.inputState || 'Disconnected');
  const detail = node('p',{id:'remote-input-detail',class:'small muted','aria-live':'polite',hidden:ready},
    !enabled ? 'Remote Input is installed but disabled in Manager Settings.' :
      ready ? '' : 'Connect to the PC to use Remote Input.');
  const connect = available && button('Connect to PC',() => h.connect(),{kind:'primary',disabled:!ready,id:'remote-input-connect'});
  const disconnect = button('Stop input',() => h.disconnect(),{disabled:true,id:'remote-input-disconnect'});
  const savedSensitivity = typeof state.pointerSensitivity === 'number' && Number.isFinite(state.pointerSensitivity)
    ? Math.max(.5,Math.min(3,Math.round(state.pointerSensitivity*4)/4)) : 1;
  const sensitivity = node('input',{type:'range',class:'range-control',min:'0.5',max:'3',step:'0.25',
    value:savedSensitivity,id:'remote-input-sensitivity',disabled:!enabled});
  const sensitivityValue = node('output',{for:sensitivity.id,class:'range-value'});
  const updateSensitivity = () => {
    const value = sensitivity.valueAsNumber;
    sensitivityValue.textContent = value+'×';
    sensitivity.setAttribute('aria-valuetext',value+' times');
    sensitivity.style.setProperty('--range-position',String((value-.5)/2.5));
    return value;
  };
  updateSensitivity();
  sensitivity.addEventListener('input',() => h.pointerSensitivity?.(pc,updateSensitivity(),false));
  sensitivity.addEventListener('change',() => h.pointerSensitivity?.(pc,updateSensitivity(),true));
  const pad = node('div',{class:'remote-touchpad'+(!enabled?' disabled':''),id:'remote-touchpad',role:'application',tabindex:'0',
    'aria-disabled':String(!enabled),
    'aria-label':'Remote touchpad. Drag to move, tap to click, use two fingers to scroll.'},
    node('span',{class:'remote-touchpad-label'},'Touchpad'),
    node('span',{class:'remote-touchpad-help'},'Drag to move · tap to click · two fingers to scroll'));
  const pointers = new Map();
  let startPoint;
  let movePoint;
  let twoFingerY;
  let scrollRemainder = 0;
  let motionX = 0, motionY = 0, motionTimer;
  const send = event => enabled && h.send(event);
  const flushMotion = () => {
    clearTimeout(motionTimer);
    motionTimer = undefined;
    const dx = Math.max(-180,Math.min(180,Math.round(motionX)));
    const dy = Math.max(-180,Math.min(180,Math.round(motionY)));
    motionX -= Math.round(motionX);
    motionY -= Math.round(motionY);
    if (dx || dy) send({type:'move',dx,dy});
  };
  pad.addEventListener('contextmenu',event => event.preventDefault());
  pad.addEventListener('pointerdown',event => {
    if (!enabled || event.button !== 0) return;
    event.preventDefault();
    if (document.activeElement !== deviceText) pad.focus({preventScroll:true});
    pad.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
    if (pointers.size === 1) {
      startPoint = {x:event.clientX,y:event.clientY,time:performance.now(),moved:false};
      movePoint = {x:event.clientX,y:event.clientY};
      twoFingerY = undefined;
    } else {
      flushMotion();
      if (startPoint) startPoint.moved = true;
      twoFingerY = [...pointers.values()].reduce((sum,point) => sum+point.y,0)/pointers.size;
    }
  });
  pad.addEventListener('pointermove',event => {
    if (!pointers.has(event.pointerId)) return;
    event.preventDefault();
    pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
    if (pointers.size >= 2) {
      const currentY = [...pointers.values()].reduce((sum,point) => sum+point.y,0)/pointers.size;
      const distance = twoFingerY === undefined ? 0 : twoFingerY-currentY;
      twoFingerY = currentY;
      if (startPoint) startPoint.moved = true;
      scrollRemainder += distance/30;
      const steps = Math.max(-5,Math.min(5,Math.trunc(scrollRemainder)));
      if (steps) { scrollRemainder -= steps; send({type:'scroll',delta:steps}); }
      return;
    }
    const dx = (event.clientX-movePoint.x)*sensitivity.valueAsNumber;
    const dy = (event.clientY-movePoint.y)*sensitivity.valueAsNumber;
    movePoint = {x:event.clientX,y:event.clientY};
    if (startPoint && Math.hypot(event.clientX-startPoint.x,event.clientY-startPoint.y)>8) startPoint.moved = true;
    motionX += dx;
    motionY += dy;
    // Keep high refresh touchscreens below the backend's input event limit.
    motionTimer ??= setTimeout(flushMotion,17);
  });
  const endPointer = event => {
    if (!pointers.has(event.pointerId)) return;
    const wasSingle = pointers.size === 1;
    const point = pointers.get(event.pointerId);
    pointers.delete(event.pointerId);
    try { pad.releasePointerCapture(event.pointerId); } catch {}
    if (wasSingle) {
      flushMotion();
      motionX = motionY = 0;
    }
    if (wasSingle && startPoint && !startPoint.moved && performance.now()-startPoint.time<450 &&
        Math.hypot(point.x-startPoint.x,point.y-startPoint.y)<9) send({type:'click',button:'left'});
    startPoint = undefined;
    movePoint = pointers.size === 1 ? pointers.values().next().value : undefined;
    if (pointers.size < 2) { twoFingerY = undefined; scrollRemainder = 0; }
  };
  pad.addEventListener('pointerup',endPointer);
  const resetPointers = () => {
    const captured = [...pointers.keys()];
    pointers.clear();
    for (const id of captured) {
      try { pad.releasePointerCapture(id); } catch {}
    }
    startPoint = movePoint = twoFingerY = undefined;
    scrollRemainder = 0;
    clearTimeout(motionTimer);
    motionTimer = undefined;
    motionX = motionY = 0;
  };
  for (const type of ['pointercancel','lostpointercapture']) pad.addEventListener(type,event => {
    if (pointers.has(event.pointerId)) resetPointers();
  });
  const left = button('Left click',() => send({type:'click',button:'left'}),{disabled:!ready});
  const right = button('Right click',() => send({type:'click',button:'right'}),{disabled:!ready});
  const controls = node('div',{class:'remote-input-bar'},
    node('div',{class:'toolbar spread'},node('h1',{},'Remote Input'),row(status,connect,disconnect)),detail);
  const pointerSettings = node('details',{class:'remote-pointer-settings'},
    node('summary',{},'Pointer'),node('div',{class:'card remote-input-sensitivity'},
      node('label',{for:sensitivity.id},'Pointer sensitivity'),sensitivityValue,sensitivity));
  const clearModifiers = () => keyboard.querySelectorAll('.remote-key[aria-pressed=true]')
    .forEach(control => control.setAttribute('aria-pressed','false'));
  const closeKeyboard = () => {
    keyboard.hidden = true;
    deviceText.blur();
    clearModifiers();
    modeButtons.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed','false'));
  };
  const keyboard = node('section',{class:'card stack remote-virtual-keyboard',id:'remote-input-keyboard',hidden:true,
    'aria-label':'Remote Input keyboard'});
  const deviceText = node('textarea',{id:'remote-device-keyboard',class:'remote-device-keyboard',rows:'2',maxlength:'4096',
    autocomplete:'on',spellcheck:'true','aria-label':'Text for the PC',hidden:true,disabled:!enabled,
    placeholder:'Tap here to open your device keyboard'});
  let committedText = '';
  let composing = false;
  const resetText = () => { committedText = ''; deviceText.value = ''; composing = false; };
  deviceText.addEventListener('blur',resetText);
  const sendDeviceEdit = () => {
    if (composing) return;
    const edit = textEdit(committedText,deviceText.value);
    if (!edit.erase && !edit.text) return;
    const bytes = new TextEncoder();
    let remaining = edit.erase;
    while (remaining > 40) {
      if (!send({type:'text',erase:40,text:''})) { resetText(); return; }
      remaining -= 40;
    }
    let chunk = '';
    for (const char of edit.text) {
      if (bytes.encode(chunk+char).length > 1200) {
        if (!send({type:'text',erase:remaining,text:chunk})) { resetText(); return; }
        chunk = '';
        remaining = 0;
      }
      chunk += char;
    }
    if (send({type:'text',erase:remaining,text:chunk})) committedText = deviceText.value;
    else resetText();
  };
  deviceText.addEventListener('compositionstart',() => { composing = true; });
  deviceText.addEventListener('compositionend',() => { composing = false; sendDeviceEdit(); });
  deviceText.addEventListener('input',event => { if (!event.isComposing && !composing) sendDeviceEdit(); });
  deviceText.addEventListener('keydown',event => {
    if (event.isComposing || composing) return;
    const map = {Enter:'ENTER',Tab:'TAB',Escape:'ESC',Delete:'DELETE',
      ArrowLeft:'LEFT',ArrowRight:'RIGHT',ArrowUp:'UP',ArrowDown:'DOWN',Home:'HOME',End:'END'};
    if (map[event.key]) {
      event.preventDefault(); sendDeviceEdit(); send({type:'key',keys:[map[event.key]]}); resetText();
    }
    else if (event.key === 'Backspace' && !deviceText.value) {
      event.preventDefault(); send({type:'key',keys:['BACKSPACE']});
    }
  });
  const modeButtons = node('div',{class:'remote-keyboard-modes','role':'group','aria-label':'Keyboard mode'});
  const groupButtons = node('div',{class:'remote-keyboard-groups','role':'group','aria-label':'System keyboard groups'});
  const keyboardBody = node('div',{class:'remote-keyboard-body'});
  const key = (label,name,extra={}) => {
    const control = node('button',{type:'button',class:'remote-key'+(extra.wide?' wide':''),
      'aria-label':extra.label || label,disabled:!enabled},label);
    control.dataset.key = name;
    if (extra.modifier) control.setAttribute('aria-pressed','false');
    control.addEventListener('click',() => {
      if (extra.modifier) {
        control.setAttribute('aria-pressed',String(control.getAttribute('aria-pressed')!=='true'));
        return;
      }
      const modifiers = [...keyboard.querySelectorAll('.remote-key[aria-pressed=true]')].map(button => button.dataset.key);
      send({type:'key',keys:[...modifiers,name]});
      clearModifiers();
    });
    return control;
  };
  const keyRow = (...keys) => node('div',{class:'remote-key-row'},keys);
  const shortcut = (label,keys,description='') => button(label,() => {
    clearModifiers();
    send({type:'key',keys});
  },{disabled:!enabled,title:description});
  const groupViews = new Map();
  const makeGroup = (name,rows) => {
    const id = 'input-keys-'+name.toLowerCase().replace(/[^a-z]+/g,'-');
    const section = node('div',{class:'remote-key-group',id,hidden:true,'data-key-group':name},rows);
    groupViews.set(name,section);
    const tab = button(name,() => {
      for (const [label,view] of groupViews) view.hidden = label !== name;
      groupButtons.querySelectorAll('button').forEach(item => item.setAttribute('aria-pressed',String(item.textContent===name)));
    },{kind:'tiny'});
    tab.setAttribute('aria-pressed','false');
    tab.setAttribute('aria-controls',id);
    groupButtons.append(tab);
    keyboardBody.append(section);
  };
  const letters = (...rows) => rows.map(chars => keyRow(...[...chars].map(char => key(char,char))));
  makeGroup('Main',[
    keyRow(key('Esc','ESC'),key('Tab','TAB'),key('⌫','BACKSPACE',{label:'Backspace'}),key('Del','DELETE'),key('Enter','ENTER',{wide:true})),
    keyRow(...[...'1234567890'].map(char => key(char,char))),
    ...letters('QWERTYUIOP','ASDFGHJKL'),
    ...letters('ZXCVBNM'),
    keyRow(key('Space','SPACE',{wide:true}),key('Menu','MENU'),key('←','LEFT'),key('↑','UP'),key('↓','DOWN'),key('→','RIGHT')),
    keyRow(...[['−','MINUS'],['=','EQUAL'],['[','LEFTBRACE'],[']','RIGHTBRACE'],[';','SEMICOLON'],["'",'APOSTROPHE'],[',','COMMA'],['.','DOT'],['/','SLASH']].map(([label,name])=>key(label,name))),
  ]);
  makeGroup('Navigation',[
    keyRow(key('Esc','ESC'),key('Tab','TAB'),key('Home','HOME'),key('End','END'),key('Page Up','PAGEUP'),key('Page Down','PAGEDOWN')),
    keyRow(key('Insert','INSERT'),key('Delete','DELETE'),key('Backspace','BACKSPACE'),key('Enter','ENTER')),
    keyRow(key('←','LEFT'),key('↑','UP'),key('↓','DOWN'),key('→','RIGHT'),key('Menu','MENU'),key('Pause','PAUSE')),
  ]);
  makeGroup('Function',[
    ...[1,7].map(start=>keyRow(...Array.from({length:6},(_,index)=>key('F'+(start+index),'F'+(start+index))))),
    keyRow(key('Print Screen','SYSRQ'),key('Pause / Break','PAUSE'),key('Esc','ESC'),key('Tab','TAB')),
  ]);
  makeGroup('Numpad',[
    keyRow(key('Num Lock','NUMLOCK'),key('/','KPSLASH'),key('*','KPASTERISK'),key('−','KPMINUS')),
    keyRow(key('7','KP7'),key('8','KP8'),key('9','KP9'),key('+','KPPLUS')),
    keyRow(key('4','KP4'),key('5','KP5'),key('6','KP6'),key('Enter','KPENTER')),
    keyRow(key('1','KP1'),key('2','KP2'),key('3','KP3'),key('0','KP0',{wide:true}),key('.','KPDOT')),
  ]);
  makeGroup('Media',[
    keyRow(key('Mute','MUTE'),key('Volume −','VOLUMEDOWN'),key('Volume +','VOLUMEUP')),
    keyRow(key('Previous','PREVIOUS'),key('Play / Pause','PLAYPAUSE'),key('Next','NEXT'),key('Stop','STOP')),
  ]);
  makeGroup('Linux / KDE',[
    notice('Common suggestions. Shortcuts depend on the active desktop and its keyboard settings.'),
    node('div',{class:'remote-shortcut-grid'},
      shortcut('Ctrl + Alt + T',['LEFTCTRL','LEFTALT','T'],'Often opens a terminal; desktop settings may differ.'),
      shortcut('Super',['LEFTMETA'],'Open the desktop launcher on many Linux desktops.'),
      shortcut('Alt + Tab',['LEFTALT','TAB'],'Switch windows.'),
      shortcut('Ctrl + C',['LEFTCTRL','C'],'Copy selected content.'),
      shortcut('Ctrl + X',['LEFTCTRL','X'],'Cut selected content.'),
      shortcut('Ctrl + V',['LEFTCTRL','V'],'Paste.'),
      shortcut('Ctrl + A',['LEFTCTRL','A'],'Select all.'),
      shortcut('Ctrl + Z',['LEFTCTRL','Z'],'Undo in applications that support it.'),
      shortcut('Ctrl + Shift + Z',['LEFTCTRL','LEFTSHIFT','Z'],'Redo in applications that use this combination.'),
      shortcut('Ctrl + Shift + Esc',['LEFTCTRL','LEFTSHIFT','ESC'],'System monitor shortcut varies by desktop.'),
      shortcut('Super + E',['LEFTMETA','E'],'File manager shortcut varies by desktop.')),
  ]);
  groupViews.get('Main').hidden = false;
  groupButtons.querySelector('button')?.setAttribute('aria-pressed','true');
  const modifiers = node('div',{class:'remote-modifiers','role':'group','aria-label':'Modifiers for the next key'},
    keyRow(key('Ctrl','LEFTCTRL',{modifier:true}),key('Alt','LEFTALT',{modifier:true}),
      key('Shift','LEFTSHIFT',{modifier:true}),key('Super','LEFTMETA',{modifier:true})));
  const switchMode = mode => {
    if (!enabled) return;
    if (!keyboard.hidden && mode === 'system' &&
        modeButtons.querySelector('[data-mode=system]').getAttribute('aria-pressed') === 'true') {
      closeKeyboard();
      return;
    }
    keyboard.hidden = false;
    modeButtons.querySelectorAll('button').forEach(control=>control.setAttribute('aria-pressed',String(control.dataset.mode===mode)));
    keyboardBody.hidden = mode !== 'system';
    groupButtons.hidden = mode !== 'system';
    modifiers.hidden = mode !== 'system';
    deviceText.hidden = mode !== 'device';
    if (mode === 'device') deviceText.focus({preventScroll:true});
    else deviceText.blur();
    clearModifiers();
  };
  for (const [mode,label] of [['system','BCM System Keyboard'],['device','Device Keyboard']]) {
    const control = button(label,()=>switchMode(mode),{
      id:mode==='system' ? 'remote-input-keyboard-toggle' : 'remote-input-device-toggle',disabled:!enabled});
    control.dataset.mode=mode;
    control.setAttribute('aria-controls',keyboard.id);
    control.setAttribute('aria-pressed','false');
    modeButtons.append(control);
  }
  keyboard.append(node('div',{class:'toolbar spread'},node('h2',{},'Keyboard'),
    button('Close keyboard',closeKeyboard,{kind:'tiny'})),groupButtons,modifiers,keyboardBody,deviceText);
  const page = node('div',{class:'remote-input-page'},controls,available && node('div',{class:'remote-input-controls'},
    pad,node('div',{class:'remote-input-tools'},row(left,right,pointerSettings),modeButtons),keyboard));
  page.addEventListener('input-text-rejected',resetText);
  page.addEventListener('inputconnection',event => {
    left.disabled = right.disabled = !event.detail;
    if (event.detail) return;
    clearModifiers();
    resetPointers();
    resetText();
    deviceText.blur();
  });
  return page;
}

export function connectedDisplays(pc, state, h) {
  const panel = card(node('h2', {}, 'Connected Displays'));
  panel.id = 'connected-displays';
  const live = state.connected;
  const online = state.connection === 'Online';
  if (!live || !online) {
    panel.append(notice(online ? 'Reading connected displays…' : 'Connect to the PC to see its active displays.'));
    return panel;
  }
  if (live.message) panel.append(notice(live.message));
  if (!live.connected?.length) panel.append(notice('No physical displays are currently detected.'));
  for (const display of live.connected ?? []) {
    const details = [display.label && display.name, display.mode, display.enabled ? 'Active' : 'Inactive',
      display.primary && 'Primary', live.canSelect && !display.output && 'Selection unavailable'].filter(Boolean).join(' · ');
    const canSwitch = live.canSelect && display.output && pc.scopes.includes('control');
    panel.append(node('div', {class:'item toolbar spread'},
      node('div', {}, node('h3', {}, display.label || display.name), notice(details)),
      live.canSelect && button('Use this display', () => h.selectDisplay(display.id), {
        disabled:!canSwitch || Boolean(state.selectingDisplay) })));
  }
  return panel;
}

export function canApplyDisplay(pc, state, name) {
  return state.connection === 'Online' && !state.applyingProfile && pc?.scopes.includes('control') &&
    Object.hasOwn(pc.draft?.displays ?? {}, name) && equal(pc.draft.displays[name], pc.base?.displays[name]);
}

export function displaysPage(pc, state, h) {
  if (!pc?.draft) return node('div', {}, title('Displays'), card(notice('Pair a PC and complete the first sync.')));
  const live = state.displays;
  const profiles = pc.draft.displays;
  const inventory = live ?? pc.displayInventory ?? [];
  const names = new Set([...inventory.map(display => display.name), ...Object.values(profiles).flatMap(p => Object.keys(p.outputs))]);
  const saved = Object.entries(profiles).map(([name, profile]) => displayEditor(name, profile));
  return node('div', {class:'stack'}, title('Displays', 'Edit saved layouts offline. Applying a layout requires KDE and a live PC.'),
    card(node('div', {class:'toolbar spread'}, node('h2', {}, 'Display Profiles'),
      button('New profile', h.addDisplay, {kind:'primary', disabled:state.newDisplay})),
      state.newDisplay && displayEditor('', {description:'', outputs:Object.fromEntries(inventory.map(d => [d.name, {
        enabled:d.enabled, primary:d.primary, scale:d.scale, orientation:d.orientation, position:d.position, mode:d.currentMode, hdr:d.hdr,
      }]))}), saved.length ? saved : notice('No profiles saved.')),
    connectedDisplays(pc, state, h),
    card(row(node('h2', {}, live ? 'Live layout inventory' : 'Saved layout inventory'),
      button('Detect displays', h.discover, {disabled:state.connection !== 'Online', symbol:'sync'})),
      inventory.length ? grid(inventory.map(d => node('div', {}, node('h3', {}, d.label || d.name),
        notice([d.name,d.currentMode,d.hdr ? 'HDR' : '', d.orientation, d.scale ? '×' + d.scale : ''].filter(Boolean).join(' · ')))))
        : notice('No display inventory has been saved.')));

  function displayEditor(name, profile) {
    const editingNew = !name;
    const profileName = editingNew ? input('', {maxlength:41, placeholder:'living-room'}) : null;
    const description = input(profile.description || '', {maxlength:300});
    const extraOutput = input('', {maxlength:60, placeholder:'HDMI-A-1'});
    const audio = profile.audio;
    const audioModes = [['keep','Keep current output'],['auto','Automatic'],['display','Follow display audio'],['device','Choose an output']];
    const audioMode = select(audioModes, audio?.mode ?? 'keep');
    const audioOutput = select([], '');
    const [moveLabel, moveStreams] = check('Move active playback', audio?.move_streams !== false);
    const audioStatus = node('output', {class:'small', 'aria-live':'polite'});
    let audioDirty = false;
    let soundTargets = new Map(audio?.target ? [['saved', audio.target]] : []);
    function enableAudioControls() {
      audioOutput.disabled = !['auto','device'].includes(audioMode.value);
      moveStreams.disabled = audioMode.value === 'keep';
    }
    function renderAudioOutputs(inventory) {
      const current = soundTargets.get(audioOutput.value) ?? audio?.target;
      const outputs = inventory?.outputs ?? [];
      soundTargets = new Map(outputs.map(output => [output.id, output.target]));
      const options = [['','No fixed output'], ...outputs.map(output => [output.id,
        output.label + (output.available ? '' : ' (Unavailable)')])];
      let selected = outputs.find(output => equal(output.target,current))?.id;
      if (current && !selected) {
        soundTargets.set('saved', current);
        options.push(['saved', (current.label || current.sink_name || 'Audio output') + ' (Saved)']);
        selected = 'saved';
      }
      audioOutput.replaceChildren(...options.map(([id,label]) => node('option', {value:id}, label)));
      audioOutput.value = selected ?? '';
      enableAudioControls();
    }
    renderAudioOutputs(state.audio?.inventory);
    for (const control of [audioMode, audioOutput, moveStreams]) control.addEventListener('change', () => {
      audioDirty = true;
      enableAudioControls();
    });
    const scanAudio = button('Scan audio outputs', async () => {
      scanAudio.disabled = true;
      try {
        const inventory = await h.audioOutputs(pc);
        renderAudioOutputs(inventory);
        audioStatus.textContent = inventory.message;
      } catch (error) { audioStatus.textContent = error.message; }
      finally { scanAudio.disabled = false; }
    }, {disabled:state.connection !== 'Online', symbol:'sync'});
    function editedAudio() {
      if (!audioDirty) return audio;
      const mode = audioMode.value;
      const target = !audioOutput.disabled && soundTargets.get(audioOutput.value);
      if (mode === 'device' && !target) throw Error('Scan for audio outputs and choose a device.');
      return {mode, move_streams:moveStreams.checked, ...(target ? {target} : {})};
    }
    const outputs = new Map();
    const list = node('div', {class:'stack'});
    const canvas = svg('svg',{class:'layout-stage', viewBox:'0 0 640 320', role:'group', 'aria-label':'Arrange displays'});
    const hint = node('p',{class:'small muted'});
    const [snapLabel, snap] = check('Snap to edges', true);
    const redrawLayout = () => {
      const current = Object.fromEntries([...outputs].map(([key,output]) => [key,output.collect()]).filter(([,value]) => value));
      globalThis.BCMDisplayLayout.render(canvas,hint,current,inventory,(id,x,y) => {
        outputs.get(id).position.value = x + ',' + y;
        h.editorChanged?.();
        redrawLayout();
      },() => snap.checked);
    };
    const addOutput = (connector, opt, included) => {
      if (!/^[A-Za-z0-9_-]{1,60}$/.test(connector) || outputs.has(connector)) return;
      const [includeLabel, include] = check('Include ' + connector, included);
      const [enableLabel, enable] = check('Enabled', opt.enabled ?? false);
      const [primaryLabel, primary] = check('Primary', opt.primary ?? false);
      const [hdrLabel, hdr] = check('HDR', opt.hdr ?? false);
      const mode = input(opt.mode || '', {placeholder:'1920x1080@60'});
      const availableModes = inventory.find(display => display.name === connector)?.modes || [];
      const modes = availableModes.length ? select([['','Use a detected mode'], ...availableModes.map(m => [m.value,m.label])], '',
        {'aria-label':'Detected modes for ' + connector, onchange:e => { if (e.target.value) mode.value = e.target.value; redrawLayout(); }}) : null;
      const scale = input(opt.scale ?? '', {type:'number', min:.5, max:4, step:'any', placeholder:'1'});
      const orientation = select(['','normal','left','right','inverted'], opt.orientation ?? '');
      const position = input(opt.position ?? '', {placeholder:'0,0'});
      list.append(node('div', {class:'item'}, row(includeLabel, enableLabel, primaryLabel, hdrLabel),
        grid(field('Resolution @ refresh rate', mode), modes, field('Scale', scale), field('Orientation', orientation)),
        node('details',{},node('summary',{},'Coordinates'),field('Position', position))));
      outputs.set(connector, {position, primary, collect:() => include.checked ? {enabled:enable.checked, ...(enable.checked ? {
        ...(primary.checked || opt.primary !== undefined ? {primary:primary.checked} : {}),
        ...(hdr.checked || opt.hdr !== undefined ? {hdr:hdr.checked} : {}), ...(mode.value ? {mode:mode.value.trim()} : {}),
        ...(scale.value ? {scale:Number(scale.value)} : {}), ...(orientation.value ? {orientation:orientation.value} : {}),
        ...(position.value ? {position:position.value.trim()} : {})} : {})} : null});
      for (const control of [include,enable,primary,mode,scale,orientation,position]) control.addEventListener('input', () => {
        if (control === primary && primary.checked) {
          for (const output of outputs.values()) if (output.primary !== primary) output.primary.checked = false;
        }
        redrawLayout();
      });
    };
    for (const connector of names) addOutput(connector, Object.hasOwn(profile.outputs, connector) ? profile.outputs[connector] : {}, Object.hasOwn(profile.outputs, connector));
    redrawLayout();
    const store = async () => {
      if (saveButton.disabled) return;
      const id = name || profileName.value;
      saveButton.disabled = true;
      saveButton.textContent = 'Saving…';
      try {
        await h.edit(doc => {
          if (editingNew && Object.hasOwn(doc.displays, id)) throw Error('A profile with this name already exists.');
          const edited = Object.create(null);
          for (const [key, output] of outputs) { const opt = output.collect(); if (opt) edited[key] = opt; }
          const editedProfile = {description:description.value, outputs:edited};
          const currentAudio = editedAudio();
          if (currentAudio !== undefined) editedProfile.audio = currentAudio;
          doc.displays[id] = editingNew ? editedProfile : mergeDisplayEdit(profile, editedProfile,
            Object.hasOwn(doc.displays, id) ? doc.displays[id] : undefined);
        });
      } finally {
        saveButton.disabled = false;
        saveButton.textContent = 'Save profile';
      }
    };
    const saveButton = button('Save profile', store, {kind:'primary'});
    const applyButton = !editingNew && button('Apply', event => {
      event.preventDefault();
      event.stopPropagation();
      h.apply(name);
    }, {disabled:!canApplyDisplay(pc,state,name)});
    if (applyButton) {
      applyButton.dataset.applyProfile = name;
      applyButton.setAttribute('aria-label','Apply ' + name);
    }
    return node('details', {open:editingNew}, node('summary', {class:applyButton && 'profile-summary'},
      applyButton ? node('span',{},name) : 'New profile', applyButton),
      node('div', {class:'stack'}, profileName && field('Profile name', profileName), field('Description', description),
        node('div', {class:'display-workspace'}, node('div',{class:'stack'},canvas,hint,snapLabel),list),
        node('details', {}, node('summary', {}, 'Audio output'),
          grid(field('Audio behavior', audioMode), field('Playback output', audioOutput)),
          row(moveLabel, scanAudio), audioStatus),
        row(field('Add connector', extraOutput), button('Add output', () => {
          addOutput(extraOutput.value.trim(), {enabled:true}, true);
          redrawLayout();
        })),
        row(saveButton, !editingNew && pc.scopes.includes('control') && button('Preview saved layout',() => h.displayCheck(name,false)),
          !editingNew && pc.scopes.includes('control') && button('Test saved audio',() => h.displayCheck(name,true)),
          editingNew ? button('Cancel',h.cancelDisplay) :
          button('Delete', () => { if (confirm('Delete this display profile?')) h.edit(doc => {
            if (!equal(profile, doc.displays[name])) throw Error('The saved profile changed. Review it before deleting.');
            delete doc.displays[name];
          }); }, {kind:'danger'}))));
  }
}

function settingsDraft(control) {
  control.dataset.settingsDraft = '';
  if (control.type !== 'file') {
    control.defaultValue = control.value;
    control.defaultChecked = control.checked;
  }
  return control;
}

export function settingsHaveDrafts(view) {
  return [...view.querySelectorAll('[data-settings-draft]')].some(control =>
    control.type === 'file' ? control.files.length :
      control.type === 'checkbox' ? control.checked !== control.defaultChecked : control.value !== control.defaultValue);
}

export function settingsPage(pc, state, h, pcs) {
  const picker = select([...(pc ? [] : [['','Select a PC']]), ...pcs.map(entry => [entry.id,entry.name]), ['add','+ Pair a PC']],
    pc?.id || '', {id:'pc-picker', 'aria-label':'Selected PC', onchange:event => h.choose(event.target.value)});
  const invitation = state.invitation;
  const code = settingsDraft(input('', {type:'password', maxlength:43, spellcheck:'false', autocapitalize:'off'}));
  const device = settingsDraft(input(/iPad/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
    ? 'iPad' : /iPhone/.test(navigator.userAgent) ? 'iPhone' : /Android/.test(navigator.userAgent) ? 'Android device' : 'This device',
    {maxlength:64}));
  const invite = settingsDraft(input('', {type:'url', spellcheck:'false', autocapitalize:'off'}));
  const theme = select([['auto','System'],['light','Light'],['dark','Dark']], state.theme, {onchange:e => h.theme(e.target.value)});
  const secure = globalThis.isSecureContext === true && location.protocol === 'https:';
  const scanner = secure && typeof globalThis.CanvasRenderingContext2D === 'function';
  const manual = node('div', {class:'stack'}, field('Pairing link', invite),
    row(button('Continue', () => h.invitation(invite.value.trim()))));
  const pair = card(node('div', {class:'toolbar spread'}, node('h2', {}, 'Pair a PC'),
    node('a', {class:'btn', href:'./guide.txt', target:'_blank', rel:'noopener'}, 'BCM Remote guide')),
    invitation ? node('div', {class:'stack'},
      notice('Pair with ' + invitation.name),
      !invitation.code && field('Pairing code', code), field('Device name', device),
      row(button('Pair and synchronize', async event => {
        event.currentTarget.disabled = true;
        const submit = event.currentTarget;
        await h.pair({...invitation, code:invitation.code || code.value.trim(), deviceName:device.value.trim()});
        submit.disabled = false;
      }, {kind:'primary', disabled:state.pairing}), button('Use another invitation', () => h.invitation(null))))
      : node('div', {class:'stack'},
        notice('In the desktop Manager, open BCM Remote and create a pairing invitation. Keep that section open until pairing finishes.'),
        scanner && row(button('Scan QR code', h.scan, {kind:'primary', symbol:'clipboard'})),
        !scanner && notice('Scan the Manager QR with your device camera or QR reader and open its link. For an installed web app, paste the pairing link here if the scan opens a separate browser.'),
        secure ? node('details', {}, node('summary', {}, 'Use a pairing link and code'), manual) : manual));
  const httpStatus = !secure && location.protocol === 'http:' &&
    card(node('h2', {}, 'Local HTTP'), notice('Use a trusted local network. Pair with a link or your device camera and send clipboard text manually. Live camera access, browser clipboard and the offline app require HTTPS.'));
  return node('div', {class:'stack'}, title('Settings'),
    card(node('h2',{},'Paired PCs'),field('Selected PC',picker)), httpStatus, pair,
    pc && pcSettings(pc),
    card(node('h2', {}, 'Appearance'), field('Theme',theme),
      notice('BCM Remote __REMOTE_VERSION__'), state.offlineReady && notice('Offline interface ready on this device.'),
      state.install && button('Install BCM Remote',h.install)),
    node('div',{id:'settings-host',class:'stack'}));

  function pcSettings(pc) {
    const name = settingsDraft(input(pc.name, {maxlength:64}));
    const [autoLabel, auto] = check('Send saved edits automatically while the app is open', pc.autoSync);
    settingsDraft(auto);
    const file = settingsDraft(input('', {type:'file', accept:'application/json,.json'}));
    const sections = [...KINDS,'keyboard','ssh'].map(k => check(LABELS[k], true));
    const heading = node('h2', {}, pc.name);
    return node('div', {class:'stack'},
      card(heading, notice(pc.endpoint + ' · ' + (pc.snapshot?.manager ? 'Manager ' + pc.snapshot.manager : 'Awaiting first sync')),
        field('Name', name), autoLabel,
        row(button('Save PC settings', async () => {
          const submittedName = name.value;
          const prefs = {name:submittedName.trim(), autoSync:auto.checked};
          if (!await h.preferences(prefs)) return;
          heading.textContent = prefs.name;
          picker.selectedOptions[0].textContent = prefs.name;
          name.defaultValue = prefs.name;
          if (name.value === submittedName) name.value = prefs.name;
          auto.defaultChecked = prefs.autoSync;
          h.editorChanged();
        },
          {kind:'primary'}), button('Remove PC from this device',h.remove,{kind:'danger'}))),
      pc.draft && card(node('h2', {}, 'Backup & reference'), row(
        button('Export configuration',h.backup), field('Restore configuration',file),
        button('Import backup', () => h.restore(file.files[0]))),
        node('h3', {}, 'PDF sections'), row(sections.map(([label]) => label)),
        button('Download PDF', () => h.pdf([...KINDS,'keyboard','ssh'].filter((_, i) => sections[i][1].checked)))));
  }
}

export function wakeInfo(pc,state,h) {
  const data = pc.wakeOnLan;
  const verified = state.connection === 'Online' && state.wakeChecked;
  return node('section',{id:'wake-on-lan-info',class:'card stack'},node('h2',{},'Wake-on-LAN (Ethernet)'),
    data && notice((verified ? 'Last PC query' : 'Saved from the last successful check')+' · '+stamp(data.checked)),
    !data ? notice('Connect to the PC to check its wired Ethernet adapters.') :
      !data.adapters.length ? notice('No active physical Ethernet adapter was detected.') :
      data.adapters.map(adapter => node('div',{class:'item'},
        node('h3',{},adapter.interface),
        notice(adapter.supported === false ? 'Magic Packet wake is not supported.' : adapter.supported === null ?
          'Live driver status could not be verified.' : adapter.enabled ? 'Supported · Enabled' : 'Supported · Disabled'),
        adapter.source === 'saved' && notice('Last verified driver setting · ' + stamp(adapter.checked * 1000)),
        adapter.source === 'unverified' && adapter.profileMagic != null &&
          notice(adapter.profileMagic ? 'The saved Ethernet profile requests Magic Packet wake.' :
            'The saved Ethernet profile does not request Magic Packet wake.'),
        row(node('code',{},adapter.mac),button('Copy MAC',() => h.copy(adapter.mac))))),
    notice('On your local network, send a Magic Packet from a phone app, router, shortcut or another device. Wake depends on BIOS or UEFI settings, the adapter, the PC power state and the network.'),
    notice('Away from home, use an authorized router or another online device on the local network to send the packet. Tailscale on a powered-off PC cannot receive it.'));
}

export function refreshSettingsHost(pc,state,h) {
  const host = document.getElementById('settings-host');
  if (!pc?.scopes.includes('configuration')) {
    if (host.firstChild) host.replaceChildren();
    return;
  }
  if (!host.firstChild) host.append(wakeInfo(pc,state,h), ...hostSettings(h));
  const profileSection = host.querySelector('#profile-section');
  const components = state.components || pc.snapshot?.components;
  for (const option of profileSection.options) option.hidden = option.disabled = components?.[option.value] === false;
  if (profileSection.selectedOptions[0]?.disabled)
    profileSection.value = [...profileSection.options].find(option=>!option.disabled)?.value || '';
  profileSection.closest('.card').hidden = !profileSection.value;
  const savedAliases = host.querySelector('#saved-aliases');
  savedAliases.hidden = state.connection === 'Online';
  const aliases = (pc.snapshot?.catalog?.targets || []).filter(target =>
    target.aliases?.length && (pc.scopes.includes('custom') || !target.target.startsWith('custom:')));
  const aliasKey = JSON.stringify(aliases);
  if (!savedAliases.hidden && savedAliases.dataset.revision !== aliasKey) {
    savedAliases.dataset.revision = aliasKey;
    savedAliases.replaceChildren(aliases.length ? node('dl',{},aliases.map(target =>
      node('div',{},node('dt',{},target.label),node('dd',{},target.aliases.join(', '))))) :
      notice('No synchronized aliases are available.'));
  }
  for (const control of host.querySelectorAll('[data-host-command]')) {
    control.disabled = state.connection !== 'Online' ||
      (control.dataset.hostCommand === 'diagnostics' && !pc.scopes.includes('control'));
  }
}

function showHostStatus(info) {
  const componentNames = {
    displays:'Display & HDR', audio:'System Audio', clipboard:'Clipboard', power:'Power',
    system:'System Controls', session:'Session Control', steam:'Steam Controls',
    'display-manager':'Display Manager Control', 'bcm-remote':'BCM Remote', 'remote-desktop':'Remote Desktop',
    'remote-input':'Remote Input', decky:'Decky Plugin', 'controller-input':'Controller Input',
    keyboard:'Keyboard Shortcuts', ssh:'SSH Commands',
  };
  const components = {...info.components, 'controller-input':info.controllers};
  const serviceStates = {
    active:'Running', inactive:'Stopped', failed:'Failed', activating:'Starting', deactivating:'Stopping',
    reloading:'Reloading', maintenance:'Maintenance', refreshing:'Refreshing',
  };
  const services = (key,title) => {
    const records = info.services?.[key] || [];
    return records.length ? section(title,records.map(item => [
      node('span',{},item.unit, node('small',{class:'muted'},item.scope === 'user' ? 'User service' : 'System service')),
      serviceStates[item.state] || 'Unknown',
    ])) : null;
  };
  const wake = info.controllerWake?.devices || [];
  const dialog = node('dialog',{id:'host-status-report',class:'card','aria-label':'Host status'},
    row(node('h2',{},'Host status'),button('Close',() => dialog.close())),
    node('div',{class:'host-status-details'},
      section('Components',Object.entries(componentNames).map(([key,label]) => [
        label, components[key] === false ? 'Not installed' : components[key] !== true ? 'Unknown' :
          info.componentEnabled?.[key] === false ? 'Installed · Disabled' :
          info.componentEnabled?.[key] === true ? 'Installed · Enabled' : 'Installed',
      ])),
      services('managed','BCM services'),
      services('dependencies','System dependencies'),
      wake.length ? section('Wake on Controller',wake.map(item => [item.name,item.state])) : null));
  showDialog(dialog);

  function section(title,values) {
    return node('section',{},node('h3',{},title),node('dl',{},values.map(([label,value]) =>
      node('div',{},node('dt',{},label),node('dd',{},value)))));
  }
}

function hostSettings(h) {
  const aliasList = node('div',{id:'alias-editor',class:'stack',hidden:''});
  const aliasCheck = hostButton('Check aliases',checkAliases);
  const section = select([['controllers','Controllers'],['keyboard','Keyboard'],['displays','Display profiles']],
    'controllers',{id:'profile-section'});
  const profile = settingsDraft(input('',{type:'file',accept:'application/json,.json'}));
  function hostButton(label, callback, command = '') {
    const control = button(label,callback);
    control.dataset.hostCommand = command;
    return control;
  }
  return [
    card(node('h2',{},'Host status'),
      row(hostButton('Check components and services',async event => {
        const info = await checkHost(event.currentTarget,h.hostInfo);
        if (info) showHostStatus(info);
      }), hostButton('Run diagnostics', h.diagnostics,'diagnostics'))),
    card(node('h2',{},'Action aliases'),
      row(aliasCheck), node('div',{id:'saved-aliases',hidden:''}),aliasList),
    card(node('h2',{},'Individual profiles'), field('Section',section),
      row(hostButton('Export from PC',() => h.profile(section.value)),
        field('Profile file',profile),hostButton('Import to PC',async () => {
          const file = profile.files[0];
          if (file && confirm('Replace this section on the PC with the selected profile?') &&
              await h.profile(section.value,file) && profile.files[0] === file) {
            profile.value = '';
            h.editorChanged();
          }
        }))),
  ];

  async function checkHost(control,request) {
    if (control.hasAttribute('aria-busy')) return;
    control.setAttribute('aria-busy','true');
    try {
      const result = await request();
      if (control.isConnected) return result;
    } finally { control.removeAttribute('aria-busy'); }
  }

  async function checkAliases() {
    if (!aliasList.hidden) {
      aliasList.querySelector('input,button')?.focus();
      return;
    }
    let data = await checkHost(aliasCheck,h.aliases);
    if (!data) return;
    const entries = new Map(data.targets.map(target => [target.id,settingsDraft(input(target.aliases[0]||'',{maxlength:64}))]));
    aliasList.hidden = false;
    aliasList.replaceChildren(node('div',{class:'grid alias-fields'},
      data.targets.map(target => field(target.label,entries.get(target.id)))),
      row(button('Save aliases',async () => {
        const submitted = new Map([...entries].map(([id,field]) => [id,field.value]));
        const changes = Object.fromEntries([...submitted].filter(([id,value]) => value !== entries.get(id).defaultValue)
          .map(([id,value]) => [id,value.trim()]));
        if (!Object.keys(changes).length) return;
        const updated = await h.saveAliases(data.revision,changes);
        if (!updated) return;
        data = updated;
        for (const target of updated.targets) {
          const field = entries.get(target.id);
          if (!field) continue;
          const saved = target.aliases[0] || '';
          field.defaultValue = saved;
          if (field.value === submitted.get(target.id)) field.value = saved;
        }
        h.editorChanged();
      },{kind:'primary'}),button('Fill default aliases',() => {
        for (const target of data.targets) {
          const field = entries.get(target.id);
          if (field) field.value = target.defaultAlias || '';
        }
        h.editorChanged();
      }),button('Close',() => {
        if (settingsHaveDrafts(aliasList) && !confirm('Discard unsaved alias edits?')) return;
        aliasList.hidden = true;
        aliasList.replaceChildren();
        aliasCheck.focus();
        h.editorChanged();
      })));
  }
}

export function conflictPage(conflicts, h) {
  const choices = new Map();
  function value(data) {
    return node('pre', {}, data === undefined ? '(Deleted)' : JSON.stringify(data, null, 2));
  }
  return node('div', {class:'stack'}, title('Sync Conflict', 'Choose what to keep for each item changed on both devices.'),
    conflicts.map(item => card(node('h2', {}, item.key),
      grid(node('div', {}, node('h3', {}, 'This device'), value(item.local)), node('div', {}, node('h3', {}, 'PC'), value(item.remote))),
      field('Keep', select([['','Choose a version'],['phone','This device'],['pc','PC']], '', {onchange:e => choices.set(item.key,e.target.value)})))),
    row(button('Apply choices and sync', () => h.resolve(Object.fromEntries(choices)), {kind:'primary'}), link('Back to dashboard','dashboard')));
}
