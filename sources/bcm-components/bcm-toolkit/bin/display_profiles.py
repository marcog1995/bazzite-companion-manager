#!/usr/bin/env python3
"""KDE display profiles: terminal configuration and activation via display-ssh.
Editing and previews never alter connected displays.
"""
from __future__ import annotations
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

CONF = Path.home() / '.config/bazzite-companion-manager/displays.json'
KSCREEN = Path.home() / '.local/share/bazzite-companion-manager/bin/display-ssh'
OUTPUT = re.compile(r'^[A-Za-z0-9_-]+$')
PROFILE = re.compile(r'^[A-Za-z](?:[A-Za-z0-9 _-]{0,39}[A-Za-z0-9_-])?$')
POSITION = re.compile(r'^-?\d+,-?\d+$')
MODE = re.compile(r'^(?:\d+|\d{3,5}x\d{3,5}@\d+(?:\.\d+)?)$')
ORIENTATIONS = ('normal', 'left', 'right', 'inverted')


def _load_sibling_module(name, candidates):
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            spec = importlib.util.spec_from_file_location(name, str(path))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    return None


def _display_audio():
    here = Path(__file__).resolve().parent
    return _load_sibling_module('bcm_display_audio', [
        here / 'display_audio.py',
        Path.home() / '.local/share/bazzite-companion-manager/bin/display_audio.py',
        Path.home() / '.local/share/bazzite-companion-manager/backend/BCM-Components/BCM-Toolkit/bin/display_audio.py',
    ])


def _display_discovery():
    here = Path(__file__).resolve().parent
    return _load_sibling_module('bcm_display_discovery', [
        here / 'display_discovery.py',
        Path.home() / '.local/share/bazzite-companion-manager/backend/display_discovery.py',
        here.parents[2] / 'display_discovery.py',
    ])


def canonical_mode(mode):
    """Keep portable resolution@Hz values; never save temporary KScreen IDs."""
    value=str(mode)
    if re.fullmatch(r'\d+',value):
        raise ValueError('Legacy numeric display mode ID '+value+
                         ' is not portable. Open Displays and select the resolution and refresh rate again.')
    match=re.fullmatch(r'(\d{3,5}x\d{3,5})@(\d+(?:\.\d+)?)',value)
    if not match:raise ValueError('Invalid display mode: '+value)
    hz=f'{float(match.group(2)):.3f}'.rstrip('0').rstrip('.')
    return match.group(1)+'@'+hz


def canonical_document(doc):
    clean=copy.deepcopy(doc)
    audio_mod=_display_audio()
    for profile in clean.get('profiles',{}).values():
        for settings in profile.get('outputs',{}).values():
            if settings.get('enabled') and settings.get('mode'):
                settings['mode']=canonical_mode(settings['mode'])
        if 'audio' in profile:
            if profile['audio'] is None:
                profile.pop('audio', None)
            elif audio_mod is not None:
                profile['audio']=audio_mod.validate_audio_config(profile['audio'])
    validate(clean)
    return clean


def validate(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get('profiles'), dict):
        raise ValueError('The file must contain profiles')
    if len(doc['profiles']) > 10: raise ValueError('Maximum 10 display profiles')
    audio_mod=_display_audio()
    names = set()
    for name, profile in doc['profiles'].items():
        if not PROFILE.fullmatch(name): raise ValueError(f'Invalid profile name: {name!r}')
        if name.casefold() in names: raise ValueError(f'Duplicate profile name: {name!r}')
        names.add(name.casefold())
        outs = profile.get('outputs') if isinstance(profile, dict) else None
        if not isinstance(outs, dict) or not outs: raise ValueError(f'{name}: no outputs configured')
        active = [x for x, settings in outs.items() if isinstance(settings, dict) and settings.get('enabled') is True]
        if not active: raise ValueError(f'{name}: at least one display must be enabled')
        primaries = 0
        for output, opt in outs.items():
            if not OUTPUT.fullmatch(output) or not isinstance(opt, dict) or not isinstance(opt.get('enabled'), bool):
                raise ValueError(f'{name}: invalid output: {output}')
            if opt.get('primary'):
                if not opt['enabled']: raise ValueError(f'{name}: primary display is disabled')
                primaries += 1
            if not opt['enabled']: continue
            if 'orientation' in opt and opt['orientation'] not in ORIENTATIONS: raise ValueError('Invalid orientation')
            if 'position' in opt and not POSITION.fullmatch(str(opt['position'])): raise ValueError('Position must be X,Y')
            if 'mode' in opt and not MODE.fullmatch(str(opt['mode'])): raise ValueError('Mode must be 1920x1080@60')
            if 'scale' in opt and not isinstance(opt['scale'], (int,float)): raise ValueError('Scale must be a number')
            if 'scale' in opt and (not .5 <= float(opt['scale']) <= 4): raise ValueError('Scale must be between 0.5 and 4')
            if 'hdr' in opt and not isinstance(opt['hdr'], bool): raise ValueError('HDR must be true/false')
        if primaries > 1: raise ValueError(f'{name}: more than one primary display')
        if 'audio' in profile and profile['audio'] is not None and audio_mod is not None:
            audio_mod.validate_audio_config(profile['audio'])
    return doc


def load():
    if not CONF.exists():
        raise RuntimeError('Profiles are not installed. Install the core Toolkit.')
    return validate(json.loads(CONF.read_text(encoding='utf-8')))


def load_or_init():
    if not CONF.exists():
        return {'version': 1, 'profiles': {}}
    return load()


def save(doc):
    doc=canonical_document(doc)
    registry=Path.home()/'.local/share/bazzite-companion-manager/bin/bcm_action_registry.py'
    action_aliases=None
    if registry.is_file():
        import importlib.util
        spec=importlib.util.spec_from_file_location('bazzite_ssh_aliases',str(registry))
        action_aliases=importlib.util.module_from_spec(spec);spec.loader.exec_module(action_aliases)
        action_aliases.validate_aliases(profiles=doc)
    CONF.parent.mkdir(parents=True, exist_ok=True)
    if CONF.exists():
        stamp=time.strftime('%Y%m%d-%H%M%S')
        backup=CONF.with_name(CONF.name+'.bak-'+stamp+'-'+str(os.getpid()))
        backup.write_bytes(CONF.read_bytes())
        os.chmod(backup, 0o600)
        try:
            old_backups=sorted(CONF.parent.glob(CONF.name+'.bak-*'),key=lambda p:p.stat().st_mtime,reverse=True)
            for stale in old_backups[5:]:
                if stale.is_file() and not stale.is_symlink():stale.unlink(missing_ok=True)
        except OSError:
            pass
        print(f'Backup: {backup}')
    fd, tmp=tempfile.mkstemp(prefix='.displays-', suffix='.json', dir=CONF.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(doc,f,indent=2,ensure_ascii=False)
            f.write('\n')
        os.chmod(tmp,0o600)
        os.replace(tmp,CONF)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(f'Saved: {CONF}. No display settings were applied.')
    if action_aliases is not None:
        print(action_aliases.sync_aliases(profiles=doc)['message'])


def status():
    return subprocess.run([str(KSCREEN),'-o'], capture_output=True, text=True, timeout=15)


def apply_verified_profile(profile):
    backend = KSCREEN.parent.parent / 'backend'
    if not (backend / 'remote_layout.py').is_file():
        return False
    sys.path.insert(0,str(backend))
    try:
        import component_state
        import release_manager
        import remote_desktop
        import remote_layout
    finally:
        sys.path.pop(0)
    if remote_desktop.session_kind() != 'wayland':
        return False
    with release_manager.installation_lock():
        if not component_state.enabled('display-hdr') or (
                os.environ.get('SSH_CONNECTION') and not component_state.enabled('ssh-commands')):
            raise ValueError('This BCM operation is disabled in Manager Settings.')
        layout = remote_layout.Layout(None,remote_desktop.session_kind)
        changed = layout.apply_profile(profile,output_positions,remote_desktop.require_capture_idle)
        if changed:
            refreshed = _refresh_display_brightness(profile)
            if refreshed:
                print('Brightness synced: '+', '.join(refreshed)+'.',flush=True)
        audio_mod = _display_audio()
        if audio_mod is not None:
            print(audio_mod.apply_profile_audio(profile)['message'],flush=True)
    return True


def outputs_from_status(text):
    clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    return re.findall(r'^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b', clean, re.M)


def output_positions(profile, live_positions=None):
    """Translate the whole active layout only if KWin would reject its origin."""
    outputs = profile['outputs']
    live_positions = live_positions or {}
    explicit = {name: tuple(map(int, opt['position'].split(',')))
                for name, opt in outputs.items() if opt['enabled'] and opt.get('position')}
    positions = {name: pos for name, pos in live_positions.items() if outputs.get(name, {}).get('enabled', True)}
    positions.update(explicit)
    dx = -min(0, *(pos[0] for pos in positions.values())) if positions else 0
    dy = -min(0, *(pos[1] for pos in positions.values())) if positions else 0
    if not (dx or dy):
        return explicit
    return {name: (x + dx, y + dy) for name, (x, y) in positions.items()}


def command(profile, resolved_modes=None, live_positions=None):
    """Use mode IDs resolved for the currently connected KDE outputs, if provided.

    Emit enabled outputs before disabled outputs so KWin/KScreen activates target
    displays cleanly. Do not overwrite persistent, human-readable profile modes
    with local IDs.
    """
    resolved_modes = resolved_modes or {}
    argv=[str(KSCREEN)]
    positions = output_positions(profile, live_positions)
    ordered = sorted(
        profile['outputs'].items(),
        key=lambda item: (0 if item[1].get('enabled') else 1, 0 if item[1].get('primary') else 1),
    )
    for output, settings in ordered:
        if not settings['enabled']:
            argv.append(f'output.{output}.disable'); continue
        argv.append(f'output.{output}.enable')
        for attr in ('mode','scale','orientation'):
            if attr in settings and str(settings[attr]):
                argv.append(f'output.{output}.{attr}.{resolved_modes.get(output, canonical_mode(settings[attr])) if attr == "mode" else settings[attr]}')
        if output in positions:
            x, y = positions[output]
            argv.append(f'output.{output}.position.{x},{y}')
        if settings.get('primary'): argv.append(f'output.{output}.primary')
        if 'hdr' in settings: argv.append(f'output.{output}.hdr.'+('enable' if settings['hdr'] else 'disable'))
    for output, (x, y) in positions.items():
        if output not in profile['outputs']:
            argv.append(f'output.{output}.position.{x},{y}')
    return argv


def _parse_output_brightness(kscreen_text: str) -> dict[str, dict]:
    """Parse KScreen brightness, dimming, and HDR flags per output name."""
    clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', kscreen_text or '')
    info = {}
    for segment in re.split(r'(?=^\s*Output:\s*\d+\s+)', clean, flags=re.M):
        mat = re.search(r'^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b', segment, re.M)
        if not mat:
            continue
        out_name = mat.group(1)
        b_match = re.search(
            r'^\s*Brightness control:\s*supported,\s*set to\s+(\d+)%(?:\s+and dimming to\s+(\d+)%)?',
            segment, re.M | re.I
        )
        hdr_enabled = bool(re.search(r'^\s*HDR:\s*enabled\b', segment, re.M | re.I))
        if b_match:
            pct = max(0, min(100, int(b_match.group(1))))
            dim = int(b_match.group(2)) if b_match.group(2) is not None else 100
            info[out_name] = {'supported': True, 'brightness': pct, 'dimming': dim, 'hdr_enabled': hdr_enabled}
        else:
            info[out_name] = {'supported': False, 'brightness': None, 'dimming': None, 'hdr_enabled': hdr_enabled}
    return info


def _run_kscreen_best_effort(args: list[str], timeout: float = 8.0) -> bool:
    try:
        proc = subprocess.run([str(KSCREEN), *args], capture_output=True, text=True, timeout=timeout)
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _refresh_display_brightness(profile: dict) -> list[str]:
    """Clear stale KDE idle dimming and re-sync software/backlight brightness.

    On KDE Plasma 6 Wayland, re-enabling a display after switching profiles can
    leave KWin's dimming multiplier (e.g. 30% idle dim) or software brightness
    shader out of sync while the Plasma brightness slider still reports 100%.
    Resetting dimming to 100% and nudging brightness by 1% and back restores
    the exact user-configured brightness cleanly.
    """
    enabled_outputs = [out for out, cfg in profile.get('outputs', {}).items() if cfg.get('enabled')]
    if not enabled_outputs:
        return []
    time.sleep(0.25)
    try:
        after = status()
    except (OSError, subprocess.TimeoutExpired):
        return []
    if after.returncode != 0:
        return []
    binfo = _parse_output_brightness(after.stdout)
    refreshed = []
    nudge_args = []
    restore_args = []
    dim_only_args = []
    for out in enabled_outputs:
        entry = binfo.get(out)
        if not entry or not entry.get('supported'):
            continue
        pct = entry.get('brightness')
        dim = entry.get('dimming')
        hdr_on = entry.get('hdr_enabled', False)
        if not hdr_on and isinstance(pct, int):
            nudge = pct - 1 if pct >= 2 else min(100, pct + 1)
            nudge_args.extend([f'output.{out}.dimming.100', f'output.{out}.brightness.{nudge}'])
            restore_args.extend([f'output.{out}.dimming.100', f'output.{out}.brightness.{pct}'])
            dim_note = f', dimming {dim}% -> 100%' if isinstance(dim, int) and dim < 100 else ''
            refreshed.append(f'{out} ({pct}%{dim_note})')
        else:
            dim_only_args.append(f'output.{out}.dimming.100')
            if isinstance(dim, int) and dim < 100:
                refreshed.append(f'{out} (dimming {dim}% -> 100%)')
    if nudge_args and restore_args:
        if not _run_kscreen_best_effort(nudge_args):
            # Older libkscreen without dimming opcode: retry brightness-only nudge.
            fallback_nudge = [a for a in nudge_args if '.dimming.' not in a]
            fallback_restore = [a for a in restore_args if '.dimming.' not in a]
            if fallback_nudge and _run_kscreen_best_effort(fallback_nudge):
                time.sleep(0.08)
                _run_kscreen_best_effort(fallback_restore)
            else:
                return []
        else:
            time.sleep(0.08)
            _run_kscreen_best_effort(restore_args)
    if dim_only_args:
        _run_kscreen_best_effort(dim_only_args)
    return refreshed


def mode_from_live_output(content, selected, output_name):
    """Find a selected mode in KScreen output, comparing numeric Hz rather than text.

    Saved 1920x1080@144 correctly matches reported 1920x1080@144.00*!
    and resolves to the current display's own mode ID.
    """
    block = re.search(r'^\s*Modes:\s*(.*?)(?=^\s*(?:Geometry|Scale|Rotation|Orientation|Overscan|HDR|VRR|Vrr|RgbRange|EDR|RGB|Output):|\Z)',
                      content, re.M|re.S)
    if not block:
        raise RuntimeError(f'Display {output_name}: KDE did not return available display modes. No changes applied.')
    entries=[]
    for m in re.finditer(r'(?<![A-Za-z0-9_])(\d+)\s*:\s*(\d{3,5}x\d{3,5})@(\d+(?:\.\d+)?)([*!]*)',block.group(1)):
        mode_id,resolution,refresh,flags=m.groups()
        entries.append((mode_id,resolution,float(refresh),flags))
    if not entries:
        raise RuntimeError(f'Display {output_name}: could not read the current monitor modes. No changes applied.')
    if str(selected).isdigit():
        raise RuntimeError('Legacy display mode ID '+str(selected)+' must be reselected in the profile editor.')
    else:
        want=re.fullmatch(r'(\d{3,5}x\d{3,5})@(\d+(?:\.\d+)?)',str(selected))
        if want:
            resolution,refresh=want.group(1),float(want.group(2))
            candidates=[e for e in entries if e[1]==resolution and abs(e[2]-refresh)<=0.05]
            if candidates:
                best=min(candidates,key=lambda e:(abs(e[2]-refresh),0 if '*' in e[3] else 1))
                return best[0]
    raise RuntimeError(f'Display {output_name}: saved mode {selected} does not match this display. No changes applied.')


def prompt(label, default=None, required=False):
    suffix=f' [{default}]' if default is not None else ''
    while True:
        value=input(label+suffix+': ').strip()
        if value: return value
        if default is not None: return str(default)
        if not required: return ''
        print('This field is required')


def choice(label, options, default=None):
    print(label)
    for n, name in enumerate(options,1):print(f'  {n}. {name}')
    while True:
        s=prompt('Select number', default)
        if s.isdigit() and 1 <= int(s) <= len(options):return int(s)-1
        print('Invalid selection')


def yesno(msg, default=False):
    s=prompt(msg+' (y/n)','y' if default else 'n').lower()
    return s in ('y','yes','s','si')  # Accept former CLI confirmation inputs


def edit_output(orig, name):
    prev=orig or {'enabled':True}
    print('\nDisplay output', name)
    enabled=yesno('Enable display?',prev.get('enabled',True))
    if not enabled:return {'enabled':False}
    r={'enabled':True}
    mode=prompt('Mode, e.g. 1920x1080@60 (empty = automatic)',prev.get('mode',''))
    if mode:r['mode']=mode
    scale=prompt('Scale (0.5 to 4)',prev.get('scale',1))
    r['scale']=float(scale)
    orientation=prompt('Orientation (normal/left/right/inverted)',prev.get('orientation','normal')).lower()
    r['orientation']=orientation
    pos=prompt('Position X,Y',prev.get('position','0,0'))
    r['position']=pos
    r['hdr']=yesno('Enable HDR? (only if supported)',prev.get('hdr',False))
    r['primary']=yesno('Primary display?',prev.get('primary',False))
    return r


def _edit_audio_interactive(profile):
    audio_mod = _display_audio()
    if audio_mod is None:
        return profile.get('audio')
    current_cfg = profile.get('audio') or {'mode': 'auto', 'move_streams': True}
    modes = [
        ('auto', 'Automatic (captured output, fallback to display HDMI/DP audio)'),
        ('display', 'Follow enabled display audio (HDMI/DP)'),
        ('device', 'Selected audio device only'),
        ('keep', 'Keep current audio (do not switch)'),
    ]
    cur_idx = next((i for i, (m, _) in enumerate(modes) if m == current_cfg.get('mode', 'auto')), 0)
    print('\nAudio rule for this display profile:')
    idx = choice('Choose audio behavior:', [label for _, label in modes], default=cur_idx + 1)
    mode = modes[idx][0]
    if mode == 'keep':
        return {'mode': 'keep', 'move_streams': True}
    move_streams = yesno('Move currently playing audio streams to the new output?', current_cfg.get('move_streams', True))
    if mode == 'display':
        return {'mode': 'display', 'move_streams': move_streams}
    inv = audio_mod.inventory()
    live_outputs = inv.get('outputs', []) if inv.get('available') else []
    saved_target = current_cfg.get('target')
    choices = []
    choice_targets = []
    if inv.get('current'):
        choices.append(f'Capture current active output ({inv["current"]["label"]})')
        choice_targets.append(inv['current']['target'])
    if saved_target:
        choices.append(f'Keep saved output ({saved_target.get("label") or saved_target.get("sink_name", "saved")})')
        choice_targets.append(saved_target)
    for item in live_outputs:
        tag = '' if item['available'] else ' (currently offline)'
        choices.append(f'Select: {item["label"]}{tag}')
        choice_targets.append(item['target'])
    if mode == 'auto':
        choices.append('No fixed device (auto-detect enabled display HDMI/DP audio)')
        choice_targets.append(None)
    if not choices:
        return {'mode': mode, 'move_streams': move_streams}
    picked = choice('Select target audio output:', choices, default=1)
    target = choice_targets[picked]
    out_cfg = {'mode': mode, 'move_streams': move_streams}
    if target:
        out_cfg['target'] = target
    return out_cfg


def _discover_live_displays():
    discovery = _display_discovery()
    if discovery is not None:
        res = discovery.discover()
        if res.get('available') and res.get('displays'):
            return res['displays']
        if KSCREEN.is_file():
            for flag, parser in (('-j', discovery.parse_kscreen_json), ('-o', discovery.parse_kscreen_output)):
                proc = subprocess.run([str(KSCREEN), flag], capture_output=True, text=True, timeout=12)
                if proc.returncode == 0:
                    try:
                        parsed = [d for d in parser(proc.stdout) if d.get('connected')]
                        if parsed:
                            return parsed
                    except ValueError:
                        pass
    raise RuntimeError('Could not detect KDE Plasma displays. Start Desktop Mode or check display-profiles status.')


def _validate_profile_name(name: str) -> str:
    if not PROFILE.fullmatch(name):
        raise ValueError('Start the profile name with a letter. Use letters, digits, spaces, - or _.')
    return name


def _live_outputs_to_profile(displays):
    outs = {}
    for d in displays:
        if d.get('enabled'):
            entry = {
                'enabled': True,
                'scale': float(d.get('scale', 1)),
                'orientation': d.get('orientation', 'normal'),
                'position': d.get('position', '0,0'),
                'hdr': bool(d.get('hdr', False)),
                'primary': bool(d.get('primary', False)),
            }
            if d.get('currentMode'):
                entry['mode'] = d['currentMode']
            outs[d['name']] = entry
        else:
            outs[d['name']] = {'enabled': False}
    return outs


def capture_profile(name, description='Captured from KDE Plasma', audio_mode='auto', move_streams=True, force=False):
    clean_name = _validate_profile_name(name)
    doc = load_or_init()
    if any(saved.casefold() == clean_name.casefold() and saved != clean_name for saved in doc['profiles']):
        raise ValueError('A profile already uses this name with different capitalization.')
    if clean_name not in doc['profiles'] and len(doc['profiles']) >= 10:
        raise ValueError('Maximum 10 display profiles reached. Delete an unused profile first.')
    if clean_name in doc['profiles'] and not force:
        if sys.stdin.isatty():
            if not yesno(f'Profile "{clean_name}" already exists. Overwrite it?', default=False):
                print('Capture cancelled.')
                return 1
        else:
            raise ValueError(f'Profile "{clean_name}" already exists. Pass --force to update it.')
    displays = _discover_live_displays()
    outputs = _live_outputs_to_profile(displays)
    profile = {
        'description': description,
        'outputs': outputs,
    }
    audio_mod = _display_audio()
    if audio_mod is not None:
        if audio_mode == 'keep':
            profile['audio'] = {'mode': 'keep', 'move_streams': bool(move_streams)}
        elif audio_mode == 'display':
            profile['audio'] = {'mode': 'display', 'move_streams': bool(move_streams)}
        else:
            profile['audio'] = audio_mod.capture_current_audio(mode=audio_mode, move_streams=move_streams)
    tmp = copy.deepcopy(doc)
    tmp['profiles'][clean_name] = profile
    save(tmp)
    enabled_names = [k for k, v in outputs.items() if v.get('enabled')]
    print(f'Captured profile "{clean_name}" (enabled displays: {", ".join(enabled_names) or "none"}).')
    if audio_mod is not None:
        print(audio_mod.preview_profile_audio(profile))
    alias = ''.join(part[:1].upper() + part[1:] for part in re.split('[-_ ]+', clean_name) if part)
    print(f'SSH command alias: {alias}')
    return 0


def capture_profile_audio(name, audio_mode='auto', move_streams=True):
    doc = load()
    if name not in doc['profiles']:
        raise ValueError(f'Profile not found: {name}. Use display-profiles list')
    audio_mod = _display_audio()
    if audio_mod is None:
        raise RuntimeError('Audio helper module (display_audio.py) is not installed.')
    tmp = copy.deepcopy(doc)
    if audio_mode in ('keep', 'display'):
        tmp['profiles'][name]['audio'] = {'mode': audio_mode, 'move_streams': bool(move_streams)}
    else:
        tmp['profiles'][name]['audio'] = audio_mod.capture_current_audio(mode=audio_mode, move_streams=move_streams)
    save(tmp)
    print(f'Updated audio for profile "{name}".')
    print(audio_mod.preview_profile_audio(tmp['profiles'][name]))
    return 0


def editor(doc):
    print('\n=== KDE DISPLAY PROFILE EDITOR ===')
    r=status()
    detected=outputs_from_status(r.stdout) if r.returncode==0 else []
    if r.returncode==0:
        print('Detected displays:', ', '.join(detected) or 'none')
    else:
        print('KDE Plasma is not active. Profiles can be edited offline; for available display modes, enter Plasma.')
    print('To check supported resolutions and refresh rates: ~/.local/share/bazzite-companion-manager/bin/display-profiles status')
    while True:
        opts=['List profiles','Capture current layout + audio','Create profile (blank or clone)','Edit profile','Delete profile','Show command examples','Exit']
        n=choice('\nAction:', opts)
        if n==6:return
        if n==0:
            if not doc['profiles']: print('No profiles yet. Choose Capture or Create profile to get started.')
            for name,p in doc['profiles'].items():
                audio_mod=_display_audio()
                anote=(' · '+audio_mod.preview_profile_audio(p)) if audio_mod else ''
                print(f'  {name}: {p.get("description","")}{anote}')
        elif n==1:
            name=prompt('Profile name to capture (e.g. tele, pc, living-room)',required=True)
            desc=prompt('Description','Captured from KDE Plasma')
            try:
                capture_profile(name,description=desc,audio_mode='auto',move_streams=True)
                doc=load_or_init()
            except (ValueError,RuntimeError) as exc:
                print('Capture failed:',exc)
        elif n==5:
            print('Example: ~/.local/share/bazzite-companion-manager/bin/display-profiles apply living-room')
            print('Capture layout + audio: ~/.local/share/bazzite-companion-manager/bin/display-profiles capture tele')
            print('Capture audio only: ~/.local/share/bazzite-companion-manager/bin/display-profiles capture-audio tele')
            print('Preview without applying: ~/.local/share/bazzite-companion-manager/bin/display-profiles preview living-room')
            print('Configure without applying: ~/.local/share/bazzite-companion-manager/bin/display-profiles configure')
        elif n==4:
            if not doc['profiles']:print('No profiles to delete');continue
            name=list(doc['profiles'])[choice('Profile to delete',list(doc['profiles']))]
            if yesno(f'Delete {name}?'):
                tmp=copy.deepcopy(doc);del tmp['profiles'][name];save(tmp);doc=tmp
        else:
            existing=list(doc['profiles'])
            if n==3 and not existing:
                print('No profiles yet. Create one first.');continue
            if n==3:
                name=existing[choice('Edit which profile?',existing)]
                profile=copy.deepcopy(doc['profiles'][name])
            else:
                name=prompt('Profile name (e.g. Living Room)',required=True)
                if any(name.casefold() == saved.casefold() for saved in existing) or not PROFILE.fullmatch(name):print('Invalid or duplicate name');continue
                templates=['Start with a blank profile']+[f'Clone {x}' for x in existing]
                idx=choice('Choose a starting point:',templates)
                profile=copy.deepcopy(doc['profiles'][existing[idx-1]]) if idx else {'description':'','outputs':{},'audio':{'mode':'auto','move_streams':True}}
            profile['description']=prompt('Description',profile.get('description',''))
            candidates=list(dict.fromkeys(list(profile['outputs'])+detected))
            if not candidates:
                first=prompt('Name of first display output (e.g. DP-1)',required=True)
                candidates=[first]
            while True:
                items=[f'Edit output {x}' for x in candidates]+['Add display output','Finish editing outputs']
                i=choice('Display outputs:',items)
                if i==len(candidates)+1:break
                if i==len(candidates):
                    output=prompt('Output name',required=True)
                    if not OUTPUT.fullmatch(output):print('Invalid output name');continue
                    if output not in candidates:candidates.append(output)
                else:output=candidates[i]
                try: profile['outputs'][output]=edit_output(profile['outputs'].get(output),output)
                except ValueError as exc:print('Invalid value:',exc)
            audio_cfg=_edit_audio_interactive(profile)
            if audio_cfg is not None:
                profile['audio']=audio_cfg
            tmp=copy.deepcopy(doc);tmp['profiles'][name]=profile
            try:validate(tmp)
            except ValueError as e:print('Configuration not saved:',e);continue
            print('Command preview:',shlex.join(command(profile)))
            audio_mod=_display_audio()
            if audio_mod:print(audio_mod.preview_profile_audio(profile))
            if yesno('Save this profile?'):
                save(tmp);doc=tmp


def hdr_action(output, operation):
    """Control HDR on a connected KDE display; no baked-in output identifiers."""
    if not OUTPUT.fullmatch(output): raise ValueError('Invalid display output')
    if operation not in ('enable','disable','toggle','status'):
        raise ValueError('HDR action must be enable, disable, toggle or status')
    response = status()
    if response.returncode: raise RuntimeError('KDE display query failed: '+response.stderr[-400:])
    clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', response.stdout)
    blocks = re.split(r'(?=^\s*Output:\s*\d+\s+)',clean,flags=re.M)
    found=[]
    for block in blocks:
        match = re.search(r'^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b',block,re.M)
        if match and match.group(1)==output:
            found.append(block)
    if not found or not re.search(r'^\s*connected\s*$',found[0],re.M) or re.search(r'^\s*disconnected\s*$',found[0],re.M):
        raise RuntimeError('Display is not connected: '+output)
    if operation=='status':
        line = re.search(r'^\s*HDR:\s*(.*)$',found[0],re.M|re.I)
        print(output+' HDR: '+(line.group(1).strip() if line else 'status not reported by KDE'))
        return 0
    # Toggle is resolved from the live monitor status, never sent as an unsupported KScreen opcode.
    if operation=='toggle':
        matched=re.search(r'^\s*HDR:\s*(.*)$',found[0],re.M|re.I)
        if not matched:raise RuntimeError('HDR state not reported for this output')
        current=matched.group(1).lower()
        if 'enabled' in current or current.startswith('on'):operation='disable'
        elif 'disabled' in current or current.startswith('off'):operation='enable'
        else:raise RuntimeError('Cannot determine the current HDR state')
    # Let KScreen validate support; a display listed by KScreen need not support HDR.
    command=[str(KSCREEN),f'output.{output}.hdr.{operation}']
    result=subprocess.run(command,timeout=20)
    if result.returncode:raise RuntimeError('KScreen refused the requested HDR change')
    print('HDR '+operation+' requested for '+output)
    return 0


def main(args):
    # Legacy CLI spellings remain accepted, but the public command set is English.
    aliases={'guida':'help','configura':'configure','profili':'list',
             'stato':'status','mostra':'show','prova':'preview'}
    if args and args[0] in aliases:args=[aliases[args[0]],*args[1:]]
    if len(args)==1 and args[0] in ('help','--help','-h'):
        print('''USAGE: ~/.local/share/bazzite-companion-manager/bin/display-profiles <command>
  status                          current display settings (requires Plasma)
  list                            list saved profiles
  audio-list                      list available PipeWire/PulseAudio outputs
  capture NAME [--force] [--desc TEXT] [--audio auto|device|display|keep] [--no-move-streams]
                                  capture live KDE display layout and current audio output
  capture-audio NAME [--mode auto|device|display|keep] [--no-move-streams]
                                  attach/update current audio output on an existing profile
  configure                       interactive editor; does not apply settings
  show NAME                       profile details (including audio rule)
  preview NAME                    preview display and audio plan without applying changes
  apply NAME                      apply display profile and its configured audio output
  hdr OUTPUT enable|disable       set HDR on a connected output

Configuration file: ~/.config/bazzite-companion-manager/displays.json
''');return 0
    if args and args[0]=='hdr':
        if len(args)!=3: raise ValueError('Usage: display-profiles hdr OUTPUT enable|disable')
        return hdr_action(args[1],args[2])
    if args and args[0] in ('audio-list', 'audio'):
        if len(args)!=1: raise ValueError('Usage: display-profiles audio-list')
        audio_mod=_display_audio()
        if audio_mod is None:raise RuntimeError('Audio helper module (display_audio.py) is not installed.')
        inv=audio_mod.inventory()
        if not inv.get('available'):
            print(inv.get('message','Audio daemon unavailable.'));return 1
        for item in inv.get('outputs',[]):
            flags=[]
            if item.get('active'):flags.append('Active')
            if not item.get('available'):flags.append('unplugged')
            if item['target'].get('display_output'):flags.append('Display: '+item['target']['display_output'])
            suffix=' ['+', '.join(flags)+']' if flags else ''
            print(f'- {item["label"]}{suffix}')
        return 0
    if args and args[0]=='capture':
        ap=argparse.ArgumentParser(prog='display-profiles capture')
        ap.add_argument('name')
        ap.add_argument('--desc','--description',dest='desc',default='Captured from KDE Plasma')
        ap.add_argument('--audio',choices=('auto','device','display','keep'),default='auto')
        ap.add_argument('--no-move-streams',action='store_true')
        ap.add_argument('--force','-f',action='store_true')
        parsed=ap.parse_args(args[1:])
        return capture_profile(parsed.name,description=parsed.desc,audio_mode=parsed.audio,
                               move_streams=not parsed.no_move_streams,force=parsed.force)
    if args and args[0]=='capture-audio':
        ap=argparse.ArgumentParser(prog='display-profiles capture-audio')
        ap.add_argument('name')
        ap.add_argument('--mode',choices=('auto','device','display','keep'),default='auto')
        ap.add_argument('--no-move-streams',action='store_true')
        parsed=ap.parse_args(args[1:])
        return capture_profile_audio(parsed.name,audio_mode=parsed.mode,move_streams=not parsed.no_move_streams)
    if not args or args[0]=='configure':
        if not sys.stdin.isatty():raise RuntimeError('Interactive editor requires Konsole or an SSH TTY')
        editor(load_or_init());return 0
    doc=load()
    op=args[0]
    if op=='list':
        if not doc['profiles']: print('No display profiles defined. Run display-profiles configure.')
        for name,p in doc['profiles'].items():
            audio_cfg=p.get('audio')
            audio_tag=f" [audio: {audio_cfg.get('mode','auto')}]" if isinstance(audio_cfg,dict) else ''
            print(f'{name:18} {p.get("description","")}{audio_tag}')
        return 0
    if op=='status':
        result=status();sys.stdout.write(result.stdout);sys.stderr.write(result.stderr);return result.returncode
    if op in ('apply','preview','show'):
        if len(args)!=2:raise ValueError(f'Usage: display-profiles {op} NAME')
        name=args[1]
    else:
        if len(args)!=1:raise ValueError('Usage: display-profiles NAME')
        name=op
    p=doc['profiles'].get(name)
    if not p:raise ValueError(f'Profile not found: {name}. Use display-profiles list')
    if op!='show':
        for settings in p['outputs'].values():
            if settings.get('enabled') and settings.get('mode'):
                canonical_mode(settings['mode'])
    argv=command(p)
    if op=='show':print(json.dumps(p,ensure_ascii=False,indent=2));return 0
    if op=='preview':
        print('DRY RUN, NO COMMAND WAS EXECUTED:\n'+shlex.join(argv))
        audio_mod=_display_audio()
        if audio_mod is not None:
            print(audio_mod.preview_profile_audio(p))
        return 0
    if apply_verified_profile(p):
        print('Verified display profile:',name,flush=True)
        return 0
    current=status()
    if current.returncode!=0:raise RuntimeError('Cannot query KDE Plasma: '+current.stderr[-500:])
    # Only accept actually connected outputs. Detect names dynamically per host;
    # a profile captured elsewhere may contain valid but absent output names.
    no_ansi=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', current.stdout)
    segments=re.split(r'(?=^\s*Output:\s*\d+\s+)',no_ansi,flags=re.M)
    live={}
    for segment in segments:
        mat=re.search(r'^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b',segment,re.M)
        if mat:live[mat.group(1)]=segment
    missing=[]
    resolved_modes={}
    for output_name,settings in p['outputs'].items():
        content=live.get(output_name,'')
        if not content or not re.search(r'^\s*connected\s*$',content,re.M) or re.search(r'^\s*disconnected\s*$',content,re.M):
            missing.append(output_name);continue
        if settings.get('enabled') and settings.get('mode'):
            resolved_modes[output_name]=mode_from_live_output(content,str(settings['mode']),output_name)
    if missing:raise RuntimeError('Display outputs unavailable/disconnected: '+', '.join(sorted(missing))+'; recapture this layout on the current computer')
    # Validate every output before applying anything; then use live mode IDs.
    # Include active outputs left unchanged by a partial profile when moving
    # the origin. This preserves their position relative to the edited layout.
    positions = {}
    for output, content in live.items():
        pos = re.search(r'Geometry:\s*(-?\d+),(-?\d+)', content)
        if pos and re.search(r'^\s*enabled\s*$', content, re.M):
            positions[output] = tuple(map(int, pos.groups()))
    argv=command(p,resolved_modes,positions)
    print('Applying:',name,flush=True)
    rc=subprocess.call(argv)
    if rc==0:
        refreshed=_refresh_display_brightness(p)
        if refreshed:
            print('Brightness synced: '+', '.join(refreshed)+'.',flush=True)
        audio_mod=_display_audio()
        if audio_mod is not None:
            audio_res=audio_mod.apply_profile_audio(p)
            print(audio_res['message'],flush=True)
    return rc


if __name__=='__main__':
    try:sys.exit(main(sys.argv[1:]))
    except (ValueError,RuntimeError,FileNotFoundError,json.JSONDecodeError,KeyboardInterrupt) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
