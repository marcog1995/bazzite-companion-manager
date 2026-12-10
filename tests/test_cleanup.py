"""Isolated launcher, plugin ownership and cleanup regression checks."""

import json
import os
from pathlib import Path
import tempfile
import sys
import subprocess
import unittest
from unittest.mock import patch

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0,str(SRC_DIR))

import decky_installer
import release_manager as release
import reset_tool


class CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.payload = build_pyz(current_version(), temp)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, 'home', return_value=self.home))
        self.enterContext(patch.dict(os.environ, {'DBUS_SESSION_BUS_ADDRESS':'', 'XDG_DATA_HOME':'', 'XDG_CONFIG_HOME':''}))
        self.enterContext(patch.object(reset_tool, 'admin_removals', return_value=[]))
        self.enterContext(patch.object(reset_tool, 'system_launchers', return_value=[]))
        self.enterContext(patch.object(reset_tool, 'remaining_managed_units', return_value=[]))
        self.enterContext(patch.object(reset_tool, 'execute', return_value=True))
        self.enterContext(patch.object(reset_tool.wake_on_controller, 'cleanup'))
        self.enterContext(patch.object(reset_tool.wake_on_lan, 'cleanup'))
        self.cache = self.enterContext(patch.object(
            release, 'refresh_kde_menu', return_value={'refreshed':True, 'message':'Fixture index refreshed.'}))
        self.apps = self.home/'.local/share/applications'
        self.desktop = self.apps/'bazzite-companion-manager.desktop'
        self.permanent = self.home/'.local/opt/bazzite-companion-manager'
        self.executable = self.permanent/'Bazzite-Companion-Manager.pyz'
        icons = self.home/'.local/share/icons/hicolor/256x256/apps'
        for name,value in {'APP_DIR':self.permanent,'APP_FILE':self.executable,'DESKTOP_FILE':self.desktop,
                           'ICON_DIR':icons,'LEGACY_ICON_FILE':icons/'bazzite-companion-manager.png'}.items():
            self.enterContext(patch.object(release,name,value))

    def put(self, path, value='fixture'):
        file = self.home/path
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(value)
        return file

    def test_reinstall_reuses_launcher_id_after_each_full_removal_mode(self):
        for mode in ('uninstall','complete'):
            with self.subTest(mode=mode):
                release.install_launcher(self.payload)
                bodies = self.desktop.read_text()
                legacy = self.put('.local/share/applications/submenu/legacy.desktop',bodies)
                other = self.put('.local/share/applications/other.desktop','[Desktop Entry]\nExec=other\n')
                autostart = self.put('.config/autostart/old-launcher.desktop',bodies)
                menu = self.put('.config/menus/applications-kmenuedit.menu',
                                '<Menu><Filename>bazzite-companion-manager.desktop</Filename><Filename>other.desktop</Filename></Menu>')
                link = self.desktop.with_name('bcm-link.desktop')
                link.symlink_to(self.desktop)
                config = self.put('.config/bazzite-companion-manager/preferences.json')
                unrelated = self.put('.local/opt/bazzite-companion-manager/user-note')
                self.cache.reset_mock()
                self.assertEqual(reset_tool.apply(mode,self.home,'fixture'),0)
                self.cache.assert_called_once_with()
                for path in (self.desktop,legacy,autostart,link,self.executable):
                    self.assertFalse(path.exists() or path.is_symlink(),path)
                self.assertEqual(config.exists(),mode=='uninstall')
                self.assertEqual(menu.read_text(),'<Menu><Filename>other.desktop</Filename></Menu>')
                self.assertTrue(other.is_file())
                self.assertTrue(unrelated.is_file())
                self.assertEqual(list(release.launcher_icons(self.home)),[])
                release.install_launcher(self.payload)
                release.install_launcher(self.payload)
                self.assertEqual(release.launcher_artifacts(self.home),[self.desktop])
                self.assertEqual(len(list(release.launcher_icons(self.home))),1)

    def test_system_and_autostart_scan_only_matches_the_owned_executable(self):
        directory = self.home/'system-apps'
        owner = self.put(directory/'manager.desktop',f'[Desktop Entry]\nExec=python3 "{self.executable}"\n')
        other = self.put(directory/'other.desktop','[Desktop Entry]\nExec=unrelated\n')
        with patch.object(release,'launcher_roots',return_value=(directory,)):
            self.assertEqual(release.launcher_artifacts(self.home,system=True),[owner])
        self.assertTrue(other.is_file())

    def test_cleanup_keeps_decky_and_shared_runtime_for_both_loader_origins(self):
        for mode,origin in (('uninstall','preinstalled'),('complete','preinstalled'),
                            ('complete','legacy-manager-record')):
            with self.subTest(mode=mode,origin=origin):
                keep = {self.put(path):'fixture' for path in (
                    'homebrew/services/PluginLoader','homebrew/settings/pluginOrder.json',
                    'homebrew/plugins/other-plugin/main.py','homebrew/settings/other-plugin/settings.json',
                    'homebrew/data/other-plugin/cache','homebrew/logs/other-plugin/run.log',
                    '.local/share/Steam/.cef-enable-remote-debugging')}
                plugin = self.put('homebrew/plugins/BazziteCompanionManager/plugin.json',
                                  json.dumps({'name':'Bazzite Companion Manager'})).parent
                owned_log = self.put('homebrew/logs/BazziteCompanionManager/run.log')
                legacy = origin=='legacy-manager-record'
                data = {'packages':['decky-loader','bluez'], 'services':
                        {'plugin_loader.service':{'enabled':True,'started':True}}} if legacy else {}
                reset_tool.host_dependencies.write(self.home,data)
                with patch.object(reset_tool.host_dependencies,'requested_layers',return_value={'bluez'}), \
                     patch.object(reset_tool.host_dependencies,'rpm_present',return_value=False), \
                     patch.object(reset_tool.host_dependencies,'remove',wraps=reset_tool.host_dependencies.remove) as remove:
                    options = reset_tool.host_dependencies.plan(self.home) if mode=='complete' else None
                    if options:
                        self.assertEqual(options['services'],{})
                        self.assertEqual(options['known'],[])
                    reset_tool.execute.reset_mock()
                    self.assertEqual(reset_tool.apply(mode,self.home,'fixture',dependencies=options),0)
                    self.assertEqual(remove.called,mode=='complete')
                self.assertFalse(plugin.exists() or owned_log.exists())
                self.assertEqual({path:path.read_text() for path in keep},keep)
                service_changes = [cmd.args for cmd in reset_tool.execute.call_args_list]
                self.assertEqual(service_changes,[('systemctl','--user','daemon-reload')])

    def test_sudoers_resources_require_exact_contents_and_are_optional(self):
        path = Path('/etc/sudoers.d/bcm-power-fixture')
        allowed = release.bcm_paths.sudoers_rule('fixture','power')
        for probe, contents, expected in (([0], '', False), ([1,1], '', None),
                                          ([1,0,0],allowed,True), ([1,0,0],allowed+' # edited',False)):
            with self.subTest(probe=probe,expected=expected), patch.object(
                    release.subprocess,'run',side_effect=[
                        subprocess.CompletedProcess([],code,stdout=contents) for code in probe]) as run:
                self.assertIs(release.owned_sudoers_rule(path,'fixture'),expected)
                self.assertEqual(len(run.call_args_list),len(probe))

    def test_cleanup_is_repeatable_and_keeps_unrelated_installation_state(self):
        config = self.put('.config/bazzite-companion-manager/settings.json','{}')
        copied = self.put('.local/share/bazzite-companion-manager/actions/copy.sh')
        source = self.put('documents/original-action.sh')
        other = self.put('.config/other-manager/settings.json')
        release.install_launcher(self.payload)
        self.assertEqual(reset_tool.apply('uninstall',self.home,'fixture'),0)
        self.assertTrue(config.exists() and copied.exists())
        release.install_launcher(self.payload)
        for _ in range(2):
            self.assertEqual(reset_tool.apply('complete',self.home,'fixture'),0)
            self.assertFalse(config.exists() or copied.exists() or self.desktop.exists())
            self.assertTrue(source.exists() and other.exists())
        release.install_launcher(self.payload)
        self.assertTrue(release.launcher_state()['installed'])

    def test_decky_removal_rejects_an_unrelated_plugin_at_the_same_path(self):
        path = self.put('homebrew/plugins/BazziteCompanionManager/plugin.json','{"name":"Another plugin"}')
        with self.assertRaisesRegex(ValueError,'belongs to another plugin'):
            decky_installer.remove_plugin(self.home)
        self.assertEqual(path.read_text(),'{"name":"Another plugin"}')

    def test_cleanup_keeps_remote_state_and_dependencies_when_stop_fails(self):
        unit = reset_tool.bcm_paths.REMOTE_UNIT
        self.put('.config/systemd/user/'+unit,
                 '[Unit]\nDescription=Bazzite Companion Manager - BCM Remote\n')
        settings = self.put('.config/bazzite-companion-manager/remote-settings.json','{}')
        transfers = self.put('.config/bazzite-companion-manager/file-transfers/fixture')
        backend = self.put('.local/share/bazzite-companion-manager/backend/remote_server.py')
        ledger = reset_tool.host_dependencies.ledger_path(self.home)
        reset_tool.host_dependencies.write(self.home,{'packages':['lego']})
        with (patch.object(reset_tool,'execute',side_effect=lambda *args: args[-2:] != ('--now',unit)),
              patch.object(reset_tool.host_dependencies,'remove') as remove):
            self.assertEqual(reset_tool.apply('complete',self.home,'fixture',dependencies={}),1)
        self.assertTrue(all(path.is_file() for path in (settings,transfers,backend,ledger)))
        remove.assert_not_called()
