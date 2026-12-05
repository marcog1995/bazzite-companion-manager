"""Exercise resources used by the installed and portable Manager backends."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0, str(SRC_DIR))
import release_manager


class BackendPackagingTests(unittest.TestCase):
    def test_release_requires_both_wake_helpers(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        for helper in ('wake_on_controller.py', 'wake_on_lan.py'):
            with self.subTest(helper=helper):
                candidate = directory / (helper + '.pyz')
                with ZipFile(archive) as source, ZipFile(candidate, 'w') as package:
                    for member in source.infolist():
                        if member.filename != helper:
                            package.writestr(member, source.read(member))
                with self.assertRaisesRegex(ValueError, 'Missing Wake-on'):
                    release_manager.inspect_pyz(candidate)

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
        subprocess.run([
            sys.executable, '-I', '-B', '-c',
            'import sys; sys.path.insert(0, sys.argv[1]); import lan_server',
            str(backend),
        ], check=True)
