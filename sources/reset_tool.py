#!/usr/bin/env python3
"""Preview, reset, or fully uninstall resources managed by Bazzite Shortcuts Manager.

RESET: remove managed services, runtimes, plugin and configurations while retaining
       the permanently installed KDE application and its launcher.
UNINSTALL: do all of RESET, then remove the permanent application and KDE launcher.

Shared system packages, SSH server/firewall settings, Steam, Decky Loader, and
unrelated users' files are deliberately outside the removal scope.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import wake_on_controller
import wake_on_lan
import host_dependencies

from release_manager import KEYBOARD_UNITS

USER_UNITS = (
    'bazzite-controller-steam.service',
    'bazzite-controller-gamepads.service',
    'bazzite-shortcuts-lan.service',
)
SYSTEM_UNITS = (
    *KEYBOARD_UNITS,
    'bazzite-shortcuts-ydotoold.service',
)
APP_ID = 'org.bazzite.ShortcutsManager'


def managed_launcher(home: Path) -> bool:
    """Don't remove an unrelated desktop shortcut occupying the same filename."""
    desktop = home/'.local/share/applications/bazzite-shortcuts-manager.desktop'
    if not desktop.is_file() or desktop.is_symlink():
        return False
    try:
        return 'X-Bazzite-Shortcuts-Manager=true' in desktop.read_text(encoding='utf-8',errors='replace')
    except OSError:
        return False


def managed_app(home: Path) -> bool:
    """Only consider the permanent directory ours with verified app identity."""
    app = home/'.local/opt/bazzite-shortcuts-manager/Bazzite-Shortcuts-Manager.pyz'
    if not app.is_file() or app.is_symlink():
        return False
    try:
        with zipfile.ZipFile(app) as archive:
            metadata=json.loads(archive.read('release.json'))
            return isinstance(metadata,dict) and metadata.get('app_id')==APP_ID
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return False


def files_for_user(home: Path, *, uninstall: bool = False) -> list[Path]:
    # BSM Remote's installed assets, pairing records, and imported TLS copies
    # are kept under the same owned roots. The original certificate remains
    # at its provider's path outside the installation.
    paths = [home/'.config/bazzite-shortcuts-manager',
             home/'.local/share/bazzite-shortcuts-manager',
             home/'.cache/bazzite-shortcuts-manager']
    units = home/'.config/systemd/user'
    for unit in USER_UNITS:
        paths.extend((units/unit, units/'default.target.wants'/unit))
    if uninstall:
        permanent = home/'.local/opt/bazzite-shortcuts-manager'
        owned_app = managed_app(home)
        # Avoid removing unrelated user data in a repurposed installation path.
        # Remove only our dedicated directory, never the parent ~/.local/opt.
        if owned_app:
            paths.append(permanent)
        if managed_launcher(home):
            paths.append(home/'.local/share/applications/bazzite-shortcuts-manager.desktop')
        if owned_app or managed_launcher(home):
            icon_dir=home/'.local/share/icons/hicolor/256x256/apps'
            paths.append(icon_dir/'bazzite-shortcuts-manager.png')
            if icon_dir.is_dir() and not icon_dir.is_symlink():
                for icon in icon_dir.glob('bazzite-shortcuts-manager-*.png'):
                    if re.fullmatch(r'bazzite-shortcuts-manager-[0-9a-f]{12}\.png', icon.name):
                        paths.append(icon)
    return [p for p in dict.fromkeys(paths) if p.exists() or p.is_symlink()]


def owned_decky_plugin(home: Path) -> Path | None:
    """Only remove our exact plugin ID, never Decky Loader or another plugin."""
    base = home/'homebrew/plugins'
    path = base/'BazziteShortcutsManager'
    if base.is_symlink() or path.is_symlink() or not path.is_dir():
        return None
    identity = path/'plugin.json'
    if identity.is_symlink() or not identity.is_file():
        return None
    try:
        info=json.loads(identity.read_text(encoding='utf-8'))
        if isinstance(info,dict) and info.get('name') == 'BazziteShortcutsManager':
            return path
    except (OSError, ValueError, TypeError):
        pass
    return None


def files_for_admin(username: str) -> list[Path]:
    return [Path('/usr/local/libexec/bazzite-shortcuts-manager/keyboard_hotkeys.py'),
            *(Path('/etc/systemd/system')/unit for unit in SYSTEM_UNITS),
            *(Path('/etc/systemd/system')/(unit+'.d')/'zzzz-bazzite-shortcuts.conf' for unit in SYSTEM_UNITS),
            *(Path('/etc/systemd/system/multi-user.target.wants')/unit for unit in SYSTEM_UNITS),
            Path('/etc/sudoers.d')/('bazzite-shortcuts-power-'+username),
            Path('/etc/sudoers.d')/('bazzite-shortcuts-display-manager-'+username)]


def admin_removals(username):
    paths=[]
    for path in files_for_admin(username):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except PermissionError:
            # The exact per-user sudoers entry can be inaccessible until sudo.
            if path.parent!=Path('/etc/sudoers.d'):
                raise
        paths.append(path)
    return paths


def execute(*args: str) -> bool:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print('WARNING:', ' '.join(args), exc, flush=True)
        return False
    if result.returncode and 'not loaded' not in result.stderr.lower():
        print('WARNING:', ' '.join(args), (result.stderr or result.stdout)[:250].strip(), flush=True)
    return result.returncode == 0


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    print('Removed:',path,flush=True)


def remove_decky_plugin(path: Path | None, home: Path) -> bool:
    if path is None:
        return True
    if not path.is_dir() or path.is_symlink() or owned_decky_plugin(home) != path:
        raise ValueError('The installed Decky plugin changed; refusing to remove an unverified directory')
    if os.access(path,os.W_OK) and os.access(path.parent,os.W_OK):
        remove_path(path)
    elif not execute('sudo','rm','-rf','--',str(path)):
        return False
    # Refresh just the plugin loader, never Steam or the display manager.
    if subprocess.run(['systemctl','--user','is-active','--quiet','plugin_loader.service'],
                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
        execute('systemctl','--user','restart','plugin_loader.service')
    elif subprocess.run(['systemctl','is-active','--quiet','plugin_loader.service'],
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
        execute('sudo','systemctl','restart','plugin_loader.service')
    print('Decky plugin removed; Decky Loader was preserved.',flush=True)
    return True


def remove_shell_path(home: Path) -> None:
    """Remove only the exact Bash PATH stanza installed by the Manager.

    The stanza can move within .bashrc after users edit their configuration;
    do not require it to be the first line, and do not erase unrelated text.
    """
    rc = home/'.bashrc'
    if not rc.is_file() or rc.is_symlink():
        return
    block = ('# >>> BAZZITE SHORT SSH COMMANDS >>>\n'
             'case ":$PATH:" in *":$HOME/.local/share/bazzite-shortcuts-manager/bin:"*) ;; *) export PATH="$HOME/.local/share/bazzite-shortcuts-manager/bin:$PATH" ;; esac\n'
             '# <<< BAZZITE SHORT SSH COMMANDS <<<\n')
    source = rc.read_text(encoding='utf-8')
    if block not in source:
        if '# >>> BAZZITE SHORT SSH COMMANDS >>>' in source:
            print('WARNING: Managed Bash PATH stanza was modified; review ~/.bashrc manually.',flush=True)
        return
    content = source.replace(block, '', 1)
    fd,tmp = tempfile.mkstemp(dir=home,prefix='.bsm-rc-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            f.write(content)
        os.chmod(tmp,rc.stat().st_mode & 0o777)
        os.replace(tmp,rc)
        print('Removed Manager PATH entry from ~/.bashrc',flush=True)
    finally:
        Path(tmp).unlink(missing_ok=True)


def preview(mode: str, home: Path, username: str, dependencies=None) -> str:
    uninstall = mode == 'uninstall'
    files = files_for_user(home,uninstall=uninstall)
    admin = admin_removals(username)
    decky = owned_decky_plugin(home)
    lines = [f'Bazzite Shortcuts Manager — {"FULL UNINSTALL" if uninstall else "COMPONENT RESET"} preview',
             'Managed user services: '+', '.join(USER_UNITS),
             'Managed system services: '+', '.join(SYSTEM_UNITS),
             'The Manager may remove saved profiles, LAN credentials, custom actions and installed controller scripts.',
             'Paths scheduled for removal:']
    lines += ['  '+str(path) for path in files+admin]
    if wake_on_controller.cleanup_pending(wake_on_controller.Host(), home, os.getuid()):
        lines.append('Restore previous Wake-on-Controller settings and remove Manager USB wake rules.')
    if wake_on_lan.records(home):
        lines.append('Restore previous Wake-on-LAN settings in managed Ethernet profiles.')
    if decky:
        lines.append('  '+str(decky)+' (verified Manager Decky plugin)')
    if uninstall and (home/'.local/opt/bazzite-shortcuts-manager').exists() and not managed_app(home):
        lines.append('WARNING: Unverified application folder detected. It will NOT be removed automatically: '+str(home/'.local/opt/bazzite-shortcuts-manager'))
    if not files and not admin and not decky:
        lines.append('  (no managed files found)')
    if not uninstall:
        lines.append('PRESERVED: the permanent KDE app, KDE shortcut and its icon, if installed.')
    else:
        lines.append('REMOVED: the permanent KDE app, its managed launcher and icon, if present.')
    if dependencies is not None:
        lines.append(host_dependencies.description(dependencies))
    else:
        lines.append('Existing system packages and SSH service and firewall settings will be kept.')
    lines.append('Decky Loader, Steam, KDE Plasma and unrelated files will be kept.')
    lines.append('No change has been made. This operation cannot be undone after confirmation.')
    return '\n'.join(lines)


def apply(mode: str, home: Path, username: str, *, dependencies=None, include_unknown=False) -> int:
    uninstall = mode == 'uninstall'
    user_paths = files_for_user(home,uninstall=uninstall)
    admin_paths = admin_removals(username)
    decky = owned_decky_plugin(home)
    failed=[]
    if admin_paths and not execute('sudo','-v'):
        print('Administrator authentication failed; nothing was removed.',file=sys.stderr)
        return 2
    try:
        wake_on_controller.cleanup(home)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print('Wake-on-Controller cleanup failed. Removal stopped before deleting components:', exc, file=sys.stderr)
        return 1
    try:
        wake_on_lan.cleanup(home)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print('Wake-on-LAN cleanup failed. Removal stopped before deleting components:', exc, file=sys.stderr)
        return 1
    for unit in USER_UNITS:
        # Only managed unit files will be disabled; don't interfere with an
        # unrelated service if a unit of that name is no longer installed.
        if (home/'.config/systemd/user'/unit).exists():
            if not execute('systemctl','--user','disable','--now',unit):
                failed.append('disable user service '+unit)
    for unit in SYSTEM_UNITS:
        if (Path('/etc/systemd/system')/unit).exists():
            if not execute('sudo','systemctl','disable','--now',unit):
                failed.append('disable system service '+unit)
    if failed:
        print('Removal stopped before deleting files: '+', '.join(failed),file=sys.stderr)
        return 1
    if dependencies is not None:
        if not uninstall:
            raise ValueError('Dependency removal requires a full uninstall.')
        host_dependencies.remove(home,dependencies,include_unknown=include_unknown)
    try:
        remove_shell_path(home)
    except OSError as exc:
        failed.append('shell PATH: '+str(exc))
    try:
        if not remove_decky_plugin(decky,home):
            failed.append('Decky plugin')
    except (OSError,ValueError) as exc:
        failed.append('Decky plugin: '+str(exc))
    for path in user_paths:
        try:
            remove_path(path)
        except OSError as exc:
            failed.append(str(path)+': '+str(exc))
    for path in admin_paths:
        if not execute('sudo','rm','-f','--',str(path)):
            failed.append(str(path))
    execute('systemctl','--user','daemon-reload')
    if admin_paths:
        execute('sudo','systemctl','daemon-reload')
    if uninstall:
        # Plasma can retain removed applications in its menu cache until
        # the KDE service index is rebuilt. Never restart Plasma/SDDM here.
        kde_index=shutil.which('kbuildsycoca6') or shutil.which('kbuildsycoca5')
        if kde_index:
            if not execute(kde_index,'--noincremental'):
                print('WARNING: KDE menu index could not be refreshed; a new Plasma login may be needed.',flush=True)
        else:
            print('NOTE: KDE menu index tool not available; the launcher may disappear after the next Plasma login.',flush=True)
    if failed:
        print('INCOMPLETE: The following items need manual attention:',file=sys.stderr)
        for item in failed:print('  - '+item,file=sys.stderr)
        return 1
    if uninstall:
        print('FULL UNINSTALL COMPLETE. All detected Manager components, plugin, permanent KDE application, launcher and icon were removed.')
    else:
        print('COMPONENT RESET COMPLETE. The permanent KDE application and its launcher remain installed and can be used to reinstall components.')
    print('Decky Loader, KDE Plasma and Steam were preserved.')
    return 0


def main() -> int:
    parser=argparse.ArgumentParser(description='Preview, reset or uninstall Bazzite Shortcuts Manager')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--preview',action='store_true')
    group.add_argument('--reset',action='store_true')
    group.add_argument('--uninstall',action='store_true')
    parser.add_argument('--mode',choices=['reset','uninstall'],default='reset',
                        help='Preview scope; used only with --preview')
    parser.add_argument('--remove-dependencies',action='store_true')
    args=parser.parse_args()
    if os.geteuid()==0:
        raise SystemExit('Run as the desktop user, without sudo.')
    if not args.preview and args.mode!='reset':
        parser.error('--mode is for --preview only')
    mode = ('uninstall' if args.uninstall else 'reset') if not args.preview else args.mode
    if args.remove_dependencies and mode != 'uninstall':
        parser.error('Dependency removal requires a full uninstall.')
    home=Path.home()
    username=pwd.getpwuid(os.getuid()).pw_name
    dependencies = host_dependencies.plan(home) if args.remove_dependencies else None
    print(preview(mode,home,username,dependencies),flush=True)
    if args.preview or not (args.reset or args.uninstall):
        return 0
    required='UNINSTALL' if mode=='uninstall' else 'RESET'
    if input(f'Type {required} to confirm: ').strip()!=required:
        print('Cancelled; no changes made.')
        return 1
    include_unknown = False
    if dependencies and dependencies['unknown']:
        include_unknown = input('To also unlayer the packages marked unknown above, type REMOVE UNKNOWN. Press Enter to keep them: ').strip()=='REMOVE UNKNOWN'
    from release_manager import installation_lock
    try:
        with installation_lock():
            return apply(mode,home,username,dependencies=dependencies,include_unknown=include_unknown)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
