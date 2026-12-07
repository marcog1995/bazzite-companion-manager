#!/usr/bin/env python3
"""Read connected KDE Plasma outputs, using native KScreen JSON first.
No changes to display settings. Never invent outputs or modes.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess

MODE_TEXT=re.compile(r"(?:^|\s)(\d+)\s*:\s*(\d{3,5}x\d{3,5}@\d+(?:\.\d+)?)([*!]*)")
OUTPUT=re.compile(r"^\s*Output:\s*\d+\s+([A-Za-z0-9_-]+)\b",re.M)

@contextmanager
def display_operation_lock():
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    with (runtime/'bsm-display.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Another display change is in progress. Try again shortly.') from error
        yield lock.fileno()


def _make_modes(raw_modes, current_id=None):
    """Expose stable resolution@refresh values, never KScreen's local mode IDs.

    Numeric IDs can be renumbered when monitors reconnect or Plasma updates.
    The apply command resolves the saved resolution/Hz against the live monitor.
    """
    entries=[]
    for item in raw_modes:
        try:
            size=str(item['resolution'])
            rate=float(item['rate'])
            identifier=str(item['id'])
            if not re.fullmatch(r'\d{3,5}x\d{3,5}',size) or not 1<=rate<=1000:
                continue
        except (KeyError,TypeError,ValueError):
            continue
        # Millihertz precision is enough for EDID 59.94 / 119.88 variants.
        hz=f'{rate:.3f}'.rstrip('0').rstrip('.')
        value=f'{size}@{hz}'
        current=(str(current_id)==identifier if current_id is not None else bool(item.get('current')))
        entries.append({'value':value,'label':f'{size} · {hz} Hz',
                        'resolution':size,'refresh':hz,'current':current,
                        'preferred':bool(item.get('preferred'))})
    result=[]
    seen=set()
    selected=''
    for entry in entries:
        if entry['current']:selected=entry['value']
        if entry['value'] in seen:continue
        seen.add(entry['value']);result.append(entry)
    return result,selected


def parse_kscreen_json(text):
    try:
        obj=json.loads(text[text.index('{'):text.rindex('}')+1])
    except (ValueError,TypeError) as exc:
        raise ValueError('KScreen did not return valid JSON') from exc
    if not isinstance(obj.get('outputs'),list):raise ValueError('KScreen JSON does not contain an outputs list')
    found=[]
    for d in obj['outputs']:
        if not isinstance(d,dict) or not isinstance(d.get('name'),str):continue
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,60}',d['name']):continue
        current_id=str(d.get('currentModeId'))
        preferred={str(p) for p in (d.get('preferredModes') or [])}
        raw=[]
        for m in d.get('modes',[]):
            if not isinstance(m,dict):continue
            size=m.get('size') or {}
            try:
                w,h=int(size['width']),int(size['height'])
                refresh=float(m['refreshRate'])
                if not 320<=w<=16384 or not 200<=h<=16384:continue
            except (KeyError,ValueError,TypeError):continue
            raw.append({'resolution':f'{w}x{h}','rate':refresh,'id':m.get('id'),
                        'preferred':str(m.get('id')) in preferred})
        modes,current=_make_modes(raw,current_id)
        pos=d.get('pos') or {}
        try:x,y=int(pos.get('x',0)),int(pos.get('y',0))
        except (ValueError,TypeError):x,y=0,0
        try:rotation=int(d.get('rotation',1))
        except (ValueError,TypeError):rotation=1
        label = ' '.join(dict.fromkeys(str(d[key]).strip() for key in ('vendor','model')
                                        if isinstance(d.get(key), str) and d[key].strip()))
        found.append({'name':d['name'],'label':label,'connected':bool(d.get('connected')),'enabled':bool(d.get('enabled')),
          'primary':d.get('priority')==1 or d.get('primary') is True,'modes':modes,
          'currentMode':current or (modes[0]['value'] if modes else ''),
          'position':f'{x},{y}','scale':float(d.get('scale') or 1),
          'orientation':{1:'normal',2:'left',4:'inverted',8:'right'}.get(rotation,'normal'),
          'hdr':bool(d.get('hdr',d.get('hdrEnabled',False)))})
    return found


def parse_kscreen_output(text):
    # Terminal output may include ANSI colours even when captured by a pipe.
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
    found=[]
    starts=list(OUTPUT.finditer(text))
    for i,m in enumerate(starts):
        block=text[m.end():starts[i+1].start() if i+1<len(starts) else len(text)]
        con=bool(re.search(r'(?m)^\s*connected\s*$',block))
        enabled=bool(re.search(r'(?m)^\s*enabled\s*$',block))
        raw=[]
        mm=re.search(r'\bModes:\s*',block)
        if mm:
            tail=block[mm.end():]
            stop=re.search(r'(?m)^\s*(?:Geometry|Scale|Rotation|Orientation|Overscan|HDR|Vrr|RgbRange|EDR|RGB)\s*:',tail)
            tail=tail[:stop.start()] if stop else tail
            for x in MODE_TEXT.finditer(tail):
                size,rate=x.group(2).split('@')
                raw.append({'id':x.group(1),'resolution':size,'rate':float(rate),
                            'current':'*' in x.group(3),'preferred':'!' in x.group(3)})
        modes,current=_make_modes(raw)
        pos=re.search(r'Geometry:\s*(-?\d+),(-?\d+)(?:\s+(\d+)x(\d+))?',block)
        sc=re.search(r'Scale:\s*([\d.]+)',block)
        rot=re.search(r'Rotation:\s*(\d+)',block)
        priority=re.search(r'(?m)^\s*priority\s+(\d+)',block)
        hdr=re.search(r'(?mi)^\s*HDR:\s*enabled',block)
        found.append({'name':m.group(1),'connected':con,'enabled':enabled,
          'primary':bool(priority and priority.group(1)=='1'),
          'modes':modes,'currentMode':current or (modes[0]['value'] if modes else ''),
          'position':f'{pos.group(1)},{pos.group(2)}' if pos else '0,0',
          **({'logicalSize':[int(pos.group(3)),int(pos.group(4))]} if pos and pos.group(3) else {}),
          'scale':float(sc.group(1)) if sc else 1.0,
          'orientation':{'1':'normal','2':'left','4':'inverted','8':'right'}.get(rot.group(1) if rot else '1','normal'),
          'hdr':bool(hdr)})
    return found

def _kwin_state():
    uid=str(os.getuid())
    wayland_pids=[]
    has_x11=False
    try:
        pw=subprocess.run(['pgrep','-u',uid,'-x','kwin_wayland'],capture_output=True,text=True,timeout=2)
        if pw.returncode==0:
            wayland_pids=[tok for tok in pw.stdout.split() if tok.isdigit()]
    except (OSError,subprocess.TimeoutExpired):
        wayland_pids=None
    try:
        px=subprocess.run(['pgrep','-u',uid,'-x','kwin_x11'],capture_output=True,text=True,timeout=2)
        has_x11=(px.returncode==0)
    except (OSError,subprocess.TimeoutExpired):
        has_x11=False
    return wayland_pids,has_x11


def discovery_environments():
    """Try the launched graphical session and KDE's user session sockets.
    Avoid passing raw X11 DISPLAY to kscreen-doctor when kwin_wayland is active,
    which causes Qt6 to abort with SIGABRT when the xcb platform cannot connect.
    """
    uid=os.getuid(); runtime=Path(f'/run/user/{uid}')
    base=os.environ.copy()
    base['XDG_RUNTIME_DIR']=str(runtime)
    base['DBUS_SESSION_BUS_ADDRESS']=f'unix:path={runtime}/bus'
    base['QT_QPA_PLATFORM']='wayland'
    base.pop('DISPLAY',None)
    wayland_pids,has_x11=_kwin_state()
    sockets=[]
    sys_display=''
    name=os.environ.get('WAYLAND_DISPLAY','')
    if name:sockets.append(name)
    try:
        p=subprocess.run(['systemctl','--user','show-environment'],capture_output=True,text=True,timeout=3)
        for line in p.stdout.splitlines():
            if line.startswith('WAYLAND_DISPLAY='):sockets.append(line.split('=',1)[1])
            elif line.startswith('DISPLAY=') and not sys_display:sys_display=line.split('=',1)[1]
    except (OSError,subprocess.TimeoutExpired):pass
    for pid in (wayland_pids or []):
        try:
            raw=Path(f'/proc/{pid}/environ').read_bytes().decode('utf-8',errors='replace')
            for entry in raw.split('\0'):
                if entry.startswith('WAYLAND_DISPLAY='):
                    sockets.append(entry.split('=',1)[1])
        except OSError:
            pass
    for p in sorted(runtime.glob('wayland-*')):
        if p.is_socket():sockets.append(p.name)
    if has_x11:
        disp=os.environ.get('DISPLAY') or sys_display
        if disp:
            xenv=os.environ.copy()
            xenv['DISPLAY']=disp
            xenv.pop('QT_QPA_PLATFORM',None)
            yield xenv
    seen=set()
    for name in sockets:
        if not name or name in seen:continue
        seen.add(name)
        sock=Path(name) if name.startswith('/') else runtime/name
        if not sock.is_socket():continue
        env=base.copy();env['WAYLAND_DISPLAY']=name
        yield env
    # Only try a raw X11 fallback when kwin_wayland is not confirmed active.
    if not wayland_pids and os.environ.get('DISPLAY'):
        yield dict(os.environ)

def discover(runner=None):
    errors=[]
    if runner is None:
        def runner(cmd,env):
            return subprocess.run(cmd,capture_output=True,text=True,env=env,timeout=6)
    wayland_pids,has_x11=_kwin_state()
    kwin=None if wayland_pids is None else bool(wayland_pids or has_x11)
    for i,env in enumerate(discovery_environments()):
        if i>=8:break
        for arg,parser in (('-j',parse_kscreen_json),('-o',parse_kscreen_output)):
            try:
                out=runner(['kscreen-doctor',arg],env)
                if out.returncode:
                    errors.append((out.stderr or out.stdout)[-160:]);continue
                outputs=parser(out.stdout)
                connected=[d for d in outputs if d['connected']]
                if connected:
                    return {'displays':connected,'available':True,'message':f'Detected {len(connected)} connected display(s) in KDE Plasma.'}
                errors.append('The KScreen backend returned no connected outputs')
            except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
                errors.append(str(exc)[-140:])
    hint=('KDE Plasma is not running. Start the manager from Desktop Mode.' if kwin is False else
          'Could not query KDE displays. In KDE Konsole, try: kscreen-doctor -j')
    if errors:hint+=' Latest error: '+next((e for e in reversed(errors) if e), 'Unknown')
    return {'displays':[],'available':False,'message':hint}


def physical_displays(sysfs=Path('/sys/class/drm'), *, parse_edid=None):
    """List physical connectors independently of the compositor."""
    connectors = {}
    for entry in sorted(sysfs.glob('card*-*')):
        match = re.fullmatch(r'card[0-9]+-((?:DP|eDP|HDMI-[AB]|DVI-[AID]|VGA|LVDS|DSI|DPI|TV|Composite|SVIDEO|USB|SPI|DIN)-[0-9]+(?:-[0-9]+)*)',
                             entry.name)
        if not match:
            continue
        try:
            if (entry/'status').read_text().strip() != 'connected':
                continue
            enabled = (entry/'enabled').read_text().strip()
        except OSError:
            continue
        name = match[1]
        row = {'id':entry.name, 'name':name, 'enabled':enabled == 'enabled'}
        if parse_edid is not None:
            try:
                monitor = parse_edid((entry/'edid').read_bytes()).get('monitor_name')
                if monitor:
                    row['label'] = monitor
            except OSError:
                pass
        connectors[entry.name] = row
    return connectors


def connector_name(name):
    # X11 and DRM can use different names for HDMI-A and DisplayPort.
    return re.sub(r'^HDMI-A-', 'HDMI-', name).replace('DisplayPort-', 'DP-', 1)


def connected_displays(physical, kde, *, game=False):
    """Match physical connectors to one addressable KScreen output."""
    outputs = kde.get('displays', [])
    rows = []
    for connector in physical.values():
        name = connector_name(connector['name'])
        matching = [output for output in outputs if connector_name(output['name']) == name]
        unique = sum(connector_name(row['name']) == name for row in physical.values()) == 1
        output = matching[0] if unique and len(matching) == 1 else None
        row = dict(connector)
        if output:
            row.update(enabled=output['enabled'], mode=output.get('currentMode',''),
                       label=output.get('label') or row.get('label',''), output=output['name'], primary=output.get('primary',False),
                       orientation=output.get('orientation','normal'),
                       position=output.get('position',''))
        rows.append(row)
    message = ('Game Mode does not expose a supported live switch between physical connectors.'
               if game else 'Direct display selection requires an active KDE Plasma session.'
               if not kde.get('available') else '')
    return {'connected':rows, 'canSelect':not message, 'message':message}


def select_display(device_id, inventory, apply):
    """Enable and verify the target before removing any other physical output."""
    original = inventory()
    if not original['canSelect']:
        raise ValueError(original['message'])
    previous = {row['id']: row for row in original['connected']}
    target = previous.get(device_id) if isinstance(device_id,str) else None
    if not target or not target.get('output'):
        raise ValueError('This display is no longer available for selection.')
    other_active = [row for row in previous.values() if row is not target and row['enabled']]
    if any(not row.get('output') for row in other_active):
        raise ValueError('Another active display cannot be addressed safely.')
    output = 'output.' + target['output']
    if target['enabled'] and not other_active and target['primary']:
        return original
    try:
        if not target['enabled']:
            # A disabled output can have a negative saved position. Activate
            # it at a valid origin, while keeping the other screens active.
            apply([output+'.enable',output+'.position.0,0'])
            stages = {row['id']:row for row in inventory()['connected']}
            if not stages.get(device_id, {}).get('enabled'):
                raise ValueError('KDE did not activate the selected display.')
        current = inventory()
        if not current['canSelect']:
            raise ValueError(current['message'])
        attached = {row['id']:row for row in current['connected']}
        if not attached.get(device_id, {}).get('enabled'):
            raise ValueError('The selected display disconnected during the switch.')
        others = [row for row in attached.values() if row['enabled'] and row['id'] != device_id]
        if any(not row.get('output') for row in others):
            raise ValueError('Another active display cannot be addressed safely.')
        apply([output+'.enable',output+'.position.0,0',output+'.primary',
               *('output.'+row['output']+'.disable' for row in others)])
        final = inventory()
        selected = next((row for row in final['connected'] if row['id'] == device_id), None)
        if (not final['canSelect'] or not selected or not selected['primary'] or not selected['enabled']
                or any(row['enabled'] and row['id'] != device_id for row in final['connected'])):
            raise ValueError('KDE did not confirm the requested display selection.')
        return final
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        # Keep the new display active until a previously active output is
        # confirmed again, even if a connector was unplugged during apply.
        try:
            current = inventory()
            latest = {row['id']:row for row in current['connected']}
            restore = [row for id,row in previous.items() if row['enabled'] and row.get('output')
                       and latest.get(id, {}).get('output') == row['output']]
            if current['canSelect'] and restore:
                commands = []
                for row in restore:
                    connector = 'output.'+row['output']
                    commands.append(connector+'.enable')
                    if row.get('position'):
                        commands.append(connector+'.position.'+row['position'])
                    if row.get('primary'):
                        commands.append(connector+'.primary')
                apply(commands)
                restored = {row['id']:row for row in inventory()['connected']}
                if any(restored.get(row['id'], {}).get('enabled') for row in restore):
                    if not target['enabled'] and restored.get(device_id, {}).get('enabled'):
                        apply([output+'.disable'])
                    restored_output = True
                else:
                    restored_output = False
            else:
                restored_output = False
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            restored_output = False
        if restored_output:
            raise ValueError('Could not switch displays. A previously active display is still available.') from error
        raise ValueError('Could not confirm the display switch. Check the connected displays in KDE.') from error
