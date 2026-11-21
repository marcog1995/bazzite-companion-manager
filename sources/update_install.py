#!/usr/bin/env python3
"""Apply a locally selected, validated full release update in a visible terminal.

The existing service/script/configuration paths are kept intact.  Only the
KDE application copy is placed in ~/.local/opt/bazzite-shortcuts-manager.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

import release_manager as release

HOME=Path.home()
CONF=HOME/'.config/bazzite-shortcuts-manager'
APP=HOME/'.local/share/bazzite-shortcuts-manager'
ALLOWED={'ssh','clipboard','audio','displays','session','steam','power','system','lan-web','keyboard','display-manager','decky','controller-runtime'}


def installed_components():
    """Reconcile the component manifest and files/units actually installed."""
    manifest=CONF/'components.json'
    try:
        data=json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
    except (OSError,ValueError,TypeError):data={}
    recorded=data.get('components',[]) if isinstance(data,dict) else []
    selection={c for c in recorded if isinstance(c,str) and c in ALLOWED} if isinstance(recorded,list) else set()
    # An installation manifest can become stale when a user removes optional
    # modules manually. Never reactivate LAN, Decky or hotkey readers solely
    # because their old manifest entries remain.
    observed_optional = {
        'lan-web': (HOME/'.config/systemd/user/bazzite-shortcuts-lan.service').is_file(),
        'keyboard': Path('/etc/systemd/system/bazzite-audio-hotkey.service').is_file(),
        'decky': False,
        'controller-runtime': False,
        'display-manager': (CONF/'display-manager-installed.json').is_file(),
    }
    selection={c for c in selection if c not in observed_optional or observed_optional[c]}
    scripts={
        'clipboard':'clipboard-ssh','audio':'audio-control','displays':'display-profiles',
        'session':'session-switch','steam':'steam-ssh','power':'power-ssh',
        'system':'system-control',
    }
    for c,name in scripts.items():
        if (APP/'bin'/name).is_file():selection.add(c)
    if (HOME/'.config/systemd/user/bazzite-shortcuts-lan.service').is_file():selection.add('lan-web')
    if Path('/etc/systemd/system/bazzite-audio-hotkey.service').is_file():selection.add('keyboard')
    controller=(APP/'bin/steam_hid.py').is_file() and (APP/'bin/bazzite-controller-gamepads.py').is_file()
    controller|=(HOME/'.config/systemd/user/bazzite-controller-steam.service').is_file()
    if controller:selection.add('controller-runtime')
    bashrc=HOME/'.bashrc'
    try:
        if ((APP/'bin/bsm-action').is_file() and bashrc.is_file() and not bashrc.is_symlink() and
            '# >>> BAZZITE SHORT SSH COMMANDS >>>' in bashrc.read_text(encoding='utf-8')):
            selection.add('ssh')
    except OSError:pass
    decky=HOME/'homebrew/plugins/BazziteShortcutsManager'
    identity=decky/'plugin.json'
    try:
        if (not decky.is_symlink() and not identity.is_symlink() and
            json.loads(identity.read_text(encoding='utf-8')).get('name')=='BazziteShortcutsManager'):
            selection.add('decky')
            selection.add('controller-runtime')
    except (OSError,ValueError,TypeError):pass
    return sorted(selection)


def current_minimum():
    """Installed release baseline, accounting for an older installed backend.

    When bootstrapping the first ZIP updater from a newer *portable* .pyz,
    compare the selected ZIP with the installed application/components, not
    only the portable version currently running. A candidate may match that
    portable version but must still upgrade the installed release.
    """
    candidates=[]
    stable=release.installed_version()
    if stable:candidates.append(stable)
    version_file=CONF/'version'
    try:
        recorded=version_file.read_text().strip()
        release.version_tuple(recorded)
        candidates.append(recorded)
    except (OSError,ValueError):pass
    return min(candidates,key=release.version_tuple) if candidates else release.VERSION


def inspect_package(path):
    """Accept either a complete release ZIP or a verified Manager PYZ."""
    path=Path(path)
    try:
        return {**release.inspect_archive(path),'kind':'zip'}
    except ValueError as zip_err:
        try:
            meta=release.inspect_pyz(path)
            return {**meta,'kind':'pyz','member':path.name,'size':path.stat().st_size}
        except (ValueError,OSError):
            raise zip_err


def preview(path,mode):
    if mode!='manager':raise ValueError('Only full Manager updates are supported')
    info=inspect_package(path)
    current=current_minimum()
    incoming=release.version_tuple(info['version'])
    comparison=(incoming>release.version_tuple(current)) - (incoming<release.version_tuple(current))
    if incoming<release.version_tuple(release.VERSION):
        raise ValueError('The selected package is older than the Manager currently running ('+release.VERSION+').')
    if comparison<0:
        raise ValueError('The selected release must not be older than the installed Manager/components ('+current+').')
    parts=installed_components()
    return {'version':info['version'],'currentVersion':current,'scope':'manager',
            'fullUpdate':True,'components':parts,'kind':info.get('kind','zip'),
            'description':'Complete Manager update: update the permanent KDE app and every installed component, including installed Decky and LAN Web.'}


def apply(package,mode,restart_port=0,restart_secret="",restart_token=""):
    if os.geteuid()==0:raise ValueError('Launch the update as your desktop user, not root')
    plan=preview(package,mode)
    print('Bazzite Shortcuts Manager update',flush=True)
    print('Current version:',plan['currentVersion'],'New version:',plan['version'])
    print('Mode:',plan['description'])
    print('Previously installed modules:',', '.join(plan['components']) or '(none)')
    print('Configuration, actions, scripts and service paths are preserved.')
    with tempfile.TemporaryDirectory(prefix='bsm-release-') as workspace:
        directory=Path(workspace)
        candidate=directory/'candidate.pyz'
        if plan.get('kind')=='pyz':
            import shutil
            shutil.copyfile(package,candidate)
            release.inspect_pyz(candidate)
        else:
            release.extract_app_from_archive(package,candidate)
        source=directory/'source'
        release.extract_payload(candidate,source)
        # Keep the currently working KDE launch target in place until all
        # selected component upgrades succeed.  User settings are not replaced.
        if plan['fullUpdate']:
            parts=plan['components']
            if parts:
                core=source/'Bazzite-Complete/Bazzite-Toolkit/install-components.py'
                selected=sorted(set(parts)-{'controller-runtime'})
                if not selected:selected=['controller-runtime']
                print('\n=== Update installed action modules and dependencies ===',flush=True)
                subprocess.run([sys.executable,str(core),'--components',','.join(selected),'--upgrade'],check=True)
                if 'controller-runtime' in parts or 'decky' in parts:
                    print('\n=== Update existing controller readers ===',flush=True)
                    subprocess.run(['bash',str(source/'Bazzite-Complete/Bazzite-Controller-Shortcuts/install.sh'),'--upgrade'],check=True)
                if 'decky' in parts:
                    print('\n=== Update installed Decky plugin ===',flush=True)
                    subprocess.run([sys.executable,str(source/'decky_installer.py'),'--upgrade'],check=True)
            print('\n=== Install/update permanent KDE application ===',flush=True)
            installed=release.install_launcher(candidate)
            print(installed['path'],flush=True)
    print('\nSUCCESS: version',plan['version'],'installed.',flush=True)
    if restart_port and restart_secret and restart_token:
        import urllib.error
        body=json.dumps({'token':restart_token}).encode('utf-8')
        request=urllib.request.Request('http://127.0.0.1:'+str(restart_port)+'/api/update/complete',
            data=body,headers={'Content-Type':'application/json',
                               'X-Bazzite-Token':restart_secret},method='POST')
        try:
            with urllib.request.urlopen(request,timeout=6) as response:
                result=json.loads(response.read())
                if response.status!=200:raise ValueError('Restart request failed')
            print('Manager restart requested:',result['message'],flush=True)
        except (OSError,ValueError,KeyError) as exc:
            print('Automatic Manager restart failed:',exc,flush=True)
            print('Close the old Manager window and open Bazzite Shortcuts Manager from KDE.',flush=True)
    return 0


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--apply',type=Path,required=True)
    ap.add_argument('--mode',choices=['manager'],required=True)
    ap.add_argument('--restart-port',type=int,default=0)
    ap.add_argument('--restart-secret',default='')
    ap.add_argument('--restart-token',default='')
    args=ap.parse_args()
    try:return apply(args.apply,args.mode,args.restart_port,args.restart_secret,args.restart_token)
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        print('UPDATE FAILED:',exc,file=sys.stderr)
        print('Existing user configuration was not intentionally cleared. Review the error and retry after resolving it.',file=sys.stderr)
        return 1

if __name__=='__main__':sys.exit(main())
