#!/usr/bin/env python3
"""Remove only user-selected Bazzite Shortcuts components.

An exact, previewable allowlist prevents deleting unrelated applications and
rejects changes that would break an installed dependent component. User mapping
configurations and the permanent KDE application are always preserved.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import wake_on_controller

from release_manager import KEYBOARD_UNITS

HOME=Path.home()
SHARE=HOME/'.local/share/bazzite-shortcuts-manager'
BIN=SHARE/'bin'
CONF=HOME/'.config/bazzite-shortcuts-manager'
USER_UNITS=HOME/'.config/systemd/user'
SYS_UNITS=Path('/etc/systemd/system')
APP_PLUGIN=HOME/'homebrew/plugins/BazziteShortcutsManager'
FEATURES=('ssh','clipboard','audio','displays','session','steam','power','system',
          'lan-web','bsm-remote','keyboard','display-manager','decky','controllers')
SCRIPTS={
  'clipboard':('clipboard-ssh','clipboard_bridge.py'),
  'audio':('audio-control',),
  'displays':('display-ssh','display-profiles','display_profiles.py','display_audio.py'),
  'session':('session-switch',),
  'steam':('steam-ssh','steam-actions.py'),
  'power':('power-ssh',),
  'system':('system-control',),
  'controllers':('steam_hid.py','bazzite-controller-gamepads.py',
                 'controller-shortcuts-config','controller_configurator.py'),
}
USER_SERVICES={
  'controllers':('bazzite-controller-steam.service','bazzite-controller-gamepads.service'),
  'lan-web':('bazzite-shortcuts-lan.service',),
}
SYSTEM_SERVICES={
  'keyboard':KEYBOARD_UNITS,
  'clipboard':('bazzite-shortcuts-ydotoold.service',),
}
# Decky needs a controller reader to edit the mappings. Other features are
# deliberately independent: removing Audio must not uninstall a controller or
# delete the shortcut that used Audio. That shortcut becomes dormant instead.
REQUIRES={'decky': {'controllers'}}


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def manifest():
    path=CONF/'components.json'
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}

def owned_decky():
    if APP_PLUGIN.is_symlink() or not APP_PLUGIN.is_dir():return False
    marker=APP_PLUGIN/'plugin.json'
    if marker.is_symlink() or not marker.is_file():return False
    try:
        if any((APP_PLUGIN/name).is_symlink() or not (APP_PLUGIN/name).is_file() for name in ('main.py','bridge.py','dist/index.js')):return False
        info=json.loads(marker.read_text(encoding='utf-8'))
        return isinstance(info,dict) and info.get('name')=='BazziteShortcutsManager'
    except (OSError,ValueError):return False

def managed_reader(path):
    """Reader scripts are installed by a separate Bash installer; unlike
    shared component scripts, they are not recorded in components.json.
    """
    if path.is_symlink() or not path.is_file():return False
    try:
        prefix=path.read_text(encoding='utf-8',errors='replace')[:1500]
    except OSError:return False
    marker=('Steam Controller HID shortcut reader' if path.name=='steam_hid.py'
            else 'Bazzite Controller Shortcuts: backend DualSense/Xbox')
    return marker in prefix


def unit_identity(path):
    if path.is_symlink() or not path.is_file():return False
    try:body=path.read_text(encoding='utf-8',errors='replace')
    except OSError:return False
    return ('Bazzite Controller Shortcuts' in body or 'Bazzite Toolkit' in body
            or 'Bazzite Shortcuts Manager - LAN editor' in body)


def installed():
    data=manifest();manifest_parts=set(data.get('components',[]))
    exists=lambda path: path.is_file() and not path.is_symlink()
    found=set()
    for feature,names in SCRIPTS.items():
        if any(exists(BIN/name) for name in names):found.add(feature)
    for feature,units in USER_SERVICES.items():
        if any(exists(USER_UNITS/u) for u in units):found.add(feature)
    for feature,units in SYSTEM_SERVICES.items():
        if any(exists(SYS_UNITS/u) for u in units):found.add(feature)
    for comp in ('display-manager',):
        if comp in manifest_parts:found.add(comp)
    from release_manager import lan_web_installed, managed_ssh_installed
    if not lan_web_installed(HOME):found.discard('lan-web')
    if managed_ssh_installed():found.add('ssh')
    if (CONF/'display-manager-installed.json').is_file():found.add('display-manager')
    if owned_decky():found.add('decky')
    import remote_access
    if remote_access.addon_installed():found.add('bsm-remote')
    if wake_on_controller.cleanup_pending(wake_on_controller.Host(), HOME, os.getuid()):
        found.add('controllers')
    return found


def checked_selection(csv):
    chosen=csv.split(',') if isinstance(csv,str) else []
    if not chosen or any(not x or x not in FEATURES for x in chosen) or len(set(chosen))!=len(chosen):
        raise ValueError('Choose one or more valid components')
    return set(chosen)


def removal_plan(selection):
    current=installed()
    # The managed sudoers file can survive an interrupted installation without
    # a user-visible marker. Allow explicit cleanup of that exact path.
    absent=selection-current-{'display-manager'}
    if absent:
        raise ValueError('Components not installed: '+', '.join(sorted(absent)))
    remains=current-selection
    blocked=[(dep,required) for dep in sorted(remains)
             for required in sorted(REQUIRES.get(dep,set()) & selection)]
    if blocked:
        raise ValueError('Cannot remove '+', '.join(f'{needed} (required by {dependent})' for dependent,needed in blocked)+
                         '. Select the dependent components for removal too.')
    data=manifest();owned=data.get('files',{})
    files=[]
    for part in sorted(selection):
        for name in SCRIPTS.get(part,()):
            p=BIN/name
            if p.exists() or p.is_symlink():
                # Never remove a user-modified or unidentified executable.
                if (p.is_symlink() or not p.is_file() or
                    (owned.get(str(p))!=digest(p) and
                     not (part=='controllers' and name in ('steam_hid.py','bazzite-controller-gamepads.py') and managed_reader(p)))):
                    raise ValueError('Unmanaged or modified file will not be removed: '+str(p))
                files.append(p)
    # Manager shared backend/dispatcher, other module files, user aliases,
    # stored controller profiles, custom actions and KDE launcher are preserved.
    user_services=tuple(u for c in selection if c!='lan-web' for u in USER_SERVICES.get(c,()))
    if selection & {'lan-web','bsm-remote'} and not remains & {'lan-web','bsm-remote'}:
        user_services+=USER_SERVICES['lan-web']
    sys_services=tuple(u for c in selection for u in SYSTEM_SERVICES.get(c,()))
    user_paths=[USER_UNITS/u for u in user_services if (USER_UNITS/u).exists() or (USER_UNITS/u).is_symlink()]
    admin_paths=[SYS_UNITS/u for u in sys_services if (SYS_UNITS/u).exists() or (SYS_UNITS/u).is_symlink()]
    for path in (*user_paths,*admin_paths):
        if not unit_identity(path):
            raise ValueError('Refusing to modify an unverified service unit: '+str(path))
    for u in sys_services:
        drop=SYS_UNITS/(u+'.d')
        override=drop/'zzzz-bazzite-shortcuts.conf'
        if override.exists() or override.is_symlink():
            if override.is_symlink() or not override.is_file() or 'bazzite-shortcuts-manager' not in override.read_text(errors='replace'):
                raise ValueError('Unverified keyboard service override: '+str(override))
            admin_paths.append(override)
    if 'keyboard' in selection:
        lib=Path('/usr/local/libexec/bazzite-shortcuts-manager/keyboard_hotkeys.py')
        if lib.exists() or lib.is_symlink():admin_paths.append(lib)
    if 'controllers' in selection:
        # The reader installer creates an additional dedicated data directory.
        # It is not a settings directory; verify the marker before removing it.
        runtime=SHARE/'controllers'
        marker=runtime/'controller-dry-run.sh'
        if runtime.exists() or runtime.is_symlink():
            if (runtime.is_symlink() or not runtime.is_dir() or marker.is_symlink() or
                not marker.is_file() or 'controller' not in marker.read_text(errors='replace').lower()):
                raise ValueError('Unverified controller support directory: '+str(runtime))
            user_paths.append(runtime)
    if 'bsm-remote' in selection:
        import remote_access
        import remote_sync
        if not remote_access.addon_installed():
            raise ValueError('Unverified BSM Remote installation directory')
        remote_paths = (remote_access.app_directory(), remote_access.SETTINGS, remote_access.DEVICES,
                        remote_access.INVITE, remote_access.ROOT/'remote-acme',
                        remote_access.ROOT/'remote-tls/imported', remote_sync.RECEIPTS,
                        remote_sync.BACKUP)
        for path in remote_paths:
            if path.is_symlink() or path.parent.is_symlink():
                raise ValueError('Symbolic link not accepted: '+str(path))
            if path.exists():
                user_paths.append(path)
    user=pwd.getpwuid(os.getuid()).pw_name
    sudoers_paths=[]
    for c,suffix in (('power','power'),('display-manager','display-manager')):
        if c in selection:
            p=Path('/etc/sudoers.d')/('bazzite-shortcuts-'+suffix+'-'+user)
            # These are the exact managed sudoers names for this user only.
            sudoers_paths.append(p)
    if 'display-manager' in selection:
        marker=CONF/'display-manager-installed.json'
        if marker.exists() or marker.is_symlink():
            user_paths.append(marker)
    return {'selected':sorted(selection),'remaining':sorted(remains),
            'files':sorted(set(files)),'user_services':user_services,
            'system_services':sys_services,'user_paths':user_paths,
            'admin_paths':admin_paths,'sudoers_paths':sudoers_paths,'decky':'decky' in selection}


def preview(plan):
    lines=['SELECTIVE COMPONENT UNINSTALL — PREVIEW',
           'Selected: '+', '.join(plan['selected']),
           'Other installed components kept: '+(', '.join(plan['remaining']) or '(none)'),
           'Files to remove (only files installed by this Manager):']
    paths=[*plan['files'],*plan['user_paths'],*plan['admin_paths'],*plan['sudoers_paths']]
    if plan['decky']:paths.append(APP_PLUGIN)
    lines.extend('  '+str(p) for p in paths) if paths else lines.append('  (no individual files)')
    installed_units = {path.name for path in (*plan['user_paths'], *plan['admin_paths'])}
    for unit in (*plan['user_services'],*plan['system_services']):
        if unit not in installed_units:
            continue
        lines.append('Stop and disable: '+unit)
    if 'ssh' in plan['selected']:
        lines.append('Remove only the Manager Bash PATH integration (not OpenSSH itself).')
    if 'controllers' in plan['selected']:
        lines.append('Restore previous Wake-on-Controller settings and remove Manager USB wake rules.')
    lines += ['PRESERVED: controller mappings, keyboard settings, aliases, custom actions, LAN credentials, shared dependencies and KDE application.',
              'PRESERVED: system packages, SSH server, firewall, Decky Loader, Steam and unrelated files.',
              'This is a preview; no changes have been made.']
    return '\n'.join(lines)


def execute(*args):
    try:
        p=subprocess.run(args,capture_output=True,text=True,timeout=35)
    except (OSError,subprocess.TimeoutExpired) as exc:
        print('ERROR:',*args,exc,file=sys.stderr,flush=True);return False
    if p.returncode:
        print('ERROR:',*args,(p.stderr or p.stdout)[-1000:],file=sys.stderr,flush=True);return False
    return True


def remove_owned(path):
    if path.is_symlink():raise ValueError('Symbolic link not accepted: '+str(path))
    if path.is_file():path.unlink()
    elif path.is_dir():shutil.rmtree(path)
    elif path.exists():raise ValueError('Unexpected managed path: '+str(path))
    print('Removed:',path,flush=True)


def remove_shell_integration():
    # Only remove the exact block created by the installer.
    path=HOME/'.bashrc'
    if path.is_symlink() or not path.is_file():return
    head='# >>> BAZZITE SHORT SSH COMMANDS >>>\n'
    tail='# <<< BAZZITE SHORT SSH COMMANDS <<<\n'
    contents=path.read_text(encoding='utf-8')
    if head not in contents:return
    start=contents.index(head);end=contents.find(tail,start)
    if end<0:raise ValueError('Modified Manager SSH PATH block; leaving it in place')
    end+=len(tail)
    expected=contents[start:end]
    if 'bazzite-shortcuts-manager/bin' not in expected or expected.count('\n')!=3:
        raise ValueError('Modified SSH PATH block; leaving it in place')
    tmp=path.with_name('.bashrc.bsm-uninstall-'+str(os.getpid()))
    try:
        tmp.write_text(contents[:start]+contents[end:],encoding='utf-8')
        tmp.chmod(path.stat().st_mode&0o777)
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)
    print('Removed Manager SSH PATH block',flush=True)


def remove_web_interfaces(plan):
    import remote_access
    import release_manager

    selected, remaining = set(plan['selected']), set(plan['remaining'])
    marker = release_manager.lan_http_marker(HOME)
    if not remaining & {'bsm-remote','lan-web'}:
        marker.unlink(missing_ok=True)
        return
    config = remote_access.settings()
    remove_lan = 'lan-web' in selected
    remove_remote = 'bsm-remote' in selected
    previous_marker = marker.read_bytes() if remove_lan and marker.is_file() else None
    updated = config
    if config.get('enabled') and remove_remote:
        updated = {**config,'enabled':False}
    elif config.get('enabled') and remove_lan and not config.get('remoteOnly'):
        updated = {**config,'remoteOnly':True}

    command = ['systemctl','--user']
    unit = remote_access.UNIT
    running = subprocess.run([*command,'is-active','--quiet',unit],
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode == 0
    disable = (remove_remote and config.get('remoteOnly')) or (remove_lan and not config.get('enabled'))
    try:
        if remove_lan:
            release_manager._atomic_bytes(marker,b'remote-only\n',0o600)
        if updated != config:
            remote_access.write(remote_access.SETTINGS,updated)
        operation = ('disable','--now') if disable else ('restart',) if running else ()
        if operation and not execute(*command,*operation,unit):
            raise ValueError('Could not reload the remaining web interface.')
    except Exception:
        if remove_lan:
            if previous_marker is None:
                marker.unlink(missing_ok=True)
            else:
                release_manager._atomic_bytes(marker,previous_marker,0o600)
        if updated != config:
            remote_access.write(remote_access.SETTINGS,config)
        if running:
            execute(*command,'restart',unit)
        raise


def remove(plan):
    # Recompute plan immediately before any change; do not trust an old preview.
    plan=removal_plan(set(plan['selected']))
    if os.geteuid()==0:raise ValueError('Run as the desktop user, not root')
    admin=bool(plan['admin_paths'] or plan['system_services'] or plan['sudoers_paths'])
    if admin and not execute('sudo','-v'):
        raise ValueError('Administrator authorization failed; nothing removed')
    if 'controllers' in plan['selected']:
        try:
            wake_on_controller.cleanup(HOME)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ValueError(f'Wake-on-Controller cleanup failed. Removal stopped before deleting components: {exc}') from exc
    for unit in plan['user_services']:
        path=USER_UNITS/unit
        if path.is_file() and not path.is_symlink():
            if not execute('systemctl','--user','disable','--now',unit):
                raise ValueError('Unable to stop '+unit+'; not removing its files')
    for unit in plan['system_services']:
        path=SYS_UNITS/unit
        if path.is_file() and not path.is_symlink():
            if not execute('sudo','systemctl','disable','--now',unit):
                raise ValueError('Unable to stop '+unit+'; not removing its files')
    for path in plan['sudoers_paths']:
        # rm needs elevated traversal of sudoers.d. Without recursion it can
        # only unlink the exact managed entry, including a stale symlink.
        if not execute('sudo','rm','-f','--',str(path)):
            raise ValueError('Unable to remove '+str(path))
    if set(plan['selected']) & {'bsm-remote','lan-web'}:
        remove_web_interfaces(plan)
    for path in plan['files']:
        remove_owned(path)
    for path in plan['user_paths']:
        if path.exists() or path.is_symlink():
            remove_owned(path)
    for path in plan['admin_paths']:
        if path.is_symlink():raise ValueError('Refusing administrator deletion of symlink: '+str(path))
        if not execute('sudo','rm','-rf','--',str(path)):
            raise ValueError('Unable to remove '+str(path))
    if 'ssh' in plan['selected']:remove_shell_integration()
    if plan['decky']:
        if not owned_decky():raise ValueError('Plugin identity changed during uninstall')
        if os.access(APP_PLUGIN,os.W_OK) and os.access(APP_PLUGIN.parent,os.W_OK):
            remove_owned(APP_PLUGIN)
        elif not execute('sudo','rm','-rf','--',str(APP_PLUGIN)):
            raise ValueError('Unable to remove Decky plugin')
        if execute('systemctl','--user','is-active','--quiet','plugin_loader.service'):
            execute('systemctl','--user','restart','plugin_loader.service')
        elif subprocess.run(['systemctl','is-active','--quiet','plugin_loader.service'],
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
            execute('sudo','systemctl','restart','plugin_loader.service')
    if plan['user_services']:execute('systemctl','--user','daemon-reload')
    if plan['system_services']:execute('sudo','systemctl','daemon-reload')
    # Manifest accurately reflects removed modules; shared files remain managed.
    data=manifest()
    comps=set(data.get('components',[]))-set(plan['selected'])
    if 'controllers' in plan['selected']:comps.discard('controller-runtime')
    data['components']=sorted(comps)
    files=data.get('files',{})
    for path in plan['files']:files.pop(str(path),None)
    data['files']=files
    manifest_path=CONF/'components.json'
    if manifest_path.is_file() and not manifest_path.is_symlink():
        tmp=CONF/('.components-'+str(os.getpid())+'.tmp')
        try:
            tmp.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
            tmp.chmod(0o600)
            os.replace(tmp,manifest_path)
        finally:tmp.unlink(missing_ok=True)
    print('SUCCESS: selected components removed. Other modules, settings and the KDE launcher are preserved.',flush=True)
    return 0


def main():
    parser=argparse.ArgumentParser(description='Uninstall selected Bazzite components')
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--preview',action='store_true')
    group.add_argument('--apply',action='store_true')
    parser.add_argument('--components',required=True)
    args=parser.parse_args()
    selection=checked_selection(args.components)
    if args.preview:
        print(preview(removal_plan(selection)),flush=True)
        return 0
    from release_manager import installation_lock
    with installation_lock():
        plan=removal_plan(selection)
        print(preview(plan),flush=True)
        return remove(plan)

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,TypeError) as exc:
        print('ERROR:',exc,file=sys.stderr);sys.exit(1)
