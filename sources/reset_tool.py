#!/usr/bin/env python3
"""Preview, reset, or fully uninstall resources managed by Bazzite Shortcuts Manager.

RESET: remove managed services, runtimes, plugin and configurations while retaining
       the permanently installed KDE application and its launcher.
UNINSTALL: do all of RESET, then remove the permanent application and KDE launcher.

External packages and service changes are removable only on explicit request.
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


def managed_launchers(home: Path) -> list[Path]:
    directory = home/'.local/share/applications'
    if directory.is_symlink() or not safe_user_parent(home,directory):
        return []
    launchers = []
    for path in directory.glob('*.desktop'):
        if (not path.stem.lower().startswith(('bazzite-shortcuts-manager','org.bazzite.shortcutsmanager'))
                or path.is_symlink() or not path.is_file()):
            continue
        try:
            if 'X-Bazzite-Shortcuts-Manager=true' in path.read_text(encoding='utf-8',errors='replace').splitlines():
                launchers.append(path)
        except OSError:
            continue
    return launchers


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


def safe_user_parent(home, path):
    parts = path.relative_to(home).parts
    return not any(home.joinpath(*parts[:depth]).is_symlink() for depth in range(1,len(parts)))


def files_for_user(home: Path, *, uninstall: bool = False) -> list[Path]:
    # BSM Remote's installed assets, pairing records, and imported TLS copies
    # are kept under the same owned roots. The original certificate remains
    # at its provider's path outside the installation.
    paths = [home/'.config/bazzite-shortcuts-manager',
             home/'.local/share/bazzite-shortcuts-manager',
             home/'.cache/bazzite-shortcuts-manager']
    units = home/'.config/systemd/user'
    for unit in USER_UNITS:
        paths.extend((units/unit, units/'default.target.wants'/unit,
                      units/(unit+'.d')/'zzzz-bazzite-shortcuts.conf'))
    if uninstall:
        permanent = home/'.local/opt/bazzite-shortcuts-manager'
        owned_app = managed_app(home)
        launchers = managed_launchers(home)
        # Avoid removing unrelated user data in a repurposed installation path.
        # Remove only our dedicated directory, never the parent ~/.local/opt.
        if owned_app:
            paths.append(permanent)
        paths.extend(launchers)
        if owned_app or launchers:
            icon_dir=home/'.local/share/icons/hicolor/256x256/apps'
            paths.append(icon_dir/'bazzite-shortcuts-manager.png')
            if icon_dir.is_dir() and not icon_dir.is_symlink():
                for icon in icon_dir.glob('bazzite-shortcuts-manager-*.png'):
                    if re.fullmatch(r'bazzite-shortcuts-manager-[0-9a-f]{12}\.png', icon.name):
                        paths.append(icon)
    # Unlink owned links without traversing links in their parent directories.
    return [p for p in dict.fromkeys(paths) if safe_user_parent(home,p) and (p.exists() or p.is_symlink())]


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
            *(Path('/run/systemd/system/multi-user.target.wants')/unit for unit in SYSTEM_UNITS),
            Path('/etc/sudoers.d')/('bazzite-shortcuts-power-'+username),
            Path('/etc/sudoers.d')/('bazzite-shortcuts-display-manager-'+username)]


def admin_removals(username):
    paths=[]
    for path in files_for_admin(username):
        if path.parent.is_symlink():
            continue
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
    else:
        return
    print('Removed:',path,flush=True)


def remove_except(path, retained):
    if path in retained:
        return
    if path.is_dir() and not path.is_symlink() and any(item.is_relative_to(path) for item in retained):
        for child in path.iterdir():
            remove_except(child,retained)
        if not any(path.iterdir()):
            path.rmdir()
    else:
        remove_path(path)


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
    content = source.replace(block, '')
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
    import remote_desktop
    uninstall = mode == 'uninstall'
    files = files_for_user(home,uninstall=uninstall)
    admin = admin_removals(username)
    decky = owned_decky_plugin(home)
    lines = [f'Bazzite Shortcuts Manager — {"FULL UNINSTALL" if uninstall else "COMPONENT RESET"} preview',
             'Managed user services: '+', '.join(USER_UNITS),
             'Managed system services: '+', '.join(SYSTEM_UNITS),
             'The Manager may remove saved profiles, LAN credentials, custom actions and installed controller scripts.',
             'Paths scheduled for removal:']
    lines += ['  '+str(path) for path in [*files,*admin,*remote_desktop.capture_permission_files(home)]]
    try:
        if wake_on_controller.cleanup_pending(wake_on_controller.Host(), home, os.getuid()):
            lines.append('Restore previous Wake-on-Controller settings and remove Manager USB wake rules.')
    except (OSError,ValueError) as error:
        lines.append('Wake recovery could not be previewed: '+str(error))
    try:
        if wake_on_lan.records(home):
            lines.append('Restore previous Wake-on-LAN settings in managed Ethernet profiles.')
    except (OSError,ValueError) as error:
        lines.append('Ethernet wake recovery could not be previewed: '+str(error))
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
    if uninstall and host_dependencies.ledger_path(home).exists():
        lines.append('  '+str(host_dependencies.ledger_path(home))+' (dependency ownership record)')
    lines.append('Decky Loader, Steam, KDE Plasma and unrelated files will be kept.')
    lines.append('No change has been made. This operation cannot be undone after confirmation.')
    return '\n'.join(lines)


def apply(mode: str, home: Path, username: str, *, dependencies=None, include_unknown=False) -> int:
    uninstall = mode == 'uninstall'
    if dependencies is not None and not uninstall:
        raise ValueError('Dependency removal requires a full uninstall.')
    user_paths = files_for_user(home,uninstall=uninstall)
    admin_paths = admin_removals(username)
    decky = owned_decky_plugin(home)
    failed, retained = [], set()
    config = home/'.config/bazzite-shortcuts-manager'
    data = home/'.local/share/bazzite-shortcuts-manager'
    def attempt(label, step):
        try:
            if step() is not False:
                return True
            failed.append(label)
        except (OSError,ValueError,ImportError,RuntimeError,subprocess.SubprocessError) as error:
            failed.append(f'{label}: {error}')
        return False

    authorized = not admin_paths or execute('sudo','-v')
    if not authorized:
        if not uninstall:
            print('Administrator authentication failed; nothing was removed.',file=sys.stderr)
            return 2
        failed.append('Administrator authentication failed. Managed system files were kept for retry.')
    wake_ok = attempt('Restore controller wake settings',lambda:
                      wake_on_controller.cleanup(home,continue_on_error=uninstall))
    if not wake_ok:
        retained.add(wake_on_controller.state_file(home))
        if not uninstall:
            print(failed[-1],file=sys.stderr)
            return 1
    if not attempt('Restore Ethernet wake settings',lambda: wake_on_lan.cleanup(home)):
        retained.add(wake_on_lan.state_file(home))
        if not uninstall:
            print(failed[-1],file=sys.stderr)
            return 1
    for unit in USER_UNITS:
        units = home/'.config/systemd/user'
        unit_file = units/unit
        if unit_file in user_paths and unit_file.is_file() and not unit_file.is_symlink():
            if not attempt('Disable '+unit,lambda: execute('systemctl','--user','disable','--now',unit)):
                retained.update((unit_file,units/'default.target.wants'/unit,units/(unit+'.d')/'zzzz-bazzite-shortcuts.conf'))
                retained.add(data/'backend' if unit == 'bazzite-shortcuts-lan.service' else data/'bin')
    blocked_units = set()
    if authorized:
        for unit in SYSTEM_UNITS:
            if Path('/etc/systemd/system',unit) in admin_paths and not attempt(
                    'Disable '+unit,lambda: execute('sudo','systemctl','disable','--now',unit)):
                blocked_units.add(unit)
        if blocked_units.intersection(KEYBOARD_UNITS):
            retained.add(config/'hotkeys.json')
    if failed and not uninstall:
        print('Removal stopped before deleting files: '+', '.join(failed),file=sys.stderr)
        return 1

    def remove_serve():
        import remote_access
        import remote_tailscale
        remote_tailscale.remove(remote_access.connection(
            'tailscale',remote_access.read(config/'remote-settings.json',{})),interactive=True)

    serve_ok = True
    if not config.is_symlink() and (config/'remote-settings.json').is_file():
        serve_ok = attempt('Remove the BSM Tailscale Serve route',remove_serve)
        if not serve_ok:
            retained.add(config/'remote-settings.json')

    def remove_streaming():
        import remote_desktop
        import remote_layout
        remote_desktop.stop()
        if layout_journal.exists() and not remote_layout.Layout(None,remote_desktop.session_kind).restore():
            raise ValueError('Return to KDE Wayland to restore the saved display layout.')

    layout_journal = config/'remote-stream-layout.json'
    streaming_ok = True
    if (not config.is_symlink() and ((config/'remote-desktop').is_dir() or layout_journal.exists())
            or not data.is_symlink() and (data/'remote-desktop').is_dir()):
        streaming_ok = attempt('Stop Remote Desktop and restore its display layout',remove_streaming)
        if not streaming_ok:
            retained.update((layout_journal,config/'remote-desktop',data/'remote-desktop'))
    if streaming_ok:
        import remote_desktop
        attempt('Remove Sunshine capture permissions',lambda: remote_desktop.remove_capture_permissions(home))
    if failed and not uninstall:
        print('Removal stopped before deleting files: '+', '.join(failed),file=sys.stderr)
        return 1

    ledger_ok = True
    if dependencies is not None:
        keep_packages = set()
        if not wake_ok:
            keep_packages.add('bluez')
        if not serve_ok:
            keep_packages.add('tailscale')
        ledger_ok = attempt('Remove optional dependencies and external services',lambda:
            host_dependencies.remove(home,dependencies,include_unknown=include_unknown,keep_packages=keep_packages))
    attempt('Remove the Manager PATH entry',lambda: remove_shell_path(home))
    attempt('Remove the Manager Decky plugin',lambda: remove_decky_plugin(decky,home))
    for path in user_paths:
        attempt('Remove '+str(path),lambda: remove_except(path,retained))
        if path.parent.name.endswith('.service.d') and path.parent.is_dir() and not any(path.parent.iterdir()):
            attempt('Remove '+str(path.parent),path.parent.rmdir)
    if uninstall and ledger_ok and not (dependencies is not None and keep_packages):
        ledger = host_dependencies.ledger_path(home)
        if safe_user_parent(home,ledger):
            attempt('Remove dependency records',lambda: remove_path(ledger))
            if ledger.parent.is_dir() and not any(ledger.parent.iterdir()):
                attempt('Remove dependency state directory',ledger.parent.rmdir)
    if authorized:
        for path in admin_paths:
            is_listener = path == Path('/usr/local/libexec/bazzite-shortcuts-manager/keyboard_hotkeys.py')
            if not (is_listener and blocked_units.intersection(KEYBOARD_UNITS)) and not any(
                    unit in path.parts or unit+'.d' in path.parts for unit in blocked_units):
                attempt('Remove '+str(path),lambda: execute('sudo','rm','-f','--',str(path)))
        for parent in {path.parent for path in admin_paths if path.parent.name.endswith('.service.d') or
                       path.parent==Path('/usr/local/libexec/bazzite-shortcuts-manager')}:
            if parent.is_dir() and not parent.is_symlink() and not any(parent.iterdir()):
                attempt('Remove '+str(parent),lambda: execute('sudo','rmdir','--',str(parent)))
    execute('systemctl','--user','daemon-reload')
    if admin_paths and authorized:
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
        for path in sorted(retained):
            if path.exists() or path.is_symlink():
                print('  Kept for retry:',path,file=sys.stderr)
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
    parser.add_argument('--confirmed',action='store_true',help=argparse.SUPPRESS)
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
    dependencies = None
    if args.remove_dependencies:
        try:
            dependencies = host_dependencies.plan(home)
        except (OSError,ValueError) as error:
            dependencies = {'error':str(error)}
    print(preview(mode,home,username,dependencies),flush=True)
    if args.preview or not (args.reset or args.uninstall):
        return 0
    required='UNINSTALL' if mode=='uninstall' else 'RESET'
    if not args.confirmed and input(f'Type {required} to confirm: ').strip()!=required:
        print('Cancelled; no changes made.')
        return 1
    include_unknown = False
    if dependencies and dependencies.get('unknown'):
        try:
            include_unknown = input('To also unlayer the packages marked unknown above, type REMOVE UNKNOWN. Press Enter to keep them: ').strip()=='REMOVE UNKNOWN'
        except EOFError:
            pass
    from release_manager import installation_lock
    try:
        with installation_lock():
            return apply(mode,home,username,dependencies=dependencies,include_unknown=include_unknown)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
