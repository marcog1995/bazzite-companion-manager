"""Exercise wired Wake-on-LAN without reading or changing the host network."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from build_release import SRC_DIR
sys.path.insert(0, str(SRC_DIR))
import wake_on_lan as wol


class FakeHost(wol.Host):
    def __init__(self):
        self.profile = wol.Profile('01234567-0000-0000-0000-0123456789ab', 'eno1', '02:00:00:00:00:01')
        self.setting = 'default'
        self.supported = 'pg'
        self.flags = 'p'
        self.active = True
        self.deleted = False
        self.ethtool = 'fixture'
        self.error = False
        self.writes = []

    def profiles(self):
        return {self.profile.uuid: self.profile} if self.active else {}

    def connection_ids(self):
        return set() if self.deleted else {self.profile.uuid}

    def mode(self, _):
        return self.setting

    def set_mode(self, uuid, mode):
        self.setting = mode
        self.writes.append(('profile', uuid, mode))

    def device_flags(self, profile):
        return self.supported, self.flags

    def apply_mode(self, profile, mode):
        self.writes.append(('device', profile.interface, mode))
        if self.error:
            raise ValueError('Driver unavailable')
        if mode == 'magic':
            self.flags = 'g'

    def restore_flags(self, profile, flags):
        self.flags = flags
        self.writes.append(('flags', profile.interface, flags))


class WakeLanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = FakeHost()
        self.uuid = self.host.profile.uuid

    def test_inventory_only_includes_physical_wired_profiles(self):
        sysfs = self.root/'net'
        rows = [f'{self.uuid}:802-3-ethernet:eno1',
                '11234567-0000-0000-0000-0123456789ab:802-11-wireless:wlp1',
                '21234567-0000-0000-0000-0123456789ab:802-3-ethernet:veth1']
        for name in ('eno1', 'wlp1', 'veth1'):
            path = sysfs/name
            path.mkdir(parents=True)
            (path/'type').write_text('1\n')
            (path/'address').write_text('02:00:00:00:00:01\n')
            if name != 'veth1':
                (path/'device').mkdir()
        host = wol.Host(sysfs)
        with patch.object(host, 'nm', return_value='\n'.join(rows)):
            self.assertEqual(list(host.profiles().values()), [self.host.profile])

    def test_remote_inventory_is_read_only_without_elevation(self):
        with patch.object(wol,'command',return_value='Supports Wake-on: pg\nWake-on: g\n') as run:
            report = wol.public_inventory(self.host,home=self.root)
        self.assertEqual(report,{'observed':True,'adapters':[{
            'interface':'eno1','mac':'02:00:00:00:00:01','enabled':True,'supported':True,'source':'driver','profileMagic':False}]})
        run.assert_called_once_with('fixture','eno1')
        self.assertFalse(self.host.writes)
        with patch.object(wol,'command',side_effect=wol.PermissionNeeded('Privilege needed')) as run:
            adapter, = wol.public_inventory(self.host,home=self.root)['adapters']
        self.assertIsNone(adapter['supported'])
        self.assertIsNone(adapter['enabled'])
        run.assert_called_once_with('fixture','eno1')

    def test_saved_driver_result_is_labeled_and_requires_the_same_profile(self):
        self.host.setting = 'magic'
        self.host.flags = 'g'
        wol.enable(self.root,self.host,self.uuid)
        with patch.object(wol,'command',side_effect=wol.PermissionNeeded('Privilege needed')):
            adapter, = wol.public_inventory(self.host,home=self.root)['adapters']
            self.assertEqual((adapter['enabled'],adapter['source']),(True,'saved'))
            self.host.setting = 'default'
            adapter, = wol.public_inventory(self.host,home=self.root)['adapters']
            self.assertEqual((adapter['enabled'],adapter['source']),(None,'unverified'))

    def test_enables_magic_live_and_in_profile_and_restores_both(self):
        adapter, = wol.inventory(self.root, self.host)['adapters']
        self.assertTrue(adapter['canEnable'])
        self.assertEqual(adapter['mac'], self.host.profile.mac)
        wol.enable(self.root, self.host, self.uuid)
        wol.enable(self.root, self.host, self.uuid)
        self.assertEqual(self.host.writes, [('profile', self.uuid, 'magic'), ('device', 'eno1', 'magic')])
        self.assertEqual(self.host.flags, 'g')
        adapter, = wol.inventory(self.root, self.host)['adapters']
        self.assertEqual(adapter['state'], 'Enabled in profile')
        self.assertTrue(adapter['canRestore'])
        wol.restore(self.root, self.host, self.uuid)
        self.assertEqual(self.host.setting, 'default')
        self.assertEqual(self.host.flags, 'p')
        self.assertFalse(wol.state_file(self.root).exists())

    def test_unsupported_adapter_does_not_change_profile(self):
        self.host.supported = 'p'
        with self.assertRaisesRegex(ValueError, 'does not support'):
            wol.enable(self.root, self.host, self.uuid)
        self.assertEqual(self.host.writes, [])
        self.assertFalse(wol.records(self.root))

    def test_preserves_an_existing_secureon_policy(self):
        self.host.flags = 'gs'
        with self.assertRaisesRegex(ValueError, 'SecureOn'):
            wol.enable(self.root, self.host, self.uuid)
        self.assertEqual(self.host.writes, [])
        self.assertFalse(wol.records(self.root))

    def test_driver_error_keeps_saved_enable_and_undo(self):
        self.host.error = True
        message = wol.enable(self.root, self.host, self.uuid)
        self.assertIn('could not be verified', message)
        self.assertEqual(self.host.setting, 'magic')
        self.assertEqual(wol.records(self.root)[self.uuid]['mode'], 'default')

    def test_inactive_profile_can_be_restored_without_touching_live_nic(self):
        wol.enable(self.root, self.host, self.uuid)
        self.host.active = False
        self.host.writes.clear()
        adapter, = wol.inventory(self.root, self.host)['adapters']
        self.assertEqual(adapter['state'], 'Profile inactive')
        self.assertTrue(adapter['canRestore'])
        wol.restore(self.root, self.host, self.uuid)
        self.assertEqual(self.host.writes, [('profile', self.uuid, 'default')])

    def test_external_profile_change_is_preserved(self):
        wol.enable(self.root, self.host, self.uuid)
        self.host.setting = 'ignore'
        self.host.writes.clear()
        message = wol.restore(self.root, self.host, self.uuid)
        self.assertIn('outside the Manager', message)
        self.assertEqual(self.host.writes, [])
        self.assertFalse(wol.records(self.root))

    def test_reads_driver_flags_without_disclosing_other_ethtool_fields(self):
        output = '\tSupports Wake-on: pumbg\n\tWake-on: g\n\tSecureOn password: 00:11:22:33:44:55\n'
        self.assertEqual(wol.ethernet_flags(output), ('pumbg', 'g'))
        with self.assertRaisesRegex(ValueError, 'did not report'):
            wol.ethernet_flags('Speed: 1000Mb/s\n')
