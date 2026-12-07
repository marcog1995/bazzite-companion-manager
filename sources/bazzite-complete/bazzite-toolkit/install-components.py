#!/usr/bin/env python3
"""Selective installer for Bazzite Shortcuts. No optional feature is default-selected.

Never executed by the portable GUI itself. The GUI opens Konsole to run this
installer interactively as the desktop user, with sudo only for system changes.
"""
from __future__ import annotations
import argparse
import hashlib
import grp
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tempfile

SRC = Path(__file__).resolve().parent
if str(SRC.parent.parent) not in sys.path:
    sys.path.insert(0,str(SRC.parent.parent))
import release_manager
import host_dependencies
import wake_on_controller
from release_manager import KEYBOARD_UNIT, LEGACY_KEYBOARD_UNITS
HOME = Path.home()
BIN = HOME/'.local/share/bazzite-shortcuts-manager/bin'
CONF = HOME/'.config/bazzite-shortcuts-manager'
APP = HOME/'.local/share/bazzite-shortcuts-manager'
SYSTEM_UNITS = Path('/etc/systemd/system')
KEYBOARD_LISTENER = Path('/usr/local/libexec/bazzite-shortcuts-manager/keyboard_hotkeys.py')
ALL = {'ssh', 'clipboard', 'audio', 'displays', 'session', 'steam', 'power', 'system', 'bsm-remote', 'keyboard', 'controller-runtime','display-manager','decky'}
SCRIPTS = {
  'clipboard': ['clipboard-ssh','clipboard_bridge.py'],
  'audio': ['audio-control'],
  'displays': ['display-ssh','display-profiles','display_profiles.py','display_audio.py'],
  'session': ['session-switch'],
  'steam': ['steam-ssh','steam-actions.py'],
  'power': ['power-ssh'],
  'controller-runtime': ['controller-shortcuts-config','controller_configurator.py'],
  'system': ['system-control'],
}
DEPENDENCIES = {
  'decky': {'controller-runtime'},
}

SYSTEM_COMMANDS = host_dependencies.COMMANDS


def expand(selected):
    chosen=set(selected)
    if not chosen or not chosen <= ALL:
        raise ValueError('Select one or more valid components')
    while True:
        nxt=chosen|set().union(*(DEPENDENCIES.get(n,set()) for n in chosen))
        if nxt==chosen:return sorted(chosen)
        chosen=nxt

def command_available(name):
    return bool(shutil.which(name) or (name=='sshd' and Path('/usr/sbin/sshd').exists()))

def run(*argv, check=True):
    print('RUN:', ' '.join(str(x) for x in argv),flush=True)
    return subprocess.run(list(map(str,argv)),check=check)

def sudo(*argv,check=True):
    return run('sudo',*argv,check=check)


def stage_packages(packages, *, idempotent=False):
    if not shutil.which('rpm-ostree'):
        raise ValueError('rpm-ostree required for missing system packages')
    host_dependencies.stage(HOME,packages,lambda argv:run(*argv),idempotent=idempotent)
    print('System packages staged. Reboot may be required to activate missing commands.')

def script_validation(files):
    import ast
    for name in files:
        path=SRC/'bin'/name
        if not path.is_file():raise ValueError('Missing package script '+str(path))
        if name.endswith('.py') or path.read_bytes().startswith(b'#!/usr/bin/env python3'):
            ast.parse(path.read_text(),filename=str(path))
        else:
            p=subprocess.run(['bash','-n',str(path)],capture_output=True,text=True)
            if p.returncode:raise ValueError('Invalid shell script '+name+': '+p.stderr)

def plan(selected):
    expanded=expand(selected)
    scripts=sorted({name for component in expanded for name in SCRIPTS.get(component,[])} | {'bsm-action','bsm_action_registry.py'})
    pkgs={pkg for component in expanded for cmd,pkg in SYSTEM_COMMANDS.get(component,{}).items() if not command_available(cmd)}
    if 'bsm-remote' in expanded:
        import remote_access
        if remote_access.qr_library() is None:
            pkgs.add('qrencode-libs')
    return expanded,scripts,sorted(pkgs)

def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def store_scripts(scripts):
    if BIN.is_symlink():raise ValueError('Managed bin cannot be a symlink')
    BIN.mkdir(parents=True,exist_ok=True)
    APP.mkdir(parents=True,exist_ok=True)
    manifest=CONF/'components.json'
    try:owned=json.loads(manifest.read_text(encoding='utf-8')).get('files',{})
    except (OSError,ValueError,TypeError):owned={}
    installed={}
    for name in scripts:
        src=SRC/'bin'/name
        dest=BIN/name
        if dest.is_symlink():raise ValueError('Managed executable is a symbolic link: '+str(dest))
        if dest.exists() and not dest.is_file():raise ValueError('Executable path is not a file: '+str(dest))
        content=src.read_bytes()
        digest=hashlib.sha256(content).hexdigest()
        previous=file_sha(dest) if dest.is_file() else None
        if previous!=digest:
            if previous is not None and owned.get(str(dest))!=previous:
                raise ValueError('Refusing to overwrite an unmanaged/modified executable: '+str(dest))
            release_manager._atomic_bytes(dest,content,0o755)
            print('INSTALLED:',dest)
        else:
            dest.chmod(0o755)
        installed[str(dest)]=digest
    return installed

def write_config(component):
    CONF.mkdir(parents=True,exist_ok=True)
    config_map={'displays':('displays.json','displays.json'),
                'keyboard':('hotkeys.json','hotkeys.json')}
    if component not in config_map:return
    fname,source=config_map[component]
    out=CONF/fname
    if out.is_symlink():raise ValueError('Unsafe configuration path: '+str(out))
    if not out.exists():
        release_manager._atomic_bytes(out,(SRC/'config'/source).read_bytes(),0o600)
        print('DEFAULT CONFIG:',out)
    else:
        print('PRESERVED CONFIG:',out)

def setup_shared_backend():
    """Stage one shared, user-owned mapping API for LAN and optional plugins."""
    source=SRC.parent.parent
    dest=APP/'backend'
    if dest.is_symlink():raise ValueError('Backend destination is a symlink')
    dest.mkdir(parents=True,exist_ok=True)
    for filename in ('manager.py','display_discovery.py','lan_server.py','ui.html',
                     'release_manager.py','release.json','update_install.py','install_selected.py',
                     'remote_access.py','remote_acme.py','remote_tailscale.py','remote_sync.py','remote_server.py',
                     'service_maintenance.py','button_glyphs.json','wake_on_controller.py'):
        origin=source/filename
        if not origin.is_file():raise ValueError('Missing backend resource '+filename)
        target=dest/filename
        if target.is_symlink():raise ValueError('Unsafe backend resource: '+str(target))
        release_manager._atomic_bytes(target,origin.read_bytes())
    obsolete = [dest/'wake_on_controller.py.bsm-wake-original', dest/'wake_on_lan.py',
                dest/'lan_auth.py', dest/'mobile.html']
    cache = dest/'__pycache__'
    if not cache.is_symlink():
        obsolete.extend(cache.glob('wake_on_lan.*.pyc'))
        obsolete.extend(cache.glob('lan_auth.*.pyc'))
    for path in obsolete:
        if not path.is_symlink() and path.is_file() and path.stat().st_uid == os.getuid():
            path.unlink()
    release_manager._atomic_bytes(dest/'display-layout.js',(source/'BSM-Remote/display-layout.js').read_bytes())
    # The LAN interface serves this logo from its own backend directory.
    # Installing the desktop payload alone does not make that asset available
    # to the independent systemd user service.
    icons=dest/'assets'
    if icons.is_symlink():raise ValueError('Backend assets directory cannot be a symlink')
    icons.mkdir(parents=True,exist_ok=True)
    for name in ('bsm-icon.png','favicon.png'):
        icon_source=source/'assets'/name
        icon_target=icons/name
        if not icon_source.is_file() or icon_target.is_symlink():
            raise ValueError('Missing or unsafe LAN icon resource')
        release_manager._atomic_bytes(icon_target,icon_source.read_bytes())
    for sub,names in (
        ('',('QUICK_START.txt',)),
        ('Bazzite-Toolkit/config',('displays.json','hotkeys.json')),
        ('Bazzite-Toolkit/docs',('IOS_SSH_GUIDE.txt','ANDROID_SSH_GUIDE.txt',
                                 'BSM_REMOTE_GUIDE.txt')),
        ('Bazzite-Controller-Shortcuts/docs',('CONTROLLER_GUIDE.txt',)),
        ('Bazzite-Controller-Shortcuts/src',('steam.json','generic.json',
                                           'steam_hid.py','bazzite-controller-gamepads.py')),
        ('Bazzite-Toolkit/bin',('bsm_action_registry.py','controller_configurator.py',
                                'display_profiles.py','display_audio.py','steam-actions.py')),
    ):
        source_dir=source/'Bazzite-Complete'/sub
        target_dir=dest/'Bazzite-Complete'/sub
        if target_dir.is_symlink():raise ValueError('Unsafe backend asset directory')
        target_dir.mkdir(parents=True,exist_ok=True)
        for name in names:
            target=target_dir/name
            if target.is_symlink():raise ValueError('Unsafe backend asset')
            release_manager._atomic_bytes(target,(source_dir/name).read_bytes())
    for name in ('BSM_REMOTE_SETUP.txt','BSM_REMOTE_DNS.txt'):
        legacy_guide = dest/'Bazzite-Complete/Bazzite-Toolkit/docs'/name
        if legacy_guide.is_file() and not legacy_guide.is_symlink() and legacy_guide.stat().st_uid == os.getuid():
            legacy_guide.unlink()
    return dest


def setup_lan_service():
    """Install the unified BSM Remote systemd user service (HTTP or HTTPS)."""
    dest=APP/'backend'
    if not (dest/'lan_server.py').is_file():
        raise ValueError('Install the shared backend first')
    import remote_access
    try:
        remote_ready=remote_access.settings().get('enabled',False)
    except (ValueError,OSError):
        remote_ready=False
    service_dir=HOME/'.config/systemd/user'
    preexisting=(service_dir/'bazzite-shortcuts-lan.service').is_file()
    legacy_marker=release_manager.lan_http_marker(HOME)
    if not legacy_marker.is_symlink() and legacy_marker.is_file():
        legacy_marker.unlink(missing_ok=True)

    enabled_before=subprocess.run(['systemctl','--user','is-enabled','--quiet','bazzite-shortcuts-lan.service'],capture_output=True).returncode==0
    active_before=subprocess.run(['systemctl','--user','is-active','--quiet','bazzite-shortcuts-lan.service'],capture_output=True).returncode==0
    service_dir.mkdir(parents=True,exist_ok=True)
    unit=service_dir/'bazzite-shortcuts-lan.service'
    if unit.is_symlink():raise ValueError('BSM Remote unit cannot be a symlink')
    content=('[Unit]\nDescription=Bazzite Shortcuts Manager - BSM Remote\n'
             'After=network.target\n\n[Service]\nType=simple\n'
             'ExecStart=/usr/bin/python3 "%h/.local/share/bazzite-shortcuts-manager/backend/lan_server.py"\n'
             'WorkingDirectory=%h/.local/share/bazzite-shortcuts-manager/backend\n'
             'Restart=on-failure\nRestartSec=3\n'
             'NoNewPrivileges=true\nPrivateTmp=true\n'
             'MemoryAccounting=true\nMemoryMax=256M\nTasksMax=48\n'
             'UMask=0077\n\n[Install]\nWantedBy=default.target\n')
    unit.write_text(content)
    unit.chmod(0o644)
    run('systemctl','--user','daemon-reload')
    if preexisting and remote_ready:
        if active_before:
            run('systemctl','--user','restart','bazzite-shortcuts-lan.service')
        print('BSM Remote service refreshed; previous enabled/running state preserved.')
    else:
        if enabled_before or active_before:
            run('systemctl','--user','disable','--now','bazzite-shortcuts-lan.service')
        print('BSM Remote service installed disabled. Enable Instant LAN (HTTP) or HTTPS in the Manager.')


def setup_ydotool():
    # Prefer the existing daemon and socket; never start a second one.
    if Path('/run/ydotool/socket').is_socket():
        print('ydotoold socket already exists, using existing daemon')
        return
    # A stock ydotool daemon may already be enabled but not running.
    enabled=subprocess.run(['systemctl','is-enabled','--quiet','ydotool.service'],capture_output=True)
    if enabled.returncode==0:
        sudo('systemctl','start','ydotool.service')
        if Path('/run/ydotool/socket').is_socket():return
        print('NOTE: ydotool.service enabled, socket not ready. Inspect service status.')
        return
    unit='/etc/systemd/system/bazzite-shortcuts-ydotoold.service'
    if not Path(unit).exists():
        content=(SRC/'services/bazzite-shortcuts-ydotoold.service.in').read_text().replace('@GROUP@',grp.getgrgid(os.getgid()).gr_name)
        with tempfile.NamedTemporaryFile('w',delete=False) as f:
            f.write(content);tmp=f.name
        try:sudo('install','-m','0644',tmp,unit)
        finally:os.unlink(tmp)
    sudo('systemctl','daemon-reload')
    sudo('systemctl','enable','--now','bazzite-shortcuts-ydotoold.service')

def setup_ssh(upgrade=False):
    if not command_available('sshd'):
        print('NOTE: SSH server package staged; enable sshd after reboot.')
    elif upgrade:
        print('SSH server package verified; existing SSH service state preserved on update.')
        return
    else:
        enabled = subprocess.run(['systemctl','is-enabled','sshd.service'],capture_output=True,text=True)
        active = subprocess.run(['systemctl','is-active','sshd.service'],capture_output=True,text=True)
        sudo('systemctl','enable','--now','sshd.service')
        host_dependencies.remember_ssh(HOME,enabled=enabled.stdout.strip()=='disabled',
                                      started=active.stdout.strip()=='inactive')
    if not upgrade and shutil.which('firewall-cmd'):
        active=subprocess.run(['systemctl','is-active','--quiet','firewalld.service']).returncode==0
        if active:
            zone=subprocess.run(['firewall-cmd','--get-default-zone'],capture_output=True,text=True,check=True).stdout.strip()
            if not host_dependencies.ZONE.fullmatch(zone):
                raise ValueError('Invalid default firewall zone.')
            for options in (('--permanent',), ()):
                args = [f'--zone={zone}',*options]
                query=subprocess.run(['sudo','firewall-cmd',*args,'--query-service=ssh'],capture_output=True)
                if query.returncode == 1 and query.stdout.strip() == b'no':
                    sudo('firewall-cmd',*args,'--add-service=ssh')
                    host_dependencies.remember_ssh(HOME,zone=zone,permanent=bool(options))
                else:
                    query.check_returncode()


def setup_keyboard(upgrade=False):
    username = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r'[A-Za-z_][\w.-]*', username):
        raise ValueError('Unsupported user name')
    service = SYSTEM_UNITS/KEYBOARD_UNIT
    legacy = []
    overrides = []
    for unit in LEGACY_KEYBOARD_UNITS:
        path = SYSTEM_UNITS/unit
        if path.is_file() or path.is_symlink():
            if path.is_symlink() or 'Bazzite Toolkit' not in path.read_text(errors='replace'):
                raise ValueError('Unverified keyboard service: '+str(path))
            legacy.append(unit)
        override = SYSTEM_UNITS/(unit+'.d')/'zzzz-bazzite-shortcuts.conf'
        if override.is_file() or override.is_symlink():
            if override.is_symlink() or 'keyboard_hotkeys.py' not in override.read_text(errors='replace'):
                raise ValueError('Unverified keyboard service override: '+str(override))
            overrides.append(override)
    if service.is_symlink():
        raise ValueError('Keyboard service path cannot be a symbolic link: '+str(service))

    source = SRC/'root/keyboard_hotkeys.py'
    rendered = (SRC/'services'/(KEYBOARD_UNIT+'.in')).read_text().replace('@USERNAME@', username)
    if (upgrade and not legacy and not overrides and service.is_file()
            and service.read_text() == rendered and KEYBOARD_LISTENER.is_file()
            and KEYBOARD_LISTENER.read_bytes() == source.read_bytes()):
        print('Keyboard service and listener already up to date.')
        return

    active = {unit for unit in [*legacy, KEYBOARD_UNIT] if subprocess.run(
        ['systemctl','is-active','--quiet',unit], capture_output=True).returncode == 0}
    enabled = {subprocess.run(['systemctl','is-enabled',unit], capture_output=True,
                              text=True).stdout.strip() for unit in legacy}
    if legacy:
        sudo('systemctl','stop',*legacy)
    sudo('install','-d','-m','0755',KEYBOARD_LISTENER.parent)
    sudo('install','-m','0755',source,KEYBOARD_LISTENER)
    with tempfile.NamedTemporaryFile('w',delete=False) as f:
        f.write(rendered)
        tmp = f.name
    try:
        sudo('install','-m','0644',tmp,service)
    finally:
        os.unlink(tmp)

    if legacy:
        if upgrade and 'enabled' in enabled:
            sudo('systemctl','enable',KEYBOARD_UNIT)
        elif upgrade and 'enabled-runtime' in enabled:
            sudo('systemctl','--runtime','enable',KEYBOARD_UNIT)
        sudo('systemctl','disable',*legacy)
        sudo('systemctl','--runtime','disable',*legacy)
    if legacy or overrides:
        sudo('rm','-f','--',*(SYSTEM_UNITS/unit for unit in legacy),*overrides)
    sudo('systemctl','daemon-reload')
    if not upgrade:
        sudo('systemctl','enable','--now',KEYBOARD_UNIT)
    elif active:
        sudo('systemctl','restart' if KEYBOARD_UNIT in active else 'start',KEYBOARD_UNIT)
    if legacy:
        print('Migrated keyboard shortcuts to '+KEYBOARD_UNIT)

def has_sudo_nopasswd(command):
    """Accurately check whether sudo -n -l grants NOPASSWD for an exact command.

    Do NOT rely on `sudo -n -l <cmd>` exit status alone: for users with
    `(ALL) ALL`, sudo exits 0 even when NO `NOPASSWD:` rule exists.
    """
    env = {**os.environ, 'LC_ALL': 'C', 'LANG': 'C'}
    try:
        proc = subprocess.run(
            ['sudo', '-n', '-l'],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=env,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        return False
    lines = proc.stdout.splitlines()
    start = 0
    for idx, line in enumerate(lines):
        if 'may run the following commands' in line.lower():
            start = idx + 1
            break
    rules = []
    for line in lines[start:]:
        if not line.strip():
            continue
        if re.match(r'^\s+\(', line):
            rules.append(line.strip())
        elif rules and re.match(r'^\s+', line):
            rules[-1] += ' ' + line.strip()
    tag_re = re.compile(
        r'^(NOPASSWD|PASSWD|SETENV|NOSETENV|EXEC|NOEXEC|FOLLOW|NOFOLLOW|'
        r'LOG_INPUT|NOLOG_INPUT|LOG_OUTPUT|NOLOG_OUTPUT|INTERCEPT|NOINTERCEPT):\s*(.*)$'
    )
    for rule in rules:
        m = re.match(r'^\(([^)]*)\)\s*(.*)$', rule)
        if not m:
            continue
        runas_user = m.group(1).split(':', 1)[0].strip()
        if runas_user not in ('root', 'ALL'):
            continue
        nopasswd = False
        for raw_part in m.group(2).split(','):
            part = raw_part.strip()
            while True:
                t = tag_re.match(part)
                if not t:
                    break
                if t.group(1) == 'NOPASSWD':
                    nopasswd = True
                elif t.group(1) == 'PASSWD':
                    nopasswd = False
                part = t.group(2).strip()
            if nopasswd and part in ('ALL', command):
                return True
    return False


def setup_power(upgrade=False):
    username=pwd.getpwuid(os.getuid()).pw_name
    target='/etc/sudoers.d/bazzite-shortcuts-power-'+username
    if upgrade:
        if all(has_sudo_nopasswd('/usr/bin/systemctl '+op) for op in ('poweroff','reboot','suspend')):
            print('Power sudoers rule already active; preserved on update.')
            return
        if not sys.stdin.isatty():
            print('NOTE: Power sudoers rule is not installed (skipped interactive sudo during non-interactive update). '
                  'Power commands still work in active Desktop/Game Mode sessions via systemd-logind; '
                  'run Install -> Power Commands in Konsole if you also want headless SSH sudoers.')
            return
    content=f'{username} ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot, /usr/bin/systemctl suspend\n'
    with tempfile.NamedTemporaryFile('w',delete=False) as f:
        f.write(content);tmp=f.name
    try:
        sudo('visudo','-cf',tmp)
        sudo('install','-m','0440',tmp,target)
    finally:os.unlink(tmp)

def setup_display_manager(upgrade=False):
    """Grant exactly one noninteractive command. Only selected explicitly by user."""
    username=pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r'[A-Za-z_][\w.-]*',username):raise ValueError('Unsupported user name')
    if upgrade:
        if has_sudo_nopasswd('/usr/bin/systemctl restart display-manager.service'):
            print('Display Manager sudoers rule already active; preserved on update.')
            return
        if not sys.stdin.isatty():
            print('NOTE: Display Manager sudoers rule is missing; skipped interactive sudo during non-interactive update.')
            return
    target='/etc/sudoers.d/bazzite-shortcuts-display-manager-'+username
    content=f'{username} ALL=(root) NOPASSWD: /usr/bin/systemctl restart display-manager.service\n'
    with tempfile.NamedTemporaryFile('w',delete=False) as f:
        f.write(content);tmp=f.name
    try:
        sudo('visudo','-cf',tmp)
        sudo('install','-m','0440',tmp,target)
        # Write a local completion marker only after installing the sudoers rule.
        CONF.mkdir(parents=True,exist_ok=True)
        (CONF/'display-manager-installed.json').write_text(json.dumps({'installed':True, 'component':'display-manager-restart'})+'\n')
        (CONF/'display-manager-installed.json').chmod(0o600)
    finally:os.unlink(tmp)


def validate_short_ssh_alias_install():
    """Reject PATH/name conflicts and protect unrelated files."""
    import importlib.util
    spec=importlib.util.spec_from_file_location('bazzite_alias_preflight',str(SRC/'bin/bsm_action_registry.py'))
    aliases=importlib.util.module_from_spec(spec);spec.loader.exec_module(aliases)
    commands=aliases.validate_aliases()
    manifest=CONF/'components.json'
    try:installed=json.loads(manifest.read_text()).get('files',{}) if manifest.is_file() else {}
    except (OSError,ValueError):installed={}
    for name in ('bsm-action','bsm_action_registry.py'):
        target=BIN/name
        if target.exists() or target.is_symlink():
            if target.is_symlink() or not target.is_file():
                raise ValueError(f'File {target} conflicts with the SSH dispatcher; refusing to overwrite')
            if str(target) not in installed and file_sha(target)!=file_sha(SRC/'bin'/name):
                raise ValueError(f'Unmanaged file already exists: {target}. Rename it before installation.')
    return commands


def ensure_alias_path_for_bash():
    """Put ~/.local/share/bazzite-shortcuts-manager/bin on SSH Bash command PATH; preserve user shell customizations."""
    shell=pwd.getpwuid(os.getuid()).pw_shell
    if Path(shell).name!='bash':
        print('NOTE: for non-Bash shells, add ~/.local/share/bazzite-shortcuts-manager/bin to the remote shell PATH to use names without ~/.local/share/bazzite-shortcuts-manager/bin/.')
        return
    rc=HOME/'.bashrc'
    if rc.is_symlink() or (rc.exists() and not rc.is_file()):
        print('WARNING: ~/.bashrc is not a regular file. Configure SSH PATH manually.')
        return
    marker='# >>> BAZZITE SHORT SSH COMMANDS >>>'
    source=rc.read_text(encoding='utf-8') if rc.exists() else ''
    if marker in source:return
    line=(marker+'\n'
          'case ":$PATH:" in *":$HOME/.local/share/bazzite-shortcuts-manager/bin:"*) ;; *) export PATH="$HOME/.local/share/bazzite-shortcuts-manager/bin:$PATH" ;; esac\n'
          '# <<< BAZZITE SHORT SSH COMMANDS <<<\n')
    rc.parent.mkdir(parents=True,exist_ok=True)
    tmp=rc.with_name('.bashrc.bazzite-shortcuts-'+str(os.getpid())+'.tmp')
    try:
        tmp.write_text(line+source,encoding='utf-8')
        tmp.chmod(rc.stat().st_mode&0o777 if rc.exists() else 0o644)
        os.replace(tmp,rc)
    finally:tmp.unlink(missing_ok=True)
    print('SSH Bash PATH: ~/.local/share/bazzite-shortcuts-manager/bin added with a removable managed block in ~/.bashrc.')


def main():
    ap=argparse.ArgumentParser(description='Install only selected Bazzite Shortcuts components')
    selection=ap.add_mutually_exclusive_group(required=True)
    selection.add_argument('--components',help='Comma-separated component IDs')
    selection.add_argument('--wake-dependencies',action='store_true',help=argparse.SUPPRESS)
    selection.add_argument('--acme-dependencies',action='store_true',help=argparse.SUPPRESS)
    selection.add_argument('--tailscale-dependencies',action='store_true',help=argparse.SUPPRESS)
    ap.add_argument('--dry-run',action='store_true')
    ap.add_argument('--check',action='store_true')
    install_mode=ap.add_mutually_exclusive_group()
    install_mode.add_argument('--upgrade',action='store_true',help='Refresh installed components while preserving optional service state')
    install_mode.add_argument('--defer-packages',action='store_true',help=argparse.SUPPRESS)
    a=ap.parse_args()
    if a.acme_dependencies or a.tailscale_dependencies:
        pkg = 'lego' if a.acme_dependencies else 'tailscale'
        cmd = 'lego' if a.acme_dependencies else 'tailscale'
        label = 'DNS-01 certificate support (lego)' if a.acme_dependencies else 'Tailscale'
        if command_available(cmd):
            print(f'{label} is already installed.')
        elif a.dry_run or a.check:
            print(f'Missing package for {label}: {pkg}')
        elif os.geteuid() != 0 and not a.upgrade and not a.defer_packages:
            with release_manager.installation_lock():
                if not command_available(cmd):
                    stage_packages([pkg], idempotent=True)
        else:
            raise ValueError(f'Request {label} installation from the desktop Manager.')
        return 0
    if a.wake_dependencies:
        try:
            wake_on_controller.Host().bluez()
            bluez_available = True
        except (OSError, ValueError, subprocess.TimeoutExpired):
            bluez_available = False
        packages = wake_on_controller.missing_packages(bluez_available=bluez_available)
        if not packages:
            print('No additional Wake-on-Controller packages are needed.')
        elif a.dry_run or a.check:
            print('Missing Wake-on-Controller packages:', ', '.join(packages))
        elif os.geteuid() != 0 and not a.upgrade and not a.defer_packages:
            with release_manager.installation_lock():
                # Another installation may have satisfied the dependency.
                packages = wake_on_controller.missing_packages(bluez_available=bluez_available)
                if packages:
                    stage_packages(packages, idempotent=True)
        else:
            raise ValueError('Request Wake-on-Controller dependencies from the desktop Manager.')
        return 0
    if a.upgrade and a.components=='':
        expanded,scripts,pkgs=[],['bsm-action','bsm_action_registry.py'],[]
    else:
        expanded,scripts,pkgs=plan(set(a.components.split(',')))
    script_validation(scripts)
    short_commands=validate_short_ssh_alias_install()
    print('Short SSH command names validated:',len(short_commands))
    print('Selected and required components:', ', '.join(expanded))
    print('Shared scripts:', ', '.join(scripts) if scripts else '(none)')
    print('Missing system packages:', ', '.join(pkgs) if pkgs else '(none)')
    essentials=['python3','systemctl','systemd-run','loginctl','sudo','visudo','konsole']
    unavailable=[cmd for cmd in essentials if not command_available(cmd)]
    print('Host prerequisites:', 'OK' if not unavailable else 'MISSING: '+', '.join(unavailable))
    if unavailable:
        print('NOTE: host prerequisites are required to use this application; use a Bazzite KDE host with sudo and Konsole.')
    if 'session' in expanded:
        print('Game Mode switching tools:', 'available' if command_available('steamos-session-select') or command_available('steamosctl') else 'MISSING: Bazzite session switching commands (requires supported Game Mode image)')
    if 'steam' in expanded:
        print('Steam executable:', 'available' if command_available('steam') else 'MISSING: Steam must be provided by the Bazzite host')
    print('Input device access (controller/keyboard) must be verified on this computer after installation.')
    print('System services:', ', '.join(x for c,x in [('ssh','sshd'),('clipboard','ydotoold'),('keyboard',KEYBOARD_UNIT)] if c in expanded) or '(none)')
    if a.dry_run or a.check:
        print('PREVIEW ONLY: No files, packages or services changed.')
        return 0
    if os.geteuid()==0:raise ValueError('Launch as a normal user, not root')
    if unavailable:
        raise ValueError('Missing host prerequisite: '+', '.join(unavailable))
    metadata=json.loads((SRC.parent.parent/'release.json').read_text(encoding='utf-8'))
    release_manager.check_update_version(metadata)
    # Stage missing host dependencies only on explicit component install,
    # never block or force rpm-ostree layering during a Manager update (--upgrade).
    if pkgs and not (a.upgrade or a.defer_packages):
        stage_packages(pkgs)
    elif pkgs and a.upgrade:
        print('NOTE: optional host packages not present ('+', '.join(pkgs)+'); skipping rpm-ostree layering during Manager update.')
    installed=store_scripts(scripts)
    setup_shared_backend()
    for c in expanded:write_config(c)
    # These links do not duplicate scripts. One bsm-action dispatcher routes
    # through the saved, validated action/profile registries.
    import importlib.util
    spec=importlib.util.spec_from_file_location('bazzite_aliases',str(BIN/'bsm_action_registry.py'))
    aliases=importlib.util.module_from_spec(spec);spec.loader.exec_module(aliases)
    print('SSH ACTION ALIASES:', aliases.sync_aliases()['message'])
    ensure_alias_path_for_bash()
    CONF.mkdir(parents=True,exist_ok=True)
    release_manager._atomic_bytes(CONF/'version',(metadata['version']+'\n').encode(),0o600)
    if pkgs:
        pending=[cmd for component in expanded for cmd in SYSTEM_COMMANDS.get(component,{}) if not command_available(cmd)]
        if pending:
            print('REBOOT REQUIRED: verify activated packages and services after restarting Bazzite.')
            print('Pending commands:',', '.join(sorted(set(pending))))
    if 'session' in expanded and not (command_available('steamos-session-select') or command_available('steamosctl')):
        print('WARNING: Bazzite Game Mode session switch command not found; desktop switching unavailable until host provides it.')
    if 'steam' in expanded and not command_available('steam'):
        print('WARNING: Steam executable unavailable; Steam actions cannot run until provided by the host.')
    if 'clipboard' in expanded and not a.upgrade:
        if command_available('ydotoold'):setup_ydotool()
        else:print('NOTE: ydotool not yet available, activate service after reboot.')
    if 'ssh' in expanded:setup_ssh(upgrade=a.upgrade)
    if 'bsm-remote' in expanded:
        import remote_access
        if remote_access.install_addon(SRC.parent.parent/'BSM-Remote',interactive=not a.upgrade):
            print('BSM Remote installed. HTTPS files detected. Open BSM Remote in the Manager to enable Instant LAN (HTTP) or HTTPS.')
        else:
            print('BSM Remote installed. Open BSM Remote in the Manager to enable Instant LAN (HTTP) or set up HTTPS.')
        setup_lan_service()
    if 'power' in expanded:setup_power(upgrade=a.upgrade)
    if 'display-manager' in expanded:setup_display_manager(upgrade=a.upgrade)
    if 'keyboard' in expanded:setup_keyboard(upgrade=a.upgrade)
    # Record only files this particular installer placed. Preserve installed components.
    manifest=CONF/'components.json'
    try:data=json.loads(manifest.read_text()) if manifest.exists() else {}
    except (OSError,ValueError):data={}
    data['components']=sorted((set(data.get('components',[]))-{'lan-web'})|(set(expanded)-{'decky'}))
    data['files']={**data.get('files',{}),**installed}
    data['channel']=release_manager.CHANNEL
    release_manager._atomic_bytes(manifest,(json.dumps(data,indent=2)+'\n').encode(),0o600)
    pending={c:sorted(cmd for cmd in SYSTEM_COMMANDS.get(c,{}) if not command_available(cmd)) for c in expanded}
    pending={c:xs for c,xs in pending.items() if xs}
    if pending:
        print('INSTALLATION INCOMPLETE until restart/recheck:',json.dumps(pending,sort_keys=True))
    for unit,component in [('sshd.service','ssh'),('bazzite-shortcuts-ydotoold.service','clipboard'),(KEYBOARD_UNIT,'keyboard')]:
        if component not in expanded: continue
        if unit=='bazzite-shortcuts-ydotoold.service' and Path('/run/ydotool/socket').is_socket(): continue
        if unit=='bazzite-shortcuts-ydotoold.service' and not command_available('ydotoold'):continue
        active=subprocess.run(['systemctl','is-active','--quiet',unit],capture_output=True).returncode==0
        if not active:print('SERVICE CHECK: '+unit+' not active (verify after reboot if dependencies were layered)')
    print('DONE. Components staged:',', '.join(expanded))
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,subprocess.CalledProcessError) as e:
        print('ERROR:',e,file=sys.stderr);sys.exit(1)
