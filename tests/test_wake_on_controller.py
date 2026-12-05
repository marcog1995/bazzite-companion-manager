"""Simulate controller wake configuration without using real devices or sudo."""

import json
import importlib.util
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sources'))
from build_release import build_pyz, current_version
import release_manager
import reset_tool
import selective_uninstall
import wake_on_controller as wake


class FakeHost(wake.Host):
    def __init__(self, base):
        super().__init__(base/'sys', base/'rules', base/'system-state')
        self.rules.mkdir()
        self.objects = {}
        self.inputs = set()
        self.ports = {}
        self.writes = []
        self.reloads = 0
        self.deny_bluetooth = False
        self.deny_usb = False
        self.ignore_bluetooth = False
        self.put(self.sysfs/'power/state', 'freeze mem disk')
        self.put(self.sysfs/'power/mem_sleep', '[s2idle] deep')
        self.pci = self.sysfs/'devices/platform/pci0'
        self.put(self.pci/'power/wakeup', 'enabled')
        self.link(self.pci/'subsystem', self.sysfs/'bus/pci')

    @staticmethod
    def put(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + '\n', encoding='utf-8')

    @staticmethod
    def link(link, path):
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(path)

    def dbus(self, operation, service, path, interface, *rest, elevated=False):
        assert service == wake.BLUEZ
        if operation == 'call':
            assert rest == ('GetManagedObjects',)
            sigs = {bool: 'b', str: 's', int: 'u'}
            data = {obj: {name: {key: {'type': sigs[type(value)], 'data': value}
                                 for key, value in values.items()}
                          for name, values in interfaces.items()}
                    for obj, interfaces in self.objects.items()}
            return json.dumps({'type': 'a{oa{sa{sv}}}', 'data': [data]})
        assert interface == wake.DEVICE and rest[0] == 'WakeAllowed'
        props = self.objects[path][interface]
        if operation == 'get-property':
            return json.dumps({'type': 'b', 'data': props['WakeAllowed']})
        assert rest[1] == 'b'
        if self.deny_bluetooth and not elevated:
            raise wake.PermissionNeeded('Access denied')
        value = rest[2] == 'true'
        self.writes.append((path, value))
        if not self.ignore_bluetooth:
            props['WakeAllowed'] = value
        return ''

    def gamepad_inputs(self):
        return self.inputs

    def usb_identity(self, path, *, property_name=None):
        return self.ports.get(path)

    def reload_rules(self):
        self.reloads += 1

    def set_usb(self, path, identity, value):
        if self.deny_usb:
            raise PermissionError('sysfs write denied')
        super().set_usb(path, identity, value)
        self.writes.append((path, value))

    def usb(self, port, *, value='disabled', name='Example USB device'):
        path = self.pci/'usb1'/f'1-{port}'
        self.put(path/'uevent', 'DEVTYPE=usb_device')
        self.put(path/'idVendor', '1234')
        self.put(path/'idProduct', '5678')
        self.put(path/'product', name)
        if value is not None:
            self.put(path/'power/wakeup', value)
        self.ports[path] = ('ID_PATH', f'pci-test-usb-0:{port}', '1234', '5678', '')
        self.link(self.sysfs/'bus/usb/devices'/path.name, path)
        return path

    def input(self, usb, number, name, bus='0003', uniq=''):
        path = usb/'input'/f'input{number}'
        self.put(path/'name', name)
        self.put(path/'id/bustype', bus)
        self.put(path/'uniq', uniq)
        self.inputs.add(path)
        return path

    def adapter(self, index, transport, *, powered=True):
        name = f'hci{index}'
        path = f'/org/bluez/{name}'
        self.objects[path] = {wake.ADAPTER: {'Address': f'02:00:00:00:00:{index:02X}', 'Powered': powered}}
        self.link(self.sysfs/'class/bluetooth'/name/'device', transport)
        return path

    def bluetooth(self, adapter, number, *, appearance=0x03C4, allowed=False, connected=False, paired=True):
        address = f'02:00:00:00:01:{number:02X}'
        path = adapter + '/dev_' + address.replace(':', '_')
        props = {'Adapter': adapter, 'Appearance': appearance, 'Alias': f'Bluetooth device {number}',
                 'Address': address, 'Connected': connected, 'Paired': paired}
        if allowed is not None:
            props['WakeAllowed'] = allowed
        self.objects[path] = {wake.DEVICE: props}
        return path


class WakeTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.base/'home'
        self.host = FakeHost(self.base)
        self.uid = os.getuid()
        self.enterContext(patch.dict(wake.OBSERVED, clear=True))
        self.enterContext(patch.object(wake, 'native_dependencies', return_value={
            'systemd': True, 'D-Bus': True, 'udev': True, 'BlueZ': True, 'bluetoothctl': True, 'sysfs': True,
        }))

    def rows(self):
        return wake.inventory(self.host, self.home, uid=self.uid)['devices']

    def adapter_rows(self):
        return wake.inventory(self.host, self.home, uid=self.uid)['adapters']

    def row(self, connection):
        return next(device for device in self.rows() if device['connection'] == connection)

    def bt_pair(self, **kwargs):
        adapter = self.host.adapter(0, self.host.usb(1, value='enabled'))
        path = self.host.bluetooth(adapter, 1, **kwargs)
        return path, self.row('Bluetooth')['id']

    def usb_pad(self, **kwargs):
        path = self.host.usb(3, **kwargs)
        self.host.input(path, 3, 'USB gamepad')
        return path, self.row('USB')['id']

    def test_bluez_detects_powered_off_pads_separately_by_adapter(self):
        p1 = self.host.usb(1, value='enabled')
        p2 = self.host.usb(2, value='enabled')
        a1 = self.host.adapter(0, p1)
        a2 = self.host.adapter(1, p2)
        self.host.bluetooth(a1, 1)
        classic = self.host.bluetooth(a2, 1, appearance=0, allowed=True)
        self.host.objects[classic][wake.DEVICE]['Class'] = 0x0508
        self.host.bluetooth(a2, 2, appearance=0x03C1)
        devices = self.rows()
        self.assertEqual(len(devices), 2)
        self.assertEqual({d['state'] for d in devices}, {'Enabled', 'Disabled'})
        self.assertEqual(len({d['id'] for d in devices}), 2)
        self.assertTrue(all(d['canToggle'] and not d['connected'] for d in devices))

    def test_connected_bluetooth_uses_kernel_identity_and_requires_pairing(self):
        transport = self.host.usb(1, value='enabled')
        adapter = self.host.adapter(0, transport)
        path = self.host.bluetooth(adapter, 1, appearance=0, connected=True, paired=False)
        addr = self.host.objects[path][wake.DEVICE]['Address']
        self.host.input(transport, 3, 'Gamepad', bus='0005', uniq=addr)
        row = self.row('Bluetooth')
        self.assertTrue(row['connected'])
        self.assertFalse(row['canToggle'])
        self.assertEqual(row['state'], 'Requires Configuration')
        self.assertEqual(len(self.rows()), 1)

    def test_bluetooth_native_change_verifies_and_restores_original(self):
        path, key = self.bt_pair()
        wake.change_bluetooth(self.host, self.home, key, 'enable')
        self.assertTrue(self.host.bluez_value(path))
        self.assertTrue(self.row('Bluetooth')['canRestore'])
        self.assertEqual(self.row('Bluetooth')['state'], 'Enabled')
        self.assertFalse(self.row('Bluetooth')['wakeVerified'])
        wake.change_bluetooth(self.host, self.home, key, 'enable')
        self.assertEqual(self.host.writes, [(path, True)])
        wake.change_bluetooth(self.host, self.home, key, 'disable')
        self.assertFalse(self.host.bluez_value(path))
        self.assertFalse(wake.state_file(self.home).exists())

    def test_bluetooth_denied_write_leaves_no_preference_then_admin_retry(self):
        path, key = self.bt_pair()
        self.host.deny_bluetooth = True
        with self.assertRaises(wake.PermissionNeeded):
            wake.change_bluetooth(self.host, self.home, key, 'enable')
        self.assertFalse(wake.bt_records(self.home))
        wake.change_bluetooth(self.host, self.home, key, 'enable', elevated=True)
        self.assertTrue(wake.bt_records(self.home)[key]['desired'])
        self.assertTrue(self.host.bluez_value(path))

    def test_bluetooth_readback_mismatch_is_an_error(self):
        _, key = self.bt_pair()
        self.host.ignore_bluetooth = True
        with self.assertRaisesRegex(ValueError, 'did not apply'):
            wake.change_bluetooth(self.host, self.home, key, 'enable')
        self.assertFalse(wake.bt_records(self.home))

    def test_bluetooth_wake_allowed_does_not_override_adapter_capability(self):
        transport = self.host.usb(1, value='disabled')
        adapter = self.host.adapter(0, transport)
        self.host.bluetooth(adapter, 1, allowed=True)
        row = self.row('Bluetooth')
        self.assertEqual(row['state'], 'Requires Configuration')
        with self.assertRaisesRegex(ValueError, 'shared'):
            wake.change_bluetooth(self.host, self.home, row['id'], 'enable')
        self.assertEqual(self.host.writes, [])
        (transport/'power/wakeup').unlink()
        self.assertEqual(self.row('Bluetooth')['state'], 'Unsupported')

    def test_bluetooth_without_property_is_unsupported_with_known_wake_path(self):
        _, key = self.bt_pair(allowed=None)
        row = self.row('Bluetooth')
        self.assertFalse(row['canToggle'])
        self.assertEqual(row['state'], 'Unsupported')
        with self.assertRaisesRegex(ValueError, 'WakeAllowed'):
            wake.change_bluetooth(self.host, self.home, key, 'enable')

    def test_adapter_wake_is_persistent_and_only_changes_the_selected_adapter(self):
        first = self.host.usb(1)
        other = self.host.usb(2)
        adapter = self.host.adapter(0, first)
        self.host.adapter(1, other)
        pad = self.host.bluetooth(adapter, 1)
        already_allowed = self.host.bluetooth(adapter, 2, appearance=0x03C2, allowed=True)
        key = self.adapter_rows()[0]['id']
        self.assertTrue(self.adapter_rows()[0]['canEnable'])
        self.assertEqual(self.row('Bluetooth')['state'], 'Requires Configuration')
        wake.change_usb(self.host, self.uid, key, 'enable')
        wake.change_usb(self.host, self.uid, key, 'enable')
        self.assertEqual(self.host.writes, [(first, True)])
        self.assertEqual(wake.read_text(other/'power/wakeup'), 'disabled')
        self.assertEqual(wake.read_text(self.host.pci/'power/wakeup'), 'enabled')
        self.assertFalse(self.host.bluez_value(pad))
        self.assertTrue(self.host.bluez_value(already_allowed))
        self.assertTrue(self.row('Bluetooth')['canToggle'])
        rule, = self.host.rules.glob('*.rules')
        self.assertIn('ENV{ID_PATH}=="pci-test-usb-0:1"', rule.read_text())
        self.assertTrue(self.adapter_rows()[0]['canRestore'])
        wake.change_usb(self.host, self.uid, key, 'restore')
        self.assertEqual(wake.read_text(first/'power/wakeup'), 'disabled')
        self.assertFalse(rule.exists())

    def test_adapter_wake_rejects_a_shared_hub_or_blocked_pci_path(self):
        transport = self.host.usb(1)
        self.host.adapter(0, transport)
        self.host.put(self.host.pci/'power/wakeup', 'disabled')
        row, = self.adapter_rows()
        self.assertEqual(row['state'], 'Requires Configuration')
        self.assertFalse(row['canEnable'])
        with self.assertRaisesRegex(ValueError, 'upstream PCI'):
            wake.change_usb(self.host, self.uid, row['id'], 'enable')
        self.host.put(transport/'bDeviceClass', '09')
        hub = next(row for row in self.adapter_rows() if row['present'])
        self.assertEqual(hub['state'], 'Unsupported')
        self.assertFalse(hub['canEnable'])
        self.assertEqual(self.host.writes, [])

    def test_unplugged_adapter_cleanup_removes_the_managed_rule(self):
        transport = self.host.usb(1)
        adapter = self.host.adapter(0, transport)
        row, = self.adapter_rows()
        key = row['id']
        wake.change_usb(self.host, self.uid, key, 'enable')
        del self.host.objects[adapter]
        (self.host.sysfs/'bus/usb/devices'/transport.name).unlink()
        row, = self.adapter_rows()
        self.assertEqual(row['state'], 'Unknown')
        self.assertTrue(row['canRestore'])

        def sudo(argv, check):
            self.assertTrue(check)
            self.assertEqual(argv[-3:], ['--usb', key, 'restore'])
            wake.change_usb(self.host, self.uid, key, 'restore')

        with patch.object(wake.subprocess, 'run', side_effect=sudo) as runner:
            wake.cleanup(self.home, host=self.host)
            runner.assert_called_once()
        self.assertFalse(wake.cleanup_pending(self.host, self.home, self.uid))
        self.assertEqual(list(self.host.rules.iterdir()), [])

    def test_usb_shared_receiver_is_one_wake_target(self):
        receiver = self.host.usb(3, name='Shared receiver')
        self.host.input(receiver, 1, 'Pad one')
        self.host.input(receiver, 2, 'Pad two')
        self.host.input(self.host.sysfs/'devices/virtual', 3, 'Virtual pad')
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['connection'], 'Wireless receiver')
        self.assertCountEqual(rows[0]['names'], ['Pad one', 'Pad two'])
        self.assertTrue(rows[0]['canToggle'])

    def test_usb_native_receiver_driver_is_visible_with_no_connected_pad(self):
        receiver = self.host.usb(3, name='Shared receiver')
        interface = receiver/'1-3:1.0'
        self.host.put(interface/'bInterfaceProtocol', '81')
        self.host.link(interface/'driver', self.host.sysfs/'bus/usb/drivers/xpad')
        self.host.link(self.host.sysfs/'bus/usb/devices'/interface.name, interface)
        self.assertEqual(self.row('Wireless receiver')['name'], 'Shared receiver')

    def test_usb_persistence_and_duplicate_prevention(self):
        path, key = self.usb_pad()
        for _ in range(2):
            wake.change_usb(self.host, self.uid, key, 'enable')
        rules = list(self.host.rules.iterdir())
        self.assertEqual(len(rules), 1)
        self.assertEqual(self.host.reloads, 1)
        self.assertEqual(self.host.writes, [(path, True)])
        text = rules[0].read_text()
        self.assertIn('ENV{ID_PATH}=="pci-test-usb-0:3"', text)
        self.assertIn('ATTR{idVendor}=="1234", ATTR{idProduct}=="5678"', text)
        self.assertIn('TEST!="serial"', text)
        self.assertNotIn('RUN', text)
        self.host.put(path/'power/wakeup', 'disabled')
        self.assertEqual(self.row('USB')['state'], 'Requires Configuration')
        wake.change_usb(self.host, self.uid, key, 'enable')
        self.assertEqual(self.host.reloads, 1)
        wake.change_usb(self.host, self.uid, key, 'disable')
        self.assertEqual(list(self.host.rules.iterdir()), [])
        self.assertFalse(self.host.usb_state.exists())
        self.assertEqual(wake.read_text(path/'power/wakeup'), 'disabled')

    def test_usb_disable_and_restore_original_enabled_policy(self):
        path, key = self.usb_pad(value='enabled')
        wake.change_usb(self.host, self.uid, key, 'disable')
        self.assertEqual(list(self.host.rules.iterdir()), [])
        self.assertEqual(wake.read_text(path/'power/wakeup'), 'disabled')
        wake.change_usb(self.host, self.uid, key, 'restore')
        self.assertEqual(wake.read_text(path/'power/wakeup'), 'enabled')
        self.assertFalse(self.host.usb_state.exists())

    def test_usb_rejects_non_owner_and_preserves_modified_rule(self):
        _, key = self.usb_pad()
        rule = self.host.rules/(wake.RULE_PREFIX + key + '.rules')
        rule.write_text('# administrator policy\n')
        with self.assertRaisesRegex(ValueError, 'outside the Manager'):
            wake.change_usb(self.host, self.uid, key, 'enable')
        self.assertEqual(rule.read_text(), '# administrator policy\n')
        rule.unlink()
        wake.change_usb(self.host, self.uid, key, 'enable')
        with self.assertRaisesRegex(ValueError, 'another desktop account'):
            wake.change_usb(self.host, self.uid + 1, key, 'restore')
        rule.write_text('# altered policy\n')
        with self.assertRaisesRegex(ValueError, 'outside the Manager'):
            wake.change_usb(self.host, self.uid, key, 'restore')
        self.assertEqual(rule.read_text(), '# altered policy\n')

    def test_usb_permission_failure_rolls_back_state_and_rule(self):
        _, key = self.usb_pad()
        self.host.deny_usb = True
        with self.assertRaises(PermissionError):
            wake.change_usb(self.host, self.uid, key, 'enable')
        self.assertFalse(self.host.usb_state.exists())
        self.assertEqual(list(self.host.rules.iterdir()), [])

    def test_usb_unsupported_and_missing_stay_distinct(self):
        path, _ = self.usb_pad(value=None)
        self.assertEqual(self.row('USB')['state'], 'Unsupported')
        self.host.inputs.clear()
        (self.host.sysfs/'bus/usb/devices'/path.name).unlink()
        self.assertEqual(self.row('USB')['state'], 'Unknown')
        self.assertFalse(self.row('USB')['canToggle'])

    def test_unplugged_usb_rule_and_bluetooth_preference_are_cleaned_up(self):
        bt, bt_key = self.bt_pair()
        usb, usb_key = self.usb_pad()
        wake.change_bluetooth(self.host, self.home, bt_key, 'enable')
        wake.change_usb(self.host, self.uid, usb_key, 'enable')
        self.host.inputs.clear()
        (self.host.sysfs/'bus/usb/devices'/usb.name).unlink()
        self.assertTrue(self.row('USB')['canRestore'])

        def sudo(argv, check):
            self.assertTrue(check)
            self.assertEqual(argv[-3:], ['--usb', usb_key, 'restore'])
            wake.change_usb(self.host, self.uid, usb_key, 'restore')

        with patch.object(wake.subprocess, 'run', side_effect=sudo) as runner:
            wake.cleanup(self.home, host=self.host)
            wake.cleanup(self.home, host=self.host)
            runner.assert_called_once()
        self.assertFalse(self.host.bluez_value(bt))
        self.assertFalse(wake.cleanup_pending(self.host, self.home, self.uid))
        self.assertEqual(list(self.host.rules.iterdir()), [])

    def test_unavailable_bluetooth_adapter_keeps_restore_record(self):
        path, key = self.bt_pair()
        wake.change_bluetooth(self.host, self.home, key, 'enable')
        objects = self.host.objects
        self.host.objects = {}
        self.assertEqual(self.row('Bluetooth')['state'], 'Unknown')
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            wake.cleanup(self.home, host=self.host)
        self.host.objects = objects
        self.assertTrue(self.host.bluez_value(path))
        wake.cleanup(self.home, host=self.host)
        self.assertFalse(self.host.bluez_value(path))

    def test_forgetting_a_bluetooth_pair_discards_saved_state(self):
        path, key = self.bt_pair()
        wake.change_bluetooth(self.host, self.home, key, 'enable')
        del self.host.objects[path]
        wake.cleanup(self.home, host=self.host)
        self.assertFalse(wake.state_file(self.home).exists())

    def test_no_suspend_state_blocks_enable_without_invoking_sleep(self):
        _, key = self.usb_pad()
        self.host.put(self.host.sysfs/'power/state', 'disk')
        self.assertEqual(self.row('USB')['state'], 'Unsupported')
        self.assertFalse(self.row('USB')['canToggle'])
        with self.assertRaisesRegex(ValueError, 'suspend support'):
            wake.change_usb(self.host, self.uid, key, 'enable')

    def test_missing_native_prerequisite_does_not_install_system_components(self):
        with patch.object(wake, 'native_dependencies', return_value={
            'BlueZ': False, 'systemd': True, 'D-Bus': False, 'sysfs': True,
        }), patch.object(wake.subprocess, 'run') as command:
            self.assertEqual(wake.missing_packages(), [])
            command.assert_not_called()

    def test_only_confirmed_missing_bluez_is_offered_with_a_physical_adapter(self):
        packages = {'BlueZ': False, 'systemd': True, 'D-Bus': True, 'sysfs': True}
        missing = subprocess.CompletedProcess(['rpm'], 1, b'', b'')
        with patch.object(wake, 'native_dependencies', return_value=packages), \
                patch.object(wake.shutil, 'which', return_value='/usr/bin/rpm'), \
                patch.object(wake.subprocess, 'run', return_value=missing) as query:
            self.assertEqual(wake.missing_packages(sysfs=self.host.sysfs), [])
            query.assert_not_called()
            self.host.adapter(0, self.host.usb(1, value='enabled'))
            self.assertEqual(wake.missing_packages(sysfs=self.host.sysfs), ['bluez'])
            self.assertEqual(wake.missing_packages(bluez_available=True, sysfs=self.host.sysfs), [])
            query.assert_called_once()

    def test_permission_error_from_busctl_is_recognized(self):
        denial = subprocess.CompletedProcess(['busctl'], 1, '', 'Call failed: Access denied')
        with patch.object(wake.subprocess, 'run', return_value=denial):
            with self.assertRaises(wake.PermissionNeeded):
                wake.command('/usr/bin/busctl')

    def test_desktop_switch_routes_only_current_targets(self):
        archive = build_pyz(current_version(), self.base)
        payload = self.base/'payload'
        release_manager.extract_payload(archive, payload)
        spec = importlib.util.spec_from_file_location('desktop_wake_test', payload/'manager.py')
        manager = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(manager)
        path, key = self.bt_pair()
        with patch.object(manager, 'HOME', self.home), patch.object(wake, 'Host', return_value=self.host), \
                patch.object(release_manager, 'installation_lock', side_effect=nullcontext):
            with self.assertRaisesRegex(ValueError, 'valid wake operation'):
                manager.wake_change(key, 'suspend')
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                manager.wake_change('bt-' + '0'*32, 'enable')
            manager.wake_change(key, 'enable')
            self.assertTrue(self.host.bluez_value(path))
            self.host.deny_bluetooth = True
            with patch.object(manager, 'wake_terminal', return_value={'jobToken': 'stub'}) as launch:
                self.assertEqual(manager.wake_change(key, 'disable'), {'jobToken': 'stub'})
            self.assertEqual(launch.call_args.args[0][-3:], ['--bluetooth', key, 'disable'])
            second = self.host.usb(2)
            self.host.adapter(1, second)
            adapter = next(row for row in self.adapter_rows() if row['canEnable'])
            with patch.object(manager, 'wake_terminal', return_value={'jobToken': 'stub'}) as launch:
                with self.assertRaisesRegex(ValueError, 'Confirm'):
                    manager.wake_change(adapter['id'], 'enable')
                launch.assert_not_called()
                self.assertEqual(manager.wake_change(adapter['id'], 'enable', True), {'jobToken': 'stub'})
                self.assertEqual(launch.call_args.args[0][-3:], ['--desktop-usb', adapter['id'], 'enable'])

    def test_uninstall_stops_before_removal_if_wake_restore_fails(self):
        with patch.object(reset_tool, 'files_for_user', return_value=[self.home]),                 patch.object(reset_tool, 'admin_removals', return_value=[]),                 patch.object(reset_tool, 'owned_decky_plugin', return_value=None),                 patch.object(reset_tool, 'remove_path') as remove_file,                 patch.object(wake, 'cleanup', side_effect=ValueError('Reconnect Bluetooth adapter')):
            self.assertEqual(reset_tool.apply('uninstall', self.home, 'example'), 1)
            remove_file.assert_not_called()
        plan = dict(selected=['controllers'], admin_paths=[], system_services=[], sudoers_paths=[])
        with patch.object(selective_uninstall, 'removal_plan', return_value=plan),                 patch.object(selective_uninstall, 'remove_owned') as remove_file,                 patch.object(selective_uninstall.os, 'geteuid', return_value=1000),                 patch.object(wake, 'cleanup', side_effect=ValueError('Reconnect Bluetooth adapter')):
            with self.assertRaisesRegex(ValueError, 'cleanup failed'):
                selective_uninstall.remove(plan)
            remove_file.assert_not_called()


if __name__ == '__main__':
    unittest.main()
