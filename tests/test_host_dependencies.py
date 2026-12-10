from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sources'))
import host_dependencies as dependencies


class HostDependencyTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path,'home',return_value=self.home))

    def test_only_new_layer_requests_become_owned(self):
        run = Mock()
        with (patch.object(dependencies,'requested_layers',side_effect=[
                {'ydotool'},{'ydotool','lego','wl-clipboard'}]),
              patch.object(dependencies,'rpm_present',side_effect=lambda name:name=='wl-clipboard')):
            dependencies.stage(self.home,['lego','wl-clipboard','ydotool'],run)
        self.assertEqual(dependencies.read(self.home)['packages'],['lego'])
        self.assertEqual(dependencies.read(self.home)['preexisting'],['wl-clipboard'])
        self.assertEqual(dependencies.ledger_path(self.home).stat().st_mode & 0o777,0o600)
        run.assert_called_once_with(['sudo','rpm-ostree','install','lego'])

    def test_reference_model_counts_shared_input_tools_once_per_module(self):
        self.assertEqual(dependencies.references(['clipboard','remote-input'])['ydotool'],
                         ['clipboard','remote-input'])
        self.assertEqual(dependencies.references(['clipboard'])['ydotool'], ['clipboard'])
        self.assertNotIn('ydotool',dependencies.references(['decky']))

    def test_uninstall_preserves_native_and_unconfirmed_layers(self):
        dependencies.write(self.home,{'packages':['lego','native-example'],'preexisting':['bluez']})
        run = Mock()
        with (patch.object(dependencies,'requested_layers',return_value={'lego','xclip','bluez'}),
              patch.object(dependencies,'rpm_present',side_effect=lambda name:name=='openssh-server')):
            shown = dependencies.plan(self.home)
            self.assertEqual(shown['known'],['lego'])
            self.assertEqual(shown['unknown'],['xclip'])
            self.assertEqual(shown['preserved'],['bluez','openssh-server'])
            dependencies.remove(self.home,shown,runner=run)
        run.assert_called_once_with(['sudo','rpm-ostree','uninstall','lego'],check=True)

    def test_remove_owned_ssh_changes_only(self):
        dependencies.remember_ssh(self.home,started=True,zone='public',permanent=True)
        run = Mock(return_value=subprocess.CompletedProcess([],0,stdout=b'loaded\n'))
        with (patch.object(dependencies,'requested_layers',return_value=set()),
              patch.object(dependencies,'rpm_present',return_value=False)):
            shown = dependencies.plan(self.home)
            dependencies.remove(self.home,shown,runner=run)
        commands = [args[0] for args,_ in run.call_args_list]
        self.assertIn(['sudo','firewall-cmd','--zone=public','--permanent','--remove-service=ssh'],commands)
        self.assertIn(['sudo','systemctl','stop','sshd.service'],commands)
        self.assertNotIn(['sudo','systemctl','disable','sshd.service'],commands)
        self.assertEqual(dependencies.read(self.home)['firewall'],[])

    def test_changed_installation_requires_a_new_preview(self):
        run = Mock()
        with (patch.object(dependencies,'requested_layers',side_effect=[set(),{'xclip'}]),
              patch.object(dependencies,'rpm_present',return_value=False)):
            shown = dependencies.plan(self.home)
            with self.assertRaisesRegex(ValueError,'changed'):
                dependencies.remove(self.home,shown,runner=run)
        run.assert_not_called()

    def test_shared_ydotool_survives_legacy_activation_record(self):
        dependencies.write(self.home,{'packages':['ydotool'],
                                      'services':{'ydotool.service':{'started':True}}})
        run = Mock()
        with (patch.object(dependencies,'requested_layers',return_value={'ydotool'}),
              patch.object(dependencies,'rpm_present',return_value=False)):
            shown = dependencies.plan(self.home)
            self.assertEqual(shown['known'],[])
            self.assertEqual(shown['preserved'],['ydotool'])
            self.assertEqual(shown['services'],{})
            dependencies.remove(self.home,shown,runner=run)
        run.assert_not_called()

    def test_shared_tailscale_survives_external_cleanup(self):
        dependencies.write(self.home,{'packages':['tailscale']})
        dependencies.remember_service(self.home,'tailscaled.service',enabled=True,started=True)
        run = Mock()
        with (patch.object(dependencies,'requested_layers',return_value={'tailscale'}),
              patch.object(dependencies,'rpm_present',return_value=False),
              patch.dict(sys.modules,{'remote_tailscale':SimpleNamespace(other_uses=lambda: True)})):
            dependencies.remove(self.home,dependencies.plan(self.home),runner=run)
        run.assert_not_called()
        self.assertIn('tailscale',dependencies.read(self.home)['packages'])
