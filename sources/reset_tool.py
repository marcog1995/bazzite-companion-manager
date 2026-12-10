#!/usr/bin/env python3
"""Preview and remove only resources managed by Bazzite Companion Manager."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path

import bcm_paths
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
import decky_installer
import release_manager

from release_manager import KEYBOARD_UNITS

USER_UNITS = (
    bcm_paths.STEAM_UNIT,
    bcm_paths.GAMEPAD_UNIT,
    bcm_paths.REMOTE_UNIT,
)
SYSTEM_UNITS = (
    *KEYBOARD_UNITS,
    bcm_paths.YDOTOOL_UNIT,
)
APP_ID = release_manager.APP_ID


def managed_bundles(home):
    app = bcm_paths.app_dir(home)
    if not safe_user_parent(home,app/'entry'):
        return []
    managed = []
    for path in app.glob('*.pyz'):
        if (path.is_symlink() or not path.is_file() or not re.fullmatch(
                r'Bazzite-Companion-Manager(?:-\d+\.\d+\.\d+)?\.pyz',path.name,re.I)):
            continue
        try:
            with zipfile.ZipFile(path) as archive:
                metadata = json.loads(archive.read('release.json'))
                if isinstance(metadata,dict) and metadata.get('app_id') == APP_ID:
                    managed.append(path)
        except (OSError,ValueError,KeyError,zipfile.BadZipFile):
            continue
    return managed


def remove_kde_menu_references(home, launchers):
    config = home/'.config'
    roots = {config, release_manager._xdg_root('XDG_CONFIG_HOME', config, home)}
    app_dirs = tuple(directory for directory in (*release_manager.launcher_roots(home),
                     *release_manager.launcher_roots(home,system=True)) if directory.name == 'applications')
    ids = {'-'.join(path.relative_to(directory).parts)
           for path in launchers if path.suffix == '.desktop'
           for directory in app_dirs if path.is_relative_to(directory)}
    # The same KDE ID can still be provided by an unrelated entry in a different data directory.
    ids.difference_update('-'.join(path.relative_to(directory).parts)
                          for directory in app_dirs for path in directory.rglob('*.desktop')
                          if path.is_file())
    if not ids:
        return
    if shutil.which('busctl') and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        for desktop_id in sorted(ids):
            try:
                result = subprocess.run(
                    ['busctl','--user','--auto-start=no','--timeout=2','call','org.kde.ActivityManager',
                     '/ActivityManager/Resources/Linking','org.kde.ActivityManager.ResourcesLinking',
                     'UnlinkResourceFromActivity','sss','org.kde.plasma.favorites.applications',
                     'applications:'+desktop_id,':any'],
                    capture_output=True,text=True,timeout=3)
                if result.returncode and 'without providing a service' not in result.stderr:
                    print('KDE Favorites entry could not be refreshed:',desktop_id,flush=True)
            except (OSError,subprocess.TimeoutExpired):
                print('KDE Favorites entry could not be refreshed:',desktop_id,flush=True)
    for root in roots:
        path = root/'menus/applications-kmenuedit.menu'
        if not safe_user_parent(home,path) or path.is_symlink() or not path.is_file():
            continue
        old = path.read_text(encoding='utf-8')
        # Preserve the surrounding XML, comments and user-defined menu layout.
        new = re.sub(r'<Filename>([^<]+)</Filename>',lambda match:
                     '' if match[1] in ids else match[0],old)
        if new != old:
            release_manager._atomic_bytes(path,new.encode('utf-8'),path.stat().st_mode & 0o777)
            print('Removed Manager entries from the KDE menu layout.',flush=True)


def safe_user_parent(home, path):
    parts = path.relative_to(home).parts
    return not any(home.joinpath(*parts[:depth]).is_symlink() for depth in range(1,len(parts)))


def owned_unit(path):
    from selective_uninstall import unit_identity
    return unit_identity(path)


def unit_link(path, unit):
    try:
        return path.is_symlink() and path.resolve(strict=False) == unit
    except (OSError,ValueError,RuntimeError):
        return False



def files_for_user(home: Path, *, uninstall: bool = False, preserve: bool = False) -> list[Path]:
    # BCM Remote's installed assets, pairing records, and imported TLS copies
    # are kept under the same owned roots. The original certificate remains
    # at its provider's path outside the installation.
    paths = [bcm_paths.config_dir(home),
             bcm_paths.data_dir(home),
             bcm_paths.cache_dir(home)]
    if preserve:
        data = bcm_paths.data_dir(home)
        markers = [paths[0]/name for name in ('components.json','version','display-manager-installed.json')]
        paths = [paths[2],*markers,*(data/name for name in ('backend','bin','remote-app','remote-desktop'))]
    units = home/'.config/systemd/user'
    for unit in USER_UNITS:
        file = units/unit
        link = units/'default.target.wants'/unit
        override = units/(unit+'.d')/'zzzz-bcm.conf'
        if owned_unit(file):
            paths.append(file)
            if unit_link(link,file):
                paths.append(link)
        if override.is_file() and not override.is_symlink():
            if 'bazzite-companion-manager/' in override.read_text(errors='replace'):
                paths.append(override)
    if uninstall:
        paths.extend(release_manager.launcher_artifacts(home))
        paths.extend(managed_bundles(home))
        paths.extend(release_manager.launcher_icons(home))
    # Unlink owned links without traversing links in their parent directories.
    return [p for p in dict.fromkeys(paths) if safe_user_parent(home,p) and (p.exists() or p.is_symlink())]


def files_for_admin(username: str) -> list[Path]:
    return [Path('/usr/local/libexec/bazzite-companion-manager/keyboard_hotkeys.py'),
            *(Path('/etc/systemd/system')/unit for unit in SYSTEM_UNITS),
            *(Path('/etc/systemd/system')/(unit+'.d')/'zzzz-bcm.conf' for unit in SYSTEM_UNITS),
            *(Path('/etc/systemd/system/multi-user.target.wants')/unit for unit in SYSTEM_UNITS),
            *(Path('/run/systemd/system/multi-user.target.wants')/unit for unit in SYSTEM_UNITS),
            Path('/etc/sudoers.d')/('bcm-power-'+username),
            Path('/etc/sudoers.d')/('bcm-display-manager-'+username)]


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
        if path.name in SYSTEM_UNITS:
            source = Path('/etc/systemd/system')/path.name
            if (path == source and not owned_unit(path)) or (path != source and not (
                    unit_link(path,source) and (owned_unit(source) or not source.exists()))):
                continue
        if path.name == 'zzzz-bcm.conf':
            if path.is_symlink() or 'keyboard_hotkeys.py' not in path.read_text(errors='replace'):
                continue
        paths.append(path)
    return paths


def system_launchers(home):
    return [*release_manager.launcher_artifacts(home,system=True),
            *release_manager.launcher_icons(home,system=True)]


def safe_admin_remove(path, username):
    if path.parent == Path('/etc/sudoers.d'):
        owned = release_manager.owned_sudoers_rule(path,username)
        if owned is not True:
            return owned is None
    return execute('sudo','rm','-f','--',str(path))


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


def remove_shell_path(home: Path) -> None:
    """Remove only the exact Bash PATH stanza installed by the Manager.

    The stanza can move within .bashrc after users edit their configuration;
    do not require it to be the first line, and do not erase unrelated text.
    """
    rc = home/'.bashrc'
    if not rc.is_file() or rc.is_symlink():
        return
    block = ('# >>> BCM SSH COMMANDS >>>\n'
             'case ":$PATH:" in *":$HOME/.local/share/bazzite-companion-manager/bin:"*) ;; *) export PATH="$HOME/.local/share/bazzite-companion-manager/bin:$PATH" ;; esac\n'
             '# <<< BCM SSH COMMANDS <<<\n')
    source = rc.read_text(encoding='utf-8')
    if block not in source:
        if '# >>> BCM SSH COMMANDS >>>' in source:
            print('WARNING: Managed Bash PATH stanza was modified; review ~/.bashrc manually.',flush=True)
        return
    content = source.replace(block, '')
    fd,tmp = tempfile.mkstemp(dir=home,prefix='.bcm-rc-')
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
    uninstall = mode in ('uninstall','complete')
    preserve = mode == 'uninstall'
    files = files_for_user(home,uninstall=uninstall,preserve=preserve)
    admin = admin_removals(username)
    if uninstall:
        admin += system_launchers(home)
    title = {'complete':'COMPLETE CLEANUP','uninstall':'UNINSTALL MANAGER','reset':'COMPONENT RESET'}[mode]
    lines = [f'Bazzite Companion Manager — {title} preview',
             'Managed user services: '+', '.join(USER_UNITS),
             'Managed system services: '+', '.join(SYSTEM_UNITS),
             ('Saved settings, paired devices, certificates and copied custom actions will be retained.'
              if preserve else 'Saved profiles, device authorizations, private certificate keys, and copied custom actions will be permanently removed.'),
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
    try:
        decky = decky_installer.plugin_removals(home)
    except (OSError, ValueError) as error:
        lines.append('Decky plugin removal requires attention: '+str(error))
        decky = []
    lines.extend('  '+str(path)+' (Manager Decky plugin resources)' for path in decky)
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
    if mode == 'complete':
        lines.append('Stop Remote Desktop and restore its temporary display and audio state if present.')
        lines.append('Remove the saved BCM Serve route and restore positively identified provider DNS changes.')
        lines.append('Provider DNS records and external certificates without confirmed Manager ownership are preserved.')
        lines.append('A new certificate after cleanup is subject to Let’s Encrypt rate limits.')
    if uninstall and host_dependencies.ledger_path(home).exists():
        lines.append('  '+str(host_dependencies.ledger_path(home))+' (dependency ownership record, kept if needed)')
    lines.append('Decky Loader, Steam, KDE Plasma and unrelated files will be kept.')
    lines.append('No change has been made. This operation cannot be undone after confirmation.')
    return '\n'.join(lines)


def saved_remote_connections(config):
    import remote_access
    if config.is_symlink() or not (config/'remote-settings.json').is_file():
        return {}
    return remote_access.connections(remote_access.read(config/'remote-settings.json',{}))


def remaining_remote_listeners(connections):
    from http.client import HTTPException
    import remote_access
    active = []
    for kind,setup in connections.items():
        if not setup.get('enabled') or not setup.get('endpoint'):
            continue
        try:
            if remote_access.probe(setup,timeout=.5):
                active.append(f'The Manager {kind} listener still responds after cleanup.')
        except (OSError,ValueError,TypeError,KeyError,HTTPException):
            pass
    return active



def remaining_managed_units():
    pending = []
    import remote_desktop
    if remote_desktop.service_status()['canStop']:
        pending.append('Manager streaming units are still running.')
    for unit in (*USER_UNITS,*SYSTEM_UNITS):
        scope = ('--user',) if unit in USER_UNITS else ()
        try:
            status = subprocess.run(['systemctl',*scope,'is-active','--quiet',unit],
                                    timeout=4,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if status.returncode == 0:
                pending.append(f'{unit} is still running.')
        except (OSError,subprocess.SubprocessError):
            pending.append(f'Could not verify {unit}.')
    return pending



def apply(mode: str, home: Path, username: str, *, dependencies=None) -> int:
    uninstall = mode in ('uninstall','complete')
    preserve = mode == 'uninstall'
    if dependencies is not None and mode != 'complete':
        raise ValueError('Dependency removal requires Complete Cleanup.')
    user_paths = files_for_user(home,uninstall=uninstall,preserve=preserve)
    admin_paths = admin_removals(username)
    menu_paths = system_launchers(home) if uninstall else []
    admin_paths.extend(menu_paths)
    failed, retained = [], set()
    config = bcm_paths.config_dir(home)
    data = bcm_paths.data_dir(home)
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
    blocked_units = set()
    for unit in USER_UNITS:
        units = home/'.config/systemd/user'
        unit_file = units/unit
        if unit_file in user_paths and unit_file.is_file() and not unit_file.is_symlink():
            if not attempt('Disable '+unit,lambda: execute('systemctl','--user','disable','--now',unit)):
                blocked_units.add(unit)
                retained.update((unit_file,units/'default.target.wants'/unit,units/(unit+'.d')/'zzzz-bcm.conf'))
                retained.add(data/'backend' if unit == bcm_paths.REMOTE_UNIT else data/'bin')
    if bcm_paths.REMOTE_UNIT in blocked_units:
        retained.update((config,data/'remote-app',data/'bin'))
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

    remote_connections = {}
    if mode == 'complete':
        try:
            remote_connections = saved_remote_connections(config)
        except (OSError,ValueError,TypeError):
            failed.append('The saved BCM Remote listeners could not be verified.')
    serve_ok = bcm_paths.REMOTE_UNIT not in blocked_units
    if serve_ok and not config.is_symlink() and (config/'remote-settings.json').is_file():
        serve_ok = attempt('Remove the BCM Tailscale Serve route',remove_serve)
        if not serve_ok:
            retained.add(config/'remote-settings.json')

    def remove_streaming():
        import remote_desktop
        remote_desktop.stop_and_restore()

    layout_journal = config/'remote-stream-layout.json'
    streaming_ok = True
    import remote_desktop
    if (remote_desktop.service_status()['canStop']
            or not config.is_symlink() and ((config/'remote-desktop').is_dir() or layout_journal.exists())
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

    if not preserve and bcm_paths.REMOTE_UNIT not in blocked_units and (config/'file-transfers').is_dir():
        import file_transfer

        def discard_transfers():
            with file_transfer.maintenance_gate(exclusive=True):
                file_transfer.Transfers(config).cleanup(discard=True)

        if not attempt('Remove BCM file transfer staging', discard_transfers):
            retained.add(config/'file-transfers')

    if mode == 'complete' and bcm_paths.REMOTE_UNIT not in blocked_units:
        import remote_acme
        pending_dns = remote_acme.cleanup_lan_dns(config)
        if pending_dns:
            retained.update(pending_dns)
            failed.append('Some Manager-owned DNS records could not be restored. Their private recovery records were kept.')

    ledger_ok = True
    if dependencies is not None:
        keep_packages = set()
        if not wake_ok:
            keep_packages.add('bluez')
        if not serve_ok:
            keep_packages.add('tailscale')
        if blocked_units or not authorized or not streaming_ok:
            ledger_ok = False
            print('Dependency removal deferred until the owned BCM services can be stopped.')
        else:
            ledger_ok = attempt('Remove optional dependencies and external services',lambda:
                host_dependencies.remove(home,dependencies,keep_packages=keep_packages))
    attempt('Remove the Manager PATH entry',lambda: remove_shell_path(home))
    attempt('Remove the Manager Decky plugin',lambda: decky_installer.remove_plugin(home))
    for path in user_paths:
        attempt('Remove '+str(path),lambda: remove_except(path,retained))
        if path.parent.name.endswith('.service.d') and path.parent.is_dir() and not any(path.parent.iterdir()):
            attempt('Remove '+str(path.parent),path.parent.rmdir)
    if mode == 'complete' and dependencies is not None and ledger_ok and not keep_packages:
        ledger = host_dependencies.ledger_path(home)
        if safe_user_parent(home,ledger):
            attempt('Remove dependency records',lambda: remove_path(ledger))
            if ledger.parent.is_dir() and not any(ledger.parent.iterdir()):
                attempt('Remove dependency state directory',ledger.parent.rmdir)
    if authorized:
        for path in admin_paths:
            is_listener = path == Path('/usr/local/libexec/bazzite-companion-manager/keyboard_hotkeys.py')
            if not (is_listener and blocked_units.intersection(KEYBOARD_UNITS)) and not any(
                    unit in path.parts or unit+'.d' in path.parts for unit in blocked_units):
                attempt('Remove verified resource '+str(path),lambda:
                        (path not in menu_paths or path in system_launchers(home)) and safe_admin_remove(path,username))
        for parent in {path.parent for path in admin_paths if path.parent.name.endswith('.service.d') or
                       path.parent==Path('/usr/local/libexec/bazzite-companion-manager')}:
            if parent.is_dir() and not parent.is_symlink() and not any(parent.iterdir()):
                attempt('Remove '+str(parent),lambda: execute('sudo','rmdir','--',str(parent)))
    execute('systemctl','--user','daemon-reload')
    if authorized and any(path not in menu_paths for path in admin_paths):
        execute('sudo','systemctl','daemon-reload')
    if mode == 'complete':
        failed.extend(remaining_managed_units())
        failed.extend(remaining_remote_listeners(remote_connections))
    if uninstall:
        remaining = release_manager.launcher_artifacts(home) + system_launchers(home)
        removed_launchers = set(user_paths + menu_paths) - set(remaining)
        attempt('Update KDE menu references',lambda: remove_kde_menu_references(home,removed_launchers))
        permanent = bcm_paths.app_dir(home)
        if safe_user_parent(home,permanent/'entry') and permanent.is_dir() and not any(permanent.iterdir()):
            attempt('Remove empty Manager application directory',permanent.rmdir)
        remaining.extend(managed_bundles(home))
        remaining.extend(release_manager.launcher_icons(home))
        failed.extend('Manager launcher resource still present: '+str(path) for path in remaining)
        cache = release_manager.refresh_kde_menu()
        print(cache['message'],flush=True)
    if failed:
        print('INCOMPLETE: The following items need manual attention:',file=sys.stderr)
        for item in failed:print('  - '+item,file=sys.stderr)
        for path in sorted(retained):
            if path.exists() or path.is_symlink():
                print('  Kept for retry:',path,file=sys.stderr)
        return 1
    if preserve:
        print('UNINSTALL COMPLETE. Saved settings, certificates, and copied custom actions are available for reinstallation.')
    elif uninstall:
        print('FULL UNINSTALL COMPLETE. All detected Manager components, plugin, permanent KDE application, launcher and icon were removed.')
    else:
        print('COMPONENT RESET COMPLETE. The permanent KDE application and its launcher remain installed and can be used to reinstall components.')
    print('Decky Loader, KDE Plasma and Steam were preserved.')
    return 0


def main() -> int:
    parser=argparse.ArgumentParser(description='Preview, reset or uninstall Bazzite Companion Manager')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--preview',action='store_true')
    group.add_argument('--reset',action='store_true')
    group.add_argument('--uninstall',action='store_true')
    group.add_argument('--complete-cleanup',action='store_true')
    parser.add_argument('--mode',choices=['reset','uninstall','complete'],default='reset',
                        help='Preview scope; used only with --preview')
    parser.add_argument('--remove-dependencies',action='store_true')
    parser.add_argument('--confirmed',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if os.geteuid()==0:
        raise SystemExit('Run as the desktop user, without sudo.')
    if not args.preview and args.mode!='reset':
        parser.error('--mode is for --preview only')
    mode = ('complete' if args.complete_cleanup else 'uninstall' if args.uninstall else 'reset') if not args.preview else args.mode
    if args.remove_dependencies and mode != 'complete':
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
    if args.preview or not (args.reset or args.uninstall or args.complete_cleanup):
        return 0
    required={'uninstall':'UNINSTALL','complete':'CLEANUP','reset':'RESET'}[mode]
    if not args.confirmed and input(f'Type {required} to confirm: ').strip()!=required:
        print('Cancelled; no changes made.')
        return 1
    from release_manager import installation_lock
    try:
        with installation_lock():
            return apply(mode,home,username,dependencies=dependencies)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
