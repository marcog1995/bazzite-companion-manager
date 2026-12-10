#!/usr/bin/env python3
"""Apply a desktop component selection and restore its prior state on failure."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path

import bcm_paths
import pwd
import shutil
import subprocess
import sys
import tempfile

from release_manager import KEYBOARD_UNITS, installation_lock

HOME = Path.home()
APP = bcm_paths.data_dir(HOME)
CONF = bcm_paths.config_dir(HOME)
USER_UNITS = HOME / '.config/systemd/user'
SYSTEM_UNITS = Path('/etc/systemd/system')
LAN_UNIT = bcm_paths.REMOTE_UNIT
CONTROLLER_UNITS = (bcm_paths.STEAM_UNIT, bcm_paths.GAMEPAD_UNIT)
YDO_UNIT = bcm_paths.YDOTOOL_UNIT
TAR_METADATA = ['--acls', '--xattrs']


def run(args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def present(path, prefix=()):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except PermissionError:
        if not prefix:
            raise
        # sudoers.d may deny directory traversal to the desktop user.
        # Also check for dangling links, which still need to be backed up.
        for flag in ('-e', '-L'):
            args = [*prefix, 'test', flag, str(path)]
            result = subprocess.run(args, stderr=subprocess.PIPE)
            if result.returncode == 0:
                return True
            if result.returncode != 1 or result.stderr:
                message = result.stderr.decode(errors='replace').strip()
                raise ValueError(f'Cannot check protected path {path}: {message or "test failed"}')
        return False
    return True


def service_state(command, unit):
    enabled = subprocess.run([*command, 'is-enabled', unit], capture_output=True, text=True)
    active = subprocess.run([*command, 'is-active', '--quiet', unit], capture_output=True)
    return enabled.stdout.strip(), active.returncode == 0


def firewall_state(options):
    args = ['sudo', 'firewall-cmd', *options, '--query-service=ssh']
    result = subprocess.run(args, capture_output=True)
    if result.returncode == 1 and result.stdout.strip() == b'no':
        return False
    result.check_returncode()
    return True


def snapshot_paths(parts, directory, system_backups, extra_paths=(), *, installing=False):
    username = pwd.getpwuid(os.getuid()).pw_name
    user = [APP/'bin', APP/'backend', HOME/'.bashrc', *extra_paths]
    user.extend(CONF/name for name in ('components.json', 'version', 'ssh-aliases.json'))
    privileged = []
    if 'displays' in parts:
        user.append(CONF/'displays.json')
    if 'bcm-remote' in parts:
        # Pairings and invitations are owned by the live backend, not maintenance.
        user.extend([USER_UNITS/LAN_UNIT,
                     APP/'remote-app',CONF/'remote-tls/imported',CONF/'remote-settings.json'])
    if 'remote-desktop' in parts:
        user.extend([APP/'remote-desktop',CONF/'remote-desktop'])
    if 'controller-runtime' in parts:
        user.extend([APP/'controllers', CONF/'controllers/steam.json',
                     CONF/'controllers/generic.json', CONF/'preferences.json'])
        user.extend(USER_UNITS/unit for unit in CONTROLLER_UNITS)
    if 'keyboard' in parts:
        user.append(CONF/'hotkeys.json')
        privileged.append(Path('/usr/local/libexec/bazzite-companion-manager/keyboard_hotkeys.py'))
        privileged.extend(SYSTEM_UNITS/unit for unit in KEYBOARD_UNITS)
    if installing and {'clipboard','remote-input'} & set(parts):
        privileged.append(SYSTEM_UNITS/YDO_UNIT)
    if 'power' in parts:
        privileged.append(Path('/etc/sudoers.d')/('bcm-power-'+username))
    if 'display-manager' in parts:
        user.append(CONF/'display-manager-installed.json')
        privileged.append(Path('/etc/sudoers.d')/('bcm-display-manager-'+username))
    if 'decky' in parts:
        from decky_installer import DEST, PLUGINS
        owner = PLUGINS if PLUGINS.exists() else PLUGINS.parent
        paths = user if os.access(owner, os.W_OK) and (not DEST.exists() or os.access(DEST, os.W_OK)) else privileged
        paths.append(DEST)

    archives = []
    missing_dirs = set()
    for prefix, paths in (([], user), (['sudo'], privileged)):
        if not paths:
            continue
        for path in paths:
            for parent in path.parents:
                if parent == HOME or parent == Path('/'):
                    break
                if parent.is_relative_to(HOME) and parent.is_symlink():
                    raise ValueError('Unsafe managed installation directory: '+str(parent))
                if not present(parent, prefix):
                    missing_dirs.add((tuple(prefix), parent))
        metadata = [*TAR_METADATA, '--selinux'] if prefix else TAR_METADATA
        existing = [path.relative_to('/') for path in paths if present(path, prefix)]
        if prefix:
            result=run([*prefix,'mktemp','-d','/var/tmp/bcm-system-rollback.XXXXXXXXXX'],
                       capture_output=True,text=True)
            system_dir=Path(result.stdout.strip())
            system_backups.append(system_dir)
            archive=system_dir/'system.tar'
        else:
            archive=directory/'user.tar'
        members=['--',*existing] if existing else ['--files-from=/dev/null']
        run([*prefix,'tar',*metadata,'-cf',archive,'-C','/',*members])
        archives.append((prefix, paths, archive, metadata))
    return archives, sorted(missing_dirs, key=lambda item: len(item[1].parts), reverse=True)


def snapshot_services(parts, *, installing):
    user, system = [], []
    if 'bcm-remote' in parts:
        user.append(LAN_UNIT)
    if 'controller-runtime' in parts:
        user.extend(CONTROLLER_UNITS)
    if installing and 'ssh' in parts:
        system.append('sshd.service')
    if installing and {'clipboard','remote-input'} & set(parts):
        system.extend(['ydotool.service', YDO_UNIT])
    if 'keyboard' in parts:
        system.extend(KEYBOARD_UNITS)
    return [(query, change, unit, *service_state(query, unit))
            for query, change, units in [
                (['systemctl', '--user'], ['systemctl', '--user'], user),
                (['systemctl'], ['sudo', 'systemctl'], system),
            ] for unit in units]


def restore(snapshot, services, firewall, reload_decky):
    archives, missing_dirs = snapshot
    errors = []

    def attempt(operation, *args, **kwargs):
        try:
            operation(*args, **kwargs)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            errors.append(str(exc))

    for query, change, unit, enabled, active in services:
        current, running = service_state(query, unit)
        if running and not active:
            attempt(run, [*change, 'stop', unit])
        # Disable new links while the newly installed unit file still exists.
        if current in ('enabled', 'enabled-runtime') and current != enabled:
            runtime = ['--runtime'] if current == 'enabled-runtime' else []
            attempt(run, [*change, *runtime, 'disable', unit])

    for prefix, paths, archive, metadata in archives:
        for path in paths:
            # Recursive removal is confined to the fixed managed paths saved above.
            attempt(run, [*prefix, 'rm', '-rf', '--', path])
        attempt(run, [*prefix, 'tar', *metadata, '-xpf', archive, '-C', '/'])
    for prefix, parent in missing_dirs:
        if parent.is_dir() and not any(parent.iterdir()):
            attempt(run, [*prefix, 'rmdir', '--', parent])

    for change in {tuple(item[1]) for item in services}:
        attempt(run, [*change, 'daemon-reload'])
    for query, change, unit, enabled, active in services:
        current, running = service_state(query, unit)
        if enabled in ('enabled', 'enabled-runtime') and current != enabled:
            runtime = ['--runtime'] if enabled == 'enabled-runtime' else []
            attempt(run, [*change, *runtime, 'enable', unit])
        if active:
            attempt(run, [*change, 'restart' if running else 'start', unit])
    for options, was_allowed in firewall:
        def restore_firewall():
            if firewall_state(options) != was_allowed:
                action = 'add' if was_allowed else 'remove'
                run(['sudo', 'firewall-cmd', *options, '--'+action+'-service=ssh'])
        attempt(restore_firewall)
    if reload_decky:
        from decky_installer import restart_loader
        attempt(restart_loader, strict=True)
    return errors


@contextmanager
def component_transaction(parts, *, changes_firewall=False, extra_paths=()):
    """Restore component files and service state if maintenance fails."""
    directory = Path(tempfile.mkdtemp(prefix='bcm-install-rollback-'))
    keep_backup = False
    system_backups = []
    attempted = set()
    try:
        snapshot = snapshot_paths(parts, directory, system_backups, extra_paths, installing=changes_firewall)
        services = snapshot_services(parts, installing=changes_firewall)
        firewall = []
        if (changes_firewall and 'ssh' in parts and shutil.which('firewall-cmd') and
                service_state(['systemctl'], 'firewalld.service')[1]):
            firewall = [(options, firewall_state(options)) for options in (('--permanent',), ())]
        try:
            yield attempted
        except (Exception, KeyboardInterrupt):
            keep_backup = True
            print('Maintenance failed. Restoring the previous component installation.', file=sys.stderr, flush=True)
            errors = restore(snapshot, services, firewall, 'decky' in attempted)
            keep_backup = bool(errors)
            if errors:
                for error in errors:
                    print('Rollback error: '+error, file=sys.stderr)
            else:
                print('Previous installation restored.', file=sys.stderr)
            raise
    finally:
        if keep_backup:
            print('Rollback backup retained at '+str(directory), file=sys.stderr)
            for system_dir in system_backups:
                print('Administrator backup retained at '+str(system_dir),file=sys.stderr)
        else:
            shutil.rmtree(directory)
            for system_dir in system_backups:
                run(['sudo','rm','-f','--',system_dir/'system.tar'])
                run(['sudo','rmdir','--',system_dir])


def install(steps, preferred):
    import manager

    spec = importlib.util.spec_from_file_location('bcm_core_installer', manager.CORE_INSTALLER)
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    expanded, _, packages = core.plan(set(steps))
    parts = set(expanded)
    # Preflight all installers before touching files or services.
    choice = 'universal' if 'controller-runtime' in parts else 'none'
    selected = [part for part in steps if part != 'controller-runtime']
    print(manager.install_preview(selected, choice)['output'], flush=True)
    if packages and not shutil.which('rpm-ostree'):
        raise ValueError('rpm-ostree required for missing system packages')
    if 'bcm-remote' in parts:
        import remote_desktop
        if remote_desktop.active(remote_desktop.BRIDGE_UNIT):
            raise ValueError('Stop Remote Desktop Streaming before repairing or updating BCM Remote.')

    import host_dependencies
    with component_transaction(parts, changes_firewall=True, extra_paths=(host_dependencies.ledger_path(HOME),)) as attempted:
        run([sys.executable, manager.CORE_INSTALLER, '--components',
             ','.join(expanded), '--defer-packages'])
        if choice == 'universal':
            import component_state
            preserve = any((USER_UNITS/unit).is_file() for unit in CONTROLLER_UNITS)
            restore_disabled = not component_state.enabled('controller-input',HOME)
            run(['bash', manager.selected_installer(choice),
                 *(['--upgrade'] if preserve or restore_disabled else [])])
        if 'decky' in parts:
            attempted.add('decky')
            run([sys.executable, manager.DECKY_INSTALLER, '--strict'])
        if preferred is not None:
            manager.set_preferred_controller(preferred)
        if parts & {'clipboard','remote-input'}:
            import component_state
            if any(component_state.enabled(feature,HOME)
                   for feature in parts & {'clipboard','remote-input'}):
                core.setup_ydotool()
        # Package layering is the final step. No later installer can fail
        # after rpm-ostree has staged a deployment.
        if packages:
            host_dependencies.stage(HOME,packages,run)
            print('System packages staged. Reboot may be required.', flush=True)


def main():
    import manager

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--components', required=True)
    parser.add_argument('--preferred-controller', choices=manager.CONTROLLER_KINDS)
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError('Launch installation as your desktop user, not root')
    steps = args.components.split(',')
    with installation_lock():
        install(steps, args.preferred_controller)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
