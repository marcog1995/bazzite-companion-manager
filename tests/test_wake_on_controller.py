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

    def usb(self, port, *, value='disabled', name='Example USB device', hub=None):
        path = (hub or self.pci/'usb1')/f'1-{port}'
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

    def test_generic_and_unclassified_devices_are_disabled_in_controller_wake(self):
        unknown, key = self.bt_pair(appearance=0, allowed=True)
        adapter = self.host.objects[unknown][wake.DEVICE]['Adapter']
        keyboard = self.host.bluetooth(adapter, 2, appearance=0x03C1, allowed=True)
        rows = {row['classification']: row for row in self.rows()}
        for device_class in (wake.GENERIC, wake.UNCLASSIFIED):
            row = rows[device_class]
            self.assertEqual(row['state'], 'Disabled')
            self.assertFalse(row['enabled'])
            self.assertFalse(row['gameModeEnabled'])
            self.assertFalse(row['canToggle'])
        self.assertTrue(self.host.bluez_value(unknown))
        self.assertTrue(self.host.bluez_value(keyboard))
        with wake.edit_wake_monitor(self.home) as state:
            state['classifications'] = {key: {'classification': wake.CONTROLLER}}
        row = next(row for row in self.rows() if row['id'] == key)
        self.assertEqual(row['state'], 'Enabled')
        self.assertTrue(row['gameModeEnabled'])
        self.assertTrue(row['canToggle'])

    def test_manual_usb_receiver_classification_gates_the_device_counter(self):
        receiver = self.host.usb(4,value='enabled',name='Wireless adapter')
        self.host.put(receiver/'bDeviceClass','00')
        self.host.put(receiver/'1-4:1.0/bInterfaceClass','ff')
        row = self.row('USB')
        self.assertEqual(row['classification'],wake.UNCLASSIFIED)
        self.assertFalse(wake.eligible_usb_wake(self.host,self.host.inputs))
        settings = {'classifications':{row['id']:{
            'classification':wake.CONTROLLER,'device':{
                'name':row['name'],'connection':row['connection'],'usbModel':row['usbModel']}}}}
        self.assertIn(receiver,wake.eligible_usb_wake(self.host,self.host.inputs,settings))
        self.host.put(receiver/'1-4:1.1/bInterfaceSubClass','01')
        self.host.put(receiver/'1-4:1.1/bInterfaceProtocol','01')
        self.assertFalse(wake.eligible_usb_wake(self.host,self.host.inputs,settings))
        settings['classifications'][row['id']]['classification'] = wake.GENERIC
        self.host.input(receiver,8,'Joysticks')
        self.assertFalse(wake.eligible_usb_wake(self.host,self.host.inputs,settings))

    def test_meaningful_input_ignores_keyboard_mouse_releases_and_axis_noise(self):
        data = b''.join(wake.INPUT_EVENT.pack(10,0,*event) for event in (
            (1,30,1),(1,0x110,1),(1,0x130,0),(3,0,3200)))
        self.assertFalse(wake.meaningful_input(data,9,12))
        press = wake.INPUT_EVENT.pack(10,0,1,0x130,1)
        self.assertTrue(wake.meaningful_input(press,9,12))
        self.assertFalse(wake.meaningful_input(press,11,12))

    def test_controller_wake_switch_requires_a_dedicated_device_irq(self):
        first, _ = self.usb_pad(value='enabled')
        self.assertEqual(wake.controller_wake_irq(self.host), {})
        self.host.put(first/'irq', '7')
        self.assertEqual(wake.controller_wake_irq(self.host), {'7':first})
        second = self.host.usb(4, value='enabled')
        self.host.input(second, 4, 'Second USB gamepad')
        self.host.put(second/'irq', '7')
        self.assertEqual(wake.controller_wake_irq(self.host), {})

    def test_controller_wake_uses_usb_counters_and_rejects_other_sources(self):
        pad, _ = self.usb_pad(value='enabled')
        other = self.host.usb(4,value='enabled')
        self.host.put(self.host.pci/'irq','38')
        self.host.put(pad/'power/wakeup_count','13')
        self.host.put(other/'power/wakeup_count','2')
        before = wake.usb_wake_evidence(self.host)
        self.host.put(pad/'power/wakeup_count','14')
        after = wake.usb_wake_evidence(self.host)
        self.assertTrue(wake.identified_usb_wake(before,after,'38'))
        self.assertFalse(wake.identified_usb_wake(before,after,'40'))
        self.host.put(other/'power/wakeup_count','3')
        self.assertFalse(wake.identified_usb_wake(before,wake.usb_wake_evidence(self.host),'38'))

    def test_bluetooth_resume_rejects_normal_connections_and_ambiguous_events(self):
        from struct import pack
        data = bytes.fromhex('0206050403020101')
        self.assertEqual(wake.management_event(pack('<HHH',0x2e,0,len(data))+data),
                         ('resume',0,'01:02:03:04:05:06'))
        self.assertIsNone(wake.management_event(pack('<HHH',0xb,0,len(data))+data))
        unknown = bytes(8)
        self.assertIsNone(wake.management_event(pack('<HHH',0x2e,0,len(unknown))+unknown))
        peer = '01:02:03:04:05:06'
        events = [('suspend',0,None),('resume',0,peer)]
        self.assertTrue(wake.identified_bluetooth_wake({(0,peer):{'38'}},events,None))
        self.assertFalse(wake.identified_bluetooth_wake({(0,peer):{'38'}},events,'3'))
        self.assertFalse(wake.identified_bluetooth_wake({(0,peer):{'38'}},events[1:],None))

    def test_classifies_only_the_current_confirmed_controller_wake(self):
        pad, _ = self.usb_pad(value='enabled')
        keyboard = self.host.usb(4,value='enabled')
        self.host.put(self.host.pci/'irq','38')
        self.host.put(self.host.sysfs/'kernel/irq/38/actions','xhci_hcd')
        self.host.put(pad/'power/wakeup_count','13')
        self.host.put(keyboard/'power/wakeup_count','4')
        previous = wake.usb_wake_evidence(self.host)
        self.host.put(keyboard/'power/wakeup_count','5')
        self.assertIsNone(wake.wake_source(self.host,'38',{},previous,{},[]))
        self.host.put(keyboard/'power/wakeup_count','4')
        self.host.put(pad/'power/wakeup_count','14')
        self.assertIn('USB controller', wake.wake_source(self.host,'38',{},previous,{},[])[0])
        self.assertIsNone(wake.wake_source(self.host,None,{},previous,{},[]))
        peer = '01:02:03:04:05:06'
        events = [('suspend',0,None),('resume',0,peer)]
        self.assertIsNone(wake.wake_source(self.host,'38',{},previous,{},events))
        self.assertIn('Bluetooth gamepad', wake.wake_source(self.host,None,{},previous,{(0,peer):{'38'}},events)[0])
        self.assertFalse(wake.identified_bluetooth_wake({(0,peer):{'38'}},list(reversed(events)),None))

    def test_patch_uses_usb_device_counters_and_tolerates_unrelated_resume_topology(self):
        controller, _ = self.usb_pad(value='enabled')
        mouse = self.host.usb(4,value='enabled')
        hub = self.host.usb(6,value='enabled')
        self.host.put(hub/'bDeviceClass','09')
        root = self.host.sysfs/'class/wakeup'
        for i,path in enumerate((controller,mouse,hub,self.host.pci)):
            entry = root/f'wakeup{i}'
            self.host.link(entry/'device',path)
            self.host.put(entry/'event_count','4')
        initial = wake.wake_event_counters(self.host)
        self.assertEqual(set(initial),{controller,mouse})
        self.host.put(root/'wakeup0/event_count','5')
        self.host.put(root/'wakeup2/event_count','5')
        self.host.put(root/'wakeup3/event_count','5')
        self.assertEqual(wake.event_wake_device(initial,wake.wake_event_counters(self.host)),controller)
        self.host.put(root/'wakeup1/event_count','5')
        self.assertIsNone(wake.event_wake_device(initial,wake.wake_event_counters(self.host)))
        self.host.put(root/'wakeup1/event_count','0')
        self.assertIsNone(wake.event_wake_device(initial,wake.wake_event_counters(self.host)))
        (root/'wakeup1/device').unlink()
        added = self.host.usb(5,value='enabled')
        self.host.link(root/'wakeup4/device',added)
        self.host.put(root/'wakeup4/event_count','0')
        self.assertEqual(wake.event_wake_device(initial,wake.wake_event_counters(self.host)),controller)
        self.host.put(root/'wakeup4/event_count','1')
        self.assertIsNone(wake.event_wake_device(initial,wake.wake_event_counters(self.host)))

    def test_bluetooth_fallback_checks_disconnected_peers_after_resume(self):
        adapter = self.host.usb(2,value='enabled')
        pad = (adapter,False,True,True)
        unidentified = (adapter,False,True,False)
        disabled = (adapter,False,False,True)
        self.assertEqual(wake.bluetooth_wake_candidates({'pad':pad},adapter),{'pad'})
        self.assertEqual(wake.bluetooth_wake_candidates({'pad':pad,'unknown':unidentified,'disabled':disabled},adapter),
                         {'pad','unknown'})
        self.assertEqual(wake.bluetooth_wake_candidates({'pad':pad,'mouse':(adapter,True,True,False)},adapter),set())
        self.assertEqual(wake.bluetooth_wake_candidates({'pad':(adapter,True,True,True)},adapter),set())
        self.assertEqual(wake.bluetooth_wake_candidates({'pad':pad,'other pad':(adapter,True,True,True)},adapter),{'pad'})

    def test_monitor_requests_switch_once_only_after_verified_resume(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        wake.switch_on_wake_path(self.home).parent.mkdir(parents=True)
        wake.switch_on_wake_path(self.home).touch()
        pad, _ = self.usb_pad(value='enabled')
        events = self.host.sysfs/'class/wakeup/wakeup0'
        self.host.link(events/'device',pad)
        self.host.put(events/'event_count','13')
        bus = Mock()
        bus.call_with_unix_fd_list_sync.side_effect = OSError('fixture')
        callbacks = []
        bus.signal_subscribe.side_effect = lambda *args: callbacks.append(args[-1])
        def dispatch(sleeping):
            callbacks[0](None,None,None,None,None,SimpleNamespace(unpack=lambda: (sleeping,)))
        def loop():
            dispatch(False)  # Ordinary startup
            dispatch(True)
            dispatch(False)  # No kernel evidence
            dispatch(True)
            self.host.put(events/'event_count','14')
            dispatch(False)
            dispatch(False)  # Duplicate delivery
        fake_gi = SimpleNamespace(
            Gio=SimpleNamespace(bus_get_sync=lambda *_: bus, BusType=SimpleNamespace(SYSTEM=1),
                                DBusSignalFlags=SimpleNamespace(NONE=0), DBusCallFlags=SimpleNamespace(NONE=0)),
            GLib=SimpleNamespace(MainLoop=lambda: SimpleNamespace(run=loop), Variant=lambda *_: None,
                                 VariantType=SimpleNamespace(new=lambda *_:None),Error=RuntimeError,
                                 timeout_add=lambda *_:1,source_remove=lambda *_:None,
                                 SOURCE_REMOVE=False,SOURCE_CONTINUE=True))
        with patch.dict(sys.modules,{'gi.repository':fake_gi}), patch.object(wake,'Host',return_value=self.host), \
             patch('socket.socket',side_effect=OSError('fixture')), \
             patch.object(wake.time,'clock_gettime',side_effect=[0,5,5,10]), \
             patch.object(wake.time,'monotonic',return_value=0), \
             patch.object(wake,'active_desktop_session',return_value=('5',True)), \
             patch.object(wake.shutil,'which',return_value='/usr/bin/steamosctl'), \
             patch.object(wake,'command',return_value='') as execute:
            wake.run_wake_switch(self.home, Mock())
        execute.assert_called_once_with(str(self.home/'.local/share/bazzite-companion-manager/bin/session-switch'),
                                        'wake-game')
        self.assertIn('unique device wake event counter',wake.switch_diagnostic(self.home).read_text())
        self.assertIn('Plasma after resume: locked',wake.switch_diagnostic(self.home).read_text())
        self.assertIn('accepted the session switch request',wake.switch_diagnostic(self.home).read_text())
        self.assertGreaterEqual(bus.call_with_unix_fd_list_sync.call_count,1)

    def test_adapter_wake_waits_for_physical_input_and_switches_with_competing_peers(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        wake.switch_on_wake_path(self.home).parent.mkdir(parents=True)
        wake.switch_on_wake_path(self.home).touch()
        adapter_device = self.host.usb(2,value='enabled')
        adapter = self.host.adapter(0,adapter_device)
        pad = self.host.bluetooth(adapter,1,allowed=True,appearance=0)
        mouse = self.host.bluetooth(adapter,2,allowed=True,appearance=0x03C2)
        evidence = self.host.sysfs/'class/wakeup/wakeup0'
        self.host.link(evidence/'device',adapter_device)
        self.host.put(evidence/'event_count','4')
        self.host.put(self.host.pci/'irq','38')
        self.host.put(self.host.sysfs/'power/pm_wakeup_irq','38')
        self.host.put(self.host.sysfs/'kernel/irq/38/actions','xhci_hcd')
        callbacks = {}
        sources = {}
        bus = Mock()
        bus.call_with_unix_fd_list_sync.side_effect = OSError('fixture')
        bus.signal_subscribe.side_effect = lambda *args: callbacks.update({args[2]:args[-1]})
        def emit(event, path, *values):
            callbacks[event](None,None,path,None,None,SimpleNamespace(unpack=lambda: values))
        def loop():
            emit('PrepareForSleep','/',True)
            self.host.put(evidence/'event_count','5')
            emit('PrepareForSleep','/',False)
            self.assertEqual(list(sources),[250])
            execute.assert_not_called()
            with patch.object(self.host,'bluez',side_effect=OSError('BlueZ resuming')):
                self.assertTrue(sources[250]())
            self.host.objects[pad][wake.DEVICE]['Connected'] = True
            self.assertTrue(sources[250]())
            execute.assert_not_called()
            address = self.host.objects[pad][wake.DEVICE]['Address']
            original = self.host.input(adapter_device,1,'DualSense Wireless Controller',bus='0005',uniq=address)
            (original/'event19').mkdir()
            self.assertFalse(sources.pop(250)())
            self.assertIn('adapter wake event counter',wake.switch_diagnostic(self.home).read_text())
            self.host.objects[pad][wake.DEVICE]['Connected'] = False
            self.host.inputs.remove(original)
            emit('PrepareForSleep','/',True)
            self.host.put(evidence/'event_count','6')
            emit('PrepareForSleep','/',False)
            self.assertEqual(list(sources),[250])
            self.host.objects[mouse][wake.DEVICE]['Connected'] = True
            self.host.objects[pad][wake.DEVICE]['Connected'] = True
            self.host.inputs.add(original)
            self.assertFalse(sources.pop(250)())
            self.assertIn('reconnected via Bluetooth',wake.switch_diagnostic(self.home).read_text())
            self.host.objects[pad][wake.DEVICE]['Connected'] = False
            self.host.objects[mouse][wake.DEVICE]['Connected'] = False
            emit('PrepareForSleep','/',True)
            self.host.put(evidence/'event_count','7')
            self.host.put(self.host.sysfs/'power/pm_wakeup_irq','9')
            emit('PrepareForSleep','/',False)
            self.assertEqual(list(sources),[250])
            emit('PrepareForSleep','/',False)
            self.assertEqual(execute.call_count,2)
        def schedule(key, callback):
            sources[key] = callback
            return key
        fake_gi = SimpleNamespace(
            Gio=SimpleNamespace(bus_get_sync=lambda *_:bus, BusType=SimpleNamespace(SYSTEM=1),
                                DBusSignalFlags=SimpleNamespace(NONE=0), DBusCallFlags=SimpleNamespace(NONE=0)),
            GLib=SimpleNamespace(MainLoop=lambda:SimpleNamespace(run=loop), Variant=lambda *_:None,
                                 VariantType=SimpleNamespace(new=lambda *_:None),Error=RuntimeError,
                                 timeout_add=lambda ms,cb,*args:schedule(ms,lambda:cb(*args)),
                                 source_remove=sources.pop, SOURCE_REMOVE=False,SOURCE_CONTINUE=True))
        with patch.dict(sys.modules,{'gi.repository':fake_gi}), patch.object(wake,'Host',return_value=self.host), \
             patch('socket.socket',side_effect=OSError('fixture')), \
             patch.object(wake.time,'clock_gettime',side_effect=[0,5,5,10,10,15]), \
             patch.object(wake.time,'monotonic',return_value=0), \
             patch.object(wake,'active_desktop_session',return_value=('5',False)), \
             patch.object(wake,'command',return_value='') as execute:
            wake.run_wake_switch(self.home, Mock())
        self.assertEqual([call.args[-1] for call in execute.call_args_list],['wake-game','wake-game'])

    def test_unified_resume_inference_uses_paired_connections_and_activity_inside_the_window(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        wake.switch_on_wake_path(self.home).parent.mkdir(parents=True)
        wake.switch_on_wake_path(self.home).touch()
        adapter_usb = self.host.usb(4,value='enabled')
        adapter = self.host.adapter(0,adapter_usb)
        pad = self.host.bluetooth(adapter,1,allowed=True)
        props = self.host.objects[pad][wake.DEVICE]
        mouse = self.host.bluetooth(adapter,2,allowed=True,appearance=0x03C2)
        key = wake.bluetooth_device_key(self.host.objects,adapter,props['Address'])
        other_usb = self.host.usb(5,value='enabled')
        counter = self.host.sysfs/'class/wakeup/wakeup0'
        other_counter = self.host.sysfs/'class/wakeup/wakeup1'
        self.host.link(counter/'device',adapter_usb)
        self.host.link(other_counter/'device',other_usb)
        power_button = self.host.sysfs/'devices/platform/PNP0C0C:00'
        power_button.mkdir(parents=True)
        power_counter = self.host.sysfs/'class/wakeup/wakeup2'
        self.host.link(power_counter/'device',power_button)
        self.host.put(power_counter/'name','PNP0C0C:00')
        other = 'usb-'+'2'*32
        frames, live = {}, {}
        os_open, os_read, os_close = wake.os.open, wake.os.read, wake.os.close
        node = Path('/dev/input/event23')
        alternate = Path('/dev/input/event24')
        bus = Mock()
        bus.call_with_unix_fd_list_sync.side_effect = OSError('fixture')
        callbacks, timers = {}, {}
        clock = [0]
        slept = [0]
        bus.signal_subscribe.side_effect = lambda *args: callbacks.update(sleep=args[-1])

        def emit(suspending):
            callbacks['sleep'](None,None,None,None,None,SimpleNamespace(unpack=lambda:(suspending,)))

        def schedule(_interval, callback, *args):
            timer = max(timers,default=0)+1
            timers[timer] = lambda: callback(*args)
            return timer

        def tick():
            for timer, callback in list(timers.items()):
                if not callback():
                    timers.pop(timer,None)

        def activity(timestamp):
            return wake.INPUT_EVENT.pack(timestamp,0,1,0x130,1)

        def fake_open(path,*_args):
            if path not in frames:
                raise FileNotFoundError(path)
            return 23 if path == node else 24

        def fake_read(fd,_size):
            return frames[node if fd == 23 else alternate].pop(0) if frames[node if fd == 23 else alternate] else b''

        def loop():
            for index, scenario in enumerate(('early','late input','competing inputs','disabled Game Mode',
                    'disabled wake','new peer','same evdev number','unchanged input','competing Bluetooth mouse',
                    'unrelated USB','unrelated IRQ','unrelated IRQ with button activity','no suspend',
                    'late reconnect','two reconnects','ACPI power button counter','disabled direct USB wake')):
                with self.subTest(scenario=scenario):
                    timers.clear()
                    frames.clear()
                    live.clear()
                    self.host.inputs.clear()
                    props['Connected'] = scenario in ('same evdev number','unchanged input')
                    props['WakeAllowed'] = scenario != 'disabled wake'
                    self.host.objects[mouse][wake.DEVICE]['Connected'] = False
                    execute.reset_mock()
                    clock[0] = 100*index + 10
                    if scenario == 'disabled direct USB wake':
                        self.host.input(other_usb,3,'USB gamepad')
                        usb_key = wake.device_key('usb',*self.host.ports[other_usb])
                    with wake.edit_wake_monitor(self.home) as state:
                        state.clear()
                        if scenario == 'disabled Game Mode':
                            state['excluded'] = [key]
                        if scenario == 'disabled direct USB wake':
                            state['excluded'] = [usb_key]
                    self.host.put(self.host.sysfs/'power/pm_wakeup_irq',
                                  '11' if scenario.startswith('unrelated IRQ') else '0')
                    self.host.put(counter/'event_count','4')
                    self.host.put(other_counter/'event_count','4')
                    self.host.put(power_counter/'event_count','4')
                    if props['Connected']:
                        original = self.host.input(adapter_usb,1,'Bluetooth gamepad','0005',props['Address'])
                        live[node] = wake.ResumeInput(key,'Controller','Bluetooth',original,True,peer=pad)
                    emit(True)
                    if scenario != 'no suspend':
                        slept[0] += 10
                    if scenario in ('unrelated USB','disabled direct USB wake'):
                        self.host.put(other_counter/'event_count','5')
                    if scenario == 'ACPI power button counter':
                        self.host.put(power_counter/'event_count','5')
                    emit(False)
                    clock[0] += 7 if scenario.startswith('late') else 2
                    if scenario in ('early','late input','competing inputs','unrelated IRQ with button activity'):
                        live[node] = wake.ResumeInput(key,'Controller','Bluetooth',node,False,peer=pad)
                        frames[node] = [activity(clock[0])]
                    elif scenario != 'unchanged input':
                        props['Connected'] = True
                        if scenario == 'same evdev number':
                            self.host.inputs.remove(original)
                        physical = self.host.input(adapter_usb,2,'Bluetooth gamepad','0005',props['Address'])
                        live[node] = wake.ResumeInput(key,'Controller','Bluetooth',physical,props['WakeAllowed'],peer=pad)
                        frames[node] = []
                    if scenario == 'competing Bluetooth mouse':
                        self.host.objects[mouse][wake.DEVICE]['Connected'] = True
                    if scenario in ('competing inputs','two reconnects'):
                        live[alternate] = wake.ResumeInput(other,'Receiver','USB',alternate,scenario == 'two reconnects')
                        frames[alternate] = [activity(clock[0])]
                    with patch.object(wake.os,'open',side_effect=lambda path,*a: fake_open(path,*a) if path in frames else os_open(path,*a)), \
                         patch.object(wake.os,'read',side_effect=lambda fd,count: fake_read(fd,count) if fd in (23,24) else os_read(fd,count)), \
                         patch.object(wake.os,'close',side_effect=lambda fd: None if fd in (23,24) else os_close(fd)):
                        tick()
                        clock[0] += 5
                        tick()
                    state = wake.wake_monitor_settings(self.home)
                    if scenario in ('early','new peer','same evdev number','competing Bluetooth mouse','unrelated USB',
                                    'unrelated IRQ','two reconnects','ACPI power button counter','disabled direct USB wake'):
                        switches = [call.args for call in execute.call_args_list if call.args[-1] == 'wake-game']
                        self.assertEqual(switches,[
                            (str(self.home/'.local/share/bazzite-companion-manager/bin/session-switch'),'wake-game')])
                        self.assertEqual(state['reconnections'][key]['gameMode'],'requested')
                    else:
                        execute.assert_not_called()
                        self.assertNotEqual(state.get('reconnections',{}).get(key,{}).get('gameMode'),'requested')

        fake_gi = SimpleNamespace(
            Gio=SimpleNamespace(bus_get_sync=lambda *_:bus,BusType=SimpleNamespace(SYSTEM=1),
                                DBusSignalFlags=SimpleNamespace(NONE=0),DBusCallFlags=SimpleNamespace(NONE=0)),
            GLib=SimpleNamespace(MainLoop=lambda:SimpleNamespace(run=loop),Variant=lambda *_:None,
                                 VariantType=SimpleNamespace(new=lambda *_:None),Error=RuntimeError,
                                 timeout_add=schedule,source_remove=lambda timer:timers.pop(timer,None),
                                 SOURCE_REMOVE=False,SOURCE_CONTINUE=True))
        with patch.dict(sys.modules,{'gi.repository':fake_gi}), patch.object(wake,'Host',return_value=self.host), \
             patch.object(self.host,'resume_devices',side_effect=lambda *_:dict(live)), \
             patch.object(wake.time,'time',side_effect=lambda:clock[0]), \
             patch('socket.socket',side_effect=OSError('fixture')), \
             patch.object(wake.time,'clock_gettime',side_effect=lambda _:clock[0]+slept[0]), \
             patch.object(wake.time,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(wake,'active_desktop_session',return_value=('5',True)), \
             patch.object(wake.shutil,'which',return_value='/usr/bin/steamosctl'), \
             patch.object(wake,'command',return_value='') as execute:
            wake.run_wake_switch(self.home,Mock())

    def test_steam_game_mode_requires_a_connected_gamescope_display(self):
        import socket

        proc = self.base/'proc'
        steam = proc/'123'
        steam.mkdir(parents=True)
        (steam/'cmdline').write_bytes(b'steam\0-gamepadui\0')
        (steam/'environ').write_bytes(b'GAMESCOPE_WAYLAND_DISPLAY=gamescope-0\0')
        with patch.object(wake,'command',return_value='123\n'), \
                patch.dict(os.environ,{'XDG_RUNTIME_DIR':str(self.base)}):
            self.assertFalse(wake.steam_game_mode_ready(proc))
            with socket.socket(socket.AF_UNIX) as compositor:
                compositor.bind(str(self.base/'gamescope-0'))
                self.assertTrue(wake.steam_game_mode_ready(proc))
                (steam/'cmdline').write_bytes(b'steam\0')
                self.assertFalse(wake.steam_game_mode_ready(proc))

    def test_wireless_receiver_reenumeration_is_recorded_separately_from_wake(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        marker = wake.switch_on_wake_path(self.home)
        marker.parent.mkdir(parents=True)
        marker.touch()
        hub = self.host.usb(2,value='enabled')
        self.host.put(hub/'bDeviceClass','09')
        receiver = self.host.usb('2.3',hub=hub,value=None)
        self.host.put(receiver/'idVendor','3537')
        self.host.put(receiver/'idProduct','2106')
        self.host.ports[receiver] = ('ID_PATH','pci-test-usb-0:2.3','3537','1040','')
        evidence = self.host.sysfs/'class/wakeup/wakeup0'
        self.host.link(evidence/'device',hub)
        self.host.put(evidence/'event_count','4')
        key = wake.device_key('usb',*self.host.ports[receiver])
        with wake.edit_wake_monitor(self.home) as state:
            state['test'] = {'id':key,'status':'pending'}
        callbacks, timers = [], {}
        clock = [0]
        slept = [0]
        bus = Mock()
        bus.call_with_unix_fd_list_sync.side_effect = OSError('fixture')
        bus.signal_subscribe.side_effect = lambda *args: callbacks.append(args[-1])

        def dispatch(sleeping):
            if not sleeping:
                slept[0] += 5
            callbacks[0](None,None,None,None,None,SimpleNamespace(unpack=lambda:(sleeping,)))

        def schedule(ms, callback, *args):
            timers[ms] = lambda: callback(*args)
            return ms

        def finish_waiting():
            self.assertTrue(timers[250]())
            clock[0] += wake.RESUME_WINDOW
            self.assertFalse(timers.pop(250)())

        def loop():
            dispatch(True)
            self.host.put(evidence/'event_count','5')
            dispatch(False)
            self.assertTrue(timers[250]())
            execute.assert_not_called()
            self.host.put(receiver/'idProduct','1040')
            # The USB identity arrives before udev has initialized the gamepad.
            self.assertTrue(timers[250]())
            control = self.host.input(receiver,1,'Wireless controller')
            self.assertFalse(timers.pop(250)())
            self.assertFalse(timers.pop(500)())
            row = self.row('USB')
            self.assertEqual(row['state'],'Via USB hub')
            self.assertTrue(row['canToggle'])
            self.assertFalse(row['wakeVerified'])
            self.assertTrue(row['canTest'])
            self.assertEqual(row['testStatus'],'inferred')
            self.assertEqual(row['lastReconnection']['gameMode'],'confirmed')

            self.host.inputs.remove(control)
            self.host.put(receiver/'idProduct','2106')
            self.host.put(evidence/'event_count','5')
            wake.set_game_mode_permission(self.home,key,row['usbReceiver'],False)
            previous_calls = len(execute.call_args_list)
            dispatch(True)
            self.host.put(evidence/'event_count','6')
            dispatch(False)
            self.host.put(receiver/'idProduct','1040')
            control = self.host.input(receiver,1,'Wireless controller')
            finish_waiting()
            selected = self.row('USB')
            self.assertEqual(selected['state'],'Via USB hub')
            self.assertFalse(selected['gameModeEnabled'])
            self.assertEqual(selected['lastReconnection']['gameMode'],'disabled')
            self.assertTrue(selected['hubWake']['enabled'])
            self.assertEqual(wake.read_text(hub/'power/wakeup'),'enabled')
            self.assertNotIn('wake-game',[call.args[-1] for call in execute.call_args_list[previous_calls:]])
            wake.set_game_mode_permission(self.home,key,row['usbReceiver'],True)

            self.host.inputs.remove(control)
            self.host.put(receiver/'idProduct','2106')
            with wake.edit_wake_monitor(self.home) as state:
                state['excluded'] = [key]
            dispatch(True)
            self.host.put(evidence/'event_count','7')
            dispatch(False)
            self.host.put(receiver/'idProduct','1040')
            self.host.inputs.add(control)
            finish_waiting()
            self.assertEqual(self.row('USB')['lastReconnection']['gameMode'],'disabled')
            self.assertFalse(timers)

            # The next attempt enters the session launcher, but its recovery
            # path switches back to Plasma before Gamescope starts Steam.
            wake.set_game_mode_permission(self.home,key,row['usbReceiver'],True)
            self.host.inputs.remove(control)
            self.host.put(receiver/'idProduct','2106')
            dispatch(True)
            self.host.put(evidence/'event_count','8')
            dispatch(False)
            self.host.put(receiver/'idProduct','1040')
            self.host.inputs.add(control)
            self.assertFalse(timers.pop(250)())
            self.assertTrue(timers[500]())
            self.assertEqual(self.row('USB')['lastReconnection']['gameMode'],'requested')
            self.assertFalse(timers.pop(500)())
            self.assertEqual(self.row('USB')['lastReconnection']['gameMode'],'returned')

            row = self.row('USB')
            self.assertTrue(row['gameModeEnabled'])
            wake.change_controller_hub_wake(self.home,row,'disable')
            self.host.inputs.remove(control)
            self.host.put(receiver/'idProduct','2106')
            dispatch(True)
            self.host.put(evidence/'event_count','9')
            dispatch(False)
            self.host.put(receiver/'idProduct','1040')
            self.host.inputs.add(control)
            finish_waiting()
            row = self.row('USB')
            self.assertEqual(row['lastReconnection']['gameMode'],'wake-disabled')
            self.assertEqual(row['state'],'Disabled for this controller')
            self.assertFalse(row['enabled'])
            self.assertFalse(row['canTest'])
            self.assertTrue(row['gameModeEnabled'])
            self.assertTrue(row['hubWake']['enabled'])
            self.assertFalse(timers)

            wake.change_controller_hub_wake(self.home,row,'enable')
            self.host.inputs.remove(control)
            self.host.put(receiver/'idProduct','2106')
            dispatch(True)
            dispatch(False)
            self.host.put(receiver/'idProduct','1040')
            self.host.inputs.add(control)
            (control/'event25').mkdir()
            self.assertFalse(timers.pop(250)())
            self.assertEqual(self.row('USB')['lastReconnection']['gameMode'],'requested')

        fake_gi = SimpleNamespace(
            Gio=SimpleNamespace(bus_get_sync=lambda *_:bus, BusType=SimpleNamespace(SYSTEM=1),
                                DBusSignalFlags=SimpleNamespace(NONE=0), DBusCallFlags=SimpleNamespace(NONE=0)),
            GLib=SimpleNamespace(MainLoop=lambda:SimpleNamespace(run=loop),Variant=lambda *_:None,
                                 VariantType=SimpleNamespace(new=lambda *_:None),Error=RuntimeError,
                                 timeout_add=schedule,source_remove=timers.pop,SOURCE_REMOVE=False,SOURCE_CONTINUE=True))
        with patch.dict(sys.modules,{'gi.repository':fake_gi}), patch.object(wake,'Host',return_value=self.host), \
             patch('socket.socket',side_effect=OSError('fixture')), \
             patch.object(wake.time,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(wake.time,'clock_gettime',side_effect=lambda _:clock[0]+slept[0]), \
             patch.object(wake,'active_desktop_session',return_value=('5',False)), \
             patch.object(wake,'steam_game_mode_ready',side_effect=[True,False]), \
             patch.object(wake,'command',side_effect=['','Plasma: 0 | Game Mode: 1',
                                                     '','Plasma: 0 | Game Mode: 1',
                                                     'Plasma: 1 | Game Mode: 0','']) as execute:
            wake.run_wake_switch(self.home,Mock())
        self.assertEqual([call.args[-1] for call in execute.call_args_list],
                         ['wake-game','status','wake-game','status','status','wake-game'])

    def test_shared_hub_wake_requires_a_verified_physical_port(self):
        hub = self.host.usb(2,name='Front-panel hub')
        self.host.put(hub/'bDeviceClass','09')
        receiver = self.host.usb('2.3',hub=hub,value=None)
        self.host.input(receiver,1,'Xbox-compatible controller')
        row = self.row('USB')
        hub_wake = row['hubWake']
        self.assertEqual((hub_wake['name'],hub_wake['location']),('Front-panel hub','1-2'))
        self.assertTrue(hub_wake['shared'])
        self.assertFalse(self.adapter_rows())
        with self.assertRaisesRegex(ValueError,'Confirm'):
            wake.change_controller_hub_wake(self.home,row,'enable')
        wake.change_usb(self.host,self.uid,hub_wake['id'],'enable',controller=row['id'],confirmed=True)
        self.assertEqual(wake.read_text(hub/'power/wakeup'),'enabled')
        self.assertEqual(self.row('USB')['state'],'Via USB hub')
        with self.assertRaisesRegex(ValueError,'shared'):
            wake.change_usb(self.host,self.uid,hub_wake['id'],'disable',controller=row['id'])
        snapshot = wake.usb_hub_ports(self.host,(hub,))
        self.assertIsNone(wake.reconnected_usb_gamepad(self.host,hub,snapshot))
        self.host.put(receiver/'idProduct','5679')
        extra = self.host.usb('2.4',hub=hub)
        self.assertIsNone(wake.reconnected_usb_gamepad(self.host,hub,snapshot))
        (self.host.sysfs/'bus/usb/devices'/extra.name).unlink()
        self.host.put(receiver/'idVendor','4444')
        self.assertIsNone(wake.reconnected_usb_gamepad(self.host,hub,snapshot))
        wake.change_usb(self.host,self.uid,hub_wake['id'],'restore')
        self.assertEqual(wake.read_text(hub/'power/wakeup'),'disabled')

    def test_usb_identity_follows_a_receiver_between_hub_and_direct_ports(self):
        hub = self.host.usb(2,value='enabled')
        self.host.put(hub/'bDeviceClass','09')

        def attach(port,parent=None):
            device = self.host.usb(port,hub=parent,value=None,name='Wireless controller receiver')
            self.host.put(device/'serial','PadEF0571')
            return device,self.host.input(device,1,'Wireless gamepad')

        first, control = attach('2.3',hub)
        row = self.row(wake.RECEIVER)
        key = row['id']
        with wake.edit_wake_monitor(self.home) as state:
            state['aliases'] = {key:'Preferred receiver'}
            state['classifications'] = {key:{'classification':wake.CONTROLLER,'device':{
                'name':row['originalName'],'connection':row['connection'],'usbModel':row['usbModel']}}}
            state['wakeDesired'] = {key:True}
        self.host.inputs.remove(control)
        (self.host.sysfs/'bus/usb/devices'/first.name).unlink()
        self.assertEqual(self.row(wake.RECEIVER)['state'],'Disconnected')
        direct, control = attach(4)
        root = direct.parent
        self.host.put(root/'bDeviceClass','09')
        self.host.put(root/'idVendor','1d6b')
        self.host.put(root/'idProduct','0002')
        self.host.put(root/'power/wakeup','enabled')
        self.host.ports[root] = ('ID_PATH','pci-test-usb-0','1d6b','0002','')
        link = self.host.sysfs/'bus/usb/devices'/root.name
        self.host.link(link,root)
        rows = self.rows()
        self.assertEqual([item['id'] for item in rows],[key])
        self.assertEqual(rows[0]['name'],'Preferred receiver')
        self.assertEqual(rows[0]['state'],'Via USB root hub')
        self.assertTrue(rows[0]['manualClassification'])
        self.assertTrue(rows[0]['wakeDesired'])
        self.assertEqual(rows[0]['hubWake']['hardwareId'],wake.device_key('usb',*self.host.ports[direct]))
        self.host.inputs.remove(control)
        (self.host.sysfs/'bus/usb/devices'/direct.name).unlink()
        second, _ = attach('2.4',hub)
        self.assertEqual(self.row(wake.RECEIVER)['id'],key)
        self.assertEqual(self.row(wake.RECEIVER)['hubWake']['hardwareId'],wake.device_key('usb',*self.host.ports[second]))

    def test_identical_serialless_receivers_are_kept_separate(self):
        def attach(port):
            device = self.host.usb(port,value=None,name='Fixture wireless receiver')
            self.host.put(device/'manufacturer','Fixture Devices')
            self.host.put(device/'bcdDevice','0101')
            return device,self.host.input(device,port,'Wireless controller')

        first, pad = attach(3)
        first_id = self.row(wake.RECEIVER)['id']
        with wake.edit_wake_monitor(self.home) as state:
            state['aliases'] = {first_id:'Saved receiver'}
        self.host.inputs.remove(pad)
        (self.host.sysfs/'bus/usb/devices'/first.name).unlink()
        attach(4)
        moved = self.row(wake.RECEIVER)
        self.assertEqual(moved['id'],first_id)
        self.assertEqual(moved['name'],'Saved receiver')
        attach(5)
        rows = [item for item in self.rows() if item['present']]
        self.assertEqual(len({item['id'] for item in rows}),2)
        self.assertTrue(all('share these identifiers' in item['diagnostic'] for item in rows))
        self.assertNotIn('Saved receiver',[item['name'] for item in rows])

    def test_retry_remove_and_reenumerate_unverified_usb_controller(self):
        path, key = self.usb_pad(value=None)
        with self.assertRaisesRegex(ValueError,'desired wake setting is saved'):
            wake.change_device(self.home,key,'retry',host=self.host)
        self.assertTrue(self.row('USB')['wakeDesired'])
        self.assertEqual(self.row('USB')['state'],'Unsupported')
        wake.change_device(self.home,key,'remove',confirmed=True,host=self.host)
        self.assertFalse(self.rows())
        self.host.put(path/'devnum','12')
        self.assertIsNone(self.row('USB')['wakeDesired'])
        wake.change_device(self.home,key,'remove',confirmed=True,host=self.host)
        self.assertTrue(wake.inventory(self.host,self.home,rescan=True)['devices'])

    def test_usb_hid_wake_control_and_authorized_reapply(self):
        device, key = self.usb_pad(value=None)
        interface = device/(device.name+':1.0')
        hid = interface/'0003:1234:5678.0001'
        self.host.put(hid/'power/wakeup','disabled')
        self.assertEqual(self.row('USB')['state'],'Disabled')
        wake.change_device(self.home,key,'retry',host=self.host,
                           apply_usb=lambda hardware,action:wake.change_usb(self.host,self.uid,hardware,action))
        self.assertEqual(wake.read_text(hid/'power/wakeup'),'enabled')
        self.assertFalse(list(self.host.rules.iterdir()))
        self.host.put(hid/'power/wakeup','disabled')
        from unittest.mock import Mock
        apply = Mock(side_effect=lambda hardware:bool(wake.change_usb(self.host,self.uid,hardware,'enable')))
        attempted = set()
        wake.reconcile_usb_wake(self.host,self.home,Mock(),attempted,apply_usb=apply)
        wake.reconcile_usb_wake(self.host,self.home,Mock(),attempted,apply_usb=apply)
        apply.assert_called_once_with(key)
        wake.change_usb(self.host,self.uid,key,'restore')
        self.assertEqual(wake.read_text(hid/'power/wakeup'),'disabled')

    def test_shared_pci_wake_reference_is_kept_until_both_devices_release_it(self):
        self.host.pci = self.host.sysfs/'devices/0000:01:00.0'
        self.host.link(self.host.pci/'subsystem',self.host.sysfs/'bus/pci')
        self.host.link(self.host.sysfs/'bus/pci/devices/0000:01:00.0',self.host.pci)
        for field,value in {'class':'0x0c0330','vendor':'0x1234','device':'0x5678',
                            'subsystem_vendor':'0x1234','subsystem_device':'0x5678'}.items():
            self.host.put(self.host.pci/field,value)
        power = self.host.pci/'power/wakeup'
        self.host.put(power,'disabled')
        first = self.host.usb(4)
        second = self.host.usb(5)
        self.host.input(first,1,'First USB pad')
        self.host.input(second,2,'Second USB pad')
        keys = [wake.device_key('usb',*self.host.ports[item]) for item in (first,second)]
        with self.assertRaisesRegex(ValueError,'upstream'):
            wake.change_usb(self.host,self.uid,keys[0],'enable')
        wake.change_usb(self.host,self.uid,keys[0],'enable',confirmed=True)
        wake.change_usb(self.host,self.uid,keys[1],'enable')
        wake.change_usb(self.host,self.uid,keys[0],'restore')
        self.assertEqual(wake.read_text(power),'enabled')
        wake.change_usb(self.host,self.uid,keys[1],'restore')
        self.assertEqual(wake.read_text(power),'disabled')

    def test_physical_usb_reconnection_qualifies_without_hardware_wake(self):
        path, key = self.usb_pad(value=None)
        control = next(iter(self.host.inputs))
        (control/'event7').mkdir()
        self.assertEqual(self.row('USB')['state'],'Unsupported')
        found = self.host.resume_devices({},{}).get(Path('/dev/input/event7'))
        self.assertTrue(found.wake_allowed)
        self.assertEqual(found.key,key)
        with wake.edit_wake_monitor(self.home) as state:
            state['wakeDesired'] = {key:False}
        self.assertFalse(wake.allows_controller_wake(wake.wake_monitor_settings(self.home),key,found.receiver))
        settings = {'classifications':{key:{'classification':wake.GENERIC}}}
        self.assertFalse(self.host.resume_devices({},settings))

    def test_portable_rule_removal_restores_wake_after_a_port_change(self):
        source, _ = self.usb_pad()
        self.host.put(source/'serial','Portable5846')
        self.host.ports[source] = (*self.host.ports[source][:4],'Portable5846')
        hardware = wake.device_key('usb',*self.host.ports[source])
        key = self.row('USB')['id']
        wake.change_usb(self.host,self.uid,hardware,'enable')
        rule = next(self.host.rules.iterdir()).read_text()
        self.assertIn('ATTR{serial}=="Portable5846"',rule)
        self.assertNotIn('ID_PATH',rule)
        self.host.inputs.clear()
        (self.host.sysfs/'bus/usb/devices'/source.name).unlink()
        moved = self.host.usb(4,value='enabled')
        self.host.put(moved/'serial','Portable5846')
        self.host.ports[moved] = (*self.host.ports[moved][:4],'Portable5846')
        self.host.input(moved,8,'USB gamepad')
        self.assertEqual(self.row('USB')['id'],key)
        wake.change_device(self.home,key,'remove',host=self.host,confirmed=True,
                           apply_usb=lambda hardware,action:wake.change_usb(self.host,self.uid,hardware,action))
        self.assertEqual(wake.read_text(moved/'power/wakeup'),'disabled')
        self.assertFalse(list(self.host.rules.iterdir()))

    def test_hub_receiver_keeps_one_configurable_row_in_standby(self):
        hub = self.host.usb(2,value='enabled')
        self.host.put(hub/'bDeviceClass','09')
        receiver = self.host.usb('2.3',hub=hub,value=None)
        self.host.put(receiver/'bDeviceClass','00')
        control = self.host.input(receiver,1,'Wireless controller')
        row = self.row('USB')
        wake.change_controller_hub_wake(self.home,row,'disable')
        wake.set_game_mode_permission(self.home,row['id'],row['usbReceiver'],False,hub_receiver=row)
        self.host.inputs.remove(control)
        prop, port, vendor, _, serial = self.host.ports[receiver]
        standby = (prop,port,vendor,'4321',serial)
        self.host.ports[receiver] = standby
        self.host.put(receiver/'idProduct','4321')
        with patch.dict(wake.OBSERVED,clear=True):
            rows = self.rows()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['id'],row['id'])
        self.assertEqual(rows[0]['name'],'Wireless controller')
        self.assertFalse(rows[0]['enabled'])
        self.assertFalse(rows[0]['gameModeEnabled'])
        self.assertEqual(rows[0]['hubWake']['hardwareId'],wake.device_key('usb',*standby))
        wake.change_controller_hub_wake(self.home,rows[0],'enable')
        self.assertTrue(self.row('USB')['enabled'])
        self.assertFalse(self.row('USB')['gameModeEnabled'])
        self.assertEqual(wake.read_text(hub/'power/wakeup'),'enabled')

    def test_dedicated_hub_switch_controls_the_single_receiver_and_restores_hardware(self):
        hub = self.host.usb(2,value='enabled')
        self.host.put(hub/'bDeviceClass','09')
        self.host.put(hub/'maxchild','1')
        receiver = self.host.usb('2.1',hub=hub,value=None)
        self.host.input(receiver,1,'Wireless controller')
        row = self.row('USB')
        self.assertFalse(row['hubWake']['shared'])
        self.assertFalse(self.adapter_rows())

        def privileged(argv):
            index = argv.index('--usb')
            hub_id, action = argv[index+1:index+3]
            receiver_id = argv[argv.index('--controller')+1]
            wake.change_usb(self.host,self.uid,hub_id,action,controller=receiver_id)
            return subprocess.CompletedProcess(argv,0)

        with patch.object(wake.subprocess,'run',side_effect=privileged) as runner:
            with self.assertRaises(wake.PermissionNeeded):
                wake.change_controller_hub_wake(self.home,row,'disable')
            runner.assert_not_called()
            wake.change_controller_hub_wake(self.home,row,'disable',interactive=True)
        self.assertEqual(wake.read_text(hub/'power/wakeup'),'disabled')
        row = self.row('USB')
        self.assertTrue(row['gameModeEnabled'])
        self.assertFalse(row['enabled'])
        self.assertTrue(row['canRestore'])
        self.assertFalse(wake.receiver_wake_enabled(wake.wake_monitor_settings(self.home),row['usbReceiver']))
        with patch.object(wake.subprocess,'run',side_effect=privileged):
            wake.change_controller_hub_wake(self.home,row,'restore',interactive=True)
        self.assertEqual(wake.read_text(hub/'power/wakeup'),'enabled')
        self.assertTrue(self.row('USB')['enabled'])

    def test_kernel_without_a_recorded_wake_irq_is_an_unknown_source(self):
        import errno
        with patch.object(Path,'read_text',side_effect=OSError(errno.ENODATA,'No data available')):
            self.assertIsNone(wake.read_text(self.host.sysfs/'power/pm_wakeup_irq'))

    def test_locked_session_is_identified_without_requesting_unlock(self):
        with patch.object(wake,'command', side_effect=[
            'Plasma: 1 | Game Mode: 0','5','Active=yes\nRemote=no\nType=wayland\nLockedHint=yes'
        ]) as run:
            self.assertEqual(wake.active_desktop_session(Path('/fixture/session-switch')),('5',True))
        self.assertEqual(run.call_args.args[0],'loginctl')

    def test_bluez_detects_powered_off_pads_separately_by_adapter(self):
        p1 = self.host.usb(1, value='enabled')
        p2 = self.host.usb(2, value='enabled')
        a1 = self.host.adapter(0, p1)
        a2 = self.host.adapter(1, p2)
        self.host.bluetooth(a1, 1)
        classic = self.host.bluetooth(a2, 1, appearance=0, allowed=True)
        self.host.objects[classic][wake.DEVICE]['Class'] = 0x0508
        self.host.bluetooth(a2, 2, appearance=0x03C1)
        self.assertEqual(sum(row['classification'] == wake.GENERIC for row in self.rows()),1)
        devices = [row for row in self.rows() if row['classification'] == wake.CONTROLLER]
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
        self.assertEqual(row['state'], 'Disconnected')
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
        self.assertEqual(self.row('USB')['state'], 'Disconnected')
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
        self.assertEqual(self.row('Bluetooth')['state'], 'Disconnected')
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
            with patch.object(manager,'wake_reader_available',return_value=True), \
                    patch.object(manager,'wake_switch_available',return_value=True), \
                    patch.object(manager,'installed_backend_at_least',return_value=True), \
                    patch.object(manager,'_fresh_status',return_value='active'), \
                    patch.object(manager,'script_check',return_value={'code':0}) as service:
                original = self.row('Bluetooth')['name']
                manager.wake_device_action(key,'rename',name='  Living Room DS4  ')
                self.assertEqual(self.row('Bluetooth')['name'],'Living Room DS4')
                self.assertEqual(self.row('Bluetooth')['originalName'],original)
                self.assertEqual(self.host.objects[path][wake.DEVICE]['Alias'],original)
                with self.assertRaisesRegex(ValueError,'printable'):
                    manager.wake_device_action(key,'rename',name='unsafe\nname')
                manager.wake_device_action(key,'rename',name='')
                self.assertEqual(self.row('Bluetooth')['name'],original)
                manager.wake_device_action(key,'classify',name=wake.GENERIC)
                self.assertEqual(self.row('Bluetooth')['classification'],wake.GENERIC)
                self.assertFalse(wake.bluetooth_wake_peers(
                    self.host,self.host.objects,self.host.inputs,wake.wake_monitor_settings(self.home)))
                self.host.objects[path][wake.DEVICE]['Connected'] = False
                self.assertTrue(self.row('Bluetooth')['manualClassification'])
                manager.wake_device_action(key,'classify',name='Automatic')
                self.assertEqual(self.row('Bluetooth')['classification'],wake.CONTROLLER)
                manager.wake_device_action(key,'session',False)
                self.assertFalse(self.row('Bluetooth')['gameModeEnabled'])
                manager.wake_device_action(key,'test')
                self.assertEqual(self.row('Bluetooth')['testStatus'],'pending')
                self.assertFalse(wake.switch_on_wake_path(self.home).is_file())
                service.assert_called_once_with(
                    ['systemctl','--user','restart','bcm-controller-gamepads.service'],8)
            self.host.deny_bluetooth = True
            with patch.object(manager, 'wake_terminal', return_value={'jobToken': 'stub'}) as launch:
                self.assertEqual(manager.wake_change(key, 'disable'), {'jobToken': 'stub'})
            self.assertEqual(launch.call_args.args[0][-3:], ['--desktop-device', key, 'disable'])
            second = self.host.usb(2)
            self.host.adapter(1, second)
            adapter = next(row for row in self.adapter_rows() if row['canEnable'])
            with patch.object(manager, 'wake_terminal', return_value={'jobToken': 'stub'}) as launch:
                with self.assertRaisesRegex(ValueError, 'Confirm'):
                    manager.wake_change(adapter['id'], 'enable')
                launch.assert_not_called()
                self.assertEqual(manager.wake_change(adapter['id'], 'enable', True), {'jobToken': 'stub'})
                self.assertEqual(launch.call_args.args[0][-3:], ['--desktop-usb', adapter['id'], 'enable'])
            hub = self.host.usb(4,value='enabled')
            self.host.put(hub/'bDeviceClass','09')
            receiver = self.host.usb('4.3',hub=hub,value=None)
            self.host.input(receiver,1,'Wireless controller')
            row = self.row('USB')
            with patch.object(manager,'wake_terminal') as launch:
                result = manager.wake_change(row['id'],'disable')
                self.assertIn('Hardware wake remains enabled',result['message'])
                launch.assert_not_called()
            self.assertFalse(self.row('USB')['enabled'])
            self.assertEqual(wake.read_text(hub/'power/wakeup'),'enabled')

    def test_full_uninstall_keeps_only_pending_wake_record_when_restore_fails(self):
        state = wake.state_file(self.home)
        state.parent.mkdir(parents=True,exist_ok=True)
        state.write_text('{}')
        settings = state.with_name('settings.json')
        settings.touch()
        with (patch.object(reset_tool,'admin_removals',return_value=[]),
              patch.object(reset_tool,'execute',return_value=True),
              patch.object(reset_tool.decky_installer,'plugin_removals',return_value=[]),
              patch.object(reset_tool,'remaining_managed_units',return_value=[]),
              patch.object(wake,'cleanup',side_effect=ValueError('Reconnect Bluetooth adapter'))):
            self.assertEqual(reset_tool.apply('complete', self.home, 'example'), 1)
        self.assertTrue(state.exists())
        self.assertFalse(settings.exists())

    def test_selective_uninstall_stops_before_removal_if_wake_restore_fails(self):
        plan = dict(selected=['controllers'], admin_paths=[], system_services=[], sudoers_paths=[])
        with patch.object(selective_uninstall, 'removal_plan', return_value=plan),                 patch.object(selective_uninstall, 'remove_owned') as remove_file,                 patch.object(selective_uninstall.os, 'geteuid', return_value=1000),                 patch.object(wake, 'cleanup', side_effect=ValueError('Reconnect Bluetooth adapter')):
            with self.assertRaisesRegex(ValueError, 'cleanup failed'):
                selective_uninstall.remove(plan)
            remove_file.assert_not_called()


if __name__ == '__main__':
    unittest.main()
