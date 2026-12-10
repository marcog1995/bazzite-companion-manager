"""Exercise resources used by the installed and portable Manager backends."""

from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import build_release
from build_release import SRC_DIR, build_pyz, current_version
from remote.build import site_files

sys.path.insert(0, str(SRC_DIR))
import release_manager


class BackendPackagingTests(unittest.TestCase):
    def test_partial_install_plans_share_only_real_dependencies(self):
        planner = runpy.run_path(str(SRC_DIR/'bcm-components/bcm-toolkit/install-components.py'))
        with patch.dict(planner['plan'].__globals__,{'command_available':lambda _: False}):
            selected, scripts, packages = planner['plan'](['bcm-remote'])
            self.assertEqual(selected,['bcm-remote','clipboard'])
            self.assertIn('clipboard-ssh',scripts)
            self.assertTrue({'wl-clipboard','xclip','ydotool'}.issubset(packages))
            selected, scripts, packages = planner['plan'](['clipboard'])
            self.assertEqual(selected,['clipboard'])
            self.assertIn('clipboard-ssh',scripts)
            self.assertIn('wl-clipboard',packages)
            selected, scripts, packages = planner['plan'](['remote-input'])
            self.assertEqual(selected,['bcm-remote','clipboard','remote-input'])
            self.assertIn('remote-input',scripts)
            self.assertIn('clipboard-ssh',scripts)
            self.assertIn('wl-clipboard',packages)
            self.assertIn('ydotool',packages)
        self.assertEqual(planner['expand'](['display-manager']),['display-manager','system'])
        self.assertEqual(planner['expand'](['decky']),['controller-runtime','decky'])

    def test_remote_input_staged_package_enables_socket_for_next_boot(self):
        installer=runpy.run_path(str(SRC_DIR/'bcm-components/bcm-toolkit/install-components.py'))
        setup=installer['setup_ydotool']
        calls=[]
        class NoSocketPath:
            def __init__(self,value):self.value=value
            def is_socket(self):return False
            def exists(self):return False
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.dict(setup.__globals__,{'Path':NoSocketPath,'SYSTEM_UNITS':directory,
                                         'command_available':lambda _:False,
                                         'sudo':lambda *args,**kwargs:calls.append(args)}):
            setup()
        self.assertIn(('systemctl','daemon-reload'),calls)
        self.assertIn(('systemctl','enable','bcm-ydotoold.service'),calls)
        self.assertNotIn(('systemctl','enable','--now','bcm-ydotoold.service'),calls)

    def test_ydotool_setup_never_enables_a_replacement_unit(self):
        installer = runpy.run_path(str(SRC_DIR/'bcm-components/bcm-toolkit/install-components.py'))
        setup = installer['setup_ydotool']
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (directory/'bcm-ydotoold.service').write_text('[Service]\nExecStart=/usr/bin/false\n')
        with (patch.dict(setup.__globals__,{'SYSTEM_UNITS':directory}),
              patch.object(Path,'is_socket',return_value=False),
              patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],1)),
              patch.dict(setup.__globals__,{'sudo':lambda *args,**kwargs:self.fail('Unexpected privilege use')})):
            with self.assertRaisesRegex(ValueError,'unverified BCM input service'):
                setup()

    def test_keyboard_service_reads_only_bounded_regular_user_configuration(self):
        source = SRC_DIR/'bcm-components/bcm-toolkit/root/keyboard_hotkeys.py'
        read_config = runpy.run_path(str(source))['user_config']
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory/'hotkeys.json'
        path.write_text('{}')
        self.assertEqual(read_config(path, os.getuid(), 16), {})
        with self.assertRaises(ValueError):
            read_config(path, os.getuid()+1, 16)
        with self.assertRaises(ValueError):
            read_config(path, os.getuid(), 1)
        link = directory/'link'
        link.symlink_to(path)
        with self.assertRaises(OSError):
            read_config(link, os.getuid(), 16)
        fifo = directory/'pipe'
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            read_config(fifo, os.getuid(), 16)

    def test_release_zip_excludes_local_notes_and_private_profiles(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ('readme.md', 'changelog.md',
                     *(f'documentation/{doc}.md' for doc in build_release.RELEASE_DOCS),
                     'profiles/controller-defaults.json', 'documentation/private.env', 'profiles/device.json'):
            path = directory / name
            path.parent.mkdir(exist_ok=True)
            path.write_text('fixture')
        app = directory / 'app.pyz'
        app.touch()
        with patch.object(build_release, 'HERE', directory):
            output = build_release.build_release_zip(current_version(), app, directory, experimental=True)
        with ZipFile(output) as package:
            self.assertNotIn('documentation/private.env', package.namelist())
            self.assertNotIn('profiles/device.json', package.namelist())
            self.assertIn('profiles/controller-defaults.json', package.namelist())

    def test_experimental_cleanup_keeps_stable_newer_and_unverified_files(self):
        projects = Path(self.enterContext(tempfile.TemporaryDirectory()))
        checkout = projects / 'experimental'
        checkout.mkdir()
        old = checkout / 'bazzite-companion-manager-1.0.2.pyz'
        duplicate = checkout / 'bazzite-companion-manager-1.0.3-experimental.zip'
        old_zip = projects / 'bazzite-companion-manager-1.0.2-experimental.zip'
        fake = projects / 'bazzite-companion-manager-1.0.1-experimental.zip'
        for path in (old, duplicate, old_zip, fake, checkout/'bazzite-companion-manager-1.0.3.pyz',
                     projects/'bazzite-companion-manager-1.0.2.zip',
                     projects/'bazzite-companion-manager-1.0.4-experimental.zip'):
            path.touch()
        def metadata(path):
            if path == fake:
                raise ValueError('Unverified package')
            return {'version': '1.0.3' if path == duplicate else '1.0.2'}
        self.assertEqual(set(build_release.obsolete_experimental_packages(
            checkout, projects, '1.0.3', metadata, metadata)), {old, duplicate, old_zip})

    def test_bundled_remote_assets_are_required_and_checked(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        for asset, error in (('index.html','Missing BCM Remote'), ('app-update.js','Missing BCM Remote'),
                             ('app.js','integrity mismatch'),
                             ('scanner.js','integrity mismatch'), ('vendor/jsQR-1.4.0.js','integrity mismatch')):
            with self.subTest(asset=asset), ZipFile(archive) as source:
                candidate=directory/(Path(asset).name+'.pyz')
                with ZipFile(candidate,'w') as target:
                    for member in source.infolist():
                        if member.filename == 'BCM-Remote/'+asset:
                            if error == 'integrity mismatch':
                                target.writestr(member,b'Invalid web app bytes')
                        else:
                            target.writestr(member,source.read(member))
                with self.assertRaisesRegex(ValueError,error):
                    release_manager.inspect_pyz(candidate)

    def test_updater_accepts_installed_release_before_automatic_remote_updates(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        previous = directory / 'installed.pyz'
        site = site_files('1.0.1')
        metadata = {'release.json','release_manager.py','Decky/BazziteCompanionManager/package.json'}
        with ZipFile(archive) as source, ZipFile(previous,'w') as package:
            for entry in source.namelist():
                if entry == 'BCM-Remote/app-update.js':
                    continue
                data = source.read(entry)
                if entry in metadata:
                    data = data.replace(current_version().encode(), b'1.0.1')
                if entry.startswith('BCM-Remote/'):
                    data = site[entry.removeprefix('BCM-Remote/')]
                package.writestr(entry,data)
        with (patch.object(release_manager,'APP_FILE',previous),
              patch.object(release_manager.bcm_paths,'data_dir',return_value=directory),
              patch.object(release_manager.bcm_paths,'config_dir',return_value=directory)):
            self.assertEqual(release_manager.check_update_version(release_manager.inspect_pyz(archive)), '1.0.1')

    def test_release_requires_both_wake_helpers(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        for helper, label in (('wake_on_controller.py','Wake-on-Controller'),('wake_on_lan.py','Wake-on-LAN')):
            with self.subTest(helper=helper):
                candidate = directory / ('missing-'+helper+'.pyz')
                with ZipFile(archive) as source, ZipFile(candidate, 'w') as package:
                    self.assertIn(helper,source.namelist())
                    for member in source.infolist():
                        if member.filename != helper:
                            package.writestr(member,source.read(member))
                with self.assertRaisesRegex(ValueError,'missing required'):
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

    def controller_terminal(args):
        assert Path(args[1]).is_file(), args
        assert args[2:] == ['--desktop-usb', key, 'enable'], args
        subprocess.run([*args[:2], '--help'], check=True, capture_output=True)
        return {'jobToken': 'test'}

    with patch.dict(manager['wake_change'].__globals__, {
        'wake_inventory': lambda: {'adapters': [{'id': key, 'canEnable': True}]},
        'wake_terminal': controller_terminal,
    }):
        assert manager['wake_change'](key, 'enable', True) == {'jobToken': 'test'}

with patch.dict(os.environ, {'HOME': home}), patch.object(runpy, 'run_path', exercise_manager):
    bootstrap['launch'](Path(archive))
''', str(archive), str(home),
        ], check=True)

    def test_remote_backend_imports_after_staging_from_release(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        payload = directory / 'payload'
        release_manager.extract_payload(archive, payload)
        home = directory / 'home'
        home.mkdir()
        backend = home / '.local/share/bazzite-companion-manager/backend'
        wake_helper = backend / 'wake_on_lan.py'
        backend.mkdir(parents=True)
        wake_helper.write_text('obsolete version')
        installer = payload / 'BCM-Components/BCM-Toolkit/install-components.py'
        subprocess.run([
            sys.executable, '-I', '-B', '-c',
            'from pathlib import Path\n'
            'import runpy, sys\n'
            'from unittest.mock import patch\n'
            'with patch.object(Path, "home", return_value=Path(sys.argv[2])):\n'
            '    runpy.run_path(sys.argv[1])["setup_shared_backend"]()\n',
            str(installer), str(home),
        ], check=True)
        self.assertEqual(wake_helper.read_bytes(), (payload / 'wake_on_lan.py').read_bytes())
        subprocess.run([
            sys.executable, '-I', '-B', '-c',
            'import sys; sys.path.insert(0, sys.argv[1]); import remote_server',
            str(backend),
        ], check=True)

    def test_staged_manager_update_preserves_pairing_and_active_streams(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = build_pyz(current_version(), directory)
        payload = directory / 'payload'
        release_manager.extract_payload(archive, payload)
        subprocess.run([
            sys.executable, '-I', '-B', '-c', '''
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import threading
from unittest.mock import patch

payload, archive = sys.argv[1:]
sys.path.insert(0,payload)
import manager

script = """
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

staged, package, home = map(Path,sys.argv[1:])
sys.path.insert(0,str(staged))
with patch.object(Path,'home',return_value=home):
    import install_selected
    import update_install

    assert not (staged/'remote_access.py').exists()
    assert 'remote_access' not in sys.modules
    conf = install_selected.CONF
    conf.mkdir(parents=True)
    (conf/'version').write_text('1.0.0')
    sys.path.append(str(package))
    import remote_access as access
    credentials = {'1'*32:'a'*43, '2'*32:'b'*43}
    access.write(access.DEVICES,{key:{'name':'Fixture','digest':access.digest(token),
        'scopes':['control'],'realm':'https'} for key,token in credentials.items()})
    access.write(access.INVITE,{'fixture':'pending'})
    state = {path:path.read_bytes() for path in (access.DEVICES,access.INVITE)}
    app = install_selected.APP/'remote-app/index.html'
    app.parent.mkdir(parents=True)
    app.write_text('old release')
    (home/'homebrew/plugins').mkdir(parents=True)
    run = subprocess.run
    applied = []
    def run_update(argv, **kwargs):
        if argv == ['systemctl','--user','is-active','--quiet',update_install.bcm_paths.REMOTE_DESKTOP_UNIT]:
            return subprocess.CompletedProcess(argv,0 if active else 3)
        name = Path(argv[1]).name
        if name in ('install-components.py','decky_installer.py','install.sh'):
            applied.append(name)
            if name == 'install-components.py':
                parts = set(argv[argv.index('--components')+1].split(','))
                assert {'remote-input','remote-desktop','clipboard','bcm-remote'} <= parts
            if name == 'install-components.py' and fail:
                # An independent backend write during maintenance must survive rollback.
                access.revoke('2'*32)
                access.INVITE.unlink()
                app.write_text('broken release')
                raise subprocess.CalledProcessError(1,argv)
            return subprocess.CompletedProcess(argv,0)
        return run(argv,**kwargs)

    parts = ['bcm-remote','decky','remote-desktop']
    with (patch.object(update_install,'installed_components',return_value=parts),
          patch.object(install_selected,'snapshot_services',return_value=[]),
          patch.object(subprocess,'run',side_effect=run_update),
          patch.object(update_install.release,'install_launcher',return_value={'path':str(home/'application')}) as install):
        active = True
        try:
            update_install.apply_locked(package,'manager')
        except ValueError as error:
            assert 'Streaming is active' in str(error)
        else:
            raise AssertionError('The updater proceeded during a viewing lease')
        assert not applied and not install.called and app.read_text() == 'old release'
        active = False
        for fail in (False,True):
            applied.clear()
            install.reset_mock()
            try:
                assert update_install.apply_locked(package,'manager') == 0
            except subprocess.CalledProcessError:
                assert fail
            assert applied == (['install-components.py'] if fail else
                ['install-components.py','install.sh','decky_installer.py'])
            assert install.called is not fail
            header = 'Bearer ' + '1'*32 + '.' + credentials['1'*32]
            assert access.authorize(header) == ('1'*32,['control'])
            if fail:
                assert not access.INVITE.exists()
                assert set(access.devices()) == {'1'*32}
                assert app.read_text() == 'old release'
            else:
                for path, original in state.items():
                    assert path.read_bytes() == original
                    assert path.stat().st_mode & 0o777 == 0o600
"""

def verify_staged(launcher, title, *, on_completion):
    staged = launcher.parent
    try:
        assert {file.name for file in staged.iterdir()} == {
            'release.pyz','release_manager.py','bcm_paths.py','update_install.py','install_selected.py',
            'decky_installer.py','components.py','run-update.sh',
        }
        subprocess.run([sys.executable,'-I','-B','-c',script,str(staged),str(staged/'release.pyz'),
                        str(Path(payload).parent/'home')],check=True)
    finally:
        # The real terminal removes the staging directory after exit.
        from shutil import rmtree
        rmtree(staged)
    return {'jobToken':'fixture'}

http=SimpleNamespace(update_job_token=None,update_report=None,update_lock=threading.Lock())
with patch.object(manager,'terminal',side_effect=verify_staged):
    result=manager.launch_manager_update(http,Path(archive),{'kind':'pyz','scope':'manager'})
    assert result['jobToken'] == 'fixture'
''', str(payload), str(archive)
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
        descriptor = int(options['env']['BCM_UPDATE_REPORT_FD'])
        assert descriptor in options['pass_fds']
        with patch.dict(os.environ, {'BCM_UPDATE_REPORT_FD':str(os.dup(descriptor))}):
            assert manager.inherit_update_report() == http.update_report
    if report['success']:
        with patch.object(manager.subprocess,'Popen',side_effect=inspect_handoff):
            manager.restart_installed_manager(http,dedicated_window=True)
    http.update_report['expires'] = 0
    assert manager.manager_update_status(http) == {}
''', str(payload),
        ], check=True)
