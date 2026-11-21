#!/usr/bin/env python3
"""Restart installed, enabled/active Bazzite Shortcuts services once each.

No SSH, Steam, display manager, or other third-party system units are touched.
"""
from pathlib import Path
import argparse
import os
import subprocess
import sys

USER_UNITS = ('bazzite-controller-steam.service', 'bazzite-controller-gamepads.service',
              'bazzite-shortcuts-lan.service')
SYSTEM_UNITS = ('bazzite-audio-hotkey.service', 'bazzite-session-hotkey.service',
                'bazzite-shortcuts-ydotoold.service')


def call(command):
    try:
        return subprocess.run(command, text=True, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print('ERROR:', ' '.join(command), exc, flush=True)
        return None


def restart_managed(home=Path.home()):
    if os.geteuid()==0:
        raise ValueError('Run as the desktop user, not root')
    errors=[];count=0;skipped=0
    for unit in (*USER_UNITS,*SYSTEM_UNITS):
        system=unit in SYSTEM_UNITS
        path=(Path('/etc/systemd/system') if system else home/'.config/systemd/user')/unit
        if path.is_symlink() or not path.is_file():
            print('SKIP:',unit,'(not installed as a regular managed service file)')
            skipped+=1;continue
        # Check the installed service identity, never restart a replacement unit.
        try:
            content=path.read_text(encoding='utf-8',errors='replace')
        except OSError as exc:
            errors.append(unit+': '+str(exc));continue
        if ('bazzite-shortcuts-manager' not in content and
            'Bazzite Toolkit' not in content and 'Bazzite Controller Shortcuts' not in content):
            errors.append(unit+': installed file identity is not recognized');continue
        prefix=['sudo','systemctl'] if system else ['systemctl','--user']
        enabled=call(prefix+['is-enabled','--quiet',unit])
        active=call(prefix+['is-active','--quiet',unit])
        if enabled is None or active is None:
            errors.append(unit+': unable to read service state');continue
        if enabled.returncode!=0 and active.returncode!=0:
            print('SKIP:',unit,'(disabled and stopped; user preference preserved)')
            skipped+=1;continue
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
    parser=argparse.ArgumentParser(description='Restart installed Bazzite Shortcuts services')
    parser.add_argument('--restart-managed',action='store_true',required=True)
    args=parser.parse_args()
    try:sys.exit(restart_managed())
    except (ValueError,OSError) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
