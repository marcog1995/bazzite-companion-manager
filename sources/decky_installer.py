#!/usr/bin/env python3
"""Install the bundled optional Decky plugin through the desktop Install flow.

This module does not install Decky Loader, replace controller settings, or run
arbitrary commands. Installation is explicit and performed from Konsole.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

HOME = Path.home()
APP = HOME / '.local/share/bazzite-shortcuts-manager'
CONF = HOME / '.config/bazzite-shortcuts-manager'
PLUGINS = HOME / 'homebrew/plugins'
DEST = PLUGINS / 'BazziteShortcutsManager'
SOURCE_ROOT = Path(__file__).resolve().parent
SOURCE = SOURCE_ROOT / 'Decky/BazziteShortcutsManager'
EXPECTED = (
    'plugin.json', 'package.json', 'main.py', 'bridge.py',
    'dist/index.js', 'README.md', 'LICENSE',
)
import release_manager
VERSION = release_manager.VERSION


def run(args):
    subprocess.run([str(x) for x in args], check=True)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed_loader():
    if not (HOME/'homebrew').is_dir():
        return False
    for base in (['systemctl','--user'], ['systemctl']):
        try:
            p = subprocess.run([*base,'show','plugin_loader.service','--property=LoadState','--value'],
                               capture_output=True, text=True, timeout=4)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if p.returncode == 0 and p.stdout.strip() == 'loaded':
            return True
    return False


def safe_location(path):
    """Avoid following a symbolic-link Decky installation or destination."""
    current = path
    while current != HOME.parent and current != current.parent:
        if current.is_symlink():
            raise ValueError('Decky installation uses a symbolic-link path: ' + str(current))
        current = current.parent


def validate_package():
    safe_location(SOURCE)
    if not SOURCE.is_dir():
        raise ValueError('Bundled Decky plugin is missing')
    for name in EXPECTED:
        path = SOURCE / name
        if not path.is_file() or path.is_symlink():
            raise ValueError('Bundled Decky plugin file is missing or unsafe: ' + name)
    info=json.loads((SOURCE/'plugin.json').read_text(encoding='utf-8'))
    if info.get('name')!='BazziteShortcutsManager':
        raise ValueError('Invalid bundled plugin identity')
    info=json.loads((SOURCE/'package.json').read_text(encoding='utf-8'))
    if info.get('version')!=VERSION:
        raise ValueError('Bundled Decky plugin version does not match this release')
    import ast
    for name in ('main.py','bridge.py'):
        ast.parse((SOURCE/name).read_text(encoding='utf-8'), filename=name)


def validate_target():
    safe_location(DEST)
    if DEST.exists():
        if not DEST.is_dir():
            raise ValueError('Decky plugin destination is not a directory')
        info_file=DEST/'plugin.json'
        if info_file.is_symlink() or not info_file.is_file():
            raise ValueError('Existing Decky plugin directory cannot be verified')
        try:
            info=json.loads(info_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('Existing Decky plugin identity is invalid')
        if info.get('name')!='BazziteShortcutsManager':
            raise ValueError('Decky plugin destination belongs to another plugin')


def ready_backend():
    version=CONF/'version'
    try:
        actual=version.read_text(encoding='utf-8').strip()
    except OSError:
        actual=''
    if actual!=VERSION:
        return False, 'Installed Manager core must be updated with this release'
    bundled={
        APP/'backend/manager.py':SOURCE_ROOT/'manager.py',
        APP/'bin/steam_hid.py':SOURCE_ROOT/'Bazzite-Complete/Bazzite-Controller-Shortcuts/src/steam_hid.py',
        APP/'bin/bazzite-controller-gamepads.py':SOURCE_ROOT/'Bazzite-Complete/Bazzite-Controller-Shortcuts/src/bazzite-controller-gamepads.py',
    }
    for dest,source in bundled.items():
        if dest.is_symlink() or not dest.is_file() or not source.is_file() or sha(dest)!=sha(source):
            return False, 'Update the shared Manager and controller readers under Install before installing Decky'
    for name in ('steam.json','generic.json'):
        if not (CONF/'controllers'/name).is_file():
            return False, 'Controller settings are not installed. Select Controllers in Install'
    return True, 'Shared Manager and controller readers match the bundled release'


def restart_loader(strict=False):
    for prefix,privileged in ((['systemctl','--user'],False),(['systemctl'],True)):
        try:
            current=subprocess.run([*prefix,'is-active','--quiet','plugin_loader.service'],
                                   stdin=subprocess.DEVNULL,timeout=5)
        except (OSError,subprocess.TimeoutExpired):
            continue
        if current.returncode==0:
            try:
                run((['sudo'] if privileged else []) + prefix + ['restart','plugin_loader.service'])
                return 'Decky Loader reloaded'
            except subprocess.CalledProcessError:
                if strict:
                    raise
                return 'Plugin installed; reload Decky Loader manually if necessary'
    return 'Plugin installed; start Decky Loader to load it'


def install(upgrade=False, strict=False):
    if os.geteuid()==0:
        raise ValueError('Launch installation as your desktop user, not root')
    ok,message=ready_backend()
    if not ok:raise ValueError(message)
    validate_target()
    runtime_files=('plugin.json', 'main.py', 'bridge.py', 'dist/index.js', 'README.md', 'LICENSE')
    if upgrade and DEST.is_dir() and all(
            (DEST/name).is_file() and not (DEST/name).is_symlink() and sha(DEST/name)==sha(SOURCE/name)
            for name in runtime_files):
        pkg_dest=DEST/'package.json'
        pkg_src=SOURCE/'package.json'
        if pkg_dest.is_file() and not pkg_dest.is_symlink() and sha(pkg_dest)!=sha(pkg_src):
            if os.access(pkg_dest,os.W_OK):
                pkg_dest.write_bytes(pkg_src.read_bytes())
            elif subprocess.run(['sudo','-n','true'],capture_output=True).returncode==0:
                subprocess.run(['sudo','install','-m','0644',str(pkg_src),str(pkg_dest)],check=False)
        manifest=CONF/'components.json'
        try:
            data=json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
            if not isinstance(data,dict):data={}
            data['components']=sorted(set(data.get('components',[]))|{'decky'})
            manifest.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
        except (OSError, ValueError, TypeError):
            pass
        print('Decky plugin runtime files already up to date; shared backend updated to '+VERSION+'.')
        return
    # Decky generally owns its plugins directory as root. Request sudo only
    # when the destination cannot be modified by the desktop user.
    plugins=PLUGINS
    safe_location(plugins)
    if not plugins.exists():
        if os.access(plugins.parent, os.W_OK):
            plugins.mkdir(parents=True, exist_ok=True)
        else:
            run(['sudo','install','-d','-m','0755',str(plugins)])
    safe_location(plugins)
    elevated=(not os.access(plugins,os.W_OK) or
              (DEST.exists() and not os.access(DEST,os.W_OK)))
    prefix=['sudo'] if elevated else []
    token=uuid.uuid4().hex[:16]
    staged=plugins/('.bsm-stage-'+token)
    backup=plugins/('.bsm-backup-'+token)
    # Local and root-owned installs use the same limited fixed source folder.
    renamed=False
    try:
        run(prefix+['cp','-a','--',str(SOURCE),str(staged)])
        if DEST.exists():
            run(prefix+['mv','--',str(DEST),str(backup)])
            renamed=True
        try:
            run(prefix+['mv','--',str(staged),str(DEST)])
        except subprocess.CalledProcessError:
            if renamed:
                run(prefix+['mv','--',str(backup),str(DEST)])
                renamed=False
            raise
        if renamed:
            run(prefix+['rm','-rf','--',str(backup)])
    finally:
        if staged.exists() and not staged.is_symlink():
            subprocess.run(prefix+['rm','-rf','--',str(staged)],check=False)
    print('Installed Decky plugin:',DEST)
    manifest=CONF/'components.json'
    try:
        data=json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
        if not isinstance(data,dict):data={}
        data['components']=sorted(set(data.get('components',[]))|{'decky'})
        manifest.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    except (OSError, ValueError, TypeError) as exc:
        if strict:
            raise
        print('WARNING: plugin installed, but component manifest update failed:',exc)
    print(restart_loader(strict=strict))
    print('Controller mappings, settings and unrelated Decky plugins were preserved.')


def uninstall():
    """Remove only the installed plugin with the Manager's verified identity."""
    if os.geteuid()==0:
        raise ValueError('Run as the desktop user, not root')
    validate_target()
    if not DEST.exists():
        print('Decky plugin is not installed. Nothing to remove.')
        return
    safe_location(DEST)
    prefix=['sudo'] if (not os.access(PLUGINS,os.W_OK) or not os.access(DEST,os.W_OK)) else []
    # Validate again immediately before deletion; never remove the loader or
    # any other plugin, even if its directory has a similar name.
    validate_target()
    run(prefix+['rm','-rf','--',str(DEST)])
    manifest=CONF/'components.json'
    try:
        data=json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
        if isinstance(data,dict):
            data['components']=sorted(set(data.get('components',[]))-{'decky'})
            manifest.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
            manifest.chmod(0o600)
    except (OSError,ValueError,TypeError) as exc:
        print('WARNING: Decky removed, component manifest could not be updated:',exc)
    print('Removed Decky plugin:',DEST)
    print('Decky Loader, controller mappings and the Manager were preserved.')
    print(restart_loader().replace('Plugin installed','Plugin removed'))


def main():
    parser=argparse.ArgumentParser(description='Install the bundled Decky plugin')
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--uninstall',action='store_true')
    parser.add_argument('--upgrade',action='store_true')
    parser.add_argument('--strict',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.uninstall:
        if args.dry_run:raise ValueError('Choose either --dry-run or --uninstall')
        uninstall()
        return 0
    validate_package()
    validate_target()
    print('Decky plugin: '+VERSION)
    print('Destination: '+str(DEST))
    print('Decky Loader service: '+('detected' if installed_loader() else 'NOT FOUND'))
    print('Bundled plugin files:',', '.join(EXPECTED))
    if not installed_loader():
        raise ValueError('Decky Loader is not detected. Install Decky Loader from its official distribution before selecting this plugin. No third-party installer is run automatically.')
    if args.dry_run:
        print('SHARED RUNTIME: the same installation will update the core and both controller readers first.')
        print('PREVIEW ONLY: no Decky files or services changed.')
    else:
        install(upgrade=args.upgrade, strict=args.strict)
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        sys.exit(1)
