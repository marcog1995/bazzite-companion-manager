#!/usr/bin/env python3
"""KDE display profiles: terminal configuration and activation via display-ssh.
Editing and previews never alter connected displays.
"""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

CONF = Path.home() / '.config/bazzite-shortcuts-manager/displays.json'
KSCREEN = Path.home() / '.local/share/bazzite-shortcuts-manager/bin/display-ssh'
OUTPUT = re.compile(r'^[A-Za-z0-9_-]+$')
PROFILE = re.compile(r'^[a-z][a-z0-9_-]{0,40}$')
POSITION = re.compile(r'^-?\d+,-?\d+$')
MODE = re.compile(r'^(?:\d+|\d{3,5}x\d{3,5}@\d+(?:\.\d+)?)$')
ORIENTATIONS = ('normal', 'left', 'right', 'inverted')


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
    for profile in clean.get('profiles',{}).values():
        for settings in profile.get('outputs',{}).values():
            if settings.get('enabled') and settings.get('mode'):
                settings['mode']=canonical_mode(settings['mode'])
    validate(clean)
    return clean


def validate(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get('profiles'), dict):
        raise ValueError('The file must contain profiles')
    if len(doc['profiles']) > 10: raise ValueError('Maximum 10 display profiles')
    for name, profile in doc['profiles'].items():
        if not PROFILE.fullmatch(name): raise ValueError(f'Invalid profile name: {name!r}')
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
    return doc


def load():
    if not CONF.exists():
        raise RuntimeError('Profiles are not installed. Install the core Toolkit.')
    return validate(json.loads(CONF.read_text(encoding='utf-8')))


def save(doc):
    doc=canonical_document(doc)
    registry=Path.home()/'.local/share/bazzite-shortcuts-manager/bin/bsm_action_registry.py'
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


def outputs_from_status(text):
    clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    return re.findall(r'^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b', clean, re.M)


def command(profile, resolved_modes=None):
    """Use mode IDs resolved for the currently connected KDE outputs, if provided.

    Do not overwrite persistent, human-readable profile modes with local IDs.
    """
    resolved_modes = resolved_modes or {}
    argv=[str(KSCREEN)]
    for output, settings in profile['outputs'].items():
        if not settings['enabled']:
            argv.append(f'output.{output}.disable'); continue
        argv.append(f'output.{output}.enable')
        for attr in ('mode','scale','orientation','position'):
            if attr in settings and str(settings[attr]):
                argv.append(f'output.{output}.{attr}.{resolved_modes.get(output, canonical_mode(settings[attr])) if attr == "mode" else settings[attr]}')
        if settings.get('primary'): argv.append(f'output.{output}.primary')
        if 'hdr' in settings: argv.append(f'output.{output}.hdr.'+('enable' if settings['hdr'] else 'disable'))
    return argv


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


def editor(doc):
    print('\n=== KDE DISPLAY PROFILE EDITOR ===')
    r=status()
    detected=outputs_from_status(r.stdout) if r.returncode==0 else []
    if r.returncode==0:
        print('Detected displays:', ', '.join(detected) or 'none')
    else:
        print('KDE Plasma is not active. Profiles can be edited offline; for available display modes, enter Plasma.')
    print('To check supported resolutions and refresh rates: ~/.local/share/bazzite-shortcuts-manager/bin/display-profiles status')
    while True:
        opts=['List profiles','Create profile (blank or clone)','Edit profile','Delete profile','Show command examples','Exit']
        n=choice('\nAction:', opts)
        if n==5:return
        if n==0:
            if not doc['profiles']: print('No profiles yet. Choose Create profile to get started.')
            for name,p in doc['profiles'].items(): print(f'  {name}: {p.get("description","")}')
        elif n==4:
            print('Example: ~/.local/share/bazzite-shortcuts-manager/bin/display-profiles living-room')
            print('Preview without applying: ~/.local/share/bazzite-shortcuts-manager/bin/display-profiles preview living-room')
            print('Configure without applying: ~/.local/share/bazzite-shortcuts-manager/bin/display-profiles configure')
        elif n==3:
            if not doc['profiles']:print('No profiles to delete');continue
            name=list(doc['profiles'])[choice('Profile to delete',list(doc['profiles']))]
            if yesno(f'Delete {name}?'):
                tmp=copy.deepcopy(doc);del tmp['profiles'][name];save(tmp);doc=tmp
        else:
            existing=list(doc['profiles'])
            if n==2 and not existing:
                print('No profiles yet. Create one first.');continue
            if n==2:
                name=existing[choice('Edit which profile?',existing)]
                profile=copy.deepcopy(doc['profiles'][name])
            else:
                name=prompt('Profile name (e.g. living-room, tv, work)',required=True).lower().replace(' ','-')
                if name in existing or not PROFILE.fullmatch(name):print('Invalid or duplicate name');continue
                templates=['Start with a blank profile']+[f'Clone {x}' for x in existing]
                idx=choice('Choose a starting point:',templates)
                profile=copy.deepcopy(doc['profiles'][existing[idx-1]]) if idx else {'description':'','outputs':{}}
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
            tmp=copy.deepcopy(doc);tmp['profiles'][name]=profile
            try:validate(tmp)
            except ValueError as e:print('Configuration not saved:',e);continue
            print('Command preview:',shlex.join(command(profile)))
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
        print('''USAGE: ~/.local/share/bazzite-shortcuts-manager/bin/display-profiles status | list | configure | show NAME | preview NAME | NAME
  status               current display settings (requires Plasma)
  list                 list saved profiles
  configure            interactive editor; does not apply settings
  show NAME            profile details
  preview NAME         preview command without changing display settings
  NAME                 apply profile in KDE Plasma
  hdr OUTPUT enable|disable       set HDR on a connected output

Configuration file can also be edited manually: ~/.config/bazzite-shortcuts-manager/displays.json
A new installation starts with no profiles. Create one in configure or the GUI.
''');return 0
    if args and args[0]=='hdr':
        if len(args)!=3: raise ValueError('Usage: display-profiles hdr OUTPUT enable|disable')
        return hdr_action(args[1],args[2])
    doc=load()
    if not args or args[0]=='configure':
        if not sys.stdin.isatty():raise RuntimeError('Interactive editor requires Konsole or an SSH TTY')
        editor(doc);return 0
    op=args[0]
    if op=='list':
        if not doc['profiles']: print('No display profiles defined. Run display-profiles configure.')
        for name,p in doc['profiles'].items(): print(f'{name:18} {p.get("description","")}')
        return 0
    if op=='status':
        result=status();sys.stdout.write(result.stdout);sys.stderr.write(result.stderr);return result.returncode
    if op in ('preview','show'):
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
    if op=='preview':print('DRY RUN, NO COMMAND WAS EXECUTED:\n'+shlex.join(argv));return 0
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
    argv=command(p,resolved_modes)
    print('Applying:',name,flush=True)
    return subprocess.call(argv)


if __name__=='__main__':
    try:sys.exit(main(sys.argv[1:]))
    except (ValueError,RuntimeError,FileNotFoundError,json.JSONDecodeError,KeyboardInterrupt) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
