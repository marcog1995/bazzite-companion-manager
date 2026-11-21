/* Bazzite Shortcuts Manager — compact Game Mode mapping editor.
 * All selections happen inside our own route: Steam popup dropdowns may reset
 * the surrounding Decky panel. Native Focusable rows preserve D-pad traversal.
 */
const React = window.SP_REACT;
const UI = window.DFL;
const factory = window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit;
if (!React || !UI || !factory) throw new Error('Decky Loader frontend API unavailable');
let api;
try { api = factory.connect(2, 'BazziteShortcutsManager'); }
catch (_) { api = factory.connect(1, 'BazziteShortcutsManager'); }
const getMappings = api.callable('get_mappings');
const saveMappings = api.callable('save_mappings');
const getReference = api.callable('get_reference');
const { useState, useEffect, useRef } = React;
const h = React.createElement;
const { ButtonItem, TextField, ToggleField, SliderField, PanelSection, PanelSectionRow, Focusable } = UI;
const ROUTE = '/bazzite-shortcuts-manager/controller-editor';
const PICKER_ROUTE = ROUTE + '/picker';
const HOME_ROUTE = '/bazzite-shortcuts-manager/home';
const REFERENCE_ROUTE = '/bazzite-shortcuts-manager/view-mappings';
// Steam's B/Circle button navigates the route history, not React's local state.
// The landing page, editor and picker therefore each occupy one route step.
let editorCache = null;
let activePicker = null;
let autoOpenDestination = null;
const PAGE_SIZE = 24;
const PICKER_COLUMNS = 1; // One physical focus column: Up/Down always moves to the adjacent choice.
const CONTROLLERS = [
  { data: 'steam', label: 'Steam' }, { data: 'dualsense', label: 'DualSense' },
  { data: 'dualshock4', label: 'DualShock 4' }, { data: 'xbox', label: 'Xbox' },
];
const buttonNames = {
  dualsense: { MOD: 'Create', MENU: 'Options', L3: 'L3', R3: 'R3', A: 'Cross', B: 'Circle', X: 'Square', Y: 'Triangle' },
  dualshock4: { MOD: 'Share', MENU: 'Options', L3: 'L3', R3: 'R3', A: 'Cross', B: 'Circle', X: 'Square', Y: 'Triangle' },
  xbox: { MOD: 'View', MENU: 'Menu', L1: 'LB', R1: 'RB', L2: 'LT', R2: 'RT', L3: 'L3', R3: 'R3' },
  steam: { VIEW: 'View', MENU: 'Menu', LT: 'LT', RT: 'RT', L3: 'L3', R3: 'R3' },
};
const buttonLabel = (button, kind) => buttonNames[kind]?.[button] || String(button).replaceAll('_', ' ');
const copy = data => ({ ...data, bindings: (data.bindings || []).map(b => ({ ...b, buttons: [...b.buttons] })) });
const keyOf = buttons => [...buttons].sort().join('+');
const txt = (text, color = '#b8c8d9') => h('div', { style: { color, fontSize: 14, lineHeight: 1.45, margin: '5px 0' }, role: 'status' }, text);
const section = (title, child, extra = {}) => h('div', { style: { marginBottom: 14, ...extra } },
  h('div', { style: { color: '#b8c8d9', fontWeight: 600, fontSize: 13, marginBottom: 7 } }, title), child);
const row = (...children) => h(Focusable || 'div', { 'flow-children': 'row', style: {
  display: 'flex', flexDirection: 'row', flexWrap: 'wrap', gap: 10, alignItems: 'center', width: '100%',
} }, ...children);
const button = (text, callback, disabled = false, key = null) => h(ButtonItem, {
  key: key || text, layout: 'below', disabled, onClick: callback,
}, text);
const choiceButton = (label, callback, selected, key) => h(ButtonItem, {
  key, layout: 'below', onClick: callback, className: 'bsm-choice',
  style: { width: '100%', minHeight: 34, height: 38, padding: '4px 7px',
    fontSize: 13, textAlign: 'left', overflow: 'hidden', textOverflow: 'ellipsis',
    whiteSpace: 'nowrap', border: selected ? '1px solid #8bb8ff' : '1px solid rgba(255,255,255,.13)' },
  title: label,
}, (selected ? '✓ ' : '') + label);
const choiceGrid = (options, picker, onSelect, current) => h(Focusable || 'div', {
  'flow-children': 'column', style: { display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 8 },
}, ...options.map((opt, index) => h(ButtonItem, {
  key: 'opt-' + opt.id, layout: 'below', onClick: () => onSelect(opt),
  preferredFocus: index === 0, autoFocus: index === 0,
  style: { minHeight: 32, maxHeight: 37, height: 35, padding: '3px 10px', width: '100%',
    fontSize: 13, textAlign: 'left', border: opt.id === current ? '1px solid #8bb8ff' : '1px solid rgba(255,255,255,.13)' },
}, (opt.id === current ? '✓ ' : '') + opt.label + (opt.detail ? ' · ' + opt.detail : ''))));

const panel = (children, css = {}) => h('div', { style: {
  borderRadius: 12, border: '1px solid rgba(255,255,255,.12)', background: 'rgba(24,33,45,.8)',
  padding: 18, marginBottom: 14, ...css,
} }, children);
const MIN_HOLD_MS = {
  'target:builtin:DisplayManagerRestart': 6500,
  'target:builtin:PowerOff': 3500, 'target:builtin:PowerReboot': 3500,
  'target:builtin:GamescopeRestart': 3000,
  'target:builtin:PowerSuspend': 2800, 'target:builtin:PlasmaDesktop': 2800, 'target:builtin:SteamGameMode': 2800,
  'target:builtin:SteamRestart': 2500, 'target:builtin:SteamRefresh': 1600, 'target:builtin:SteamQuitGame': 1200,
};
const minHoldForAction = id => {
  const s = String(id || '');
  return MIN_HOLD_MS[s] || (s.startsWith('target:profile:') || s.startsWith('target:hdr:') ? 1800 : 100);
};
function validate(data) {
  if (!data?.installed) return 'Install the controller readers in the KDE Manager first.';
  const used = new Set();
  for (const b of data.bindings) {
    if (!b.name?.trim()) return 'Enter a shortcut name.';
    if (b.buttons.length < 2 || b.buttons.length > 3 || new Set(b.buttons).size !== b.buttons.length)
      return 'Choose two or three different buttons.';
    if (!b.buttons.every(key => data.buttons.includes(key))) return 'A button is not available on this controller.';
    if (!data.actions.some(a => a.id === b.action) &&
        !(data.dormantActions || []).includes(b.action)) return 'Choose an available action.';
    if (!Number.isInteger(b.hold_ms) || b.hold_ms < 100 || b.hold_ms > 15000) return 'Hold time must be 100–15000 ms.';
    const minReq = minHoldForAction(b.action);
    if (b.hold_ms < minReq) return `${b.name}: requires at least ${minReq} ms hold time.`;
    if (!Number.isInteger(b.cooldown_ms) || b.cooldown_ms < 0 || b.cooldown_ms > 60000) return 'Cooldown must be 0–60000 ms.';
    const code = keyOf(b.buttons);
    if (used.has(code)) return 'A different shortcut already uses these buttons.';
    used.add(code);
  }
  return '';
}
let draft = null;
let lastController = null;
function EditorPage(props) {
  // The picker is a real Steam navigation entry. B/Circle returns to the
  // previous editor route instead of closing the entire plugin.
  const pickerRoute = Boolean(props?.location?.pathname?.includes(PICKER_ROUTE) ||
    window.location?.pathname?.includes(PICKER_ROUTE));
  const [which, setWhich] = useState(() => editorCache?.which || draft?.which || lastController || 'steam');
  const [data, setData] = useState(() => editorCache?.data ? copy(editorCache.data) : draft?.data ? copy(draft.data) : null);
  const [selected, setSelected] = useState(() => editorCache?.selected ?? draft?.selected ?? 0);
  const [dirty, setDirty] = useState(() => Boolean(editorCache?.dirty ?? draft?.dirty));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(() => draft?.dirty ? 'Unsaved changes restored.' : '');
  const [picker, setPicker] = useState(() => pickerRoute ? activePicker : null); // one route level per picker
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const seq = useRef(0);
  const mounted = useRef(false);
  const load = async kind => {
    const token = ++seq.current;
    setBusy(true); setError(''); setNotice(''); setPicker(null); setConfirmRemove(false); setConfirmDiscard(false);
    try {
      let response = await getMappings(kind);
      // On a fresh editor session, use the saved preferred controller.
      if (!lastController && response.preferredController && kind !== response.preferredController) {
        kind = response.preferredController;
        response = await getMappings(kind);
      }
      if (!mounted.current || token !== seq.current) return;
      draft = null; lastController = kind;
      editorCache = { data: copy(response), which: kind, selected: 0, dirty: false };
      setData(copy(response)); setWhich(kind); setSelected(0); setDirty(false);
    } catch (ex) {
      if (mounted.current && token === seq.current) setError(String(ex?.message || ex));
    } finally {
      if (mounted.current && token === seq.current) setBusy(false);
    }
  };
  useEffect(() => {
    mounted.current = true;
    if (!pickerRoute) activePicker = null; // also handles native B/Circle back
    if (!editorCache?.data && !draft?.dirty) load(lastController || 'steam');
    return () => {
      mounted.current = false; ++seq.current;
      // Keep the draft when navigating editor -> picker, but not after exit.
      if (!pickerRoute && !activePicker) editorCache = null;
    };
  }, []);
  useEffect(() => {
    if (data) editorCache = { data: copy(data), which, selected, dirty };
    if (dirty && data) draft = { data: copy(data), which, selected, dirty: true };
    else if (!dirty) draft = null;
  }, [data, which, selected, dirty]);
  const apply = patch => {
    if (!data?.bindings[selected] || busy) return;
    const next = copy(data);
    next.bindings[selected] = { ...next.bindings[selected], ...patch };
    draft = { data: next, which, selected, dirty: true };
    editorCache = { data: copy(next), which, selected, dirty: true };
    setData(next); setDirty(true); setError(''); setNotice(''); setConfirmRemove(false);
  };
  const chooseController = kind => {
    if (busy || kind === which) return;
    if (dirty) { setError('Save or discard your changes before switching controllers.'); return; }
    load(kind);
  };
  const chooseMapping = index => {
    setSelected(index); setPicker(null); setConfirmRemove(false); setError('');
    if (data) editorCache = { data: copy(data), which, selected: index, dirty };
    if (dirty && data) draft = { data: copy(data), which, selected: index, dirty: true };
  };
  const openPicker = (type, slot) => {
    if (!data) return;
    editorCache = { data: copy(data), which, selected, dirty };
    activePicker = { type, slot };
    setPicker(activePicker); setSearch(''); setPage(0); setError('');
    UI.Navigation.Navigate(PICKER_ROUTE);
  };
  const closePicker = () => {
    activePicker = null;
    setPicker(null); setSearch(''); setPage(0);
    if (pickerRoute) UI.Navigation.NavigateBack?.();
  };
  const add = () => {
    if (!data?.installed || !data.actions.length || busy || data.bindings.length >= 80) return;
    const used = new Set(data.bindings.map(b => keyOf(b.buttons)));
    let pair;
    for (let i = 0; i < data.buttons.length && !pair; i++)
      for (let j = i + 1; j < data.buttons.length && !pair; j++) {
        const candidate = [data.buttons[i], data.buttons[j]];
        if (!used.has(keyOf(candidate))) pair = candidate;
      }
    if (!pair) { setError('No unused button combination is available.'); return; }
    const next = copy(data);
    next.bindings.push({ name: 'New shortcut', buttons: pair, action: next.actions[0].id,
      hold_ms: 1800, cooldown_ms: 1500, enabled: true });
    const index = next.bindings.length - 1;
    draft = { data: next, which, selected: index, dirty: true };
    editorCache = { data: copy(next), which, selected: index, dirty: true };
    setData(next); setSelected(index); setDirty(true); setError(''); setNotice(''); setConfirmRemove(false);
    activePicker = { type: 'action' };
    UI.Navigation.Navigate(PICKER_ROUTE);
  };
  const remove = () => {
    if (!confirmRemove) { setConfirmRemove(true); return; }
    const next = copy(data);
    next.bindings.splice(selected, 1);
    const index = Math.max(0, Math.min(selected, next.bindings.length - 1));
    draft = { data: next, which, selected: index, dirty: true };
    editorCache = { data: copy(next), which, selected: index, dirty: true };
    setData(next); setSelected(index); setDirty(true); setConfirmRemove(false); setError(''); setNotice(''); closePicker();
  };
  const save = async () => {
    if (!data || !dirty || busy) return;
    const problem = validate(data);
    if (problem) { setError(problem); return; }
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await saveMappings(which, data.bindings, data.revision);
      if (!mounted.current) return;
      draft = null;
      editorCache = { data: copy(result.state), which, selected: Math.min(selected, Math.max(0, result.state.bindings.length - 1)), dirty: false };
      setData(copy(result.state)); setSelected(n => Math.min(n, Math.max(0, result.state.bindings.length - 1)));
      setDirty(false); setNotice(result.message || 'Changes saved and synchronized.'); closePicker();
    } catch (ex) { if (mounted.current) setError(String(ex?.message || ex)); }
    finally { if (mounted.current) setBusy(false); }
  };
  const discard = () => {
    if (dirty && !confirmDiscard) { setConfirmDiscard(true); return; }
    draft = null; setConfirmDiscard(false); load(which);
  };
  const binding = data?.bindings[selected] || null;
  const action = data?.actions.find(a => a.id === binding?.action);
  const slots = [binding?.buttons[0] || '', binding?.buttons[1] || '', binding?.buttons[2] || ''];
  const chooseButton = value => {
    const next = [...slots];
    if (value && next.some((v, i) => v === value && i !== picker.slot)) {
      setError('That button is already used in this shortcut. Choose a different button.'); return;
    }
    next[picker.slot] = value;
    apply({ buttons: next.filter(Boolean) }); closePicker();
  };
  const pickerOptions = !picker ? [] : picker.type === 'mapping'
    ? data.bindings.map((b, i) => ({ id: String(i), label: b.name || b.action,
      detail: b.buttons.map(key => buttonLabel(key, which)).join(' + '), index: i }))
    : picker.type === 'action' ? data.actions.map(a => ({ id: a.id, label: a.label }))
    : [ ...(picker.slot === 2 ? [{ id: '', label: 'None (two-button shortcut)' }] : []),
      ...data.buttons.map(b => ({ id: b, label: buttonLabel(b, which) })) ];
  const term = search.toLowerCase().trim();
  const filtered = pickerOptions.filter(opt => (opt.label + ' ' + (opt.detail || '') + ' ' + opt.id).toLowerCase().includes(term));
  const maxPage = Math.max(0, Math.ceil(filtered.length / PAGE_SIZE) - 1);
  const shown = filtered.slice(Math.min(page, maxPage) * PAGE_SIZE, (Math.min(page, maxPage) + 1) * PAGE_SIZE);
  const selectChoice = opt => {
    if (picker.type === 'mapping') chooseMapping(opt.index);
    else if (picker.type === 'action') {
      const nextHold = Math.max(binding?.hold_ms || 1800, minHoldForAction(opt.id));
      apply({ action: opt.id, hold_ms: nextHold });
      closePicker();
    }
    else chooseButton(opt.id);
  };
  return h(Focusable || 'div', { 'flow-children': 'column', style: {
    width: '100%', height: 'calc(100dvh - 84px)', maxHeight: 'calc(100dvh - 84px)',
    minHeight: 0, boxSizing: 'border-box', color: '#f2f6fc',
    padding: '68px 22px 104px', overflowY: 'auto', overflowX: 'hidden',
    scrollPaddingTop: 70, scrollPaddingBottom: 110, overscrollBehavior: 'contain', fontFamily: 'inherit',
  } },
    row(h('div', { style: { flex: '1 1 320px' } },
      h('h1', { style: { margin: '0 0 5px', fontSize: 25 } }, picker ? 'Choose an option' : 'Controller Mapping Editor'),
      !picker && txt('Game Mode · Controller shortcuts')),
      !picker && button('Back', () => UI.Navigation?.NavigateBack?.(), false, 'back'),
      !picker && button(dirty ? 'Save changes *' : 'Saved', save, busy || !dirty || !data?.installed, 'save')),
    !picker && panel(h(React.Fragment, null,
      row(...[...CONTROLLERS].sort((a,b)=>{
        const order=data?.controllerOrder||CONTROLLERS.map(x=>x.data);
        return order.indexOf(a.data)-order.indexOf(b.data);
      }).map(controller => button(
        (controller.data === which ? '● ' : '') + controller.label,
        () => chooseController(controller.data), busy || controller.data === which, controller.data))),
      data && txt(`${data.bindings.length} shortcuts · ${data.installed ? 'Readers installed' : 'Readers not installed'}`),
      dirty && txt('Unsaved changes — use Save changes to synchronize all controller profiles.', '#ffcf7d'),
      data && data.bindings.some(a => a.enabled !== false && a.buttons.length === 2 && data.bindings.some(b => b.enabled !== false && b.buttons.length === 3 && a.buttons.every(k => b.buttons.includes(k)))) &&
        txt('Overlapping shortcuts: a three-button chord has priority when completed first; shared pairs wait at least 650 ms.', '#ffcf7d'),
      busy && txt('Loading or saving…'),
      error && txt('Error: ' + error, '#ffa2a2'),
      notice && txt(notice, '#a9efb8'))),
    data && (picker ? panel(h(React.Fragment, null,
      h('h2', { style: { margin: '0 0 10px', fontSize: 20 } },
        picker.type === 'mapping' ? 'Choose shortcut' : picker.type === 'action' ? 'Choose action' : `Choose button ${picker.slot + 1}`),
      choiceGrid(shown, picker, selectChoice,
        picker.type === 'mapping' ? String(selected) : picker.type === 'action' ? binding?.action : slots[picker.slot]),
      !shown.length && txt('No matching choices.'),
      maxPage > 0 && row(button('Previous page', () => setPage(Math.max(0, page - 1)), page <= 0, 'page-prev'),
        txt(`Page ${Math.min(page, maxPage) + 1} / ${maxPage + 1} · ${filtered.length} choices`),
        button('Next page', () => setPage(Math.min(maxPage, page + 1)), page >= maxPage, 'page-next')),
      picker.type === 'action' && pickerOptions.length > PAGE_SIZE &&
        section('Optional search', h(TextField, { value: search, placeholder: 'Filter actions by name',
          onChange: v => { setSearch(String(v?.target?.value ?? v ?? '')); setPage(0); } })),
      button('Back to editor', closePicker, false, 'picker-back')
    )) : panel(h(React.Fragment, null,
      row(button(`Shortcut: ${binding?.name || 'Choose a shortcut'} ▾`, () => openPicker('mapping'),
        busy || !data.bindings.length, 'choose-mapping'),
      button('+ Add', add, busy || !data.installed || data.bindings.length >= 80, 'add'),
      button(confirmRemove ? 'Confirm delete' : 'Delete', remove, busy || !binding, 'delete'),
      button(confirmDiscard ? 'Confirm discard' : 'Discard', discard, busy || !dirty, 'discard')),
      confirmRemove && txt('Select Confirm delete again to delete this shortcut.', '#ffcf7d'),
      confirmDiscard && txt('Select Confirm discard again to reload saved settings.', '#ffcf7d'),
      binding ? h(React.Fragment, null,
        section('Shortcut name', h(TextField, { value: binding.name || '', disabled: busy,
          onChange: v => apply({ name: String(v?.target?.value ?? v ?? '').slice(0, 70) }) }),
          { maxWidth: 650 }),
        section('Action', row(button(`${action?.label || 'Select action'} ▾`, () => openPicker('action'), busy, 'action-picker'))),
        section('Button combination · select two or three', row(...slots.map((key, index) =>
          button(`Button ${index + 1}: ${key ? buttonLabel(key, which) : 'None'} ▾`,
            () => openPicker('button', index), busy, `slot-${index}`)))),
        row(h('div', { style: { flex: '1 1 250px' } },
          section('Hold time', h(SliderField, { label: `${binding.hold_ms} ms`, min: 100, max: 15000,
            step: 50, value: binding.hold_ms, showValue: true, disabled: busy,
            onChange: v => apply({ hold_ms: Math.max(100, Math.min(15000, Math.round(v))) }) }))),
          h('div', { style: { flex: '1 1 250px' } },
          section('Cooldown', h(SliderField, { label: `${binding.cooldown_ms ?? 0} ms`, min: 0, max: 60000,
            step: 100, value: binding.cooldown_ms ?? 0, showValue: true, disabled: busy,
            onChange: v => apply({ cooldown_ms: Math.max(0, Math.min(60000, Math.round(v))) }) })))),
        h(ToggleField, { label: 'Shortcut enabled', checked: binding.enabled !== false, disabled: busy,
          onChange: value => apply({ enabled: value }) })
      ) : txt('Add a shortcut or select an existing one to start editing.'),
      txt('Changes use the existing synchronized Manager configuration; no separate plugin settings.')))),
  );
}
// Read-only view of the exact saved, enabled mappings used for PDF export.
// No extra configuration file or controller-detection daemon is needed.
function MappingGlyph({ kind, token, glyphs }) {
  const ops = glyphs?.[kind]?.[token] || [['r',5,9,22,14],['t',String(token)]];
  return h('span', { title: String(token), style: { flex: '0 0 44px', width: 44, height: 43,
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
    border: '1px solid #7394ba', borderRadius: 9, background: '#dce8f8', color: '#123453' } },
    h('svg', { width: 33, height: 33, viewBox: '0 0 32 32', fill: 'none', stroke: 'currentColor',
      strokeWidth: 2.0, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-label': String(token) },
      ...ops.map((op,i) => {
        if (op[0] === 'l') return h('line',{key:i,x1:op[1],y1:op[2],x2:op[3],y2:op[4]});
        if (op[0] === 'r') return h('rect',{key:i,x:op[1],y:op[2],width:op[3],height:op[4],rx:2});
        if (op[0] === 'c') return h('circle',{key:i,cx:op[1],cy:op[2],r:op[3]});
        if (op[0] === 'p') return h('polygon',{key:i,points:op.slice(1).reduce((out,n,j)=>{
          if (j%2===0)out.push(n+','+op[j+2]);return out;
        },[]).join(' ')});
        if (op[0] === 't') return h('text',{key:i,x:16,y:16,stroke:'none',fill:'currentColor',
          fontSize:String(op[1]).length>2?9:12,textAnchor:'middle',dominantBaseline:'central',
          fontFamily:'system-ui,Arial',fontWeight:700},String(op[1]));
        return null;
      })));
}
function MappingReferencePage() {
  const [reference,setReference]=useState(null);
  const [index,setIndex]=useState(0);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  // Steam's gamepad focus does not scroll a plain list of non-interactive
  // mapping cards. Give the scrollable DOM node an actual ref and let the
  // surrounding Focusable handle directional input (also offer A-clickable
  // scroll buttons for Steam clients which don't forward direction events).
  const scrollRef=useRef(null);
  const scroll=distance=>{
    const node=scrollRef.current;
    if(node)node.scrollBy({top:distance,behavior:'smooth'});
  };
  const refresh=async()=>{
    setLoading(true);setError('');
    try{
      const result=await getReference();
      setReference(result);
      setIndex(0); // controllerOrder always has preferred first
    }catch(ex){setError(String(ex?.message||ex));}
    finally{setLoading(false);}
  };
  useEffect(()=>{void refresh();},[]);
  // Changing profile starts at its first mapping instead of leaving the
  // previously viewed profile scrolled halfway down.
  useEffect(()=>{if(scrollRef.current)scrollRef.current.scrollTop=0;},[index,reference]);
  const order=reference?.controllerOrder||CONTROLLERS.map(x=>x.data);
  const selected=order[index]||order[0]||'steam';
  const section=reference?.sections?.[selected];
  const change=direction=>setIndex(value=>(value+direction+order.length)%order.length);
  const lastShoulder=useRef({direction:0,at:0});
  const shoulder=(event)=>{
    const raw=event?.detail?.button ?? event?.button ?? event?.key;
    const key=String(raw);
    // Steam's vgp_onbuttondown uses 4/5 for shoulder buttons; keyboard
    // alternatives are retained for controllers mapped to PageUp/PageDown.
    const left=['4','LB','L1','LeftBumper','GamepadLeftBumper','PageUp'].includes(key);
    const right=['5','RB','R1','RightBumper','GamepadRightBumper','PageDown'].includes(key);
    if(!left&&!right)return;
    const direction=left?-1:1;
    const now=Date.now();
    // React, keyboard and Steam native events can describe the same press.
    if(lastShoulder.current.direction===direction&&now-lastShoulder.current.at<260)return;
    lastShoulder.current={direction,at:now};
    event?.preventDefault?.();
    change(direction);
  };
  useEffect(()=>{
    // Steam delivers gamepad navigation as vgp_onbuttondown CustomEvents,
    // rather than as DOM keydown. Listen only while this route is mounted.
    const onButton=e=>shoulder(e);
    const onKey=e=>shoulder(e);
    document.addEventListener('vgp_onbuttondown',onButton,true);
    window.addEventListener('keydown',onKey,true);
    return()=>{
      document.removeEventListener('vgp_onbuttondown',onButton,true);
      window.removeEventListener('keydown',onKey,true);
    };
  },[]);
  const onDirection=e=>{
    const key=String(e?.detail?.button ?? e?.button ?? '');
    const up=String(UI.GamepadButton?.DIR_UP??'9');
    const down=String(UI.GamepadButton?.DIR_DOWN??'10');
    if([down,'10','DIR_DOWN','DOWN','ArrowDown'].includes(key))scroll(95);
    else if([up,'9','DIR_UP','UP','ArrowUp'].includes(key))scroll(-95);
  };
  const cards=(section?.entries||[]).map((entry,i)=>h('div',{
    key:'mapping-'+i,style:{display:'flex',alignItems:'center',gap:14,flexWrap:'wrap',
      padding:14,borderRadius:12,border:'1px solid rgba(255,255,255,.14)',
      background:'rgba(23,34,49,.9)'}},
    h('div',{style:{display:'flex',gap:6,alignItems:'center',flexWrap:'wrap'}},
      ...(entry.tokens||[]).flatMap((token,j)=>[
        ...(j?[h('span',{key:'plus-'+j,style:{color:'#b0c7dd'}},'+')]:[]),
        h(MappingGlyph,{key:'glyph-'+j,kind:selected,token,glyphs:reference?.glyphs})
      ])),
    h('div',{style:{flex:'1 1 170px',minWidth:0}},
      h('div',{style:{fontWeight:650,fontSize:16,overflowWrap:'anywhere'}},entry.action),
      txt(entry.hold||''))));
  const controls=reference ? panel(h(React.Fragment,null,
    row(button('◀ L1 / LB · Previous',()=>change(-1),false,'previous-controller'),
        h('strong',{style:{fontSize:19,flex:'1 1 160px',textAlign:'center'}},
          (CONTROLLERS.find(c=>c.data===selected)?.label||selected)+
          (selected===reference.preferredController?' ★':'')),
        button('Next · R1 / RB ▶',()=>change(1),false,'next-controller')),
    txt('Saved and enabled shortcuts · '+cards.length+' mappings'))) : null;
  return h(Focusable || 'div',{'flow-children':'column',onGamepadDirection:onDirection,
    onGamepadButtonDown:shoulder,style:{
      width:'100%',height:'calc(100vh - 84px)',maxHeight:'calc(100vh - 84px)',
      minHeight:0,boxSizing:'border-box',overflow:'hidden',display:'flex',
      flexDirection:'column',padding:'68px 24px 0',color:'#f2f6fc'}},
    h('div',{style:{flex:'0 0 auto'}},
      h('h1',{style:{margin:'0 0 8px',fontSize:25}},'View Mappings'),
      row(button('Back',()=>UI.Navigation?.NavigateBack?.(),false,'back'),
          button('Refresh',refresh,loading,'refresh'),
          button('▲ Scroll up',()=>scroll(-300),false,'scroll-up'),
          button('▼ Scroll down',()=>scroll(300),false,'scroll-down')),
      loading&&txt('Loading saved mappings…'),error&&txt('Error: '+error,'#ffa2a2'),
      controls),
    h('div',{ref:scrollRef,role:'region','aria-label':'Controller mappings',
      style:{flex:'1 1 auto',minHeight:0,overflowY:'auto',overflowX:'hidden',
        overscrollBehavior:'contain',WebkitOverflowScrolling:'touch',
        scrollPaddingTop:8,scrollPaddingBottom:56,
        padding:'8px 4px 64px'}},
      reference&&(cards.length ? h('div',{style:{display:'grid',gap:9}},...cards)
        :panel(txt('No enabled mappings for this controller.')))));
}

function PluginIcon() {
  return h('svg', { viewBox: '0 0 24 24', width: 22, height: 22, fill: 'none', stroke: 'currentColor', strokeWidth: 1.9 },
    h('rect', { x: 3, y: 7, width: 18, height: 12, rx: 5 }),
    h('path', { d: 'M8 10v6M5 13h6M15 12h2M18 15h1' }));
}
function PluginHome() {
  useEffect(() => {
    if (autoOpenDestination) {
      const target=autoOpenDestination;
      autoOpenDestination=null;
      UI.Navigation.Navigate(target);
    }
  }, []);
  return h(Focusable || 'div', { 'flow-children': 'column',
    style: { padding: '28px 24px 96px', color: '#f2f6fc' } },
    h('h1', null, 'Bazzite Shortcuts Manager'),
    txt('View saved shortcuts or open the mapping editor.'),
    button('Open Mapping Editor', () => UI.Navigation.Navigate(ROUTE), false, 'reopen-editor'),
    button('View Mappings', () => UI.Navigation.Navigate(REFERENCE_ROUTE), false, 'view-reference'),
    button('Back', () => UI.Navigation.NavigateBack?.(), false, 'leave-plugin'));
}
function QuickPanel() {
  const launch=(route)=>{
    if(route===ROUTE && !draft?.dirty){lastController=null;editorCache=null;}
    autoOpenDestination=route;
    UI.Navigation.Navigate(HOME_ROUTE);
    UI.Navigation.CloseSideMenus?.();
  };
  return h(PanelSection, { title: 'Controller Shortcuts' },
    h(PanelSectionRow, null, button('Open Mapping Editor', () => launch(ROUTE))),
    h(PanelSectionRow, null, button('View Mappings', () => launch(REFERENCE_ROUTE))));
}
export default function defineBSMPlugin() {
  if (!api.routerHook?.addRoute || !UI.Navigation?.Navigate)
    throw new Error('Decky full-screen route API is unavailable');
  // Register the more-specific picker route before the editor route.
  api.routerHook.addRoute(PICKER_ROUTE, EditorPage);
  api.routerHook.addRoute(ROUTE, EditorPage);
  api.routerHook.addRoute(HOME_ROUTE, PluginHome);
  api.routerHook.addRoute(REFERENCE_ROUTE, MappingReferencePage);
  return { name: 'Bazzite Shortcuts Manager',
    titleView: h('div', { style: { padding: 8, fontWeight: 'bold' } }, 'Controller shortcuts'),
    icon: h(PluginIcon), content: h(QuickPanel),
    onDismount() {
      api.routerHook.removeRoute(PICKER_ROUTE);
      api.routerHook.removeRoute(ROUTE);
      api.routerHook.removeRoute(HOME_ROUTE);
      api.routerHook.removeRoute(REFERENCE_ROUTE);
      editorCache = null; activePicker = null; draft = null; autoOpenDestination = null;
    },
  };
}
