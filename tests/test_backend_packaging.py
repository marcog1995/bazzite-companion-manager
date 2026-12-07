"""Exercise resources used by the installed and portable Manager backends."""

from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0, str(SRC_DIR))
import release_manager


class BackendPackagingTests(unittest.TestCase):
    def test_bundled_remote_assets_are_required_and_checked(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        for asset, error in (('index.html','Missing BSM Remote'), ('app.js','integrity mismatch'),
                             ('scanner.js','integrity mismatch'), ('vendor/jsQR-1.4.0.js','integrity mismatch')):
            with self.subTest(asset=asset), ZipFile(archive) as source:
                candidate=directory/(Path(asset).name+'.pyz')
                with ZipFile(candidate,'w') as target:
                    for member in source.infolist():
                        if member.filename == 'BSM-Remote/'+asset:
                            if asset != 'index.html':
                                target.writestr(member,b'Invalid web app bytes')
                        else:
                            target.writestr(member,source.read(member))
                with self.assertRaisesRegex(ValueError,error):
                    release_manager.inspect_pyz(candidate)

    def test_release_requires_controller_and_lan_wake_helpers(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        with ZipFile(archive) as source:
            self.assertIn('wake_on_controller.py', source.namelist())
            self.assertIn('wake_on_lan.py', source.namelist())

        missing_controller = directory / 'missing-wake-controller.pyz'
        with ZipFile(archive) as source, ZipFile(missing_controller, 'w') as package:
            for member in source.infolist():
                if member.filename != 'wake_on_controller.py':
                    package.writestr(member, source.read(member))
        with self.assertRaisesRegex(ValueError, 'Missing Wake-on-Controller'):
            release_manager.inspect_pyz(missing_controller)

        # Existing 1.4.5 releases from main lacked wake_on_lan.py and stay inspectable on upgrade,
        # while 1.4.6+ releases enforce wake_on_lan.py.
        legacy_145 = directory / 'legacy-145-no-wol.pyz'
        with ZipFile(archive) as source, ZipFile(legacy_145, 'w') as package:
            for member in source.infolist():
                if member.filename != 'wake_on_lan.py':
                    package.writestr(member, source.read(member))
        self.assertEqual(release_manager.inspect_pyz(legacy_145)['version'], current_version())

        future_146 = directory / 'missing-wake-lan-146.pyz'
        with ZipFile(archive) as source, ZipFile(future_146, 'w') as package:
            for member in source.infolist():
                if member.filename == 'wake_on_lan.py':
                    continue
                data = source.read(member)
                if member.filename == 'release.json':
                    meta = json.loads(data)
                    meta['version'] = '1.4.6'
                    data = json.dumps(meta).encode('utf-8')
                elif member.filename == 'Decky/BazziteShortcutsManager/package.json':
                    pkg = json.loads(data)
                    pkg['version'] = '1.4.6'
                    data = json.dumps(pkg).encode('utf-8')
                elif member.filename == 'BSM-Remote/sw.js':
                    data = data.replace(f"const VERSION = '{current_version()}-".encode(), b"const VERSION = '1.4.6-")
                elif member.filename == 'release_manager.py':
                    data = data.replace(f"VERSION = '{current_version()}'".encode(), b"VERSION = '1.4.6'")
                package.writestr(member, data)
        with self.assertRaisesRegex(ValueError, 'Missing Wake-on-LAN'):
            release_manager.inspect_pyz(future_146)

    def test_zip_launcher_uses_extracted_wake_helper(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        home = directory / 'home'
        home.mkdir()
        subprocess.run([
            sys.executable, '-I', '-B', '-c', '''
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

archive, home = sys.argv[1:]
sys.path.insert(0, archive)
bootstrap = runpy.run_path(archive, run_name='test_bootstrap')
run_path = runpy.run_path

def exercise_manager(filename, *, run_name):
    manager = run_path(filename)
    wake = manager['wake_on_controller']
    assert wake.__file__.startswith(archive + '/')
    key = 'adapter-' + '0' * 32
    profile = '01234567-0000-0000-0000-0123456789ab'

    def controller_terminal(args):
        assert Path(args[1]).is_file(), args
        assert args[2:] == ['--desktop-usb', key, 'enable'], args
        subprocess.run([*args[:2], '--help'], check=True, capture_output=True)
        return {'jobToken': 'test'}

    def ethernet_terminal(args, title, *, track_completion):
        assert Path(args[1]).is_file(), args
        assert args[2:] == ['enable', profile], args
        assert title == 'Wake-on-LAN' and track_completion
        subprocess.run([*args[:2], '--help'], check=True, capture_output=True)
        return {'jobToken': 'test'}

    with patch.dict(manager['wake_change'].__globals__, {
        'wake_inventory': lambda: {'adapters': [{'id': key, 'canEnable': True}]},
        'wake_terminal': controller_terminal,
        'terminal_action': ethernet_terminal,
    }), patch.object(manager['wake_on_lan'], 'inventory', return_value={
        'adapters': [{'id': profile, 'canEnable': True}],
    }):
        assert manager['wake_change'](key, 'enable', True) == {'jobToken': 'test'}
        assert manager['lan_wake_change'](profile, 'enable')['jobToken'] == 'test'

with patch.dict(os.environ, {'HOME': home}), patch.object(runpy, 'run_path', exercise_manager):
    bootstrap['launch'](Path(archive))
''', str(archive), str(home),
        ], check=True)

    def test_lan_backend_imports_after_staging_from_release(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        payload = directory / 'payload'
        release_manager.extract_payload(archive, payload)
        home = directory / 'home'
        home.mkdir()
        backend = home / '.local/share/bazzite-shortcuts-manager/backend'
        legacy = backend / 'lan_auth.py'
        legacy_mobile = backend / 'mobile.html'
        legacy_cache = backend / '__pycache__/lan_auth.cpython-311.pyc'
        legacy_cache.parent.mkdir(parents=True)
        legacy.touch()
        legacy_mobile.touch()
        legacy_cache.touch()
        installer = payload / 'Bazzite-Complete/Bazzite-Toolkit/install-components.py'
        subprocess.run([
            sys.executable, '-I', '-B', '-c',
            'from pathlib import Path\n'
            'import runpy, sys\n'
            'from unittest.mock import patch\n'
            'with patch.object(Path, "home", return_value=Path(sys.argv[2])):\n'
            '    runpy.run_path(sys.argv[1])["setup_shared_backend"]()\n',
            str(installer), str(home),
        ], check=True)
        self.assertFalse(legacy.exists())
        self.assertFalse(legacy_mobile.exists())
        self.assertFalse(legacy_cache.exists())
        self.assertTrue((backend / 'wake_on_lan.py').is_file())
        subprocess.run([
            sys.executable, '-I', '-B', '-c',
            'import sys; sys.path.insert(0, sys.argv[1]); import lan_server, wake_on_lan',
            str(backend),
        ], check=True)

    def test_manager_update_terminal_closes_and_log_survives_restart(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        payload = directory / 'payload'
        release_manager.extract_payload(archive, payload)
        subprocess.run([
            sys.executable, '-I', '-B', '-c', '''
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import patch

root = Path(sys.argv[1])
sys.path.insert(0,str(root))
import manager

start = subprocess.Popen
def launch_shell(command, **options):
    assert '--separate' in command and '--hold' not in command
    return start(command[command.index('-e')+1:], **options)

for code in (0, 7):
    script = root / 'fixture.sh'
    script.write_text(f'echo update-output; exit {code}\\n')
    finished = threading.Event()
    stopped = threading.Event()
    http = SimpleNamespace(update_lock=threading.Lock(), update_job_token=None, update_report=None,
                           stop_requested=False, restart_after_shutdown=False, shutdown=stopped.set)
    def on_completion(status):
        manager.finish_manager_update(http, status)
        finished.set()
    with patch.object(manager.release_manager, 'APP_FILE', script), \\
         patch.object(manager.shutil, 'which', return_value='/fixture/konsole'), \\
         patch.object(manager.subprocess, 'Popen', side_effect=launch_shell):
        with http.update_lock:
            job = manager.terminal(script, 'Fixture update', on_completion=on_completion)
            http.update_job_token = job['jobToken']
        assert finished.wait(5)
    report = manager.manager_update_status(http)
    assert report['success'] == (code == 0)
    assert report['exitCode'] == code and report['output'] == 'update-output\\n'
    assert stopped.is_set() == (code == 0)

    def inspect_handoff(command, **options):
        descriptor = int(options['env']['BSM_UPDATE_REPORT_FD'])
        assert descriptor in options['pass_fds']
        with patch.dict(os.environ, {'BSM_UPDATE_REPORT_FD':str(os.dup(descriptor))}):
            assert manager.inherit_update_report() == http.update_report
    if report['success']:
        with patch.object(manager.subprocess,'Popen',side_effect=inspect_handoff):
            manager.restart_installed_manager(http,dedicated_window=True)
    http.update_report['expires'] = 0
    assert manager.manager_update_status(http) == {}
''', str(payload),
        ], check=True)
