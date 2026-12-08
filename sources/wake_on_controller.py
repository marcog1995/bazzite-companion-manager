"""Discover Linux controller wake controls and apply reversible desktop settings."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

BLUEZ = 'org.bluez'
DEVICE = BLUEZ + '.Device1'
ADAPTER = BLUEZ + '.Adapter1'
KEY = re.compile(r'(bt|usb|adapter|hub)-[a-f0-9]{32}')
ADDRESS = re.compile(r'(?:[\da-f]{2}:){5}[\da-f]{2}', re.I)
RULE_PREFIX = '90-bazzite-shortcuts-manager-wake-'
USB_STATE = Path('/var/lib/bazzite-shortcuts-manager-wake')
UDEV_RULES = Path('/etc/udev/rules.d')
USB_ID = re.compile(r'[0-9a-f]{4}')
PORT = re.compile(r'[A-Za-z0-9_.:+-]{1,240}')
SERIAL = re.compile(r'[A-Za-z0-9_.:+-]{1,128}')
RECEIVER = 'Wireless receiver'
WAKE_VALUES = {'enabled': True, 'disabled': False}
RECONNECT_WINDOW = 4
OBSERVED = {}
OBSERVED_LOCK = threading.Lock()


def switch_on_wake_path(home):
    return home/'.config/bazzite-shortcuts-manager/controller-wake-game-mode'


def controller_wake_irq(host, eligible=None):
    """Map only a directly assigned, unshared kernel IRQ to a controller."""
    if eligible is None:
        eligible = eligible_usb_wake(host, host.gamepad_inputs())
    irqs = {}
    for path in eligible:
        irq = read_text(path/'irq')
        if irq and irq.isdecimal() and int(irq) > 0:
            irqs.setdefault(irq, []).append(path)
    return {irq:paths[0] for irq, paths in irqs.items() if len(paths) == 1}


def switch_diagnostic(home):
    return home/'.config/bazzite-shortcuts-manager/controller-wake-result'


def wake_monitor_path(home):
    return switch_diagnostic(home).with_name('controller-wake-devices.json')


def wake_monitor_settings(home):
    return load_json(wake_monitor_path(home), {})


@contextmanager
def edit_wake_monitor(home):
    path = wake_monitor_path(home)
    with locked_directory(path.parent):
        state = wake_monitor_settings(home)
        yield state
        save_text(path, json.dumps(state), 0o600)


def pending_wake_test(state):
    test = state.get('test')
    return test if test and test['status'] == 'pending' else None


def bluetooth_gamepad_nodes(inputs, objects):
    """Match paired physical gamepads to their currently enumerated HID inputs."""
    nodes = {}
    for node in inputs:
        if read_text(node/'id/bustype') == '0005':
            address = (read_text(node/'uniq') or '').lower()
            nodes.setdefault(address,set()).add(node)
    devices = {}
    for interfaces in objects.values():
        props = interfaces.get(DEVICE,{})
        address = props.get('Address','')
        if not (props.get('Paired') or props.get('Bonded')):
            continue
        key = bluetooth_device_key(objects,props.get('Adapter',''),address)
        if key:
            devices[key] = (nodes.get(address.lower(),set()) if props.get('Connected') else set(),
                            props.get('WakeAllowed') is True)
    return devices


def reconnected_gamepads(before, after):
    return {key for key, (nodes, _) in after.items() if key in before and nodes - before[key][0]}



def wake_count(device):
    value = read_text(device/'power/wakeup_count')
    return int(value) if value and value.isdecimal() else None


def transport_irqs(host, device):
    # USB peripherals normally share their parent PCI host's interrupt.
    for path in (device, *device.parents):
        if not path.is_relative_to(host.sysfs/'devices'):
            break
        if path != device and (path/'subsystem').resolve().name != 'pci':
            continue
        irq = read_text(path/'irq')
        irqs = {entry.name for entry in (path/'msi_irqs').glob('[0-9]*') if entry.name.isdecimal()}
        if irq and irq.isdecimal() and int(irq):
            irqs.add(irq)
        if irqs:
            return irqs
    return set()


def eligible_usb_wake(host, inputs):
    paths = {}
    for target in host.usb_targets(inputs, {}).values():
        path = target.path
        if target.value is not True or path is None:
            continue
        # A combined receiver can wake from a keyboard or mouse; its counter
        # cannot distinguish those inputs from a gamepad.
        if any(read_text(node/'bInterfaceSubClass') == '01' and
               read_text(node/'bInterfaceProtocol') in ('01','02') for node in path.glob('*:*')):
            continue
        paths[path] = target
    return paths


def usb_wake_evidence(host, eligible=None):
    if eligible is None:
        eligible = eligible_usb_wake(host, host.gamepad_inputs())
    counts = {device: count for device in host.usb_nodes() if (count := wake_count(device)) is not None}
    return {path: transport_irqs(host,path) for path in eligible if path in counts}, counts


def usb_descriptor(path):
    vendor, product = read_text(path/'idVendor'), read_text(path/'idProduct')
    return (vendor, product, read_text(path/'serial')) if vendor and product else None


def wake_event_counters(host, *, hubs=False):
    """Read the per-device USB counters used by Linux's wakeup class."""
    result = {}
    for entry in (host.sysfs/'class/wakeup').glob('wakeup*'):
        try:
            path = host.resolved_device(entry/'device')
            if path is None or properties(read_text(path/'uevent') or '').get('DEVTYPE') != 'usb_device':
                continue
            if (read_text(path/'bDeviceClass') == '09') != hubs:
                continue
            if hubs and read_text(path/'power/wakeup') != 'enabled':
                continue
            value = read_text(entry/'event_count')
            identity = usb_descriptor(path)
            if value and value.isdecimal() and identity:
                result[path] = (identity, int(value))
        except (OSError,ValueError):
            continue
    return result


def wake_event_changes(before, after):
    changed = set()
    for path, (identity, count) in after.items():
        if path not in before:
            if count > 0:
                return None
            continue
        previous_identity, previous_count = before[path]
        if identity != previous_identity or count < previous_count:
            return None
        if count > previous_count:
            changed.add(path)
    return changed


def event_wake_device(before, after):
    changed = wake_event_changes(before, after)
    return next(iter(changed)) if changed and len(changed) == 1 else None


def usb_hub_ports(host, hubs):
    return {path: identity for path in host.usb_nodes() if path.parent in hubs
            if (identity := usb_descriptor(path)) is not None}


def reconnected_usb_gamepad(host, hub, ports):
    previous = {path: identity for path, identity in ports.items() if path.parent == hub}
    current = usb_hub_ports(host, (hub,))
    changed = {path for path in previous.keys() | current.keys() if previous.get(path) != current.get(path)}
    if len(changed) != 1:
        return None
    path = changed.pop()
    before, after = previous.get(path), current.get(path)
    # Some 2.4 GHz receivers enumerate with a different product ID when
    # the controller powers on. A USB reset with the same ID is insufficient.
    if not before or not after or before[0] != after[0] or before[2] != after[2]:
        return None
    return path if path in host.usb_gamepads(host.gamepad_inputs()) else None


def bluetooth_device_key(objects, adapter, remote):
    address = objects.get(adapter, {}).get(ADAPTER, {}).get('Address', '')
    if ADDRESS.fullmatch(address) and ADDRESS.fullmatch(remote):
        return device_key('bt', address.lower(), remote.lower())
    return None


def bluetooth_connections(host, inputs, objects):
    addresses = bluetooth_addresses(inputs)
    transports = {}
    result = {}
    for key, interfaces in objects.items():
        props = interfaces.get(DEVICE, {})
        adapter = props.get('Adapter', '')
        if not re.fullmatch(r'/org/bluez/hci[0-9]+', adapter) or not (props.get('Paired') or props.get('Bonded')):
            continue
        if adapter not in transports:
            transports[adapter] = host.adapter_transport(adapter)[0]
        if transports[adapter] is not None:
            result[key] = (transports[adapter], props.get('Connected') is True,
                           props.get('WakeAllowed') is True, is_bluetooth_gamepad(props, addresses))
    return result


def bluetooth_wake_candidates(previous, transport):
    peers = {path: values for path, values in previous.items() if values[0] == transport}
    # A peer already connected before suspend cannot be identified by its
    # later connection. Disconnected peers are compared after resume.
    if any(connected and allowed for _, connected, allowed, _ in peers.values()):
        return set()
    # BlueZ class information can be unavailable until the gamepad reconnects
    # and Linux creates its input device.
    return {path for path, (_, connected, allowed, _) in peers.items() if not connected and allowed}


def identified_usb_wake(before, after, irq):
    candidates, counts = before
    still_present, current = after
    changed = {path for path, count in current.items() if path not in counts or count > counts[path]}
    if len(changed) != 1:
        return False
    device = changed.pop()
    return device in counts and irq in candidates.get(device,()) and irq in still_present.get(device,())


def management_event(packet):
    if len(packet) < 6:
        return None
    event, index, length = struct.unpack_from('<HHH',packet)
    if len(packet) != 6+length:
        return None
    if event == 0x002d and length == 1 and packet[6] in (1,2):
        return 'suspend',index,None
    if event == 0x002e and length == 8 and packet[6] == 2 and packet[13] in (0,1,2):
        address = ':'.join(f'{value:02x}' for value in packet[7:13][::-1])
        return 'resume',index,address
    return None


def bluetooth_wake_peers(host, objects, inputs):
    addresses = bluetooth_addresses(inputs)
    peers = {}
    for interfaces in objects.values():
        props = interfaces.get(DEVICE,{})
        adapter = props.get('Adapter','')
        match = re.fullmatch(r'/org/bluez/hci([0-9]+)',adapter)
        address = props.get('Address','')
        if (not match or not ADDRESS.fullmatch(address) or props.get('WakeAllowed') is not True or
                not (props.get('Paired') or props.get('Bonded')) or not is_bluetooth_gamepad(props,addresses)):
            continue
        transport, _ = host.adapter_transport(adapter)
        if transport is not None:
            peers[int(match[1]),address.lower()] = transport_irqs(host,transport)
    return peers


def management_events(sock):
    events = []
    if sock is not None:
        for _ in range(512):
            try:
                packet = sock.recv(4096)
            except BlockingIOError:
                break
            if (event := management_event(packet)) is not None:
                events.append(event)
    return events


def identified_bluetooth_wake(peers, events, irq):
    suspended = set()
    resumed = set()
    for kind, index, address in events:
        if kind == 'suspend':
            suspended.add(index)
        elif index in suspended:
            resumed.add((index, address))
            suspended.remove(index)
        else:
            return False
    if len(resumed) != 1:
        return False
    peer = resumed.pop()
    return peer in peers and (irq is None or irq in peers[peer])


def wake_source(host, irq, direct, usb, peers, events):
    # A peer report takes precedence over a shared USB transport interrupt.
    # An unidentified peer still rules out an independent USB classification.
    if identified_bluetooth_wake(peers, events, irq):
        index, address = next((index, address) for kind, index, address in events if kind == 'resume')
        return f'Bluetooth gamepad on hci{index} (kernel Bluetooth Management)', (index, address)
    if any(kind == 'resume' for kind, _, _ in events) or not irq:
        return None
    actions = (read_text(host.sysfs/'kernel/irq'/irq/'actions') or '').split(',')
    if len(actions) != 1 or not actions[0]:
        return None
    if irq in direct and controller_wake_irq(host).get(irq) == direct[irq]:
        return f'USB controller {direct[irq].name} (dedicated IRQ {irq})', direct[irq]
    after = usb_wake_evidence(host)
    if identified_usb_wake(usb, after, irq):
        device = next(path for path, count in after[1].items() if count > usb[1].get(path, count))
        return f'USB controller {device.name} (device wake counter and IRQ {irq})', device
    return None


def active_desktop_session(switch=None):
    if switch is not None and command(str(switch),'status').strip() != 'Plasma: 1 | Game Mode: 0':
        return None
    session = command('loginctl','show-user',str(os.getuid()),'-p','Display','--value').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]+',session):
        return None
    info = properties(command('loginctl','show-session',session,'-p','Active','-p','Remote',
                              '-p','LockedHint','-p','Type'))
    if info.get('Active') != 'yes' or info.get('Remote') != 'no' or info.get('Type') not in ('wayland','x11'):
        return None
    locked = info.get('LockedHint')
    return (session,locked == 'yes') if locked in ('yes','no') else None


def run_wake_switch(home, log):
    """Watch logind from the existing controller reader."""
    import socket
    from gi.repository import Gio, GLib

    switch = home/'.local/share/bazzite-shortcuts-manager/bin/session-switch'
    host = Host()
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
    before_sleep = None
    bluetooth = None
    try:
        # Management events are passive. Hardened kernels may restrict the
        # resume notification to privileged peers; do not grant capabilities.
        bluetooth = socket.socket(socket.AF_BLUETOOTH,socket.SOCK_RAW,socket.BTPROTO_HCI)
        bluetooth.bind((0xffff,3))
        bluetooth.setblocking(False)
    except (OSError,ValueError,TypeError):
        if bluetooth is not None:
            bluetooth.close()
        bluetooth = None

    def record(message):
        log.info('Controller wake: %s',message)
        try:
            private = switch_diagnostic(home)
            with tempfile.NamedTemporaryFile(dir=private.parent,delete=False) as file:
                file.write((message+'\n').encode())
            Path(file.name).replace(private)
        except OSError:
            pass

    def sleep_offset():
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()

    inhibitor = None
    wake_timer = game_timer = 0
    armed_test = None

    def monitoring():
        return switch_on_wake_path(home).is_file() or pending_wake_test(wake_monitor_settings(home))

    def hold_sleep():
        try:
            handle, files = bus.call_with_unix_fd_list_sync('org.freedesktop.login1','/org/freedesktop/login1',
                'org.freedesktop.login1.Manager','Inhibit',GLib.Variant('(ssss)',
                ('sleep','Bazzite Shortcuts Manager','Capture wake evidence','delay')),
                GLib.VariantType.new('(h)'),Gio.DBusCallFlags.NONE,1200,None,None)
            return files.get(handle.unpack()[0])
        except (OSError,ValueError,GLib.Error):
            return None

    def cancel_pending():
        nonlocal wake_timer, game_timer
        for timer in (wake_timer, game_timer):
            if timer:
                GLib.source_remove(timer)
        wake_timer = game_timer = 0

    def observation(key, result, observed, *, reconnected=False):
        if not key and not armed_test:
            return
        try:
            with edit_wake_monitor(home) as settings:
                if key:
                    reports = settings.setdefault('reconnections' if reconnected else 'observations', {})
                    reports.pop(key, None)
                    reports[key] = {'observed':observed, 'gameMode':result}
                    if len(reports) > 32:
                        del reports[next(iter(reports))]
                if armed_test and pending_wake_test(settings) == armed_test:
                    settings['test']['status'] = (
                        ('reconnected' if reconnected else 'verified') if key == armed_test['id'] else 'unverified')
        except (OSError,ValueError) as error:
            log.warning('Controller wake: Could not save the verification result: %s', error)

    def check_game_mode(key, observed, deadline, reconnected=False):
        nonlocal game_timer
        try:
            running = command(str(switch),'status').strip() == 'Plasma: 0 | Game Mode: 1'
        except (OSError,ValueError,subprocess.SubprocessError):
            running = False
        if not running and time.monotonic() < deadline:
            return GLib.SOURCE_CONTINUE
        game_timer = 0
        if running:
            observation(key, 'confirmed', observed, reconnected=reconnected)
        return GLib.SOURCE_REMOVE

    def request_switch(session, source, key, *, reconnected=False):
        nonlocal game_timer
        observed = int(time.time())
        settings = wake_monitor_settings(home)
        if armed_test and armed_test.get('kind') == 'practice':
            observation(key, 'skipped', observed, reconnected=reconnected)
            record(source + '. Wake practice complete. Session left unchanged.')
            return
        if reconnected and key not in settings.get('reconnect', []):
            return
        if not switch_on_wake_path(home).is_file() or key in settings.get('excluded', []):
            observation(key, 'disabled', observed, reconnected=reconnected)
            record(source + '. Game Mode switching is disabled for this controller.')
            return
        current = active_desktop_session(switch)
        if current is None or current[0] != session[0]:
            observation(key, 'skipped', observed, reconnected=reconnected)
            record(source + '. Session or wake preference changed. Session left unchanged.')
            return
        context = source + '. Plasma after resume: ' + ('locked' if current[1] else 'unlocked') + '. '
        if current[1] and not shutil.which('steamosctl'):
            observation(key, 'skipped', observed, reconnected=reconnected)
            record(context + 'Supported Bazzite session switch unavailable while locked. Session left unchanged.')
            return
        record(context + 'Requesting Game Mode through session-switch.')
        try:
            command(str(switch), 'wake-game')
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            observation(key, 'failed', observed, reconnected=reconnected)
            record(context + 'Bazzite session switch failed: ' + str(error).strip()[-200:])
            return
        observation(key, 'requested', observed, reconnected=reconnected)
        record(context + 'Bazzite accepted the session switch request. Game Mode startup is managed by the system.')
        if key:
            game_timer = GLib.timeout_add(500,check_game_mode,key,observed,time.monotonic()+30,reconnected)

    def check_usb_hub(session, hub, ports, counters, deadline):
        nonlocal wake_timer
        try:
            peer_wake = any(kind == 'resume' for kind, _, _ in management_events(bluetooth))
            if not peer_wake and wake_event_changes(counters,wake_event_counters(host)) == set():
                device = reconnected_usb_gamepad(host,hub,ports)
                if device is not None:
                    wake_timer = 0
                    identity = host.usb_identity(device)
                    key = device_key('usb', *(identity or (str(device),)))
                    request_switch(session, f'USB gamepad on {device.name} (hub wake event and receiver re-enumeration)',key)
                    return GLib.SOURCE_REMOVE
                if time.monotonic() < deadline:
                    return GLib.SOURCE_CONTINUE
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            log.warning('Controller wake: Could not check the USB receiver: %s',error)
        wake_timer = 0
        observation(None,None,None)
        record('USB hub reported a wake event without a verified controller on its ports.')
        return GLib.SOURCE_REMOVE

    def check_bluetooth(session, transport, original, possible, deadline):
        nonlocal wake_timer
        try:
            objects = host.bluez()
            latest = bluetooth_connections(host, host.gamepad_inputs(), objects)
        except (OSError,ValueError,subprocess.SubprocessError):
            if time.monotonic() < deadline:
                return GLib.SOURCE_CONTINUE
            wake_timer = 0
            observation(None,None,None)
            record('Bluetooth wake evidence became unavailable. Session left unchanged.')
            return GLib.SOURCE_REMOVE
        connected = {key for key, (path, active, _, _) in latest.items()
                     if path == transport and active and not original.get(key,(None,False))[1]}
        if connected and (len(connected) > 1 or not connected <= possible):
            wake_timer = 0
            observation(None,None,None)
            record('Bluetooth adapter reported a wake event with competing peer connections.')
            return GLib.SOURCE_REMOVE
        if connected:
            peer = next(iter(connected))
            _, _, allowed, gamepad = latest[peer]
            if allowed and (gamepad or original[peer][3]):
                wake_timer = 0
                props = objects[peer][DEVICE]
                key = bluetooth_device_key(objects,props['Adapter'],props.get('Address',''))
                request_switch(session, 'Bluetooth gamepad (adapter wake event counter and paired controller connection)',key)
                return GLib.SOURCE_REMOVE
        if time.monotonic() >= deadline:
            wake_timer = 0
            observation(None,None,None)
            record('Bluetooth adapter reported a wake event without a verified controller connection.')
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE


    def check_reconnections(session, prior, original, allowed, seen, counters, hubs, deadline):
        nonlocal wake_timer
        # A late Bluetooth peer report or USB wake event vetoes the fallback.
        blocked = True
        latest = {}
        try:
            blocked = (any(kind == 'resume' for kind, _, _ in management_events(bluetooth))
                       or wake_event_changes(counters,wake_event_counters(host)) != set()
                       or wake_event_changes(hubs,wake_event_counters(host,hubs=True)) != set())
            if not blocked:
                latest = bluetooth_gamepad_nodes(host.gamepad_inputs(),host.bluez())
                if time.monotonic() <= deadline:
                    seen.update(reconnected_gamepads(original,latest))
                    # A device may disappear and return with the same HID path.
                    for key,(old, permitted) in original.items():
                        original[key] = (old & latest.get(key,(set(),False))[0],permitted)
        except (OSError,ValueError,subprocess.SubprocessError):
            if time.monotonic() < deadline:
                return GLib.SOURCE_CONTINUE
        if not blocked and time.monotonic() < deadline and len(seen) < 2:
            return GLib.SOURCE_CONTINUE
        wake_timer = 0
        if not blocked and len(seen) == 1:
            key = next(iter(seen))
            if key in allowed and all(latest.get(key,(None,False))):
                request_switch(session,prior + 'Bluetooth controller reconnected within the wake window',key,
                               reconnected=True)
                return GLib.SOURCE_REMOVE
        observation(None,None,None)
        record(prior + 'No unique eligible Bluetooth controller reconnected within the wake window.')
        return GLib.SOURCE_REMOVE

    def on_sleep(_bus, _sender, _path, _interface, _member, args, _data=None):
        nonlocal before_sleep, inhibitor, wake_timer, armed_test
        sleeping, = args.unpack()
        try:
            if sleeping:
                cancel_pending()
                before_sleep = None
                armed_test = pending_wake_test(wake_monitor_settings(home))
                if not switch_on_wake_path(home).is_file() and not armed_test:
                    return
                offset = sleep_offset()
                session = active_desktop_session(switch if switch_on_wake_path(home).is_file() else None)
                if session is None:
                    observation(None,None,None)
                    record('No local active Plasma session before suspend. Session switching skipped.')
                    return
                management_events(bluetooth)
                inputs = host.gamepad_inputs()
                eligible = eligible_usb_wake(host,inputs)
                objects = {}
                try:
                    objects = host.bluez()
                except (OSError,ValueError,subprocess.SubprocessError):
                    log.info('Controller wake: BlueZ inventory unavailable.')
                allowed = set()
                if armed_test and armed_test.get('kind') == 'practice':
                    allowed.add(armed_test['id'])
                elif not armed_test:
                    preferences = wake_monitor_settings(home)
                    allowed = set(preferences.get('reconnect', [])) - set(preferences.get('excluded', []))
                gamepads = bluetooth_gamepad_nodes(inputs,objects) if allowed else {}
                allowed.intersection_update(key for key, (_, permitted) in gamepads.items() if permitted)
                counters = wake_event_counters(host)
                hubs = wake_event_counters(host,hubs=True)
                before_sleep = (offset, session, controller_wake_irq(host,eligible), usb_wake_evidence(host,eligible),
                                bluetooth_wake_peers(host,objects,inputs), counters, eligible,
                                bluetooth_connections(host,inputs,objects), objects, hubs, usb_hub_ports(host,hubs), gamepads, allowed)
                return

            previous, before_sleep = before_sleep,None
            if previous is None or not monitoring():
                return
            resume_time = time.monotonic()
            after = wake_event_counters(host)
            offset, session, direct, usb, peers, counters, eligible, connections, objects, hubs, ports, gamepads, allowed = previous
            prior = 'Before suspend: Plasma (' + ('locked' if session[1] else 'unlocked') + '). '
            if sleep_offset()-offset < .02:
                observation(None,None,None)
                record(prior + 'No completed suspend cycle was observed.')
                return
            irq = read_text(host.sysfs/'power/pm_wakeup_irq')
            irq = irq if irq and irq.isdecimal() and int(irq) else None
            events = management_events(bluetooth)
            source = wake_source(host, irq, direct, usb, peers, events)
            if source:
                label, device = source
                if isinstance(device,Path):
                    key = eligible[device].key
                else:
                    index, address = device
                    key = bluetooth_device_key(objects,f'/org/bluez/hci{index}',address)
                request_switch(session,prior + label,key)
                return
            if not any(kind == 'resume' for kind, _, _ in events):
                device = event_wake_device(counters, after)
                if irq is None and device in eligible and device in eligible_usb_wake(host,host.gamepad_inputs()):
                    request_switch(session, prior + 'USB controller (unique device wake event counter)',eligible[device].key)
                    return
                if device is not None and (irq is None or irq in transport_irqs(host,device)):
                    possible = bluetooth_wake_candidates(connections, device)
                    if possible:
                        record(prior + 'Bluetooth adapter wake event detected. Checking paired controller connections.')
                        arguments = session,device,connections,possible,time.monotonic()+6
                        if check_bluetooth(*arguments):
                            wake_timer = GLib.timeout_add(250,check_bluetooth,*arguments)
                        return
                if ports and wake_event_changes(counters,after) == set():
                    hub = event_wake_device(hubs,wake_event_counters(host,hubs=True))
                    if hub is not None and (irq is None or irq in transport_irqs(host,hub)):
                        record(prior + f'USB hub {hub.name} reported a wake event. Checking its controller receivers.')
                        wake_timer = GLib.timeout_add(250,check_usb_hub,session,hub,ports,counters,time.monotonic()+3)
                        return
            if (irq is None and allowed and not any(kind == 'resume' for kind, _, _ in events)
                    and wake_event_changes(counters,after) == set()):
                args = session,prior,gamepads,allowed,set(),counters,hubs,resume_time+RECONNECT_WINDOW
                if check_reconnections(*args):
                    wake_timer = GLib.timeout_add(250,check_reconnections,*args)
                return
            observation(None,None,None)
            record(prior + 'No verified controller wake. Kernel IRQ: ' + (irq or 'unavailable') +
                   '. Event counters and Bluetooth evidence were unavailable, ambiguous or unrelated to a controller.')
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            observation(None,None,None)
            record('Wake evidence could not be checked. Session left unchanged.')
            log.warning('Controller wake monitor failed: %s', error)
        finally:
            if sleeping and inhibitor is not None:
                os.close(inhibitor)
                inhibitor = None
            elif not sleeping and inhibitor is None and monitoring():
                inhibitor = hold_sleep()

    bus.signal_subscribe('org.freedesktop.login1','org.freedesktop.login1.Manager',
        'PrepareForSleep','/org/freedesktop/login1',None,Gio.DBusSignalFlags.NONE,on_sleep)
    inhibitor = hold_sleep() if monitoring() else None
    record('Watching logind suspend and resume events. Bluetooth Management socket: ' +
           ('open.' if bluetooth is not None else 'unavailable.'))
    try:
        GLib.MainLoop().run()
    finally:
        cancel_pending()
        if inhibitor is not None:
            os.close(inhibitor)
        if bluetooth is not None:
            bluetooth.close()


class PermissionNeeded(ValueError):
    """Retry an authorized operation through the visible terminal."""


def command(*args, interactive=False):
    env = {**os.environ, 'LC_ALL': 'C'}
    env.pop('DBUS_SYSTEM_BUS_ADDRESS', None)
    if interactive:
        # Keep sudo's terminal prompt and let the job wrapper capture errors.
        result = subprocess.run(args, stdout=subprocess.PIPE, text=True, env=env)
    else:
        result = subprocess.run(args, capture_output=True, text=True, errors='replace',
                                stdin=subprocess.DEVNULL, env=env, timeout=8)
    if result.returncode:
        reason = (result.stderr or result.stdout or '').strip()
        if any(s in reason.lower() for s in (
                'accessdenied', 'access denied', 'permission denied', 'not authorized',
                'notauthorized', 'not permitted', 'rejected send message', 'authentication required',
                'insufficient privileges')):
            raise PermissionNeeded(reason)
        raise ValueError(reason or f'{Path(args[0]).name} failed (exit {result.returncode}).')
    return result.stdout


def read_text(path):
    try:
        return path.read_text(encoding='utf-8', errors='replace').strip()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        if error.errno == errno.ENODATA:
            return None
        raise


def properties(text):
    return dict(line.split('=', 1) for line in text.splitlines() if '=' in line)


def device_key(kind, *identity):
    data = json.dumps(identity, separators=(',', ':')).encode()
    return kind + '-' + hashlib.sha256(data).hexdigest()[:32]


def native_dependencies():
    return {
        'systemd': shutil.which('systemctl') is not None,
        'D-Bus': shutil.which('busctl') is not None,
        'udev': shutil.which('udevadm') is not None,
        'bluetoothctl': shutil.which('bluetoothctl') is not None,
        'BlueZ': any(path.is_file() for path in (
            Path('/usr/lib/systemd/system/bluetooth.service'), Path('/usr/libexec/bluetooth/bluetoothd'),
            Path('/usr/lib/bluetooth/bluetoothd'), Path('/usr/sbin/bluetoothd'))),
        'sysfs': Path('/sys/devices').is_dir(),
    }


def missing_packages(*, bluez_available=False, sysfs=Path('/sys')):
    """Only BlueZ may be layered. Core Bazzite components are host prerequisites."""
    deps = native_dependencies()
    if bluez_available or deps['BlueZ'] or not all(deps[key] for key in ('systemd', 'D-Bus', 'sysfs')):
        return []
    if not any((hci/'device').exists() for hci in (sysfs/'class/bluetooth').glob('hci[0-9]*')):
        return []
    rpm = shutil.which('rpm')
    if rpm is None:
        return []
    try:
        query = subprocess.run([rpm, '-q', '--quiet', 'bluez'], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return ['bluez'] if query.returncode == 1 and not query.stderr else []


@dataclass
class Target:
    key: str
    name: str
    connection: str
    value: bool | None
    status: str
    note: str
    present: bool = True
    connected: bool | None = None
    paired: bool | None = None
    names: list[str] = field(default_factory=list)
    location: str | None = None
    usb: tuple[str, ...] | None = None
    path: Path | None = None
    adapter: str | None = None

    def summary(self):
        return {'name': self.name, 'connection': self.connection, 'names': self.names}

    def remembered(self):
        return {**self.summary(), 'usbModel': list(self.usb[2:4]) if self.usb else None}

    def public(self, record, uid):
        owned = bool(record and record.get('owner', uid) == uid)
        status, note = self.status, self.note
        if record and not owned:
            note += ' This wake setting is managed by another desktop account.'
        if owned and self.value is not None and record['desired'] != self.value:
            status = 'Requires Configuration'
            note += ' The current setting differs from the saved preference.'
        if owned and self.usb and not record['desired']:
            note += ' The disabled USB setting applies to this connection. The host can reset it on reconnect or reboot.'
        can_toggle = self.present and self.value is not None and (
            self.status in ('Enabled', 'Disabled') or self.value is True
        ) and (self.paired is True or self.usb is not None) and (owned or not record)
        return {
            **self.summary(), 'id': self.key, 'state': status, 'enabled': self.value,
            'present': self.present, 'connected': self.connected, 'diagnostic': note.strip(),
            'canToggle': can_toggle, 'canRestore': owned, 'managed': owned,
            'wakeVerified': False, 'location': self.location,
        }


def configured_status(value):
    return 'Enabled' if value else 'Disabled'


def unavailable(key, summary):
    return Target(key, summary['name'], summary['connection'], None, 'Unknown',
                  'Device is unavailable. Reconnect it and select Refresh Devices.',
                  present=False, names=summary.get('names', []))


def is_bluetooth_gamepad(props, controller_addresses):
    # Bluetooth SIG HID Appearance and Classic Peripheral minor classes.
    cod = props.get('Class', 0)
    return (props.get('Appearance') in (0x03C3, 0x03C4)
            or ((cod & 0x1F00) == 0x0500 and ((cod >> 2) & 0x0F) in (1, 2))
            or props.get('Address', '').lower() in controller_addresses)


class Host:
    def __init__(self, sysfs=Path('/sys'), rules=UDEV_RULES, usb_state=USB_STATE):
        self.sysfs = sysfs
        self.rules = rules
        self.usb_state = usb_state

    def sleep(self):
        try:
            states = read_text(self.sysfs/'power/state')
            modes = (read_text(self.sysfs/'power/mem_sleep') or '').split()
        except OSError:
            return {'states': [], 'modes': [], 'active': None, 'supported': None}
        suspend = [v for v in ('freeze', 'standby', 'mem') if v in (states or '').split()]
        return {'states': suspend, 'modes': [v.strip('[]') for v in modes],
                'active': next((v[1:-1] for v in modes if v.startswith('[')), None),
                'supported': bool(suspend) if states is not None else None}

    def dbus(self, *args, elevated=False):
        prefix = ['/usr/bin/sudo', '--'] if elevated else []
        return command(*prefix, '/usr/bin/busctl', '--system', '--auto-start=no',
                       '--allow-interactive-authorization=no', '--timeout=5s', '--json=short',
                       *args, interactive=elevated)

    def bluez(self):
        reply = json.loads(self.dbus('call', BLUEZ, '/', 'org.freedesktop.DBus.ObjectManager',
                                     'GetManagedObjects'))
        try:
            return {path: {interface: {key: value['data'] for key, value in props.items()}
                           for interface, props in interfaces.items()}
                    for path, interfaces in reply['data'][0].items()}
        except (KeyError, AttributeError, IndexError, TypeError) as exc:
            raise ValueError('BlueZ returned an unexpected device list.') from exc

    def bluez_value(self, path):
        reply = json.loads(self.dbus('get-property', BLUEZ, path, DEVICE, 'WakeAllowed'))
        value = reply['data']
        if reply.get('type') != 'b' or type(value) is not bool:
            raise ValueError('BlueZ returned an invalid WakeAllowed value.')
        return value

    def set_bluetooth(self, path, value, *, elevated=False):
        self.dbus('set-property', BLUEZ, path, DEVICE, 'WakeAllowed', 'b',
                  'true' if value else 'false', elevated=elevated)
        if self.bluez_value(path) != value:
            raise ValueError('BlueZ did not apply the requested WakeAllowed setting.')

    def resolved_device(self, link):
        try:
            path = link.resolve(strict=True)
        except (FileNotFoundError, NotADirectoryError):
            return None
        return path if path.is_relative_to(self.sysfs/'devices') else None

    def usb_parent(self, path):
        return next((p for p in (path, *path.parents) if p.is_relative_to(self.sysfs/'devices')
                     and properties(read_text(p/'uevent') or '').get('DEVTYPE') == 'usb_device'), None)

    def adapter_transport(self, path):
        adapter = self.resolved_device(self.sysfs/'class/bluetooth'/path.rsplit('/', 1)[-1]/'device')
        if adapter is None:
            return None, None
        transport = self.usb_parent(adapter)
        if transport is not None:
            return transport, 'USB'
        transport = next((p for p in (adapter, *adapter.parents) if p.is_relative_to(self.sysfs/'devices')
                          and (p/'subsystem').resolve().name == 'pci'), None)
        if transport is not None:
            return transport, 'PCI'
        # SoC, SDIO and UART transports may expose their own wake controls.
        transport = next((p for p in (adapter,*adapter.parents) if p.is_relative_to(self.sysfs/'devices')
                          and (p/'power/wakeup').is_file()), None)
        return transport, (transport/'subsystem').resolve().name if transport else None

    def adapter_status(self, path, props):
        if not props.get('Powered'):
            return 'Requires Configuration', 'The Bluetooth adapter is powered off.'
        transport, _ = self.adapter_transport(path)
        if transport is None:
            return 'Unknown', 'The wake path for this Bluetooth adapter could not be determined.'
        wake = read_text(transport/'power/wakeup')
        if wake in (None, ''):
            return 'Unsupported', 'The kernel exposes no system wake control for this Bluetooth adapter.'
        if wake == 'disabled':
            return 'Requires Configuration', 'Wake is disabled on the Bluetooth adapter shared by its devices.'
        if wake != 'enabled':
            return 'Unknown', 'The Bluetooth adapter returned an unexpected wake state.'
        return self.upstream_status(transport)

    def adapter_wake_targets(self, objects):
        adapters = {}
        for path, interfaces in objects.items():
            props = interfaces.get(ADAPTER, {})
            address = props.get('Address', '')
            if not ADDRESS.fullmatch(address):
                continue
            transport, bus = self.adapter_transport(path)
            identity, value, note = None, None, ''
            if bus == 'USB' and read_text(transport/'bDeviceClass') == '09':
                status = 'Unsupported'
                note = 'The Bluetooth wake path ends at a shared USB hub.'
            elif bus == 'USB':
                identity = self.usb_identity(transport)
                status, note, value = self.usb_status(transport, identity)
                if status in ('Enabled', 'Disabled'):
                    note = 'Kernel wake policy for this Bluetooth adapter.'
            elif bus == 'PCI':
                value = WAKE_VALUES.get(read_text(transport/'power/wakeup'))
                status = 'Unsupported' if value is None else configured_status(value)
                note = 'The Manager can configure adapter wake when Linux identifies a dedicated USB device.'
            else:
                status = 'Unknown'
                note = 'Linux did not identify a USB or PCI wake path for this adapter.'
            key = device_key('adapter', *identity) if identity else device_key('adapter', address.lower())
            adapter = path.rsplit('/', 1)[-1]
            location = f'{bus} · {adapter}' if bus else adapter
            product = read_text(transport/'product') if bus == 'USB' else None
            target = Target(key, product or 'Bluetooth adapter', 'Bluetooth adapter', value, status, note,
                            usb=identity, path=transport, location=location)
            if key in adapters and adapters[key].path != transport:
                target.value = None
                target.usb = None
                target.status = 'Unknown'
                target.note = 'Linux reported multiple Bluetooth adapters with the same USB wake identity.'
            adapters[key] = target
        return adapters

    def upstream_status(self, device):
        # PCI host controllers may gate the wake request. USB hub wake policy
        # can refer to hub events, so it alone does not establish a blocked path.
        host = next((p for p in device.parents if p.is_relative_to(self.sysfs/'devices')
                     and (p/'subsystem').resolve().name == 'pci'), None)
        if host is not None and read_text(host/'power/wakeup') == 'disabled':
            return 'Requires Configuration', 'Wake is disabled on the upstream PCI controller.'
        return None, ''

    def usb_hub_targets(self, devices):
        hubs = {}
        for device in devices:
            path = device.path
            if not isinstance(path,Path) or device.status != 'Unsupported' or device.value is not None or not device.present:
                continue
            hub = path.parent
            if read_text(hub/'bDeviceClass') != '09':
                continue
            identity = self.usb_identity(hub)
            if identity is None:
                continue
            key = device_key('hub',*identity)
            status, note, value = self.usb_status(hub,identity)
            hubs[hub] = Target(key,read_text(hub/'product') or 'USB hub','USB hub',value,status,
                               note + ' Wake applies to this shared hub.',usb=identity,path=hub,
                               location=hub.name)
        return hubs

    def bluetooth_targets(self, objects, addresses, known):
        devices, adapters = {}, set()
        for path, interfaces in objects.items():
            props = interfaces.get(ADAPTER, {})
            address = props.get('Address', '')
            if ADDRESS.fullmatch(address):
                adapters.add(device_key('bt', address.lower()))
        for path, interfaces in objects.items():
            props = interfaces.get(DEVICE)
            if not props:
                continue
            paired = bool(props.get('Paired') or props.get('Bonded'))
            if not (paired or props.get('Connected')):
                continue
            adapter_path = props.get('Adapter', '')
            adapter_props = objects.get(adapter_path, {}).get(ADAPTER, {})
            address = adapter_props.get('Address', '')
            key = bluetooth_device_key(objects, adapter_path, props.get('Address', ''))
            if key is None:
                continue
            if key not in known and not is_bluetooth_gamepad(props, addresses):
                continue
            value = props.get('WakeAllowed')
            if type(value) is not bool:
                value = None
            try:
                status, note = self.adapter_status(adapter_path, adapter_props)
            except PermissionError:
                status, note = 'Requires Configuration', 'Permission is required to read the Bluetooth wake path.'
            if status is None:
                if value is None:
                    status, note = 'Unsupported', 'BlueZ does not expose WakeAllowed for this device.'
                else:
                    status, note = configured_status(value), 'BlueZ WakeAllowed was read from the paired device.'
            if not paired:
                status, note = 'Requires Configuration', 'Pair this Bluetooth controller to save a wake setting.'
            elif not props.get('Connected'):
                note += ' Paired; currently disconnected.'
            devices[key] = Target(
                key, props.get('Alias') or props.get('Name') or 'Bluetooth controller',
                'Bluetooth', value, status, note, connected=bool(props.get('Connected')), paired=paired,
                location=f"Adapter {adapter_path.rsplit('/', 1)[-1]}", path=path,
                adapter=device_key('bt', address.lower()),
            )
        return devices, adapters

    def gamepad_inputs(self):
        paths = set()
        # udev identifies joystick interfaces. The physical sysfs ancestry
        # below excludes virtual Steam Input devices from USB configuration.
        try:
            database = command('/usr/bin/udevadm', 'info', '--export-db', '--subsystem-match=input',
                               '--property-match=ID_INPUT_JOYSTICK=1')
            for line in database.splitlines():
                if line.startswith('P: /devices/'):
                    path = self.resolved_device(self.sysfs/line[4:])
                    if path is not None and path.parent.parent.name == 'input':
                        paths.add(path.parent)
            return paths
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        for link in (self.sysfs/'class/input').glob('js[0-9]*'):
            path = self.resolved_device(link)
            if path is not None and gamepad_buttons(path.parent):
                paths.add(path.parent)
        return paths

    def usb_identity(self, path, *, property_name=None):
        vendor, product = read_text(path/'idVendor'), read_text(path/'idProduct')
        serial = read_text(path/'serial')
        if (not USB_ID.fullmatch(vendor or '') or not USB_ID.fullmatch(product or '')
                or (serial is not None and not SERIAL.fullmatch(serial))):
            return None
        if serial is not None and (path/'serial').read_bytes() != (serial + '\n').encode():
            return None
        try:
            data = properties(command('/usr/bin/udevadm', 'test-builtin', 'path_id', str(path)))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        prop = property_name or ('ID_PATH_WITH_USB_REVISION' if data.get('ID_PATH_WITH_USB_REVISION') else 'ID_PATH')
        port = data.get(prop, '')
        if not PORT.fullmatch(port):
            return None
        return (prop, port, vendor, product, serial or '')

    def usb_nodes(self):
        for link in (self.sysfs/'bus/usb/devices').glob('*'):
            path = self.resolved_device(link)
            if path is not None and properties(read_text(path/'uevent') or '').get('DEVTYPE') == 'usb_device':
                yield path

    def usb_gamepads(self, inputs):
        grouped = {}
        for node in inputs:
            if read_text(node/'id/bustype') != '0003':
                continue
            path = self.usb_parent(node)
            if path is None or 'virtual' in node.relative_to(self.sysfs/'devices').parts:
                continue
            # Some boot keyboards and mice also advertise joystick buttons.
            if any(read_text(p/'bInterfaceClass') == '03' and read_text(p/'bInterfaceSubClass') == '01'
                   for p in node.parents if p != path):
                continue
            grouped.setdefault(path, {})[node] = read_text(node/'name') or 'Controller'
        return grouped

    def usb_targets(self, inputs, known):
        grouped = self.usb_gamepads(inputs)
        steam_interfaces = {}
        for link in (self.sysfs/'bus/hid/devices').glob('*'):
            node = self.resolved_device(link)
            if (node is None or (node/'driver').resolve().name != 'hid-steam'
                    or not (read_text(node/'modalias') or '').startswith('hid:b0003')):
                continue
            path = self.usb_parent(node)
            if path is not None:
                steam_interfaces.setdefault(path, set()).add(node.parent)
        receivers = set()
        for link in (self.sysfs/'bus/usb/devices').glob('*:*'):
            node = self.resolved_device(link)
            if node is None:
                continue
            driver = (node/'driver').resolve().name
            # The xpad wireless protocol is an interface descriptor, not a
            # vendor/product allowlist. Dongle drivers can exist without pads.
            if ('dongle' in driver or (driver == 'xpad' and read_text(node/'bInterfaceProtocol') == '81')):
                path = self.usb_parent(node)
                if path is not None:
                    receivers.add(path)
        receivers.update(path for path, interfaces in steam_interfaces.items() if len(interfaces) > 1)
        models = {tuple(summary['usbModel']) for key, summary in known.items()
                  if key.startswith('usb-') and summary.get('usbModel')}
        devices = {}
        for path in self.usb_nodes():
            product = read_text(path/'product')
            names = sorted(grouped.get(path, {}).values(), key=str.casefold)
            receiver = path in receivers or (
                bool(names) and re.search(r'\b(receiver|dongle|wireless adapter)\b', product or '', re.I))
            model = (read_text(path/'idVendor'), read_text(path/'idProduct'))
            if not (names or path in steam_interfaces or receiver or model in models):
                continue
            identity = self.usb_identity(path)
            if identity is not None:
                key = device_key('usb', *identity)
            else:
                key = device_key('usb', str(path))
            if not (names or path in steam_interfaces or receiver or key in known):
                continue
            if key in known and known[key]['connection'] == RECEIVER:
                receiver = True
            name = (product if receiver or not names else names[0]) or 'USB controller'
            status, note, value = self.usb_status(path, identity)
            if receiver:
                note += ' One wake setting applies to the receiver and all of its controllers.'
            elif len(names) > 1:
                note += ' One wake setting applies to all inputs on this USB device.'
            target = Target(key, name, RECEIVER if receiver else 'USB', value, status, note,
                            names=names if receiver or len(names) > 1 else [], usb=identity, path=path,
                            location=identity[1] if identity else path.name)
            if key in devices:
                target.value = None
                target.usb = None
                target.status = 'Unknown'
                target.note = 'Linux reported multiple USB devices with the same wake identity.'
            devices[key] = target
        return devices

    def usb_status(self, path, identity):
        try:
            raw = read_text(path/'power/wakeup')
            if raw in (None, ''):
                if not path.is_dir():
                    return 'Unknown', 'The USB device was disconnected during detection.', None
                return 'Unsupported', 'The USB device does not expose a system wake control.', None
            if raw not in WAKE_VALUES:
                return 'Unknown', 'The USB device returned an unexpected wake state.', None
            value = WAKE_VALUES[raw]
            if identity is None:
                return 'Requires Configuration', 'A stable USB port and device identity could not be verified.', value
            status, note = self.upstream_status(path)
            return status or configured_status(value), note or 'Linux USB wake policy was read from the device.', value
        except PermissionError:
            return 'Requires Configuration', 'Permission is required to read the USB wake control.', None

    def current_usb_node(self, identity):
        matches = [p for p in self.usb_nodes()
                   if read_text(p/'idVendor') == identity[2] and read_text(p/'idProduct') == identity[3]
                   and self.usb_identity(p, property_name=identity[0]) == tuple(identity)]
        if len(matches) > 1:
            raise ValueError('The USB device identity is ambiguous.')
        return matches[0] if matches else None

    def set_usb(self, path, identity, value):
        # Keep an open reference to the enumerated device so a replacement at
        # the same USB address cannot receive a write intended for this one.
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            wake = Path(f'/proc/self/fd/{fd}/power/wakeup')
            inode = os.fstat(fd)
            if (self.usb_identity(path, property_name=identity[0]) != tuple(identity)
                    or not os.path.samestat(inode, path.stat())):
                raise ValueError('The USB device changed before the wake setting could be written.')
            wake.write_text('enabled\n' if value else 'disabled\n', encoding='ascii')
            if WAKE_VALUES.get(read_text(wake)) != value:
                raise ValueError('The kernel did not apply the requested USB wake setting.')
        finally:
            os.close(fd)

    def reload_rules(self):
        command('/usr/bin/udevadm', 'control', '--reload-rules')


def gamepad_buttons(node):
    words = (read_text(node/'capabilities/key') or '').split()
    if not words:
        return False
    width = struct.calcsize('L') * 8
    try:
        bits = sum(int(word, 16) << (width * i) for i, word in enumerate(reversed(words)))
    except ValueError:
        return False
    # Linux BTN_JOYSTICK through BTN_GAMEPAD, or BTN_DPAD_*.
    return bool((bits >> 0x120) & 0xFFFFFFFF or (bits >> 0x220) & 0xF)


def state_file(home):
    return home/'.config/bazzite-shortcuts-manager/wake-bluetooth.json'


def load_json(path, fallback):
    if path.is_symlink():
        raise ValueError(f'Wake settings path is a symbolic link: {path}')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return fallback


def save_text(path, text, mode):
    fd, temp = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


@contextmanager
def locked_directory(path, *, system=False):
    while True:
        path.mkdir(mode=0o755 if system else 0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            continue
        try:
            actual = os.fstat(fd)
            if actual.st_uid != os.geteuid() or (system and actual.st_mode & 0o022):
                raise ValueError('Unsafe ownership or permissions on the wake settings directory.')
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                current = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if os.path.samestat(actual, current):
                yield
                return
        finally:
            os.close(fd)


def valid_identity(identity):
    return (isinstance(identity, (list, tuple)) and len(identity) == 5
            and all(isinstance(part, str) for part in identity)
            and identity[0] in ('ID_PATH', 'ID_PATH_WITH_USB_REVISION')
            and PORT.fullmatch(identity[1]) and USB_ID.fullmatch(identity[2])
            and USB_ID.fullmatch(identity[3]) and (not identity[4] or SERIAL.fullmatch(identity[4])))


def usb_records(host):
    if host.usb_state.is_symlink():
        raise ValueError('The system wake settings directory is a symbolic link.')
    records = {}
    for path in host.usb_state.glob('*.json'):
        kind = path.stem.partition('-')[0]
        if kind not in ('usb', 'adapter', 'hub'):
            continue
        record = load_json(path, None)
        if record is None:
            continue
        identity = record.get('identity', [])
        if (not valid_identity(identity) or path.stem != device_key(kind, *identity)
                or type(record.get('owner')) is not int
                or any(type(record.get(key)) is not bool for key in ('original', 'desired'))):
            raise ValueError(f'Invalid USB wake record: {path.name}')
        records[path.stem] = record
    return records


def bt_records(home):
    return load_json(state_file(home), {})


def known_targets(records, *, include_observed):
    if include_observed:
        with OBSERVED_LOCK:
            known = dict(OBSERVED)
    else:
        known = {}
    known.update({key: record['summary'] for key, record in records.items()})
    return known


def remember(targets):
    with OBSERVED_LOCK:
        for key, target in targets.items():
            OBSERVED[key] = target.remembered()
        while len(OBSERVED) > 128:
            del OBSERVED[next(iter(OBSERVED))]


def bluetooth_addresses(inputs):
    return {(read_text(node/'uniq') or '').lower() for node in inputs
            if read_text(node/'id/bustype') == '0005'}


def inventory(host, home, *, uid=None):
    if uid is None:
        uid = os.getuid()
    records = bt_records(home) | usb_records(host)
    known = known_targets(records, include_observed=True)
    monitor = wake_monitor_settings(home)
    test = monitor.get('test') or {}
    if test.get('device'):
        known.setdefault(test['id'],test['device'])
    inputs = host.gamepad_inputs()
    diagnostics = []
    deps = native_dependencies()
    bluez_available = False
    try:
        objects = host.bluez()
        bluez_available = True
        deps['BlueZ'] = True
        devices, _ = host.bluetooth_targets(objects, bluetooth_addresses(inputs), known)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        devices = {}
        objects = {}
        diagnostics.append('Bluetooth: Requires Configuration. BlueZ could not be queried on the system bus. ' + str(exc))
    try:
        adapters = host.adapter_wake_targets(objects)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        adapters = {}
        diagnostics.append('Bluetooth adapters: Unknown. The kernel wake policy could not be read. ' + str(exc))
    try:
        devices.update(host.usb_targets(inputs, known))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        diagnostics.append('USB: Unknown. Linux USB devices could not be read. ' + str(exc))
    remember(devices | adapters)
    for key, summary in known.items():
        targets = adapters if key.startswith(('adapter-', 'hub-')) else devices
        targets.setdefault(key, unavailable(key, summary))
    counters = wake_event_counters(host)
    hubs = host.usb_hub_targets(devices.values())
    adapters.update({target.key:target for target in hubs.values()})
    observations = monitor.get('observations', {})
    diagnostics.append(('Wake source evidence: ' + str(len(counters)) +
                        ' readable device event counters. ' if counters else 'Wake source evidence: no readable device event counters. ') +
                       'Kernel IRQ and Bluetooth Management evidence are checked during resume when available.')
    sleep = host.sleep()
    if not sleep['supported']:
        diagnostics.append('Suspend: Unsupported. The kernel reports no suspend state.' if sleep['supported'] is False
                           else 'Suspend: Unknown. Kernel suspend states could not be read.')
        for target in (devices | adapters).values():
            if target.present and target.status in ('Enabled', 'Disabled'):
                target.status = 'Unsupported' if sleep['supported'] is False else 'Unknown'
                target.note += ' Kernel suspend is unavailable or could not be confirmed.'
    missing = [key for key, available in deps.items() if not available and key != 'bluetoothctl']
    if missing:
        diagnostics.append('Requires Configuration. Host components not found: ' + ', '.join(missing) + '.')
    packages = missing_packages(bluez_available=bluez_available, sysfs=host.sysfs)
    adapter_rows = []
    for target in sorted(adapters.values(), key=lambda item: (not item.present, item.location or '', item.key)):
        row = target.public(records.get(target.key), uid)
        row['canEnable'] = target.status == 'Disabled' and row['canToggle']
        if target.path in counters:
            row['diagnostic'] += ' Kernel event counter readable.'
        adapter_rows.append(row)
    device_rows = []
    for target in sorted(devices.values(), key=lambda item: (not item.present, item.name.casefold(), item.key)):
        row = target.public(records.get(target.key), uid)
        path = target.path
        if target.connection == 'Bluetooth' and path is not None:
            adapter = objects.get(str(path), {}).get(DEVICE, {}).get('Adapter', '')
            path = host.adapter_transport(adapter)[0] if adapter else None
        if path in counters:
            row['diagnostic'] += ' Kernel event counter readable.'
        hub = hubs.get(path.parent) if target.key.startswith('usb-') and isinstance(path,Path) else None
        if hub and hub.value is not None and target.status == 'Unsupported' and sleep['supported']:
            row['state'] = 'Via USB hub' if hub.status == 'Enabled' else 'Requires Configuration'
            row['diagnostic'] = ('Wake is available through the shared USB hub.' if hub.status == 'Enabled'
                                 else 'Check the shared USB hub wake settings.')
        observed = observations.get(target.key)
        alias = monitor.get('aliases',{}).get(target.key)
        row.update(name=alias or target.name, originalName=target.name, alias=alias or '',
                   reconnectEnabled=target.key in monitor.get('reconnect', []),
                   lastReconnection=monitor.get('reconnections', {}).get(target.key),
                   wakeVerified=bool(observed), lastWake=observed, hub=hub.key if hub else None,
                   canTest=bool(sleep['supported'] and target.present and
                                (target.status == 'Enabled' or (hub and hub.status == 'Enabled'))),
                   gameModeEnabled=target.key not in monitor.get('excluded', []),
                   testStatus=test.get('status') if test.get('id') == target.key else None,
                   testKind=test.get('kind') if test.get('id') == target.key else None)
        device_rows.append(row)
    return {
        'devices': device_rows,
        'adapters': adapter_rows, 'sleep': sleep, 'diagnostics': diagnostics, 'dependencies': deps, 'packages': packages,
    }


def write_bt_records(home, records):
    path = state_file(home)
    if records:
        save_text(path, json.dumps(records, indent=2) + '\n', 0o600)
    else:
        path.unlink(missing_ok=True)


def change_bluetooth(host, home, key, action, *, elevated=False, confirmed_gamepad=False):
    with locked_directory(state_file(home).parent):
        records = bt_records(home)
        record = records.get(key)
        if action == 'restore' and record is None:
            return 'Previous Bluetooth wake setting is already restored.'
        known = known_targets(records, include_observed=True)
        if confirmed_gamepad:
            known.setdefault(key, {})
        devices, adapters = host.bluetooth_targets(
            host.bluez(), bluetooth_addresses(host.gamepad_inputs()), known)
        target = devices.get(key)
        if target is None or not target.paired:
            if action == 'restore' and record['adapter'] in adapters:
                # The adapter is present and BlueZ no longer has the pairing.
                records.pop(key)
                write_bt_records(home, records)
                return 'BlueZ no longer has this pairing. Removed the saved wake preference.'
            raise ValueError('The Bluetooth controller or its adapter is unavailable. Reconnect it and try again.')
        if target.value is None:
            raise ValueError('BlueZ WakeAllowed is unavailable for this controller.')
        if action == 'enable' and (target.status not in ('Enabled', 'Disabled') or host.sleep()['supported'] is not True):
            raise ValueError(target.note or 'Kernel suspend support could not be confirmed.')
        current = host.bluez_value(target.path)
        original = record['original'] if record else current
        desired = original if action == 'restore' else action == 'enable'
        if current == original == desired and not record:
            return f'Bluetooth wake is already {configured_status(desired).lower()}.'
        records[key] = {'original': original, 'desired': desired, 'summary': target.summary(),
                        'adapter': target.adapter}
        write_bt_records(home, records)
        try:
            if current != desired:
                host.set_bluetooth(target.path, desired, elevated=elevated)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            # Keep the new journal if verification itself fails: BlueZ may
            # have applied the write before the connection was interrupted.
            try:
                unchanged = host.bluez_value(target.path) == current
            except (OSError, ValueError, subprocess.TimeoutExpired):
                raise exc
            if unchanged:
                if record:
                    records[key] = record
                else:
                    records.pop(key)
                write_bt_records(home, records)
            raise
        if original == desired:
            records.pop(key)
            write_bt_records(home, records)
        return ('Previous Bluetooth wake setting restored.' if action == 'restore'
                else f'Bluetooth WakeAllowed is {configured_status(desired).lower()}.')


def rule_text(identity):
    prop, port, vendor, product, serial = identity
    serial_match = f'ATTR{{serial}}=="{serial}"' if serial else 'TEST!="serial"'
    return (
        '# Managed by Bazzite Shortcuts Manager for Wake-on-Controller.\n'
        'ACTION=="add|bind", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
        'IMPORT{builtin}="path_id", '
        f'ENV{{{prop}}}=="{port}", ATTR{{idVendor}}=="{vendor}", ATTR{{idProduct}}=="{product}", '
        f'{serial_match}, TEST=="power/wakeup", ATTR{{power/wakeup}}="enabled"\n'
    )


def change_rule(host, path, text, previous):
    if text == previous:
        return
    if text is None:
        path.unlink(missing_ok=True)
    else:
        save_text(path, text, 0o644)
    host.reload_rules()


def change_usb(host, uid, key, action):
    if key.startswith(('adapter-', 'hub-')) and action not in ('enable', 'restore'):
        raise ValueError('Shared USB wake can be enabled or restored.')
    if action == 'restore' and not host.usb_state.exists():
        return 'Previous USB wake setting is already restored.'
    with locked_directory(host.usb_state, system=True):
        try:
            return change_usb_locked(host, uid, key, action)
        finally:
            # Empty after a completed restore. Other callers recheck the inode.
            if not any(host.usb_state.iterdir()):
                host.usb_state.rmdir()


def change_usb_locked(host, uid, key, action):
    records = usb_records(host)
    record = records.get(key)
    if record and record['owner'] != uid:
        raise ValueError('This USB wake setting is managed by another desktop account.')
    if action == 'restore' and not record:
        return 'Previous USB wake setting is already restored.'
    kind = key.split('-',1)[0]
    label = {'adapter':'Bluetooth adapter', 'hub':'USB hub', 'usb':'USB'}[kind]
    if kind != 'usb' and action == 'enable':
        if kind == 'adapter':
            target = host.adapter_wake_targets(host.bluez()).get(key)
        else:
            devices = host.usb_targets(host.gamepad_inputs(),{})
            target = next((hub for hub in host.usb_hub_targets(devices.values()).values() if hub.key == key),None)
        if target is None or target.usb is None or target.value is None:
            raise ValueError(f'Refresh devices and select a {label} with a verified USB wake control.')
        if target.status not in ('Enabled', 'Disabled'):
            raise ValueError(target.note)
    path = None
    if record:
        identity = tuple(record['identity'])
        path = host.current_usb_node(identity)
        current = WAKE_VALUES.get(read_text(path/'power/wakeup')) if path else None
        summary = record['summary']
    else:
        # Rediscover under the transaction lock. The caller supplies only an
        # opaque ID, never a sysfs path, serial or udev rule.
        if kind == 'usb':
            target = host.usb_targets(host.gamepad_inputs(), {}).get(key)
        if target is None or target.usb is None or target.value is None:
            raise ValueError('Reconnect the USB controller or receiver and refresh its wake identity.')
        identity, path, current, summary = target.usb, target.path, target.value, target.remembered()
    if action != 'restore' and any(device_key(other,*identity) in records for other in ('usb','adapter','hub') if other != kind):
        raise ValueError('The Manager already controls wake for this physical USB device.')
    if action != 'restore' and current is None:
        raise ValueError('Reconnect the USB controller or receiver and refresh its wake state.')
    if action == 'enable':
        status, note = host.upstream_status(path)
        if status is not None or host.sleep()['supported'] is not True:
            raise ValueError(note or 'Kernel suspend support could not be confirmed.')
    original = record['original'] if record else current
    desired = original if action == 'restore' else action == 'enable'
    if not record and current == desired:
        return f'{label} wake is already {configured_status(desired).lower()}.'
    rule_dir = host.rules.stat(follow_symlinks=False)
    if (not stat.S_ISDIR(rule_dir.st_mode) or rule_dir.st_uid != os.geteuid()
            or rule_dir.st_mode & 0o022):
        raise ValueError('Unsafe ownership or permissions on the udev rule directory.')
    rule = host.rules/(RULE_PREFIX + key + '.rules')
    state = host.usb_state/(key + '.json')
    existing_rule = load_rule(rule)
    canonical = rule_text(identity)
    if existing_rule is not None and (not record or existing_rule != canonical):
        raise ValueError('The udev rule at this path was created or modified outside the Manager.')
    desired_rule = canonical if desired and not original and action != 'restore' else None
    uses_rule = bool(desired_rule or existing_rule or (record and record.get('uses_rule')))
    save_text(state, json.dumps({'owner': uid, 'identity': identity, 'original': original,
                                 'desired': desired, 'summary': summary, 'uses_rule': uses_rule}) + '\n', 0o644)
    try:
        change_rule(host, rule, desired_rule, existing_rule)
        if uses_rule and desired_rule is None and existing_rule is None:
            # Complete a removal interrupted before udev reloaded its rules.
            host.reload_rules()
        if path is not None and current is not None and current != desired:
            host.set_usb(path, identity, desired)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        try:
            if path is not None and current is not None and WAKE_VALUES.get(read_text(path/'power/wakeup')) != current:
                if path == host.current_usb_node(identity):
                    host.set_usb(path, identity, current)
            found = load_rule(rule)
            if found not in (None, canonical):
                raise ValueError('The udev rule changed during rollback.')
            change_rule(host, rule, existing_rule, found)
            if record:
                save_text(state, json.dumps(record) + '\n', 0o644)
            else:
                state.unlink(missing_ok=True)
        except (OSError, ValueError, subprocess.TimeoutExpired) as rollback:
            raise ValueError(f'{exc} USB wake rollback needs attention: {rollback}') from exc
        raise
    if desired == original:
        state.unlink(missing_ok=True)
    if action == 'restore':
        return f'Previous {label} wake setting restored and the Manager rule removed.'
    if not desired and original:
        return 'USB wake is disabled for this connection. The host can reset it on reconnect or reboot.'
    return f'{label} wake is {configured_status(desired).lower()}.'


def load_rule(path):
    if path.is_symlink():
        raise ValueError('The wake rule path is a symbolic link.')
    try:
        return path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None


def cleanup_pending(host, home, uid):
    return bool(bt_records(home) or any(row['owner'] == uid for row in usb_records(host).values()))


def privileged_usb_command(key, action):
    return ['/usr/bin/sudo', '--', '/usr/bin/python3', '-I', '-B', str(Path(__file__).resolve()),
            '--usb', key, action]


def cleanup(home, *, host=None, continue_on_error=False):
    host = host or Host()
    errors = []
    for key in bt_records(home):
        try:
            try:
                print(change_bluetooth(host, home, key, 'restore'), flush=True)
            except PermissionNeeded:
                print(change_bluetooth(host, home, key, 'restore', elevated=True), flush=True)
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            if not continue_on_error:
                raise
            errors.append(str(error))
    owned = [key for key, value in usb_records(host).items() if value['owner'] == os.getuid()]
    for key in owned:
        try:
            subprocess.run(privileged_usb_command(key, 'restore'), check=True)
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            if not continue_on_error:
                raise
            errors.append(str(error))
    if errors:
        raise ValueError('\n'.join(dict.fromkeys(errors)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--usb', nargs=2, metavar=('DEVICE', 'ACTION'))
    mode.add_argument('--desktop-usb', nargs=2, metavar=('DEVICE', 'ACTION'))
    mode.add_argument('--bluetooth', nargs=2, metavar=('DEVICE', 'ACTION'))
    opts = parser.parse_args()
    key, action = opts.usb or opts.desktop_usb or opts.bluetooth
    valid_target = key.startswith('bt-') if opts.bluetooth else key.startswith(('usb-', 'adapter-', 'hub-'))
    if not KEY.fullmatch(key) or not valid_target or action not in ('enable', 'disable', 'restore'):
        parser.error('Invalid controller wake operation')
    try:
        if opts.usb:
            uid = os.environ.get('SUDO_UID', '')
            if os.geteuid() != 0 or not uid.isdecimal() or int(uid) == 0:
                raise ValueError('USB wake changes require authorization from the desktop user through sudo.')
            message = change_usb(Host(), int(uid), key, action)
        elif os.geteuid() != 0:
            from release_manager import installation_lock
            with installation_lock():
                if opts.desktop_usb:
                    return subprocess.run(privileged_usb_command(key, action)).returncode
                message = change_bluetooth(Host(), Path.home(), key, action,
                                           elevated=True, confirmed_gamepad=True)
        else:
            raise ValueError('Run this wake operation as the desktop user.')
        print(message, flush=True)
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f'Wake-on-Controller: {exc}', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
