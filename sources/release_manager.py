#!/usr/bin/env python3
"""Release metadata, ZIP validation and the permanent KDE application launcher.

Only the desktop application lives under ~/.local/opt.
"""
from __future__ import annotations
from contextlib import contextmanager
import fcntl
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import stat
import tempfile
import zipfile

VERSION = '1.10.1'
CHANNEL = 'stable'
APP_ID = 'org.bazzite.ShortcutsManager'
APP_DIR = Path.home()/'.local/opt/bazzite-shortcuts-manager'
APP_FILE = APP_DIR/'Bazzite-Shortcuts-Manager.pyz'
WINDOW_CLASS = 'bazzite-shortcuts-manager'
DESKTOP_FILE = Path.home()/'.local/share/applications'/(WINDOW_CLASS+'.desktop')
ICON_DIR = Path.home()/'.local/share/icons/hicolor/256x256/apps'
LEGACY_ICON_FILE = ICON_DIR/'bazzite-shortcuts-manager.png'
KEYBOARD_UNIT = 'bazzite-keyboard-hotkeys.service'
LEGACY_KEYBOARD_UNITS = ('bazzite-audio-hotkey.service', 'bazzite-session-hotkey.service')
REMOTE_DEVICES_FILE = 'remote-devices.json'
REMOTE_INVITE_FILE = 'remote-invite.json'
KEYBOARD_UNITS = (KEYBOARD_UNIT, *LEGACY_KEYBOARD_UNITS)


def icon_identity(image: bytes):
    icon_name = 'bazzite-shortcuts-manager-' + hashlib.sha256(image).hexdigest()[:12]
    return icon_name, ICON_DIR/(icon_name+'.png')


def installed_icon_identity():
    if not APP_FILE.is_file() or APP_FILE.is_symlink():
        return None
    try:
        with zipfile.ZipFile(APP_FILE) as z:
            return icon_identity(z.read('assets/bsm-icon.png'))
    except (OSError,KeyError,zipfile.BadZipFile):
        return None


def remove_obsolete_managed_icons(current):
    """Keep one Manager-owned icon. Do not touch unrelated icon files."""
    if ICON_DIR.is_symlink() or not ICON_DIR.is_dir():
        return []
    candidates = list(ICON_DIR.glob('bazzite-shortcuts-manager-*.png')) + [LEGACY_ICON_FILE]
    removed=[]
    for item in candidates:
        if item == current or item.is_symlink() or not item.is_file():
            continue
        if item != LEGACY_ICON_FILE and not re.fullmatch(
                r'bazzite-shortcuts-manager-[0-9a-f]{12}\.png',item.name):
            continue
        item.unlink()
        removed.append(item.name)
    return removed
MAX_ARCHIVE_BYTES = 24*1024*1024
MAX_TOTAL_UNCOMPRESSED = 70*1024*1024
MAX_MEMBERS = 1800
REMOTE_ASSETS = {
    'index.html': 'text/html; charset=utf-8', 'styles.css': 'text/css; charset=utf-8',
    'app.js': 'text/javascript', 'model.js': 'text/javascript', 'storage.js': 'text/javascript',
    'ui.js': 'text/javascript', 'pdf.js': 'text/javascript', 'sw.js': 'text/javascript',
    'manifest.webmanifest': 'application/manifest+json',
    'icons/icon-192.png': 'image/png', 'icons/icon-512.png': 'image/png',
    'icons/apple-touch-icon.png': 'image/png',
}
REMOTE_LEGACY_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS.update({
    'scanner.js':'text/javascript', 'vendor/jsQR-1.4.0.js':'text/javascript',
    'vendor/jsQR-LICENSE.txt':'text/plain; charset=utf-8', 'icons/favicon.png':'image/png',
})
REMOTE_12_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS['display-layout.js'] = 'text/javascript'
REMOTE_13_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS['guide.txt'] = 'text/plain; charset=utf-8'
REMOTE_14_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS['desktop-viewer.js'] = 'text/javascript'
REMOTE_163_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS['desktop-keyboard.js'] = 'text/javascript'
REMOTE_165_ASSETS = REMOTE_ASSETS.copy()
REMOTE_ASSETS.update({'desktop-audio.js':'text/javascript','qr-worker.js':'text/javascript'})
MINIMUM_CONTENT = {
    '__main__.py','manager.py','release_manager.py','update_install.py',
    'decky_installer.py','reset_tool.py','selective_uninstall.py','service_maintenance.py','ui.html','button_glyphs.json',
    'assets/bsm-icon.png','Bazzite-Complete/Bazzite-Toolkit/install-components.py',
    'Bazzite-Complete/Bazzite-Controller-Shortcuts/install.sh',
    'Decky/BazziteShortcutsManager/plugin.json',
    'Decky/BazziteShortcutsManager/package.json',
    'Decky/BazziteShortcutsManager/dist/index.js', 'release.json',
}


def lan_http_marker(home=None):
    return (home or Path.home()) / '.config/bazzite-shortcuts-manager/lan-http-component'


def lan_http_allowed(home=None):
    marker = lan_http_marker(home)
    if marker.is_symlink():
        return False
    try:
        return marker.read_text(encoding='ascii').strip() == 'installed'
    except FileNotFoundError:
        # Legacy releases had only the shared service unit and no separate marker.
        return True
    except (OSError,ValueError):
        return False


def lan_web_installed(home=None):
    home = home or Path.home()
    return ((home / '.config/systemd/user/bazzite-shortcuts-lan.service').is_file()
            and lan_http_allowed(home))


def runtime_dir():
    return Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')


@contextmanager
def installation_lock():
    """Serialize Manager maintenance across terminals and application instances."""
    with (runtime_dir() / 'bsm-install.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another Manager installation, update or removal is running') from exc
        yield


def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)',value):
        raise ValueError('Invalid release version: expected major.minor.patch (for example 1.2.3)')
    return tuple(map(int,value.split('.')))


def release_channel(info):
    if not isinstance(info,dict) or info.get('app_id') != APP_ID:
        raise ValueError('Unrecognized application release metadata')
    version_tuple(info.get('version'))
    if info.get('format') == 1 and 'channel' not in info:
        return 'experimental'
    if info.get('format') == 2 and info.get('channel') == CHANNEL:
        return CHANNEL
    raise ValueError('Unsupported release format or distribution channel')


def check_entries(z, *, max_bytes=MAX_TOTAL_UNCOMPRESSED):
    members=z.infolist()
    if len(members)>MAX_MEMBERS:raise ValueError('Release ZIP contains too many files')
    names=set();total=0
    for m in members:
        name=m.filename
        rel=PurePosixPath(name)
        if ('\\' in name or '\x00' in m.orig_filename or not rel.parts or rel.is_absolute() or
                '..' in rel.parts or ':' in rel.parts[0] or
                name != rel.as_posix()+('/' if m.is_dir() else '')):
            raise ValueError('Release ZIP contains an unsafe path')
        if name in names or (name.rstrip('/') + '/' if not m.is_dir() else name.rstrip('/')) in names:
            raise ValueError('Release ZIP has duplicate file entries')
        names.add(name)
        mode=(m.external_attr>>16)&0o170000
        if mode not in (0,stat.S_IFREG,stat.S_IFDIR):
            raise ValueError('Release ZIP contains links or unsupported file types')
        if m.file_size>16*1024*1024 or (m.compress_size and m.file_size>m.compress_size*250):
            raise ValueError('Release ZIP contains an oversized or highly compressed file')
        total+=m.file_size
        if total>max_bytes:raise ValueError('Release ZIP exceeds the unpacked-size limit')
    return names


def inspect_pyz(pyz):
    """Validate a supported Manager payload without executing code from the ZIP."""
    path=Path(pyz)
    if not path.is_file() or path.is_symlink() or path.stat().st_size>MAX_ARCHIVE_BYTES:
        raise ValueError('Invalid or oversized Manager .pyz')
    try:
        with zipfile.ZipFile(path) as z:
            names=check_entries(z)
            if not MINIMUM_CONTENT.issubset(names):
                raise ValueError('The application payload is missing required Manager or Decky files')
            info=json.loads(z.read('release.json'))
            plugin=json.loads(z.read('Decky/BazziteShortcutsManager/package.json'))
            identity=json.loads(z.read('Decky/BazziteShortcutsManager/plugin.json'))
            if not all(isinstance(data, dict) for data in (info, plugin, identity)):
                raise ValueError('Invalid Manager or Decky release metadata')
            version=info.get('version')
            channel=release_channel(info)
            if version_tuple(version)>=(1,6,0) and not {'remote_tailscale.py','remote_dns.py'} <= names:
                raise ValueError('Missing BSM Remote connection support')
            if channel==CHANNEL and not {
                'install_selected.py','Bazzite-Complete/Bazzite-Toolkit/bin/display_audio.py'
            }.issubset(names):
                raise ValueError('Missing stable component installer or audio helper')
            if channel==CHANNEL and version_tuple(version)>=(1,1,0) and 'wake_on_controller.py' not in names:
                raise ValueError('Missing Wake-on-Controller helper')
            if version_tuple(version)>=(1,1,4):
                if not {'remote_access.py','remote_server.py','remote_sync.py'}.issubset(names):
                    raise ValueError('Missing BSM Remote integration files')
            if version_tuple(version)>=(1,7,0) and 'wake_on_lan.py' not in names:
                raise ValueError('Missing Ethernet Wake-on-LAN helper')
            if version_tuple(version)>=(1,5,0) and 'remote_desktop.py' not in names:
                raise ValueError('Missing Remote Desktop Streaming integration')
            if version_tuple(version)>=(1,6,4) and 'remote_layout.py' not in names:
                raise ValueError('Missing Remote Desktop display recovery support')
            if version_tuple(version)>=(1,1,4):
                assets = (REMOTE_ASSETS if version_tuple(version)>=(1,6,6) else
                          REMOTE_165_ASSETS if version_tuple(version)>=(1,6,5) else
                          REMOTE_163_ASSETS if version_tuple(version)>=(1,6,3) else
                          REMOTE_14_ASSETS if version_tuple(version)>=(1,4,3) else
                          REMOTE_13_ASSETS if version_tuple(version)>=(1,3,0) else
                          REMOTE_12_ASSETS if version_tuple(version)>=(1,2,0) else REMOTE_LEGACY_ASSETS)
                remote = {'BSM-Remote/'+name for name in (*assets,'LICENSE')}
                if not remote.issubset(names):
                    raise ValueError('Missing BSM Remote component files')
                worker = z.read('BSM-Remote/sw.js').decode('utf-8')
                if f"const VERSION = '{version}-" not in worker:
                    raise ValueError('BSM Remote version does not match the Manager release')
                for asset in assets.keys() - {'sw.js'}:
                    checksum = base64.b64encode(hashlib.sha256(z.read('BSM-Remote/'+asset)).digest()).decode('ascii')
                    if json.dumps(asset)+':'+json.dumps('sha256-'+checksum) not in worker:
                        raise ValueError('BSM Remote asset integrity mismatch: '+asset)
            if version_tuple(version)>=(1,1,5) and 'remote_acme.py' not in names:
                raise ValueError('Missing BSM Remote automatic HTTPS setup module')
            if version_tuple(version)>=(1,2,0) and 'assets/favicon.png' not in names:
                raise ValueError('Missing Manager favicon')
            if version_tuple(version)>=(1,3,0) and 'host_dependencies.py' not in names:
                raise ValueError('Missing Manager dependency ownership helper')
            if (plugin.get('version')!=version or identity.get('name')!='BazziteShortcutsManager'):
                raise ValueError('Manager and Decky release identifiers do not match')
            source=z.read('release_manager.py').decode('utf-8')
            if not re.search(r"^VERSION\s*=\s*['\"]"+re.escape(version)+r"['\"]",source,re.M):
                raise ValueError('Manager source version does not match release metadata')
            installer=z.read('decky_installer.py').decode('utf-8')
            pinned=re.search(r"^VERSION\s*=\s*['\"]([^'\"]+)['\"]",installer,re.M)
            linked=re.search(r'^VERSION\s*=\s*release_manager\.VERSION\s*$',installer,re.M)
            if (pinned and pinned.group(1)!=version) or (not pinned and not linked):
                raise ValueError('Bundled Decky installer version does not match this release')
            with path.open('rb') as stream:
                digest=hashlib.file_digest(stream,'sha256').hexdigest()
            return {'version':version,'channel':channel,'app_id':APP_ID,'sha256':digest}
    except (zipfile.BadZipFile,UnicodeError,KeyError,TypeError,RuntimeError) as e:
        raise ValueError('Not a compatible Bazzite Shortcuts Manager payload') from e


def inspect_archive(path):
    """Require exactly one top-level Manager PYZ in an ordinary release ZIP."""
    path=Path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_size>MAX_ARCHIVE_BYTES:
        raise ValueError('Select a valid release ZIP (maximum 24 MiB)')
    try:
        with zipfile.ZipFile(path) as z:
            names=check_entries(z)
            found=[s for s in names if s.lower().endswith('.pyz')]
            if len(found)!=1:
                raise ValueError('The ZIP must contain exactly one Manager .pyz at the top level')
            member=found[0]
            parts=PurePosixPath(member).parts
            if len(parts)==2:
                root_prefix=parts[0]+'/'
                if not all(n==parts[0] or n.startswith(root_prefix) for n in names):
                    raise ValueError('The ZIP must contain exactly one Manager .pyz at the top level')
            elif len(parts)!=1:
                raise ValueError('The ZIP must contain exactly one Manager .pyz at the top level')
            filename=parts[-1]
            if not re.fullmatch(r'Bazzite-Shortcuts-Manager-\d+\.\d+\.\d+\.pyz',filename,re.I):
                raise ValueError('Unexpected Manager executable name in release ZIP')
            if z.getinfo(member).file_size>MAX_ARCHIVE_BYTES:
                raise ValueError('Embedded application exceeds the size limit')
            with tempfile.TemporaryDirectory(prefix='bsm-inspect-') as temp:
                app=Path(temp)/'release.pyz'
                with z.open(member) as inp, app.open('wb') as out:shutil.copyfileobj(inp,out,128*1024)
                meta=inspect_pyz(app)
            if filename.lower()!=f'bazzite-shortcuts-manager-{meta["version"]}.pyz'.lower():
                raise ValueError('The package filename and embedded release version differ')
            return {**meta,'member':member,'size':path.stat().st_size}
    except (zipfile.BadZipFile,KeyError,OSError,RuntimeError) as e:
        raise ValueError('Unable to read a compatible Manager release ZIP') from e


def extract_app_from_archive(path,output):
    verified=inspect_archive(path)
    with zipfile.ZipFile(path) as z, Path(output).open('wb') as f:
        with z.open(verified['member']) as source:shutil.copyfileobj(source,f,128*1024)
    if inspect_pyz(output)['sha256'] != verified['sha256']:
        raise ValueError('Release archive changed while extracting the application')
    return verified


def extract_payload(pyz,folder):
    with zipfile.ZipFile(pyz) as z:
        check_entries(z)
        for member in z.infolist():
            target=Path(folder).joinpath(*PurePosixPath(member.filename).parts)
            if member.is_dir():target.mkdir(parents=True,exist_ok=True)
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(member) as src, target.open('wb') as dst:shutil.copyfileobj(src,dst,128*1024)


def check_update_version(candidate):
    """Compare production versions only within the stable distribution channel."""
    if candidate.get('channel') != CHANNEL:
        raise ValueError('Choose a release from the stable branch')
    incoming=version_tuple(candidate['version'])
    official=[VERSION]
    installed=[]
    if APP_FILE.exists():
        app=inspect_pyz(APP_FILE)
        installed.append(app['version'])
        if app['channel']==CHANNEL:
            official.append(app['version'])
    backend=Path.home()/'.local/share/bazzite-shortcuts-manager/backend/release.json'
    if backend.is_file():
        info=json.loads(backend.read_text(encoding='utf-8'))
        if release_channel(info)==CHANNEL:
            official.append(info['version'])
        installed.append(info['version'])
    config=Path.home()/'.config/bazzite-shortcuts-manager'
    stamp=config/'version'
    if stamp.is_file():
        recorded=stamp.read_text(encoding='utf-8').strip()
        version_tuple(recorded)
        installed.append(recorded)
        manifest=config/'components.json'
        if manifest.is_file():
            components=json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(components,dict):
                raise ValueError('Invalid component manifest')
            if components.get('channel')==CHANNEL:
                official.append(recorded)
    newest=max(official,key=version_tuple)
    if incoming<version_tuple(newest):
        raise ValueError(f'Choose stable {newest} or later to update this installation')
    return max(installed,key=version_tuple) if installed else VERSION


def managed_ssh_installed():
    home=Path.home()
    dispatcher=home/'.local/share/bazzite-shortcuts-manager/bin/bsm-action'
    if not dispatcher.is_file() or dispatcher.is_symlink():
        return False
    try:
        data=json.loads((home/'.config/bazzite-shortcuts-manager/components.json').read_text())
        if isinstance(data,dict) and isinstance(data.get('components'),list):
            return 'ssh' in data['components']
    except (OSError,ValueError):
        pass
    rc=home/'.bashrc'
    try:
        return (rc.is_file() and not rc.is_symlink() and
                '# >>> BAZZITE SHORT SSH COMMANDS >>>' in rc.read_text(encoding='utf-8'))
    except OSError:
        return False


def desktop_executable():
    value=str(APP_FILE)
    for char in ('\\','"',chr(96),'$'):
        value=value.replace(char,'\\'+char)
    return value.replace('%','%%')


def installed_version():
    if not APP_FILE.is_file() or APP_FILE.is_symlink():return None
    try:return inspect_pyz(APP_FILE)['version']
    except (ValueError,OSError):return None


def launcher_state():
    """Report installed files, not an unverified claim about Plasma menu indexing."""
    valid=False
    if DESKTOP_FILE.is_file() and not DESKTOP_FILE.is_symlink():
        content=DESKTOP_FILE.read_text(encoding='utf-8',errors='replace')
        valid=('X-Bazzite-Shortcuts-Manager=true' in content and
               'Exec=python3 "'+desktop_executable()+'"' in content.splitlines() and
               'Name=Bazzite Shortcuts Manager' in content)
    version=installed_version()
    icon_info=installed_icon_identity()
    icon_name,icon_path = icon_info if icon_info else ('',LEGACY_ICON_FILE)
    if icon_info and valid:
        valid = ('Icon='+icon_name) in content.splitlines()
    return {'installed':bool(valid and version and icon_path.is_file() and not icon_path.is_symlink()),
            'path':str(APP_FILE),'desktop':str(DESKTOP_FILE),'icon':str(icon_path),
            'version':version}


def refresh_kde_menu():
    """Ask KDE to reindex desktop entries, including freshly installed apps.

    Return an explicit result: installing files is not proof that the launcher
    has appeared in the currently running Plasma menu.
    """
    command=next((shutil.which(name) for name in ('kbuildsycoca6','kbuildsycoca5')
                  if shutil.which(name)), None)
    if command is None:
        return {'refreshed':False,
                'message':'KDE menu refresh tool was not found. The launcher files are installed, but Plasma may need a new login to show the app.'}
    try:
        result=subprocess.run([command,'--noincremental'],capture_output=True,
                              text=True,timeout=25,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'refreshed':False,'message':f'KDE menu refresh could not complete: {exc}. The launcher files remain installed.'}
    if result.returncode:
        note=(result.stderr or result.stdout or '').strip()[:220]
        return {'refreshed':False,
                'message':f'KDE menu refresh exited with code {result.returncode}. {note}'}
    return {'refreshed':True,
            'message':'KDE application index refreshed. Search for Bazzite Shortcuts Manager in the application launcher.'}


def _safe_parent(path):
    """Protect managed directories without rejecting OS-managed home aliases.

    On immutable distributions such as Bazzite, /home is commonly a link to
    /var/home. Resolve the *trusted home root* first and reject links only
    inside the Manager-controlled path relative to that home directory.
    """
    destination=Path(path)
    home=Path.home()
    try:
        relative=destination.relative_to(home)
    except ValueError as exc:
        raise ValueError('The application install path is outside the user home directory') from exc
    if len(relative.parts)<2 or '..' in relative.parts:
        raise ValueError('The application destination must be inside a managed directory')
    try:
        parent=home.resolve(strict=True)
    except OSError as exc:
        raise ValueError('Unable to resolve the user home directory') from exc
    if not parent.is_dir():
        raise ValueError('The user home path is not a directory')
    for part in relative.parts[:-1]:
        parent=parent/part
        if parent.is_symlink():
            raise ValueError('The application install path contains a symbolic link inside the user home directory')
        if parent.exists() and not parent.is_dir():
            raise ValueError('The application install path contains a non-directory component')
        parent.mkdir(exist_ok=True)
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise ValueError('The destination conflicts with an existing file or link')


def _atomic_bytes(dest,data,mode=0o644):
    _safe_parent(dest)
    fd,tmp=tempfile.mkstemp(prefix='.bsm-',dir=dest.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode)
        os.replace(tmp,dest)
    finally:Path(tmp).unlink(missing_ok=True)


def _remove_obsolete_managed_entries():
    """Retire duplicate *Manager-owned* desktop IDs from earlier installations.

    The canonical entry is never removed. Do not touch unmarked user-created
    shortcuts, unrelated applications, or symbolic links.
    """
    removed=[]
    folder=DESKTOP_FILE.parent
    if not folder.is_dir() or folder.is_symlink():
        return removed
    for old in folder.glob('*.desktop'):
        if old==DESKTOP_FILE or old.is_symlink() or not old.is_file():
            continue
        # Restrict cleanup to the namespace used by this project, then verify
        # the ownership marker before changing anything.
        stem=old.stem.lower()
        if not (stem.startswith('bazzite-shortcuts-manager') or
                stem.startswith('org.bazzite.shortcutsmanager')):
            continue
        try:
            body=old.read_text(encoding='utf-8',errors='replace')
            if not any(line.strip()=='X-Bazzite-Shortcuts-Manager=true'
                       for line in body.splitlines()):
                continue
            old.unlink()
            removed.append(old.name)
        except OSError as exc:
            raise RuntimeError('Cannot remove a previous Manager-owned KDE shortcut: '+str(old)) from exc
    return removed


def _remove_obsolete_versioned_bundles():
    """Remove old verified Manager payloads in the permanent app folder only.

    Versions stored in Downloads or any other user folder are not touched.
    Never follow links or delete an unrelated file that merely has a similar name.
    """
    removed=[]
    if not APP_DIR.is_dir() or APP_DIR.is_symlink():
        return removed
    for old in APP_DIR.iterdir():
        if old==APP_FILE or old.is_symlink() or not old.is_file():
            continue
        if not re.fullmatch(r'Bazzite-Shortcuts-Manager-\d+\.\d+\.\d+\.pyz', old.name, re.I):
            continue
        try:
            if inspect_pyz(old)['app_id']!=APP_ID:
                continue
            old.unlink()
            removed.append(old.name)
        except ValueError:
            continue  # Unrecognized user file: never delete by filename alone.
        except OSError as exc:
            raise RuntimeError('Cannot remove a previous versioned Manager bundle: '+str(old)) from exc
    return removed


def install_launcher(pyz):
    pyz=Path(pyz).resolve()
    metadata=inspect_pyz(pyz)
    check_update_version(metadata)
    _safe_parent(APP_FILE)
    _safe_parent(DESKTOP_FILE)
    if DESKTOP_FILE.is_file() and 'X-Bazzite-Shortcuts-Manager=true' not in DESKTOP_FILE.read_text(errors='replace'):
        raise ValueError('Existing KDE shortcut belongs to another application')
    # No dependency on the Downloads directory or extracted release archive.
    if pyz!=APP_FILE:
        _atomic_bytes(APP_FILE,pyz.read_bytes(),0o755)
    else:
        APP_FILE.chmod(0o755)
    with zipfile.ZipFile(APP_FILE) as z:icon=z.read('assets/bsm-icon.png')
    icon_name,icon_path=icon_identity(icon)
    _atomic_bytes(icon_path,icon)
    # Escape field-code and shell-sensitive characters in desktop-entry arguments.
    executable=desktop_executable()
    desktop=(
        '[Desktop Entry]\nType=Application\nName=Bazzite Shortcuts Manager\n'
        'Comment=Configure Bazzite actions and shortcuts\n'
        f'Exec=python3 "{executable}"\nIcon={icon_name}\n'
        'Terminal=false\nCategories=Utility;Settings;\n'
        f'StartupWMClass={WINDOW_CLASS}\n'
        'X-Bazzite-Shortcuts-Manager=true\n')
    _atomic_bytes(DESKTOP_FILE,desktop.encode('utf-8'))
    # Check the actual installed application, desktop entry, and icon before
    # claiming success. The Plasma index is a separate best-effort step.
    installed=launcher_state()
    if not installed['installed'] or installed['version']!=metadata['version']:
        raise RuntimeError('KDE application files failed the post-install verification')
    removed=_remove_obsolete_managed_entries()
    old_bundles=_remove_obsolete_versioned_bundles()
    old_icons=remove_obsolete_managed_icons(icon_path)
    cache=refresh_kde_menu()
    return {**installed,'menu_refreshed':cache['refreshed'], 'obsolete_launchers_removed':removed,
            'obsolete_bundles_removed':old_bundles,'obsolete_icons_removed':old_icons,
            'message':('KDE application installed in '+str(APP_FILE)+'. '+cache['message']+
                       (' Removed '+str(len(removed))+' obsolete Manager shortcuts.' if removed else '')+
                       (' Removed '+str(len(old_bundles))+' obsolete installed bundles.' if old_bundles else '')+
                       ' This installation replaces the existing version; it does not create another app.'+
                       ' Downloaded ZIP and extracted files may now be deleted.')}
