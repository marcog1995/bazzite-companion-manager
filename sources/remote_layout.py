"""Temporary KScreen layouts for a single BCM Remote streaming lease."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

import display_discovery as discovery
import remote_access as access

ROTATION = {1:'none',2:'left',4:'inverted',8:'right',16:'flipped',32:'flipped90',64:'flipped180',128:'flipped270'}
FIELDS = ('enabled','mode','modeId','position','scale','rotation','priority','mirror','hdr','wcg','vrr',
          'overscan','rgb','sdr')
OPTIONAL_FIELDS = {'hdr','wcg','vrr','overscan','rgb','sdr'}
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,60}')
LIFECYCLE_ERRORS = (OSError,ValueError,RuntimeError,subprocess.SubprocessError)


class RecoveryBudgetExhausted(ValueError):
    """This topology has already received its bounded corrections."""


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
    rows = [row for row in document['outputs'] if row.get('connected')]
    names = {row['id']:row['name'] for row in rows}
    if (len(names) != len(rows) or len(set(names.values())) != len(rows)
            or any(not NAME.fullmatch(name) for name in names.values())):
        raise ValueError('KDE reported an ambiguous display layout.')
    states, modes = {}, {}
    for row in rows:
        mode = []
        for entry in row['modes']:
            pixels = entry['size']
            mode.append((str(entry['id']), [pixels['width'],pixels['height'],entry['refreshRate']]))
        name = row['name']
        modes[name] = dict(mode)
        states[name] = {
            'enabled':bool(row['enabled']),
            'mode':modes[name].get(str(row['currentModeId'])),
            'modeId':str(row['currentModeId']) if str(row['currentModeId']) in modes[name] else None,
            'position':[row['pos']['x'],row['pos']['y']],
            'scale':row['scale'],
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
            'edid':row.get('edidHash') or row.get('serialNumber'),
        }
    for row in states.values():
        if row['mirror'] not in states:
            row['mirror'] = ''
    return states,modes


def mode_id(modes, target, *, preferred=None, tolerance=.00005):
    if target is None:
        return None
    if preferred in modes and modes[preferred] == target:
        return preferred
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
    if 'modeId' in row:
        plan[name]['modeId'] = mode_id(modes[name], selected, preferred=row['modeId'])
    return plan


def profile_plan(before, modes, profile, positions, *, legacy_ids=False):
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
            if not match and not (legacy_ids and selected.isdecimal() and selected in modes[name]):
                raise ValueError('Re-select the saved display mode in the Manager.')
            if match:
                width,height,hz = map(float,match.groups())
                key = mode_id(modes[name],[int(width),int(height),hz],tolerance=.05)
            else:
                key = selected
            if key is None:
                raise ValueError('A saved resolution or refresh rate is no longer available.')
            row['mode'] = modes[name][key]
            if 'modeId' in row:
                row['modeId'] = key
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
        if not matches('mode',row['mode'],old['mode']) or row.get('modeId') != old.get('modeId') or activating:
            if key := mode_id(modes[name],row['mode'],preferred=row.get('modeId')):
                argv.append(prefix+'mode.'+key)
            elif row['mode'] is not None:
                raise ValueError('The requested display mode is no longer available.')
        for field,value in (('position',','.join(map(str,row['position']))),('scale',row['scale']),('rotation',row['rotation'])):
            if not matches(field,row[field],old[field]) or activating:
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
    if left.get('edid') and right.get('edid'):
        return left['edid'] == right['edid']
    return not left.get('identity') or not right.get('identity') or left['identity'] == right['identity']


def missing_active_outputs(current, original):
    return {name for name,old in original.items() if old['enabled'] and
            (name not in current or not output_matches(old,current[name]))}


def known_fields(row):
    return {field:row.get(field) for field in FIELDS if row.get(field) is not None}


def matches(field, actual, expected):
    if field == 'scale' and isinstance(actual,(int,float)) and isinstance(expected,(int,float)):
        return math.isclose(actual,expected,rel_tol=0,abs_tol=.00055)
    if field == 'mode' and actual and expected:
        return actual[:2] == expected[:2] and abs(actual[2]-expected[2]) <= .00055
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
        row.update({field:value for field,value in settings.items()
                    if field not in OPTIONAL_FIELDS or current[name].get(field) is not None})
        if row['enabled'] and mode_id(modes[name],row['mode'],preferred=row.get('modeId')) is None:
            pending.add(name)
            row['mode'] = current[name]['mode']
            if mode_id(modes[name],row['mode']) is None:
                row['mode'] = next(iter(modes[name].values()),None)
            if row['mode'] is None:
                row['enabled'] = current[name]['enabled']
        if 'modeId' in row:
            row['modeId'] = mode_id(modes[name],row['mode'],preferred=row['modeId'])
    if not any(row['enabled'] for row in target.values()):
        raise ValueError('KDE cannot restore the layout with an active output yet.')
    for name,row in target.items():
        if row['mirror'] and (row['mirror'] not in target or not target[row['mirror']]['enabled']):
            if 'mirror' in fields.get(name,{}):
                pending.add(name)
            row['mirror'] = ''
    if pending or current.keys() != original.keys() or any(
            not output_matches(original[name], row) for name, row in current.items() if name in original):
        order_outputs(target,current)
    return target,pending


def verified_layout(observed, target, *, restoring=False, equivalent_modes=False):
    if observed.keys() != target.keys():
        return False
    observed_priority, target_priority = deepcopy(observed), deepcopy(target)
    order_outputs(observed_priority)
    order_outputs(target_priority)
    return all(
        output_matches(expected,observed[name]) and all(
            (observed_priority[name]['priority'] == target_priority[name]['priority'] if field == 'priority'
             else matches(field,observed[name].get(field),expected.get(field)))
            for field in (FIELDS if expected['enabled'] or restoring else ('enabled','mirror'))
            if not (field == 'modeId' and equivalent_modes) and expected.get(field) is not None)
        for name,expected in target.items())


def original_is_active(current, original):
    """Compare live output identities and properties, allowing absent inactive outputs."""
    expected = {name:{**original.get(name,row),**{
        field:None for field in OPTIONAL_FIELDS if row.get(field) is None
    }} for name,row in current.items()}
    return (not missing_active_outputs(current,original)
            and all(name in original or not row['enabled'] for name,row in current.items())
            and verified_layout(current,expected,restoring=True,equivalent_modes=True))


def boot_identity():
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text(encoding='ascii').strip()
    except OSError:
        return ''



def compositor_identity(env):
    name = env.get('WAYLAND_DISPLAY')
    runtime = env.get('XDG_RUNTIME_DIR')
    if not name or not runtime:
        return ''
    try:
        info = (Path(runtime)/name).stat()
        return f'{info.st_dev}:{info.st_ino}'
    except OSError:
        return ''

def normalize_legacy(record, current, modes):
    """Match the precision of journals written before exact mode IDs."""
    for section in ('original','planned','applied','restore'):
        for name,row in record.get(section,{}).items():
            live = current.get(name)
            if live is None or not output_matches(record['original'].get(name,{}),live):
                continue
            key = mode_id(modes[name],row.get('mode'),preferred=live.get('modeId'),tolerance=.00055)
            if key is not None:
                row['mode'] = modes[name][key]
            if 'scale' in row and abs(row['scale']-live['scale']) <= .00051:
                row['scale'] = live['scale']


def signature(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()


def valid_snapshot(snapshot):
    if not isinstance(snapshot,dict) or not snapshot:
        return False
    if not all(isinstance(row,dict) and NAME.fullmatch(name) and type(row.get('enabled')) is bool
               and isinstance(row.get('priority'),int) and row.get('rotation') in ROTATION.values()
               and isinstance(row.get('position'),list) and len(row['position']) == 2
               and all(type(value) is int for value in row['position'])
               and type(row.get('scale')) in (int,float) and math.isfinite(row['scale']) and row['scale'] > 0
               and (not row['enabled'] or (isinstance(row.get('mode'),list) and len(row['mode']) == 3
                    and all(type(value) in (int,float) and math.isfinite(value) and value > 0 for value in row['mode'])))
               for name,row in snapshot.items()):
        return False
    return any(row['enabled'] for row in snapshot.values())


def display_log(session, message, data):
    if isinstance(data,dict):
        data = {name:{field:row[field] for field in FIELDS if field in row} for name,row in data.items()}
    print(f'BCM streaming display {session} {message} {json.dumps(data,sort_keys=True)}',flush=True)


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
                    if valid_snapshot(state):
                        return env,state,modes
            except (*LIFECYCLE_ERRORS,KeyError,TypeError,AttributeError):
                continue
        raise ValueError('KDE Wayland display settings are unavailable.')

    def settled(self, env, target=None, *, restoring=False):
        previous = None
        stable = 0
        required = 4 if restoring else 2
        for delay in (0,.12,.24,.42,.65,.65,.65):
            if delay:
                time.sleep(delay)
            try:
                snapshot = self.snapshot(env)
            except ValueError:
                previous,stable = None,0
                continue
            observed = snapshot[1]
            if target is not None and not verified_layout(observed,target,restoring=restoring):
                previous,stable = None,0
                continue
            stable = stable + 1 if previous is not None and verified_layout(
                observed,previous,restoring=True,equivalent_modes=True) else 1
            if stable >= required:
                return snapshot
            previous = observed
        raise ValueError('KDE did not confirm a stable display layout.')

    def invoke(self, env, argv, lock_fd=None):
        if not argv:
            return
        if self.session() != 'wayland':
            raise ValueError('The KDE Wayland desktop changed during streaming.')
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
            if selection == 'adaptive':
                return 'Display recovery is pending. Adaptive Streaming is using the current layout.'
            raise ValueError('Resolve the saved display recovery before streaming with a temporary profile.')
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
        session = data.get('_layoutSession') or uuid.uuid4().hex
        record = {'version':4,'session':session,'boot':boot_identity(),'compositor':compositor_identity(env),
                  'original':before,'planned':target}
        write_journal(path,record)
        if access.read(path,{}) != record:
            raise ValueError('Could not verify the saved streaming display snapshot.')
        display_log(session,'original layout saved',before)
        display_log(session,'applying temporary display changes',argv)
        self.invoke(env,argv,lock_fd)
        _,observed,_ = self.settled(env,target)
        record['applied'] = observed
        write_journal(path,record)
        return ''

    def restore(self, release_capture=lambda: None, *, reconcile_only=False):
        with discovery.display_operation_lock() as lock_fd:
            return self._restore(release_capture,lock_fd,reconcile_only=reconcile_only)

    def retry_restore(self, release_capture=lambda: None):
        with discovery.display_operation_lock() as lock_fd:
            return self._restore(release_capture,lock_fd,reset_attempts=True)

    def _retire(self, message):
        path = journal_path()
        if not path.exists():
            return False
        path.unlink()
        sync_journal_directory(path)
        print('BCM display recovery: '+message,flush=True)
        return True

    def keep_current(self, capture_idle):
        with discovery.display_operation_lock():
            capture_idle()
            if self.session() != 'wayland':
                raise ValueError('Open a KDE Wayland desktop to verify the current layout.')
            env,_,_ = self.snapshot()
            self.settled(env)
            return self._retire('current layout accepted')

    def apply_profile(self, profile, positions, capture_idle):
        with discovery.display_operation_lock() as lock_fd:
            capture_idle()
            if self.session() != 'wayland':
                raise ValueError('Open a KDE Wayland desktop to apply this profile.')
            env,_,_ = self.snapshot()
            _,before,modes = self.settled(env)
            target = profile_plan(before,modes,profile,positions,legacy_ids=True)
            legacy_ids = any(str(settings.get('mode','')).isdecimal() for settings in profile['outputs'].values())
            changed = not verified_layout(before,target,equivalent_modes=not legacy_ids)
            if changed:
                self.invoke(env,changes(before,target,modes),lock_fd)
                self.settled(env,target)
            self._retire('user-selected display profile verified')
            return changed

    def _restore(self, release_capture, lock_fd, *, reset_attempts=False, reconcile_only=False):
        path = journal_path()
        if not path.exists():
            return True
        release_capture()
        if self.session() != 'wayland':
            return False
        record = access.read(path,{})
        if record.get('version') not in (1,2,3,4) or not valid_snapshot(record.get('original')):
            raise ValueError('The saved display recovery data is invalid.')
        session = record.get('session','previous-version')
        env,_,_ = self.snapshot()
        _,current,modes = self.settled(env)
        if record['version'] < 3:
            normalize_legacy(record,current,modes)
        original = record['original']
        if original_is_active(current,original):
            return self._retire('the original layout was already active')
        if reconcile_only:
            return False
        if reset_attempts:
            record['attempts'] = {}
            write_journal(path,record)
        boot = boot_identity()
        compositor = compositor_identity(env)
        restarted = bool((boot and record.get('boot') != boot) or
                         (compositor and record.get('compositor') and record['compositor'] != compositor))
        if restarted and not reset_attempts:
            missing = missing_active_outputs(current,original)
            unexpected = {name for name,row in current.items() if row['enabled'] and
                          (name not in original or not output_matches(original[name],row))}
            if missing or unexpected:
                raise ValueError('The original display topology is unavailable. The saved layout is retained.')
        fields = record.get('restore')
        generation = [boot,compositor]
        new_recovery_session = restarted and record.get('recoveryGeneration') != generation
        if new_recovery_session:
            # KWin may load a different geometry on a new boot. The durable
            # original is the user's intent until an explicit, verified profile
            # change supersedes it. Start one bounded budget per boot.
            record.update(recoveryGeneration=generation,attempts={})
        if fields is None or new_recovery_session or reset_attempts:
            if restarted or reset_attempts:
                fields = {name:known_fields(row) for name,row in original.items()
                          if row['enabled'] or (name in current and output_matches(row,current[name]))}
            else:
                fields = restore_fields(current,original,record.get('applied') or record.get('planned',{}),
                                        verified='applied' in record)
            record['restore'] = fields
            write_journal(path,record)
            display_log(session,'restoring display properties after capture shutdown',fields)
        missing = missing_active_outputs(current,original) - fields.keys()
        if missing:
            fields.update({name:known_fields(original[name]) for name in missing})
            write_journal(path,record)
        target,pending = recovery_target(current,modes,original,fields)
        argv = changes(current,target,modes)
        if argv:
            # Kernel hotplug events can be consequences of our own modeset.
            # Persist the budget before invoking KDE and never replay an
            # identical correction against the same physical topology.
            topology = signature({name:[
                row.get('edid'),row.get('identity'),sorted({tuple(mode) for mode in modes[name].values()})
            ] for name,row in current.items()})
            attempted = record.setdefault('attempts',{})
            actions = attempted.setdefault(topology,[])
            correction = signature(argv)
            if correction in actions or len(actions) >= 2 or len(attempted) > 4:
                raise RecoveryBudgetExhausted('Display recovery stopped after repeated or unstable changes. The original layout is saved.')
            actions.append(correction)
            write_journal(path,record)
            display_log(session,'applying display recovery delta',argv)
            self.invoke(env,argv,lock_fd)
        _,observed,_ = self.settled(env,target,restoring=True)
        if not verified_layout(observed,target,restoring=True):
            raise ValueError('KDE did not confirm the requested display properties.')
        if pending:
            remaining = {}
            for name, restore in fields.items():
                actual = observed.get(name)
                if name in pending or not actual:
                    remaining[name] = restore
                    continue
                unmet = {field:value for field,value in restore.items() if not matches(field,actual.get(field),value)}
                if unmet:
                    remaining[name] = unmet
            if remaining != fields:
                record['restore'] = remaining
                write_journal(path,record)
                display_log(session,'verified the available displays and kept pending properties',remaining)
            raise ValueError('A saved display or mode is unavailable. Display recovery is pending.')
        # Enabling an output may make its HDR/VRR controls visible again.
        # Keep the transaction until those newly readable properties agree.
        if any(field in OPTIONAL_FIELDS and name in observed and observed[name].get(field) is not None
               and not matches(field,observed[name][field],value)
               for name,restore in fields.items() for field,value in restore.items()):
            raise ValueError('Newly available display settings need another verification pass.')
        self._retire('saved display properties verified')
        display_log(session,'display configuration verified stable',observed)
        return True
