"""Temporary KScreen layouts for a single BSM Remote streaming lease."""
from __future__ import annotations

from copy import deepcopy
import json
import math
import os
import re
import subprocess
import time

import display_discovery as discovery
import remote_access as access

ROTATION = {1:'none',2:'left',4:'inverted',8:'right',16:'flipped',32:'flipped90',64:'flipped180',128:'flipped270'}
FIELDS = ('enabled','mode','position','scale','rotation','priority','mirror','hdr','wcg','vrr',
          'overscan','rgb','sdr')
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,60}')
LIFECYCLE_ERRORS = (OSError,ValueError,RuntimeError,subprocess.SubprocessError)


def journal_path():
    return access.ROOT/'remote-stream-layout.json'

def sync_journal_directory(path):
    fd = os.open(path.parent,os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def write_journal(path, record):
    access.write(path,record)
    sync_journal_directory(path)


def order_outputs(states, current=None):
    current = current or states
    active = sorted((name for name,row in states.items() if row['enabled']),
                    key=lambda name:(states[name]['priority'] or 999,not current[name]['enabled'],name))
    for priority,name in enumerate(active,1):
        states[name]['priority'] = priority
    for row in states.values():
        if not row['enabled']:
            row['priority'] = 0


def screen_state(document):
    rows = [row for row in document['outputs'] if row.get('connected') and NAME.fullmatch(row['name'])]
    names = {row['id']:row['name'] for row in rows}
    states, modes = {}, {}
    for row in rows:
        mode = []
        for entry in row['modes']:
            pixels = entry['size']
            mode.append((str(entry['id']), [pixels['width'],pixels['height'],round(entry['refreshRate'],3)]))
        name = row['name']
        modes[name] = dict(mode)
        states[name] = {
            'enabled':bool(row['enabled']),
            'mode':modes[name].get(str(row['currentModeId'])),
            'position':[row['pos']['x'],row['pos']['y']],
            'scale':round(row['scale'],3),
            'rotation':ROTATION[row['rotation']],
            'priority':row['priority'],
            'mirror':names.get(row.get('replicationSource'),''),
            'hdr':row.get('hdr'),
            'wcg':row.get('wcg'),
            'vrr':row.get('vrrPolicy'),
            'overscan':row.get('overscan'),
            'rgb':row.get('rgbRange'),
            'sdr':row.get('sdr-brightness'),
            'identity':[row.get(key) for key in ('vendor','model','sizeMM')],
        }
    for row in states.values():
        if row['mirror'] not in states:
            row['mirror'] = ''
    order_outputs(states)
    return states,modes


def mode_id(modes, target, *, tolerance=.005):
    if target is None:
        return None
    alternatives = [(key,mode) for key,mode in modes.items()
                    if mode[:2] == target[:2] and abs(mode[2]-target[2]) <= tolerance]
    if alternatives:
        return min(alternatives,key=lambda item:abs(item[1][2]-target[2]))[0]
    return None


def client_view(data):
    if not isinstance(data,dict):
        raise ValueError('The browser did not provide its viewport information.')
    def number(key, low, high):
        value = data.get(key)
        if type(value) not in (int,float) or not low <= value <= high:
            raise ValueError('The browser returned invalid display dimensions.')
        return value
    return (min(number('width',100,8192),number('screenWidth',100,8192)),
            min(number('height',100,8192),number('screenHeight',100,8192)),
            number('dpr',.5,8), data.get('coarse') is True, data.get('touch') is True)


def adaptive_plan(before, modes, viewport):
    width,height,dpr,coarse,touch = viewport
    name = min((name for name in before if before[name]['enabled']),
               key=lambda name:(before[name]['priority'] != 1,before[name]['priority'] or 999,name))
    row = before[name]
    if row['mode'] is None:
        raise ValueError('KDE did not report the primary display mode.')
    # Use the client orientation for scoring but keep the local monitor's
    # orientation. Rotating the client later only resizes the viewer.
    dpr = min(dpr,2)
    if coarse or (touch and min(width,height) < 720):
        logical = max(740,min(1550,max(width,height)*1.20))
        preferred_w = min(1920,max(900,max(width,height)*dpr))
        preferred_h = min(1080,max(640,min(width,height)*dpr))
    else:
        logical = max(900,min(2200,max(width,height)))
        preferred_w = min(2560,max(1050,max(width,height)*dpr))
        preferred_h = min(1440,max(690,min(width,height)*dpr))
    ratio = width/height
    rotated = row['rotation'] in ('left','right','flipped90','flipped270')
    available = [mode for mode in modes[name].values() if min(mode[:2]) >= 480 and max(mode[:2]) <= 3840]
    if not available:
        available = [row['mode']]
    def score(mode):
        long,short = sorted(mode[:2],reverse=True)
        aspect = mode[1]/mode[0] if rotated else mode[0]/mode[1]
        return (abs(math.log(long/preferred_w)) + abs(math.log(short/preferred_h)) +
                .58*abs(math.log(aspect/ratio)) + .07*min(1,abs(mode[2] - row['mode'][2])/60))
    selected = min(available,key=score)
    long,short = sorted(selected[:2],reverse=True)
    scale = max(1,min(3,round(4*min(long/logical,short/480))/4))
    landscape = (selected[1] > selected[0]) if rotated else (selected[0] > selected[1])
    if (width > height) != landscape and coarse:
        scale = max(1,min(scale,round(4*short/520)/4))
    plan = deepcopy(before)
    for output,settings in plan.items():
        settings.update(enabled=output==name,priority=1 if output==name else 0,mirror='')
    plan[name].update(mode=selected,position=[0,0],scale=scale)
    return plan


def profile_plan(before, modes, profile, positions):
    plan = deepcopy(before)
    for name,settings in profile['outputs'].items():
        if name not in plan:
            raise ValueError('A display in the saved profile is disconnected.')
        row = plan[name]
        row['enabled'] = settings['enabled']
        if not row['enabled']:
            row.update(priority=0,mirror='')
            continue
        if selected := settings.get('mode'):
            match = re.fullmatch(r'(\d{3,5})x(\d{3,5})@(\d+(?:\.\d+)?)',selected)
            if not match:
                raise ValueError('Re-select the saved display mode in the Manager.')
            width,height,hz = map(float,match.groups())
            key = mode_id(modes[name],[int(width),int(height),hz],tolerance=.05)
            if key is None:
                raise ValueError('A saved resolution or refresh rate is no longer available.')
            row['mode'] = modes[name][key]
        for field in ('scale','hdr'):
            if field in settings:
                row[field] = settings[field]
        if 'orientation' in settings:
            row['rotation'] = 'none' if settings['orientation'] == 'normal' else settings['orientation']
    active = [name for name in plan if plan[name]['enabled']]
    if not active:
        raise ValueError('The display profile must keep at least one display active.')
    primary = next((name for name in active if profile['outputs'].get(name,{}).get('primary')),None)
    order = sorted(active,key=lambda name:(name != primary, before[name]['priority'] or 999,name))
    for priority,name in enumerate(order,1):
        plan[name]['priority'] = priority
    for name,location in positions(profile,{name:tuple(row['position']) for name,row in before.items() if row['enabled']}).items():
        plan[name]['position'] = list(location)
    for row in plan.values():
        if row['mirror'] and not plan[row['mirror']]['enabled']:
            row['mirror'] = ''
    return plan


def changes(before, target, modes):
    if not any(row['enabled'] for row in target.values()):
        raise ValueError('KDE must keep an active display.')
    argv = []
    priorities = any(target[name]['enabled'] != before[name]['enabled'] or
                     target[name]['priority'] != before[name]['priority'] for name in target)
    order = sorted(target,key=lambda name:(not target[name]['enabled'],target[name]['priority'],name))
    for name in order:
        row,old = target[name],before[name]
        prefix = f'output.{name}.'
        if row['enabled'] and not old['enabled']:
            argv.append(prefix+'enable')
        if row['mirror'] != old['mirror']:
            argv.append(prefix+'mirror.'+(row['mirror'] or 'none'))
        activating = row['enabled'] and not old['enabled']
        if row['mode'] != old['mode'] or activating:
            if key := mode_id(modes[name],row['mode']):
                argv.append(prefix+'mode.'+key)
            elif row['mode'] is not None:
                raise ValueError('The requested display mode is no longer available.')
        for field,value in (('position',','.join(map(str,row['position']))),('scale',row['scale']),('rotation',row['rotation'])):
            if row[field] != old[field] or activating:
                argv.append(prefix+field+'.'+str(value))
        for field in ('hdr','wcg'):
            if row[field] is not None and row[field] != old[field]:
                argv.append(prefix+field+'.'+('enable' if row[field] else 'disable'))
        if row['vrr'] in (0,1,2) and row['vrr'] != old['vrr']:
            argv.append(prefix+'vrrpolicy.'+('never','always','automatic')[row['vrr']])
        if row.get('rgb') in (0,1,2) and row['rgb'] != old.get('rgb'):
            argv.append(prefix+'rgbrange.'+('automatic','full','limited')[row['rgb']])
        for field,setting in (('overscan','overscan'),('sdr','sdr-brightness')):
            if row.get(field) is not None and row[field] != old.get(field):
                argv.append(prefix+setting+'.'+str(row[field]))
        if old['enabled'] and not row['enabled']:
            argv.append(prefix+'disable')
    if priorities:
        argv.extend(f"output.{name}.priority.{target[name]['priority']}" for name in order if target[name]['enabled'])
    return argv


def output_matches(left, right):
    return not left.get('identity') or not right.get('identity') or left['identity'] == right['identity']


def missing_active_outputs(current, original):
    return {name for name,old in original.items() if old['enabled'] and
            (name not in current or not output_matches(old,current[name]))}


def known_fields(row):
    return {field:row.get(field) for field in FIELDS if row.get(field) is not None}


def matches(field, actual, expected):
    if field == 'scale' and isinstance(actual,(int,float)) and isinstance(expected,(int,float)):
        return math.isclose(actual,expected,abs_tol=.01)
    if field == 'mode' and actual and expected:
        return actual[:2] == expected[:2] and abs(actual[2]-expected[2]) <= .005
    return actual == expected


def restore_fields(current, original, applied, *, verified=True):
    """Keep edits made during streaming, and retain obligations for missing displays."""
    fields = {}
    visible = any(row['enabled'] for row in current.values())
    for name,old in original.items():
        present = current.get(name)
        temporary = applied.get(name,{})
        if not present or not output_matches(old,present):
            if old['enabled']:
                fields[name] = known_fields(old)
            continue
        reactivate = (old['enabled'] and not present['enabled'] and
                      (not visible or not temporary.get('enabled',False)))
        selected = {}
        for field in FIELDS:
            value = old.get(field)
            if value is None:
                continue
            if reactivate or (not matches(field,present.get(field),value) and
                              (not verified or matches(field,present.get(field),temporary.get(field)))):
                selected[field] = value
        if selected:
            fields[name] = selected
    return fields


def recovery_target(current, modes, original, fields):
    target = deepcopy(current)
    pending = missing_active_outputs(current,original)
    for name,settings in fields.items():
        row = target.get(name)
        if row is None or not output_matches(original[name],row):
            pending.add(name)
            continue
        row.update(settings)
        if row['enabled'] and mode_id(modes[name],row['mode']) is None:
            pending.add(name)
            row['mode'] = current[name]['mode']
            if mode_id(modes[name],row['mode']) is None:
                row['mode'] = next(iter(modes[name].values()),None)
            if row['mode'] is None:
                row['enabled'] = current[name]['enabled']
    if not any(row['enabled'] for row in target.values()):
        raise ValueError('KDE cannot restore the layout with an active output yet.')
    for name,row in target.items():
        if row['mirror'] and (row['mirror'] not in target or not target[row['mirror']]['enabled']):
            if 'mirror' in fields.get(name,{}):
                pending.add(name)
            row['mirror'] = ''
    order_outputs(target,current)
    return target,pending


def verified_layout(observed, target, *, restoring=False):
    return observed.keys() == target.keys() and all(
        output_matches(expected,observed[name]) and all(
            matches(field,observed[name].get(field),expected.get(field))
            for field in (FIELDS if expected['enabled'] or restoring else ('enabled','mirror'))
            if expected.get(field) is not None)
        for name,expected in target.items())


class Layout:
    """Apply and verify one change, with a durable compare-and-restore journal."""

    def __init__(self, profiles, session):
        self.profiles = profiles
        self.session = session

    def snapshot(self, selected=None):
        for env in (selected,) if selected is not None else discovery.discovery_environments():
            if env.get('QT_QPA_PLATFORM') != 'wayland':
                continue
            try:
                result = subprocess.run(['kscreen-doctor','-j'],env=env,capture_output=True,text=True,timeout=4)
                if result.returncode == 0:
                    document = json.loads(result.stdout[result.stdout.index('{'):])
                    state,modes = screen_state(document)
                    if state and all(not row['enabled'] or row['mode'] for row in state.values()):
                        return env,state,modes
            except (*LIFECYCLE_ERRORS,KeyError,TypeError,AttributeError):
                continue
        raise ValueError('KDE Wayland display settings are unavailable.')

    def settled(self, env, target=None, *, restoring=False):
        previous = None
        for delay in (0,.12,.24,.42,.65):
            if delay:
                time.sleep(delay)
            try:
                snapshot = self.snapshot(env)
            except ValueError:
                previous = None
                continue
            observed = snapshot[1]
            if target is not None and not verified_layout(observed,target,restoring=restoring):
                previous = None
                continue
            if previous is not None and observed == previous:
                return snapshot
            previous = observed
        raise ValueError('KDE did not confirm a stable display layout.')

    def invoke(self, env, argv, lock_fd=None):
        if not argv:
            return
        # An orphaned KScreen request must finish before another process restores.
        inherited = () if lock_fd is None else (lock_fd,)
        result = subprocess.run(['kscreen-doctor',*argv],env=env,capture_output=True,text=True,
                                timeout=8,pass_fds=inherited)
        if result.returncode:
            raise ValueError('KDE rejected the temporary display layout.')

    def saved(self):
        try:
            return self.profiles.load()['profiles']
        except (OSError,ValueError,RuntimeError):
            return {}

    def options(self):
        result = {'adaptive':False,'profiles':[]}
        if self.session() != 'wayland':
            return result
        try:
            _,state,modes = self.snapshot()
        except LIFECYCLE_ERRORS:
            return result
        if not any(row['enabled'] for row in state.values()):
            return result
        result['adaptive'] = True
        for name,profile in self.saved().items():
            try:
                profile_plan(state,modes,profile,self.profiles.output_positions)
            except ValueError:
                continue
            result['profiles'].append(name)
        return result

    def apply(self, selection, data):
        with discovery.display_operation_lock() as lock_fd:
            return self._apply(selection,data,lock_fd)

    def _apply(self, selection, data, lock_fd):
        if selection == 'current':
            return ''
        if self.session() != 'wayland':
            if selection == 'profile':
                raise ValueError('Saved display profiles require a supported KDE Wayland desktop.')
            return 'Adaptive display changes are unavailable in this session. Using the current configuration.'
        path = journal_path()
        if path.exists():
            raise ValueError('A previous display layout is waiting to be restored.')
        try:
            env,_,_ = self.snapshot()
            _,before,modes = self.settled(env)
            if not any(row['enabled'] for row in before.values()):
                raise ValueError('KDE did not report an active display.')
        except ValueError:
            if selection == 'profile':
                raise
            return 'KDE display settings are unavailable. Using the current configuration.'
        if selection == 'adaptive':
            target = adaptive_plan(before,modes,client_view(data.get('viewport')))
        else:
            name = data.get('profile')
            profile = self.saved().get(name) if isinstance(name,str) else None
            if profile is None:
                raise ValueError('Select a display profile saved in the Manager.')
            target = profile_plan(before,modes,profile,self.profiles.output_positions)
        argv = changes(before,target,modes)
        if not argv:
            return ''
        record = {'version':2,'original':before,'planned':target}
        write_journal(path,record)
        self.invoke(env,argv,lock_fd)
        _,observed,_ = self.settled(env,target)
        record['applied'] = observed
        write_journal(path,record)
        return ''

    def restore(self, release_capture=lambda: None):
        with discovery.display_operation_lock() as lock_fd:
            return self._restore(release_capture,lock_fd)

    def _restore(self, release_capture, lock_fd):
        path = journal_path()
        if not path.exists():
            return True
        release_capture()
        if self.session() != 'wayland':
            return False
        record = access.read(path,{})
        if record.get('version') not in (1,2):
            raise ValueError('The saved display recovery data is invalid.')
        env,_,_ = self.snapshot()
        _,current,modes = self.settled(env)
        original = record['original']
        fields = record.get('restore')
        if fields is None:
            fields = restore_fields(current,original,record.get('applied') or record.get('planned',{}),
                                    verified='applied' in record)
            record['restore'] = fields
            write_journal(path,record)
        for attempt in range(2):
            # A display can disappear after rollback started. Keep its saved
            # settings even if the first recovery plan did not have to touch it.
            newly_missing = missing_active_outputs(current,original) - fields.keys()
            if newly_missing:
                fields.update({name:known_fields(original[name]) for name in newly_missing})
                write_journal(path,record)
            target,pending = recovery_target(current,modes,original,fields)
            argv = changes(current,target,modes)
            try:
                self.invoke(env,argv,lock_fd)
                self.settled(env,target,restoring=True)
            except LIFECYCLE_ERRORS:
                if attempt:
                    raise
                _,current,modes = self.settled(env)
            else:
                if pending:
                    raise ValueError('A saved display or mode is unavailable. Display recovery is pending.')
                path.unlink()
                sync_journal_directory(path)
                return True
