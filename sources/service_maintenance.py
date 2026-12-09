#!/usr/bin/env python3
"""Restart installed, enabled/active Bazzite Companion services once each.

No SSH, Steam, display manager, or other third-party system units are touched.
"""
from pathlib import Path

import bcm_paths
import argparse
import os
import subprocess
import sys

from release_manager import KEYBOARD_UNITS

USER_UNITS = (bcm_paths.STEAM_UNIT, bcm_paths.GAMEPAD_UNIT,
              bcm_paths.REMOTE_UNIT)
SYSTEM_UNITS = (*KEYBOARD_UNITS, bcm_paths.YDOTOOL_UNIT)


def call(command):
    try:
        return subprocess.run(command, text=True, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print('ERROR:', ' '.join(command), exc, flush=True)
        return None


TOGGLE_UNITS = (*USER_UNITS, *KEYBOARD_UNITS)


def unit_file(unit, home):
    base = Path('/etc/systemd/system') if unit in SYSTEM_UNITS else home/'.config/systemd/user'
    return base/unit


def owned_unit(path):
    if path.is_symlink() or not path.is_file():
        return False
    content = path.read_text(encoding='utf-8',errors='replace')
    return any(marker in content for marker in
               ('bazzite-companion-manager', 'BCM Toolkit', 'BCM Controller Shortcuts'))


def unit_info(unit, home):
    system = unit in SYSTEM_UNITS
    prefix = ['systemctl'] if system else ['systemctl','--user']
    result = call([*prefix,'show','--property=LoadState,ActiveState,UnitFileState,FragmentPath',unit])
    fields = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line) if result else {}
    path = unit_file(unit,home)
    present = path.exists() or path.is_symlink()
    fragment = fields.get('FragmentPath')
    own = bool(fragment and owned_unit(path) and Path(fragment).resolve() == path.resolve())
    return {'unit':unit, 'installed':present, 'active':fields.get('ActiveState','unknown'),
            'enablement':fields.get('UnitFileState','unknown'), 'canToggle':own and unit in TOGGLE_UNITS,
            'error':present and (not own or fields.get('LoadState') != 'loaded')}


def remote_paused(home=None):
    import remote_access
    marker = bcm_paths.config_dir(home)/'remote-paused.json'
    return remote_access.read(marker,{}).get('paused') is True


def set_remote_paused(paused, home=None):
    import remote_access
    remote_access.write(bcm_paths.config_dir(home)/'remote-paused.json',{'paused':paused})


def set_enabled(unit, enabled, home=None):
    if unit not in TOGGLE_UNITS or type(enabled) is not bool:
        raise ValueError('Choose a managed BCM service and its desired state.')
    if os.geteuid() == 0:
        raise ValueError('Run service maintenance as the desktop user.')
    from contextlib import nullcontext
    from release_manager import installation_lock
    if unit == bcm_paths.REMOTE_UNIT:
        from file_transfer import maintenance_gate
        transfer_guard = maintenance_gate(exclusive=True)
    else:
        transfer_guard = nullcontext()
    with installation_lock(), transfer_guard:
        if not unit_info(unit,home or Path.home())['canToggle']:
            raise ValueError('The installed BCM service identity could not be verified.')
        if unit == bcm_paths.REMOTE_UNIT and not enabled:
            import remote_desktop
            remote_desktop.stop_and_restore()
        prefix = ['sudo','systemctl'] if unit in SYSTEM_UNITS else ['systemctl','--user']
        action = 'enable' if enabled else 'disable'
        result = call([*prefix,action,'--now',unit])
        after = unit_info(unit,home or Path.home())
        if (result is None or result.returncode or
                (enabled and (after['enablement'] != 'enabled' or after['active'] != 'active')) or
                (not enabled and (after['enablement'] != 'disabled' or after['active'] not in ('inactive','failed')))):
            raise ValueError('Could not verify the requested service state. Check its status and retry.')
        if unit == bcm_paths.REMOTE_UNIT:
            set_remote_paused(not enabled,home)
        return after


def restart_managed(home=Path.home()):
    if os.geteuid()==0:
        raise ValueError('Run as the desktop user, not root')
    errors=[];count=0;skipped=0
    for unit in (*USER_UNITS,*SYSTEM_UNITS):
        system=unit in SYSTEM_UNITS
        path=unit_file(unit,home)
        if path.is_symlink() or not path.is_file():
            print('SKIP:',unit,'(not installed as a regular managed service file)')
            skipped+=1;continue
        # Check the installed service identity, never restart a replacement unit.
        try:
            owned=owned_unit(path)
        except OSError as exc:
            errors.append(unit+': '+str(exc));continue
        if not owned:
            errors.append(unit+': installed file identity is not recognized');continue
        prefix=['sudo','systemctl'] if system else ['systemctl','--user']
        enabled=call(prefix+['is-enabled','--quiet',unit])
        active=call(prefix+['is-active','--quiet',unit])
        if enabled is None or active is None:
            errors.append(unit+': unable to read service state');continue
        if enabled.returncode!=0 and active.returncode!=0:
            print('SKIP:',unit,'(disabled and stopped; user preference preserved)')
            skipped+=1;continue
        if unit == bcm_paths.REMOTE_UNIT:
            if remote_paused(home):
                skipped+=1
                continue
            from file_transfer import maintenance_gate
            from release_manager import installation_lock
            import remote_desktop
            try:
                with installation_lock(), maintenance_gate(exclusive=True):
                    remote_desktop.stop_and_restore()
                    result=call(prefix+['restart',unit])
                if result is None or result.returncode:
                    errors.append(unit+': restart failed')
                else:
                    count+=1
                    print('OK:',unit,flush=True)
            except (OSError,ValueError,RuntimeError) as error:
                errors.append(unit+': '+str(error))
            continue
        print('Recovering:',unit,flush=True)
        # Clear systemd's start-limit-hit first. No repeated restart loop.
        result=call(prefix+['reset-failed',unit])
        if result is None or result.returncode:
            errors.append(unit+': reset-failed failed: '+(result.stderr if result else 'timeout'))
            continue
        result=call(prefix+['restart' if active.returncode==0 else 'start',unit])
        if result is None or result.returncode:
            errors.append(unit+': restart failed: '+(result.stderr if result else 'timeout'))
            continue
        count+=1
        print('OK:',unit,flush=True)
    print(f'Finished: {count} managed services restarted/started; {skipped} not changed.',flush=True)
    if errors:
        for issue in errors:print('ERROR:',issue,file=sys.stderr,flush=True)
        return 1
    return 0

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Restart installed Bazzite Companion services')
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--restart-managed',action='store_true')
    actions.add_argument('--enable',choices=TOGGLE_UNITS)
    actions.add_argument('--disable',choices=TOGGLE_UNITS)
    args=parser.parse_args()
    try:
        if args.restart_managed:
            sys.exit(restart_managed())
        unit = args.enable or args.disable
        set_enabled(unit,args.enable is not None)
        print('Service state verified:',unit,flush=True)
    except (ValueError,OSError) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
