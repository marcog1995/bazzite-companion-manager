"""Verify that an installed shared backend can start from its own files."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0, str(SRC_DIR))
import release_manager


class BackendPackagingTests(unittest.TestCase):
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
