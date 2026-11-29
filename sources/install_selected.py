#!/usr/bin/env python3
"""Apply a desktop component selection and restore its prior state on failure."""
from __future__ import annotations

import argparse
import fcntl
import importlib.util
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tempfile

import manager

HOME = Path.home()
APP = HOME / '.local/share/bazzite-shortcuts-manager'
CONF = HOME / '.config/bazzite-shortcuts-manager'
USER_UNITS = HOME / '.config/systemd/user'
SYSTEM_UNITS = Path('/etc/systemd/system')
LAN_UNIT = 'bazzite-shortcuts-lan.service'
CONTROLLER_UNITS = ('bazzite-controller-steam.service', 'bazzite-controller-gamepads.service')
KEYBOARD_UNITS = ('bazzite-audio-hotkey.service', 'bazzite-session-hotkey.service')
YDO_UNIT = 'bazzite-shortcuts-ydotoold.service'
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


def snapshot_paths(parts, directory):
    username = pwd.getpwuid(os.getuid()).pw_name
    user = [APP/'bin', APP/'backend', HOME/'.bashrc']
    user.extend(CONF/name for name in ('components.json', 'version', 'ssh-aliases.json'))
    privileged = []
    if 'displays' in parts:
        user.append(CONF/'displays.json')
    if 'lan-web' in parts:
        user.append(USER_UNITS/LAN_UNIT)
    if 'controller-runtime' in parts:
        user.extend([APP/'controllers', CONF/'controllers/steam.json',
                     CONF/'controllers/generic.json', CONF/'preferences.json'])
        user.extend(USER_UNITS/unit for unit in CONTROLLER_UNITS)
    if 'keyboard' in parts:
        user.append(CONF/'hotkeys.json')
        privileged.append(Path('/usr/local/libexec/bazzite-shortcuts-manager/keyboard_hotkeys.py'))
        for unit in KEYBOARD_UNITS:
            privileged.extend([SYSTEM_UNITS/unit, SYSTEM_UNITS/(unit+'.d')/'zzzz-bazzite-shortcuts.conf'])
    if 'clipboard' in parts:
        privileged.append(SYSTEM_UNITS/YDO_UNIT)
    if 'power' in parts:
        privileged.append(Path('/etc/sudoers.d')/('bazzite-shortcuts-power-'+username))
    if 'display-manager' in parts:
        user.append(CONF/'display-manager-installed.json')
        privileged.append(Path('/etc/sudoers.d')/('bazzite-shortcuts-display-manager-'+username))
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
        archive = directory/('system.tar' if prefix else 'user.tar')
        metadata = [*TAR_METADATA, '--selinux'] if prefix else TAR_METADATA
        existing = [path.relative_to('/') for path in paths if present(path, prefix)]
        with archive.open('wb') as stream:
            run([*prefix, 'tar', *metadata, '-c', '-f', '-', '-C', '/', '--', *existing]
                if existing else ['tar', '-cf', '-', '--files-from=/dev/null'], stdout=stream)
        archives.append((prefix, paths, archive, metadata))
    return archives, sorted(missing_dirs, key=lambda item: len(item[1].parts), reverse=True)


def snapshot_services(parts):
    user, system = [], []
    if 'lan-web' in parts:
        user.append(LAN_UNIT)
    if 'controller-runtime' in parts:
        user.extend(CONTROLLER_UNITS)
    if 'ssh' in parts:
        system.append('sshd.service')
    if 'clipboard' in parts:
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
        with archive.open('rb') as stream:
            attempt(run, [*prefix, 'tar', *metadata, '-xpf', '-', '-C', '/'], stdin=stream)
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


def install(steps, preferred):
    spec = importlib.util.spec_from_file_location('bsm_core_installer', manager.CORE_INSTALLER)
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

    directory = Path(tempfile.mkdtemp(prefix='bsm-install-rollback-'))
    keep_backup = False
    decky_attempted = False
    try:
        snapshot = snapshot_paths(parts, directory)
        services = snapshot_services(parts)
        firewall = []
        if ('ssh' in parts and shutil.which('firewall-cmd') and
                service_state(['systemctl'], 'firewalld.service')[1]):
            firewall = [(options, firewall_state(options)) for options in (('--permanent',), ())]
        try:
            run([sys.executable, manager.CORE_INSTALLER, '--components',
                 ','.join(expanded), '--defer-packages'])
            if choice == 'universal':
                run(['bash', manager.selected_installer(choice)])
            if 'decky' in parts:
                decky_attempted = True
                run([sys.executable, manager.DECKY_INSTALLER, '--strict'])
            if preferred is not None:
                manager.set_preferred_controller(preferred)
            # Package layering is the final step. No later installer can fail
            # after rpm-ostree has staged a deployment.
            if packages:
                run(['sudo', 'rpm-ostree', 'install', *packages])
                print('System packages staged. Reboot may be required.', flush=True)
        except (Exception, KeyboardInterrupt):
            keep_backup = True
            print('Installation failed. Restoring the previous installation.', file=sys.stderr, flush=True)
            errors = restore(snapshot, services, firewall, decky_attempted)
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
        else:
            shutil.rmtree(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--components', required=True)
    parser.add_argument('--preferred-controller', choices=manager.CONTROLLER_KINDS)
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError('Launch installation as your desktop user, not root')
    steps = args.components.split(',')
    runtime = Path('/run/user')/str(os.getuid())
    with (runtime/'bsm-install.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another component installation is running') from exc
        install(steps, args.preferred_controller)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
