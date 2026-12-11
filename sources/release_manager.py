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

import bcm_paths
import re
import shlex
import shutil
import subprocess
import stat
import tempfile
import zipfile

def _xdg_root(variable, default, home):
    path = Path(os.environ.get(variable) or default)
    return path if path.is_absolute() and path.is_relative_to(home) else default


VERSION = '1.0.10'
CHANNEL = 'stable'
VERSION_LABEL = VERSION.removesuffix('.0') if VERSION.count('.') == 2 else VERSION
APP_ID = bcm_paths.APP_ID
APP_DIR = bcm_paths.app_dir()
APP_FILE = APP_DIR/bcm_paths.APP_FILE_NAME
WINDOW_CLASS = bcm_paths.SLUG
DESKTOP_MARKER = 'X-Bazzite-Companion-Manager=true'
ICON_PATTERN = re.compile(r'bazzite-companion-manager(?:-[0-9a-f]{12})?\.png')
DATA_HOME = _xdg_root('XDG_DATA_HOME',Path.home()/'.local/share',Path.home())
DESKTOP_FILE = DATA_HOME/'applications'/(WINDOW_CLASS+'.desktop')
ICON_DIR = DATA_HOME/'icons/hicolor/256x256/apps'
LEGACY_ICON_FILE = ICON_DIR/'bazzite-companion-manager.png'
KEYBOARD_UNIT = bcm_paths.KEYBOARD_UNIT
REMOTE_DEVICES_FILE = 'remote-devices.json'
REMOTE_INVITE_FILE = 'remote-invite.json'
KEYBOARD_UNITS = (KEYBOARD_UNIT,)


def icon_identity(image: bytes):
    icon_name = 'bazzite-companion-manager-' + hashlib.sha256(image).hexdigest()[:12]
    return icon_name, ICON_DIR/(icon_name+'.png')


def installed_icon_identity():
    if not APP_FILE.is_file() or APP_FILE.is_symlink():
        return None
    try:
        with zipfile.ZipFile(APP_FILE) as z:
            return icon_identity(z.read('assets/bcm-icon.png'))
    except (OSError,KeyError,zipfile.BadZipFile):
        return None


def remove_obsolete_managed_icons(current):
    """Keep one Manager-owned icon. Do not touch unrelated icon files."""
    removed = []
    for path in launcher_icons(Path.home()):
        if path != current:
            path.unlink()
            removed.append(path.name)
    return removed
MAX_ARCHIVE_BYTES = 24*1024*1024
MAX_TOTAL_UNCOMPRESSED = 70*1024*1024
MAX_MEMBERS = 1800
REMOTE_ASSETS = {
    'index.html': 'text/html; charset=utf-8', 'styles.css': 'text/css; charset=utf-8',
    'app.js': 'text/javascript', 'app-update.js': 'text/javascript', 'model.js': 'text/javascript', 'storage.js': 'text/javascript',
    'ui.js': 'text/javascript', 'pdf.js': 'text/javascript', 'sw.js': 'text/javascript',
    'remote-worker.js': 'text/javascript',
    'manifest.webmanifest': 'application/manifest+json',
    'icons/icon-192.png': 'image/png', 'icons/icon-512.png': 'image/png',
    'icons/apple-touch-icon.png': 'image/png',
}
REMOTE_ASSETS.update({
    'scanner.js':'text/javascript', 'vendor/jsQR-1.4.0.js':'text/javascript',
    'vendor/jsQR-LICENSE.txt':'text/plain; charset=utf-8', 'icons/favicon.png':'image/png',
})
REMOTE_ASSETS['display-layout.js'] = 'text/javascript'
REMOTE_ASSETS['file-transfer.js'] = 'text/javascript'
REMOTE_ASSETS['guide.txt'] = 'text/plain; charset=utf-8'
REMOTE_ASSETS['desktop-viewer.js'] = 'text/javascript'
REMOTE_ASSETS['desktop-keyboard.js'] = 'text/javascript'
REMOTE_ASSETS.update({'desktop-audio.js':'text/javascript','qr-worker.js':'text/javascript',
                      'remote-input.js':'text/javascript'})
MINIMUM_CONTENT = {
    '__main__.py','manager.py','release_manager.py','update_install.py',
    'decky_installer.py','reset_tool.py','selective_uninstall.py','service_maintenance.py','ui.html','button_glyphs.json',
    'bcm_paths.py','assets/bcm-icon.png','assets/favicon.png','BCM-Components/BCM-Toolkit/install-components.py',
    'BCM-Components/BCM-Controller-Shortcuts/install.sh',
    'Decky/BazziteCompanionManager/plugin.json',
    'Decky/BazziteCompanionManager/package.json',
    'Decky/BazziteCompanionManager/dist/index.js', 'release.json',
    'install_selected.py', 'host_dependencies.py', 'wake_on_controller.py', 'wake_on_lan.py',
    'remote_access.py', 'remote_acme.py', 'remote_desktop.py', 'remote_dns.py', 'remote_layout.py',
    'remote_server.py', 'remote_sync.py', 'remote_tailscale.py', 'display_discovery.py',
    'BCM-Components/BCM-Toolkit/bin/display_audio.py',
}
REMOTE_INPUT_CONTENT = {'remote_input.py', 'BCM-Components/BCM-Toolkit/bin/remote-input'}


def lan_web_installed(home=None):
    home = home or Path.home()
    return (home / '.config/systemd/user' / bcm_paths.REMOTE_UNIT).is_file()


runtime_dir = bcm_paths.runtime_dir


@contextmanager
def installation_lock():
    """Serialize Manager maintenance across terminals and application instances."""
    with (runtime_dir() / 'bcm-install.lock').open('a') as lock:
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
            info=json.loads(z.read('release.json'))
            channel=release_channel(info)
            version=info['version']
            # Validate an installed launcher against the requirements of its
            # own release. New resources must not make the preceding valid
            # launcher look corrupt while a maintenance update is replacing it.
            required_content = set(MINIMUM_CONTENT)
            if version_tuple(version) >= (1,0,7):
                required_content.update(REMOTE_INPUT_CONTENT)
            if version_tuple(version) >= (1,0,10):
                required_content.add('BCM-Components/BCM-Toolkit/bin/gamescope_keyboard.py')
            if version_tuple(version) >= (1,0,8):
                required_content.add('component_state.py')
            if not required_content.issubset(names):
                raise ValueError('The application payload is missing required Manager or Decky files')
            plugin=json.loads(z.read('Decky/BazziteCompanionManager/package.json'))
            identity=json.loads(z.read('Decky/BazziteCompanionManager/plugin.json'))
            if not all(isinstance(data, dict) for data in (info, plugin, identity)):
                raise ValueError('Invalid Manager or Decky release metadata')
            # Maintenance validates the installed package as well as the candidate.
            # The automatic update client first shipped in 1.0.2.
            assets = set(REMOTE_ASSETS)
            if version_tuple(version) < (1,0,2):
                assets = assets - {'app-update.js'}
            if version_tuple(version) < (1,0,4):
                assets = assets - {'file-transfer.js'}
            elif 'file_transfer.py' not in names:
                raise ValueError('Missing BCM File Transfer backend')
            if version_tuple(version) < (1,0,7):
                assets = assets - {'remote-input.js'}
            if version_tuple(version) >= (1,0,5):
                if not {'guides.json','manager_preferences.py'}.issubset(names):
                    raise ValueError('Missing Manager preferences or integrated guides')
                manual = json.loads(z.read('guides.json'))
                if manual.get('version') != version or not manual.get('guides'):
                    raise ValueError('The integrated guides do not match the Manager release')
            if version_tuple(version) >= (1,0,6) and 'components.py' not in names:
                raise ValueError('Missing BCM component registry')
            if version_tuple(version) < (1,0,10):
                assets.discard('remote-worker.js')
            elif z.read('BCM-Remote/remote-worker.js') != z.read('BCM-Remote/sw.js'):
                raise ValueError('BCM Remote service worker entry points do not match')
            remote = {'BCM-Remote/'+name for name in (*assets,'LICENSE')}
            if not remote.issubset(names):
                raise ValueError('Missing BCM Remote component files')
            worker = z.read('BCM-Remote/sw.js').decode('utf-8')
            if f"const VERSION = '{version}-" not in worker:
                raise ValueError('BCM Remote version does not match the Manager release')
            for asset in assets - {'sw.js','remote-worker.js'}:
                checksum = base64.b64encode(hashlib.sha256(z.read('BCM-Remote/'+asset)).digest()).decode('ascii')
                if json.dumps(asset)+':'+json.dumps('sha256-'+checksum) not in worker:
                    raise ValueError('BCM Remote asset integrity mismatch: '+asset)
            if (plugin.get('version')!=version or plugin.get('name')!=bcm_paths.DECKY_PACKAGE
                    or identity.get('name')!=bcm_paths.NAME):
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
        raise ValueError('Not a compatible Bazzite Companion Manager payload') from e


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
            if not re.fullmatch(r'Bazzite-Companion-Manager-\d+\.\d+\.\d+\.pyz',filename,re.I):
                raise ValueError('Unexpected Manager executable name in release ZIP')
            if z.getinfo(member).file_size>MAX_ARCHIVE_BYTES:
                raise ValueError('Embedded application exceeds the size limit')
            with tempfile.TemporaryDirectory(prefix='bcm-inspect-') as temp:
                app=Path(temp)/'release.pyz'
                with z.open(member) as inp, app.open('wb') as out:shutil.copyfileobj(inp,out,128*1024)
                meta=inspect_pyz(app)
            if filename.lower()!=f'bazzite-companion-manager-{meta["version"]}.pyz'.lower():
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
    if candidate.get('app_id') != APP_ID or candidate.get('channel') != CHANNEL:
        raise ValueError('Choose a Bazzite Companion Manager release from the stable branch')
    incoming = version_tuple(candidate['version'])
    installed = []
    if APP_FILE.exists():
        installed.append(inspect_pyz(APP_FILE)['version'])
    backend = bcm_paths.data_dir()/'backend/release.json'
    if backend.is_file():
        info = json.loads(backend.read_text(encoding='utf-8'))
        release_channel(info)
        installed.append(info['version'])
    stamp = bcm_paths.config_dir()/'version'
    if stamp.is_file():
        recorded = stamp.read_text(encoding='utf-8').strip()
        version_tuple(recorded)
        installed.append(recorded)
    newest = max([VERSION,*installed], key=version_tuple)
    if incoming < version_tuple(newest):
        raise ValueError(f'Choose BCM {newest} or later to update this installation')
    return max(installed,key=version_tuple) if installed else VERSION


def owned_sudoers_rule(path, username):
    """Return None if absent, or check an exact BCM per-user rule under sudo."""
    from_name = {f'bcm-{name}-{username}':name for name in ('power','display-manager')}
    feature = from_name.get(path.name)
    if path.parent != Path('/etc/sudoers.d') or not feature:
        return False
    if subprocess.run(['sudo','test','-L',str(path)],timeout=10).returncode == 0:
        return False
    if subprocess.run(['sudo','test','-e',str(path)],timeout=10).returncode == 1:
        return None
    result = subprocess.run(['sudo','cat','--',str(path)],capture_output=True,text=True,timeout=10)
    return result.returncode == 0 and result.stdout.strip() == bcm_paths.sudoers_rule(username,feature)


def managed_ssh_installed():
    home=Path.home()
    dispatcher=bcm_paths.data_dir(home)/'bin/bcm-action'
    if not dispatcher.is_file() or dispatcher.is_symlink():
        return False
    try:
        data=json.loads((bcm_paths.config_dir(home)/'components.json').read_text())
        if isinstance(data,dict) and isinstance(data.get('components'),list):
            return 'ssh' in data['components']
    except (OSError,ValueError):
        pass
    rc=home/'.bashrc'
    try:
        return (rc.is_file() and not rc.is_symlink() and
                '# >>> BCM SSH COMMANDS >>>' in rc.read_text(encoding='utf-8'))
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
        valid=('X-Bazzite-Companion-Manager=true' in content and
               'Exec=python3 "'+desktop_executable()+'"' in content.splitlines() and
               'Name=Bazzite Companion Manager' in content)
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
                'message':'KDE menu refresh tool was not found.'}
    try:
        result=subprocess.run([command,'--noincremental'],capture_output=True,
                              text=True,timeout=25,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'refreshed':False,'message':f'KDE menu refresh could not complete: {exc}'}
    if result.returncode:
        note=(result.stderr or result.stdout or '').strip()[:220]
        return {'refreshed':False,
                'message':f'KDE menu refresh exited with code {result.returncode}. {note}'}
    return {'refreshed':True,
            'message':'KDE application index refreshed.'}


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
    fd,tmp=tempfile.mkstemp(prefix='.bcm-',dir=dest.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode)
        os.replace(tmp,dest)
    finally:Path(tmp).unlink(missing_ok=True)


def launcher_roots(home, *, system=False):
    if system:
        return (Path('/usr/local/share/applications'), Path('/usr/share/applications'),
                Path('/etc/xdg/autostart'))
    data = home/'.local/share'
    config = home/'.config'
    return tuple(dict.fromkeys((data/'applications', _xdg_root('XDG_DATA_HOME', data, home)/'applications',
                                config/'autostart', _xdg_root('XDG_CONFIG_HOME', config, home)/'autostart',
                                home/'Desktop')))


def safe_launcher_parent(path, home):
    anchor = home if path.is_relative_to(home) else Path('/')
    return all(not p.is_symlink() for p in path.parents if p != anchor and p.is_relative_to(anchor))


def manager_desktop_id(name):
    return name.endswith('.desktop') and name.lower().startswith(
        ('bazzite-companion-manager', 'io.github.marcog1995.bazzitecompanionmanager'))


def _owned_executable(value, home):
    if not value:
        return False
    path = Path(value.replace('%%', '%'))
    if not path.is_absolute() or '..' in path.parts:
        return False
    # Compare both forms of the trusted home path on immutable distributions.
    for root in (home, home.resolve()):
        app = bcm_paths.app_dir(root)
        data = bcm_paths.data_dir(root)
        if path.parent == app and re.fullmatch(
                r'Bazzite-Companion-Manager(?:-\d+\.\d+\.\d+)?\.pyz',path.name,re.I):
            return True
        if path.is_relative_to(data/'remote-desktop') and path.name == 'sunshine':
            return True
    return False


def managed_desktop(path, home):
    if path.is_symlink() or not path.is_file() or not safe_launcher_parent(path, home):
        return False
    lines = path.read_text(encoding='utf-8',errors='replace').splitlines()
    fields = [line.partition('=')[2] for line in lines if line.startswith(('Exec=', 'TryExec='))]
    if path.is_relative_to(home) and manager_desktop_id(path.name) and DESKTOP_MARKER in lines:
        return True
    for value in fields:
        try:
            words = shlex.split(value)
        except ValueError:
            continue
        if any(_owned_executable(word,home) for word in words):
            return True
    return False


def launcher_artifacts(home, *, system=False):
    desktop = []
    links = []
    for folder in launcher_roots(home,system=system):
        if not folder.is_dir() or not safe_launcher_parent(folder/'entry',home):
            continue
        entries = folder.rglob('*.desktop') if folder.name == 'applications' else folder.glob('*.desktop')
        for path in entries:
            if not safe_launcher_parent(path,home):
                continue
            if path.is_symlink():
                links.append(path)
            elif managed_desktop(path,home):
                desktop.append(path)
    binaries = (Path('/usr/local/bin'),) if system else (home/'.local/bin',)
    for folder in binaries:
        if safe_launcher_parent(folder/'entry',home):
            links.extend(path for path in folder.glob('*') if path.is_symlink())
    for path in links:
        try:
            target = Path(os.path.abspath(path.parent/os.readlink(path)))
            if (_owned_executable(str(target),home) or target in desktop or
                    managed_desktop(target,home) or
                    not target.exists() and manager_desktop_id(target.name) and
                    target.parent in launcher_roots(home)):
                desktop.append(path)
        except FileNotFoundError:
            continue
    return desktop


def launcher_icons(home, *, system=False):
    data = home/'.local/share'
    roots = ((Path('/usr/local/share'),Path('/usr/share')) if system else
             dict.fromkeys((data, _xdg_root('XDG_DATA_HOME',data,home))))
    for root in roots:
        for folder in ((root/'icons/hicolor/256x256/apps'), (root/'pixmaps')):
            if safe_launcher_parent(folder/'icon',home):
                yield from (path for path in folder.glob('bazzite-companion-manager*.png')
                            if ICON_PATTERN.fullmatch(path.name) and (path.is_symlink() or path.is_file()))


def _remove_obsolete_managed_entries():
    removed = []
    for path in launcher_artifacts(Path.home()):
        if path == DESKTOP_FILE or path.parent.name != 'applications' or not manager_desktop_id(path.name):
            continue
        path.unlink()
        removed.append(path.name)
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
        if not re.fullmatch(r'Bazzite-Companion-Manager-\d+\.\d+\.\d+\.pyz', old.name, re.I):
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
    if DESKTOP_FILE.is_symlink() and DESKTOP_FILE in launcher_artifacts(Path.home()):
        DESKTOP_FILE.unlink()
    _safe_parent(DESKTOP_FILE)
    if DESKTOP_FILE.is_file() and 'X-Bazzite-Companion-Manager=true' not in DESKTOP_FILE.read_text(errors='replace'):
        raise ValueError('Existing KDE shortcut belongs to another application')
    # No dependency on the Downloads directory or extracted release archive.
    if pyz!=APP_FILE:
        _atomic_bytes(APP_FILE,pyz.read_bytes(),0o755)
    else:
        APP_FILE.chmod(0o755)
    with zipfile.ZipFile(APP_FILE) as z:icon=z.read('assets/bcm-icon.png')
    icon_name,icon_path=icon_identity(icon)
    _atomic_bytes(icon_path,icon)
    # Escape field-code and shell-sensitive characters in desktop-entry arguments.
    executable=desktop_executable()
    desktop=(
        '[Desktop Entry]\nType=Application\nName=Bazzite Companion Manager\n'
        'Comment=Manage, automate and remotely control your Bazzite PC\n'
        f'Exec=python3 "{executable}"\nIcon={icon_name}\n'
        'Terminal=false\nCategories=Utility;\n'
        f'StartupWMClass={WINDOW_CLASS}\n'
        'X-Bazzite-Companion-Manager=true\n')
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
