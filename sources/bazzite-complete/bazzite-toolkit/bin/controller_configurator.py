#!/usr/bin/env python3
"""Guided HID/evdev controller bindings editor. Editing never runs actions.
Edits only user JSON, creates backups, validates config and restarts the active reader.
"""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HOME=Path.home()
BIN=HOME/'.local/share/bazzite-shortcuts-manager/bin'
CUSTOM_BIN=HOME/'.local/share/bazzite-shortcuts-manager/actions'
BASE=HOME/'.config/bazzite-shortcuts-manager/controllers'
STEAM_ONLY=BASE/'steam.json'
STEAM_BUTTONS=('QAM','L4','L5','R4','R5','A','B','X','Y','VIEW','MENU','LB','RB','LT','RT','L3','R3','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT')
GENERIC_BUTTONS=('MOD','MENU','L1','R1','L2','R2','L3','R3','A','B','X','Y','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT')
CRITICAL={
 'target:builtin:DisplayManagerRestart':6500, 'force-quit-game':1200, 'refresh-steam-ui':1600, 'restart-steam':2500,
 'restart-gamescope':3000, 'poweroff':3500, 'reboot':3500,
 'suspend':2800, 'desktop-mode':2800, 'session-plasma':2800, 'session-game':2800,
 'target:builtin:SteamQuitGame':1200, 'target:builtin:SteamRefresh':1600,
 'target:builtin:SteamRestart':2500, 'target:builtin:GamescopeRestart':3000,
 'target:builtin:PowerOff':3500, 'target:builtin:PowerReboot':3500,
 'target:builtin:PowerSuspend':2800, 'target:builtin:PlasmaDesktop':2800,
 'target:builtin:SteamGameMode':2800,
}
STEAM_READER=(BIN/'steam_hid.py',BIN/'steam-controller-reader.py')
GENERIC_READER=BIN/'bazzite-controller-gamepads.py'


def choose(msg,options):
    print('\n'+msg)
    for i, opt in enumerate(options,1):print(f' {i}. {opt}')
    while True:
        val=input('Number: ').strip()
        if val.isdigit() and 1<=int(val)<=len(options):return int(val)-1
        print('Invalid number')


def ask(msg,default=None,required=False):
    while True:
        suffix=f' [{default}]' if default is not None else ''
        val=input(msg+suffix+': ').strip()
        if val:return val
        if default is not None:return str(default)
        if not required:return ''
        print('This field is required')


def yesno(msg,default=False):
    return ask(msg+' (y/n)','y' if default else 'n').lower() in ('y','yes')


def active(unit):
    try:return subprocess.run(['systemctl','--user','is-active','--quiet',unit],timeout=3).returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def steam_config():
    if active('bazzite-controller-steam.service') or (BASE/'steam.json').exists():
        return BASE/'steam.json','bazzite-controller-steam.service', next((p for p in STEAM_READER if p.exists()),STEAM_READER[0])
    return STEAM_ONLY,'bazzite-controller-steam.service',next((p for p in STEAM_READER if p.exists()),STEAM_READER[1])


def target(which):
    if which=='steam':
        f,svc,reader=steam_config();return f,svc,reader,'bindings'
    return BASE/'generic.json','bazzite-controller-gamepads.service',GENERIC_READER,which


def find_entries(doc,which):
    if which=='steam':return doc['bindings']
    return doc['profiles'][which]


def minimum_hold_ms(action):
    if action.startswith(('user-', 'screen:', 'target:profile:', 'target:hdr:')):
        return 1800
    return CRITICAL.get(action, 100)


def validate_basic(doc,which):
    if not isinstance(doc,dict) or not isinstance(doc.get('actions'),dict):raise ValueError('Missing actions')
    entries=find_entries(doc,which)
    if not isinstance(entries,list):raise ValueError('Missing shortcut list')
    allowed=set(STEAM_BUTTONS if which=='steam' else GENERIC_BUTTONS)
    unique=set()
    identities=set()
    for item in entries:
        uid=item.get('sync_id')
        if uid is not None:
            if not isinstance(uid,str) or not re.fullmatch(r'[0-9a-f]{32}',uid) or uid in identities:
                raise ValueError('Invalid or duplicate synchronized mapping identity')
            identities.add(uid)
        buttons=item.get('buttons',[])
        if len(buttons) not in (2,3) or len(buttons)!=len(set(buttons)) or not set(buttons)<=allowed:
            raise ValueError('Invalid buttons: '+str(buttons))
        name=item.get('action')
        if name not in doc['actions']:raise ValueError('Unknown action: '+str(name))
        hold=item.get('hold_ms',0)
        if type(hold) is not int or not 100<=hold<=15000:raise ValueError('Hold must be 100–15000 ms')
        minimum=minimum_hold_ms(name)
        if hold < minimum:raise ValueError(f'Hold too short for {name}: minimum {minimum}ms')
        # A physical chord can belong to only one action, regardless of hold.
        key=frozenset(buttons)
        if key in unique:raise ValueError('Duplicate combination: '+str(buttons))
        unique.add(key)
        cool=item.get('cooldown_ms',1000)
        if type(cool) is not int or not 0<=cool<=60000:raise ValueError('Invalid cooldown')
    # Exact combinations must be unique. A two-button combination is allowed
    # to overlap with a three-button combination; the reader handles priority.


def validate_with_reader(doc,which,reader):
    validate_basic(doc,which)
    if not reader.is_file():
        raise RuntimeError('Reader is not yet installed: '+str(reader))
    # Validate temporary JSON using the exact same reader as the service.
    with tempfile.NamedTemporaryFile('w',suffix='.json',encoding='utf-8',delete=False) as fh:
        name=fh.name; json.dump(doc,fh,ensure_ascii=False)
    try:
        p=subprocess.run(['/usr/bin/python3',str(reader),'--check','--config',name],capture_output=True,text=True,timeout=15)
        if p.returncode:raise ValueError('Reader validation failed:\n'+(p.stderr or p.stdout)[-1600:])
    finally:os.unlink(name)


def save(doc,path,svc,reader,which):
    validate_with_reader(doc,which,reader)
    stamp=time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid())
    backup=path.with_name(path.name+'.bak-'+stamp)
    backup.write_bytes(path.read_bytes());os.chmod(backup,0o600)
    try:
        old_backups=sorted(path.parent.glob(path.name+'.bak-*'),key=lambda p:p.stat().st_mtime,reverse=True)
        for stale in old_backups[5:]:
            if stale.is_file() and not stale.is_symlink():stale.unlink(missing_ok=True)
    except OSError:
        pass
    with tempfile.NamedTemporaryFile('w',suffix='.json',dir=path.parent,delete=False,encoding='utf-8') as fh:
        tmp=fh.name;json.dump(doc,fh,indent=2,ensure_ascii=False);fh.write('\n')
    os.chmod(tmp,0o600);os.replace(tmp,path)
    print('Backup:',backup)
    print('Saved:',path)
    if active(svc):
        p=subprocess.run(['systemctl','--user','restart',svc],capture_output=True,text=True)
        if p.returncode:
            print('WARNING: reader restart failed. Previous configuration restored.',file=sys.stderr)
            path.write_bytes(backup.read_bytes());os.chmod(path,0o600)
            subprocess.run(['systemctl','--user','restart',svc],capture_output=True)
            raise RuntimeError(p.stderr[-500:])
        print('Reader restarted:',svc)
    else:print('Reader is inactive; configuration will be used at its next start.')


def display_button(button, which):
    if which=='dualsense' and button=='MOD':return 'CREATE'
    if which=='dualshock4' and button=='MOD':return 'SHARE'
    if which=='dualsense':return {'A':'✕ CROSS','B':'◯ CIRCLE','X':'□ SQUARE','Y':'△ TRIANGLE','MENU':'OPTIONS'}.get(button,button)
    if which=='xbox':return {'MOD':'VIEW','L1':'LB','R1':'RB','L2':'LT','R2':'RT'}.get(button,button)
    return button


def normalize_button(button, which):
    b=button.strip().upper()
    if which=='steam':return {'...':'QAM','•••':'QAM'}.get(b,b)
    return {'CREATE':'MOD','SHARE':'MOD','VIEW':'MOD','LB':'L1','RB':'R1','LT':'L2','RT':'R2','CROSS':'A','CIRCLE':'B','SQUARE':'X','TRIANGLE':'Y'}.get(b,b)


def show(entries,which):
    for i,b in enumerate(entries,1):
        status='ON ' if b.get('enabled',True) else 'OFF'
        print(f'{i:2}. {status}  {" + ".join(display_button(v,which) for v in b["buttons"]):22}  {b["hold_ms"]/1000:.2f}s  '
              f'{b.get("name",b["action"])} ({b["action"]})')


def select_action(doc):
    names=list(doc['actions'])
    idx=choose('Choose action:',names+['Choose an imported custom action'])
    if idx<len(names):return names[idx]
    slug=ask('Short action ID (e.g. lights)',required=True).lower().replace(' ','-')
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,40}',slug):raise ValueError('Invalid action ID')
    key='user-'+slug
    if key in doc['actions']:raise ValueError('Action already exists')
    filename=ask('Executable script filename in ~/.local/share/bazzite-shortcuts-manager/actions (e.g. lights.sh)',required=True)
    path=CUSTOM_BIN/filename
    if path.name!=filename or path.is_symlink() or not path.is_file() or not os.access(path,os.X_OK):
        raise ValueError('Script must exist in the dedicated actions directory and be executable')
    if path.resolve().parent!=CUSTOM_BIN.resolve():raise ValueError('Script is outside the dedicated actions directory')
    doc['actions'][key]=[str(path)]
    print('Custom action:',key,'->',path)
    return key


def edit_binding(doc,which,original=None):
    current=original or {}
    buttons_allowed=STEAM_BUTTONS if which=='steam' else GENERIC_BUTTONS
    print('Allowed buttons:', ', '.join(display_button(b,which) for b in buttons_allowed))
    while True:
        raw=ask('Buttons separated by +', ' + '.join(display_button(b,which) for b in current.get('buttons',[])) or None,required=True)
        bs=[normalize_button(b,which) for b in raw.split('+')]
        if len(bs) in (2,3) and len(bs)==len(set(bs)) and set(bs)<=set(buttons_allowed):break
        print('Use only listed buttons, 2–3 buttons')
    action=select_action(doc) if not original or yesno('Change action?',False) else original['action']
    default_name=current.get('name',action)
    if original is None and action.startswith('target:'):
        from bsm_action_registry import target_catalog
        default_name=next((target['label'] for target in target_catalog()
                           if target['target']==action[7:]),action)[:70]
    default_hold=max(int(current.get('hold_ms',350)),minimum_hold_ms(action))
    hold=int(ask('Hold duration (milliseconds)',default_hold))
    cooldown=int(ask('Cooldown (milliseconds)',current.get('cooldown_ms',1200)))
    new={
      'name':ask('Shortcut name',default_name),
      'buttons':bs,
      'action':action,
      'hold_ms':hold,
      'cooldown_ms':cooldown,
      'enabled':yesno('Enable shortcut?',current.get('enabled',True)),
    }
    return new


def interactive():
    if not sys.stdin.isatty():raise RuntimeError('Use an interactive terminal (Konsole or SSH with a TTY).')
    while True:
        idx=choose('=== CONTROLLER SHORTCUTS EDITOR ===', ['Steam Controller','DualSense','DualShock 4','Xbox','Exit'])
        if idx==4:return
        which=['steam','dualsense','dualshock4','xbox'][idx]
        path,svc,reader,_=target(which)
        if not path.exists():print('This controller profile is not installed:',path);continue
        doc=json.loads(path.read_text(encoding='utf-8'))
        entries=find_entries(doc,which)
        while True:
            print('\nPROFILE:',which,'| file:',path)
            show(entries,which)
            action=choose('Action:', ['Add shortcut','Edit shortcut','Toggle enabled','Remove shortcut','Validate configuration','Physical input test (no actions)','Back'])
            if action==6:break
            if action==4:
                try:validate_with_reader(doc,which,reader);print('Configuration valid')
                except (RuntimeError,ValueError) as exc:print('Error:',exc)
                continue
            if action==5:
                print('Safe dry-run (no actions executed):')
                print('  bash ~/.local/share/bazzite-shortcuts-manager/controllers/controller-dry-run.sh 45')
                continue
            before=copy.deepcopy(doc)
            try:
                if action==0:entries.append(edit_binding(doc,which))
                elif action in (1,2,3):
                    i=choose('Choose shortcut:',[x.get('name',x['action']) for x in entries])
                    if action==1:entries[i]=edit_binding(doc,which,entries[i])
                    elif action==2:entries[i]['enabled']=not entries[i].get('enabled',True)
                    elif action==3:
                        if not yesno('Confirm deletion?',False):continue
                        entries.pop(i)
                validate_with_reader(doc,which,reader)
                if not yesno('Save changes?',True):
                    doc=before;entries=find_entries(doc,which);continue
                save(doc,path,svc,reader,which)
            except (ValueError,RuntimeError,IndexError) as exc:
                print('NOT SAVED:',exc)
                doc=before
            entries=find_entries(doc,which)


def main():
    if len(sys.argv)>1 and sys.argv[1] in ('--help','-h','guida'):
        print('Usage: ~/.local/share/bazzite-shortcuts-manager/bin/controller-shortcuts-config [--check]\nChoose a controller, then add or edit bindings and actions.\nCustom actions require an imported executable in the actions directory.\nThe editor backs up, validates and restarts only the active reader.');return
    if len(sys.argv)>1 and sys.argv[1]=='--check':
        for which in ('steam','dualsense','dualshock4','xbox'):
            path,_,reader,_=target(which)
            if path.exists():
                d=json.loads(path.read_text())
                validate_with_reader(d,which,reader)
                print('OK',which,path)
        return
    interactive()


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,RuntimeError,KeyboardInterrupt,json.JSONDecodeError) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
