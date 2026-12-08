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
RULE_PREFIX = '90-bazzite-companion-manager-wake-'
USB_STATE = Path('/var/lib/bazzite-companion-manager-wake')
UDEV_RULES = Path('/etc/udev/rules.d')
USB_ID = re.compile(r'[0-9a-f]{4}')
PORT = re.compile(r'[A-Za-z0-9_.:+-]{1,240}')
SERIAL = re.compile(r'[A-Za-z0-9_.:+-]{1,128}')
RECEIVER = 'Wireless receiver'
WAKE_VALUES = {'enabled': True, 'disabled': False}
RESUME_WINDOW = 6
CONTROLLER, GENERIC, UNCLASSIFIED = "Controller", "Generic Device", "Unclassified"
DEVICE_CLASSES = (CONTROLLER, GENERIC, UNCLASSIFIED)
INPUT_EVENT = struct.Struct("@llHHi")
OBSERVED = {}
OBSERVED_LOCK = threading.Lock()


def switch_on_wake_path(home):
    return home/'.config/bazzite-companion-manager'/'controller-wake-game-mode'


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
    return home/'.config/bazzite-companion-manager'/'controller-wake-result'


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
        state.pop("reconnect", None)
        save_text(path, json.dumps(state), 0o600)


def pending_wake_test(state):
    test = state.get('test')
    return test if test and test['status'] == 'pending' else None


def classification(settings, key, automatic):
    override = settings.get('classifications', {}).get(key, {}).get('classification')
    return override if override in DEVICE_CLASSES else automatic


def usb_receiver_key(identity):
    if identity:
        prop, port, vendor, _, serial = identity
        return device_key('receiver',prop,port,vendor,serial)
    return None


def receiver_wake_enabled(settings, receiver):
    return receiver not in settings.get('wakeDisabledReceivers', [])


def remember_hub_receiver(settings, row):
    settings.setdefault('hubReceivers', {})[row['usbReceiver']] = {'key':row['id'], 'device':{
        'name':row['originalName'], 'connection':row['connection'], 'names':row['names'],
        'usbModel':row['usbModel'], 'usbReceiver':row['usbReceiver'], 'automatic':row['automaticClassification'],
    }}


def set_receiver_wake_permission(home, row, enabled):
    receiver = row['usbReceiver']
    with edit_wake_monitor(home) as state:
        excluded = set(state.get('wakeDisabledReceivers', []))
        if enabled:
            excluded.discard(receiver)
        else:
            excluded.add(receiver)
        state['wakeDisabledReceivers'] = sorted(excluded)
        remember_hub_receiver(state,row)


def game_mode_enabled(settings, key, device_class, receiver=None):
    return bool(key and device_class == CONTROLLER and key not in settings.get('excluded', [])
                and (not receiver or receiver not in settings.get('excludedReceivers', [])))


def set_game_mode_permission(home, key, receiver, enabled, *, hub_receiver=None):
    with edit_wake_monitor(home) as state:
        excluded = set(state.get('excluded', []))
        receivers = set(state.get('excludedReceivers', []))
        if enabled:
            excluded.discard(key)
            receivers.discard(receiver)
        elif receiver:
            # A wireless receiver can change USB product ID as a pad connects.
            receivers.add(receiver)
        else:
            excluded.add(key)
        state['excluded'] = sorted(excluded)
        state['excludedReceivers'] = sorted(receivers)
        if hub_receiver:
            remember_hub_receiver(state,hub_receiver)


def physical_input(node):
    """BlueZ uses UHID for real Bluetooth devices; Steam Input uses virtual evdev."""
    parts = node.parts
    if not any(parts[i:i+2] == ('devices', 'virtual') for i in range(len(parts)-1)):
        return True
    return ('uhid' in parts and read_text(node/'id/bustype') == '0005'
            and ADDRESS.fullmatch(read_text(node/'uniq') or '') is not None)


def bluetooth_class(props, addresses):
    if is_bluetooth_gamepad(props, addresses):
        return CONTROLLER
    cod = props.get('Class') or 0
    appearance = props.get('Appearance') or 0
    if cod & 0xC0 and (cod & 0x1F00) == 0x0500:
        return GENERIC
    if appearance in (0x03C1, 0x03C2) or (cod & 0x1F00) in (0x0300, 0x0400):
        return GENERIC
    return UNCLASSIFIED


def usb_class(path):
    interfaces = list(path.glob('*:*'))
    classes = {read_text(node/'bInterfaceClass') for node in interfaces}
    if classes & {'03','ff'}:
        boot = [node for node in interfaces if read_text(node/'bInterfaceClass') == '03']
        if 'ff' not in classes and boot and all(read_text(node/'bInterfaceSubClass') == '01'
                and read_text(node/'bInterfaceProtocol') in ('01','02') for node in boot):
            return GENERIC
        return UNCLASSIFIED
    return GENERIC if (classes - {None}) or read_text(path/'bDeviceClass') in ('09','e0') else UNCLASSIFIED


def meaningful_input(data, earliest=0, latest=float("inf")):
    # Only gamepad buttons count. Axis jitter, keyboard events and releases do not.
    return any(kind == 1 and value == 1 and (0x120 <= code < 0x140 or
               0x2c0 <= code <= 0x2e7)
               for seconds, micros, kind, code, value in INPUT_EVENT.iter_unpack(data)
               if earliest <= seconds + micros/1e6 <= latest)


def resume_decision(candidates, conflicting):
    return next(iter(candidates)) if not conflicting and len(candidates) == 1 else None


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


def eligible_usb_wake(host, inputs, settings=None):
    paths = {}
    for target in host.usb_targets(inputs, classification_inventory(settings or {})).values():
        path = target.path
        if (target.value is not True or path is None or
                classification(settings or {}, target.key, target.automatic) != CONTROLLER):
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


def wait_device_change():
    import socket

    with socket.socket(socket.AF_NETLINK,socket.SOCK_DGRAM | socket.SOCK_CLOEXEC,
                       getattr(socket,'NETLINK_KOBJECT_UEVENT',15)) as events:
        events.bind((0,1))
        deadline = time.monotonic()+15
        while (remaining := deadline-time.monotonic()) > 0:
            events.settimeout(remaining)
            try:
                packet, sender = events.recvfrom(16384)
            except TimeoutError:
                break
            fields = packet.split(b'\0')
            if sender[0] == 0 and any(b'SUBSYSTEM='+group in fields
                                       for group in (b'input',b'hid',b'usb',b'bluetooth')):
                if b'ACTION=add' in fields or b'ACTION=remove' in fields:
                    return True
    return False


def non_controller_events(host):
    """Where exposed, a wake counter on networking or a local input vetoes inference."""
    counters = {}
    for entry in (host.sysfs/'class/wakeup').glob('wakeup*'):
        device = host.resolved_device(entry/'device')
        name = (read_text(entry/'name') or '').casefold()
        if device and (name in ('pwrb','power button','sleep button','lid0') or
                       name.startswith(('pnp0c0c','lnxpwrbn','pnp0c0d','pnp0c0e')) or
                       'serio' in str(device) or (device/'net').is_dir() or 'net' in device.parts):
            counters[device] = read_text(entry/'event_count')
    return counters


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


def advanced_usb_counters(before, after):
    """Only samples of the same device can confirm an increase."""
    return {path for path, (identity, count) in after.items()
            if path in before and identity == before[path][0] and count > before[path][1]}


def unrelated_wake_counter(before, after):
    return any(value is not None and value.isdecimal() and previous.isdecimal()
               and int(value) > int(previous)
               for path, value in after.items() if (previous := before.get(path)) is not None)


def usb_hub_ports(host, hubs):
    return {path: identity for path in host.usb_nodes() if any(hub in path.parents for hub in hubs)
            if (identity := usb_descriptor(path)) is not None}


def reconnected_usb_gamepad(host, hub, ports):
    previous = {path: identity for path, identity in ports.items() if hub in path.parents}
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


def bluetooth_connections(host, inputs, objects, settings=None):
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
                           props.get('WakeAllowed') is True,
                           classification(settings or {}, bluetooth_device_key(objects, adapter, props.get('Address','')),
                                          bluetooth_class(props, addresses)) == CONTROLLER)
    return result


def bluetooth_wake_candidates(previous, transport):
    peers = {path: values for path, values in previous.items() if values[0] == transport}
    # A connected non-gamepad with wake permission can explain the adapter
    # event. Another already-connected gamepad is not a new connection.
    if any(connected and allowed and not gamepad for _, connected, allowed, gamepad in peers.values()):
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


def bluetooth_wake_peers(host, objects, inputs, settings=None):
    addresses = bluetooth_addresses(inputs)
    peers = {}
    for interfaces in objects.values():
        props = interfaces.get(DEVICE,{})
        adapter = props.get('Adapter','')
        match = re.fullmatch(r'/org/bluez/hci([0-9]+)',adapter)
        address = props.get('Address','')
        if (not match or not ADDRESS.fullmatch(address) or props.get('WakeAllowed') is not True or
                not (props.get('Paired') or props.get('Bonded')) or
                classification(settings or {}, bluetooth_device_key(objects,adapter,address),
                               bluetooth_class(props,addresses)) != CONTROLLER):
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


def wake_source(host, irq, direct, usb, peers, events, eligible=None):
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
    if irq in direct and controller_wake_irq(host, eligible).get(irq) == direct[irq]:
        return f'USB controller {direct[irq].name} (dedicated IRQ {irq})', direct[irq]
    after = usb_wake_evidence(host, eligible)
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



def steam_game_mode_ready(proc=Path('/proc')):
    """Check that the Gamescope compositor has started and Steam is using it."""
    uid = os.getuid()
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{uid}')
    try:
        pids = command('pgrep','-u',str(uid),'-x','steam').splitlines()
    except (OSError,ValueError,subprocess.SubprocessError):
        return False
    for pid in pids:
        if not pid.isdecimal():
            continue
        try:
            if b'-gamepadui' not in (proc/pid/'cmdline').read_bytes().split(b'\0'):
                continue
            environment = (proc/pid/'environ').read_bytes().split(b'\0')
        except OSError:
            continue
        for entry in environment:
            if entry.startswith(b'GAMESCOPE_WAYLAND_DISPLAY='):
                display = entry.partition(b'=')[2]
                if re.fullmatch(rb'[A-Za-z0-9_.-]+',display) and (runtime/os.fsdecode(display)).is_socket():
                    return True
    return False


def run_wake_switch(home, log):
    """Watch logind from the existing controller reader."""
    import socket
    from gi.repository import Gio, GLib

    switch = home/'.local/share/bazzite-companion-manager'/'bin/session-switch'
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
    resume_inputs, resume_activity, resume_connections = {}, {}, set()
    resume_bluetooth, competing_bluetooth = {}, set()

    def monitoring():
        return switch_on_wake_path(home).is_file() or pending_wake_test(wake_monitor_settings(home))

    def hold_sleep():
        try:
            handle, files = bus.call_with_unix_fd_list_sync('org.freedesktop.login1','/org/freedesktop/login1',
                'org.freedesktop.login1.Manager','Inhibit',GLib.Variant('(ssss)',
                ('sleep','Bazzite Companion Manager','Capture wake evidence','delay')),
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
        close_resume_inputs()
        resume_activity.clear()
        resume_connections.clear()
        resume_bluetooth.clear()
        competing_bluetooth.clear()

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
                        ('inferred' if reconnected else 'verified') if key == armed_test['id'] else 'unverified')
        except (OSError,ValueError) as error:
            log.warning('Controller wake: Could not save the verification result: %s', error)

    game_starting = False

    def check_game_mode(key, observed, deadline, session, reconnected=False):
        nonlocal game_timer, game_starting
        result, message = None, None
        try:
            status = command(str(switch),'status').strip()
            if status == 'Plasma: 0 | Game Mode: 1':
                game_starting = True
                # A session launcher can be active while it runs Bazzite's recovery
                # and returns to Plasma before even starting the compositor.
                if steam_game_mode_ready():
                    result = 'confirmed'
                    message = 'Steam Game Mode started in Gamescope after the controller wake request.'
            elif status == 'Plasma: 1 | Game Mode: 0':
                current = active_desktop_session()
                if current is not None and (game_starting or current[0] != session):
                    result = 'returned'
                    message = 'Bazzite returned to Desktop Mode before Steam Game Mode started. Check the Gamescope journal.'
        except (OSError,ValueError,subprocess.SubprocessError):
            pass
        if result is None and time.monotonic() < deadline:
            return GLib.SOURCE_CONTINUE
        if result is None:
            result = 'unconfirmed'
            message = 'Bazzite accepted the controller wake request, but Steam Game Mode startup could not be confirmed.'
        game_timer = 0
        observation(key,result,observed,reconnected=reconnected)
        record(message)
        return GLib.SOURCE_REMOVE

    def request_switch(session, source, key, *, receiver=None, reconnected=False):
        nonlocal game_timer, game_starting
        observed = int(time.time())
        settings = wake_monitor_settings(home)
        origin = 'manual' if key in settings.get('classifications', {}) else 'automatic'
        source += f' [{origin} controller classification]'
        if not receiver_wake_enabled(settings,receiver):
            observation(key, 'wake-disabled', observed, reconnected=reconnected)
            record(source + '. Wake is disabled for this receiver. Session left unchanged.')
            return
        if armed_test and armed_test.get('kind') == 'practice':
            observation(key, 'skipped', observed, reconnected=reconnected)
            record(source + '. Wake practice complete. Session left unchanged.')
            return
        enabled = switch_on_wake_path(home).is_file()
        permitted = game_mode_enabled(settings, key, classification(settings, key, CONTROLLER), receiver)
        if not (enabled and permitted):
            observation(key, 'disabled', observed, reconnected=reconnected)
            reason = 'Wake on Controller is off' if not enabled else 'Game Mode switching is disabled for this controller'
            record(source + f'. {reason}. Session left unchanged.')
            return
        current = active_desktop_session(switch)
        if current is None or current[0] != session[0]:
            observation(key, 'skipped', observed, reconnected=reconnected)
            record(source + '. The original active Plasma session could not be verified after resume. No switch requested.')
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
            game_starting = False
            game_timer = GLib.timeout_add(500,check_game_mode,key,observed,time.monotonic()+30,session[0],reconnected)

    def check_usb_hub(session, hub, ports, counters, deadline):
        nonlocal wake_timer
        try:
            peer_wake = any(kind == 'resume' for kind, _, _ in management_events(bluetooth))
            if not peer_wake and wake_event_changes(counters,wake_event_counters(host)) == set():
                device = reconnected_usb_gamepad(host,hub,ports)
                if device is not None:
                    wake_timer = 0
                    identity = host.usb_identity(device)
                    if identity is None:
                        record('The USB receiver could not be identified after resume. No switch requested.')
                        return GLib.SOURCE_REMOVE
                    key = device_key('usb',*identity)
                    if classification(wake_monitor_settings(home),key,CONTROLLER) != CONTROLLER:
                        observation(None,None,None)
                        record('USB hub receiver is excluded by its device classification. Session left unchanged.')
                        return GLib.SOURCE_REMOVE
                    request_switch(session, 'USB gamepad (hub wake event and receiver re-enumeration)',key,
                                   receiver=usb_receiver_key(identity))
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
            latest = bluetooth_connections(host, host.gamepad_inputs(), objects,wake_monitor_settings(home))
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


    def close_resume_inputs():
        for fd in resume_inputs.values():
            os.close(fd)
        resume_inputs.clear()

    def check_resume_activity(session, prior, original, original_inputs, connections, counters, hubs, blockers,
                              deadline, earliest, latest):
        nonlocal wake_timer
        reason = None
        try:
            transports = {values[0] for values in connections.values()}
            advanced = advanced_usb_counters(counters,wake_event_counters(host))
            if any(kind == 'resume' for kind, _, _ in management_events(bluetooth)):
                reason = 'Bluetooth reported another wake peer'
            elif (advanced - transports or advanced_usb_counters(hubs,wake_event_counters(host,hubs=True))
                  or unrelated_wake_counter(blockers,non_controller_events(host))):
                reason = 'A competing hardware wake counter advanced'
            if reason is None:
                settings = wake_monitor_settings(home)
                try:
                    objects = host.bluez()
                except (OSError,ValueError,subprocess.SubprocessError):
                    objects = {}
                inputs = host.gamepad_inputs()
                live = host.resume_devices(objects,settings,inputs)
                live_keys = {key for key, _, _ in live.values()}
                new_hids = bluetooth_addresses(inputs - original_inputs)
                for path, (transport, connected, allowed, gamepad) in bluetooth_connections(
                        host,inputs,objects,settings).items():
                    if path not in connections or not connected or not allowed:
                        continue
                    props = objects[path][DEVICE]
                    address = props.get('Address','')
                    was_connected = connections[path][1]
                    adapter_woke = advanced == {transport}
                    if was_connected and not (adapter_woke and address.lower() in new_hids):
                        if adapter_woke and not gamepad:
                            competing_bluetooth.add(path)
                        continue
                    key = bluetooth_device_key(objects,props['Adapter'],address)
                    if gamepad and key in live_keys:
                        if time.monotonic() <= deadline:
                            evidence = ('adapter wake counter and a new physical gamepad input' if was_connected else
                                        'new connection from a paired controller')
                            resume_bluetooth[key] = (props.get('Alias') or 'Bluetooth controller', 'Bluetooth', evidence)
                    elif not gamepad:
                        competing_bluetooth.add(path)
                resume_connections.update(details[0] for node,details in live.items()
                                          if details != original.get(node))
                for node in resume_inputs.keys() - live.keys():
                    os.close(resume_inputs.pop(node))
                for node, (key, name, transport) in live.items():
                    try:
                        if node not in resume_inputs:
                            resume_inputs[node] = os.open(node,os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                        for _ in range(8):
                            data = os.read(resume_inputs[node],INPUT_EVENT.size*64)
                            if not data:
                                break
                            if meaningful_input(data,earliest,latest):
                                resume_activity[key] = (name, transport, 'gamepad button activity')
                    except OSError as error:
                        if error.errno not in (errno.EAGAIN,errno.EWOULDBLOCK) and node in resume_inputs:
                            os.close(resume_inputs.pop(node))
                if time.monotonic() < deadline and len(resume_activity.keys() | resume_bluetooth.keys()) < 2:
                    return GLib.SOURCE_CONTINUE
        except (OSError,ValueError,subprocess.SubprocessError):
            reason = 'Wake evidence became unavailable'
        wake_timer = 0
        close_resume_inputs()
        if competing_bluetooth:
            reason = 'A competing Bluetooth device connected'
        candidates = resume_bluetooth | resume_activity
        key = resume_decision(candidates, reason is not None)
        summary = (f'{len(resume_connections)} new controller connections, '
                   f'{len(resume_activity)} controllers with button activity')
        if key and any(peer == key for peer, _, _ in live.values()):
            name, transport, evidence = candidates[key]
            receiver = None
            if key.startswith('usb-'):
                target = host.usb_targets(inputs,classification_inventory(settings)).get(key)
                if target is None:
                    record(prior + 'The inferred USB device disappeared before its wake permission could be checked.')
                    return GLib.SOURCE_REMOVE
                receiver = usb_receiver_key(target.usb)
            request_switch(session, prior + f'Inferred controller wake: {name} via {transport} ({evidence} · {summary})',
                           key,receiver=receiver,reconnected=True)
        else:
            observation(None,None,None)
            record(prior + f'{reason or "No single active controller"} ({summary}). Session left unchanged.')
        return GLib.SOURCE_REMOVE

    def on_sleep(_bus, _sender, _path, _interface, _member, args, _data=None):
        nonlocal before_sleep, inhibitor, wake_timer, armed_test
        sleeping, = args.unpack()
        try:
            if sleeping:
                cancel_pending()
                before_sleep = None
                preferences = wake_monitor_settings(home)
                armed_test = pending_wake_test(preferences)
                if not switch_on_wake_path(home).is_file() and not armed_test:
                    log.info('Controller wake: Wake on Controller is off. Session left unchanged.')
                    return
                offset = sleep_offset()
                session = active_desktop_session(switch if switch_on_wake_path(home).is_file() else None)
                if session is None:
                    observation(None,None,None)
                    record('No local active Plasma session before suspend. Session switching skipped.')
                    return
                management_events(bluetooth)
                inputs = host.gamepad_inputs()
                eligible = eligible_usb_wake(host,inputs,preferences)
                objects = {}
                try:
                    objects = host.bluez()
                except (OSError,ValueError,subprocess.SubprocessError):
                    log.info('Controller wake: BlueZ inventory unavailable.')
                counters = wake_event_counters(host)
                hubs = wake_event_counters(host,hubs=True)
                original = host.resume_devices(objects,preferences,inputs)
                for node in original:
                    try:
                        resume_inputs[node] = os.open(node,os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                    except OSError:
                        continue
                before_sleep = (
                    offset, time.time(), session, controller_wake_irq(host,eligible), usb_wake_evidence(host,eligible),
                    bluetooth_wake_peers(host,objects,inputs,preferences), counters, eligible,
                    bluetooth_connections(host,inputs,objects,preferences), objects, hubs, usb_hub_ports(host,hubs),
                    original, set(inputs), non_controller_events(host))
                return

            previous, before_sleep = before_sleep,None
            if previous is None or not monitoring():
                close_resume_inputs()
                if previous is None and monitoring():
                    log.info('Controller wake: Resume received without a saved suspend snapshot. No switch requested.')
                return
            resume_time = time.monotonic()
            after = wake_event_counters(host)
            (offset, prepared, session, direct, usb, peers, counters, eligible, connections, objects, hubs,
             ports, original, original_inputs, blockers) = previous
            prior = 'Before suspend: Plasma (' + ('locked' if session[1] else 'unlocked') + '). '
            if sleep_offset()-offset < .02:
                close_resume_inputs()
                observation(None,None,None)
                record(prior + 'No completed suspend cycle was observed.')
                return
            irq = read_text(host.sysfs/'power/pm_wakeup_irq')
            irq = irq if irq and irq.isdecimal() and int(irq) else None
            events = management_events(bluetooth)
            peer_report = any(kind == 'resume' for kind, _, _ in events)
            detected = {} if peer_report else eligible_usb_wake(host,host.gamepad_inputs(),wake_monitor_settings(home))
            source = wake_source(host, irq, direct, usb, peers, events,detected)
            if source:
                close_resume_inputs()
                label, device = source
                if isinstance(device,Path):
                    key = eligible[device].key
                else:
                    index, address = device
                    key = bluetooth_device_key(objects,f'/org/bluez/hci{index}',address)
                receiver = usb_receiver_key(eligible[device].usb) if isinstance(device,Path) else None
                request_switch(session,prior + label,key,receiver=receiver)
                return
            adapter_irq = False
            if not peer_report:
                device = event_wake_device(counters, after)
                if irq is None and device in eligible and device in detected:
                    close_resume_inputs()
                    target = eligible[device]
                    request_switch(session, prior + 'USB controller (unique device wake event counter)',
                                   target.key,receiver=usb_receiver_key(target.usb))
                    return
                if device is not None and (irq is None or irq in transport_irqs(host,device)):
                    possible = bluetooth_wake_candidates(connections, device)
                    prior_peers = [row for row in connections.values() if row[0] == device]
                    adapter_irq = bool(prior_peers)
                    if possible and not any(active and allowed for _, active, allowed, _ in prior_peers):
                        close_resume_inputs()
                        record(prior + 'Bluetooth adapter wake event detected. Checking paired controller connections.')
                        arguments = session,device,connections,possible,time.monotonic()+6
                        if check_bluetooth(*arguments):
                            wake_timer = GLib.timeout_add(250,check_bluetooth,*arguments)
                        return
                if ports and wake_event_changes(counters,after) == set():
                    hub = event_wake_device(hubs,wake_event_counters(host,hubs=True))
                    if hub is not None and (irq is None or irq in transport_irqs(host,hub)):
                        close_resume_inputs()
                        record(prior + 'A USB hub reported a wake event. Checking its controller receivers.')
                        wake_timer = GLib.timeout_add(250,check_usb_hub,session,hub,ports,counters,time.monotonic()+3)
                        return
            if (irq is None or adapter_irq) and not peer_report:
                wall = time.time()
                args = (session,prior,original,original_inputs,connections,counters,hubs,blockers,resume_time+RESUME_WINDOW,
                        max(prepared, wall-1),wall+RESUME_WINDOW)
                if check_resume_activity(*args):
                    wake_timer = GLib.timeout_add(350,check_resume_activity,*args)
                return
            close_resume_inputs()
            observation(None,None,None)
            reason = ('Bluetooth reported a wake peer that could not be verified' if peer_report else
                      'The recorded kernel wake IRQ did not identify an eligible controller')
            record(prior + f'{reason}. Kernel IRQ: {irq or "unavailable"}. Session left unchanged.')
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            observation(None,None,None)
            close_resume_inputs()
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
    automatic: str = CONTROLLER

    def summary(self):
        return {'name': self.name, 'connection': self.connection, 'names': self.names}

    def remembered(self):
        return {**self.summary(), 'usbModel': list(self.usb[2:4]) if self.usb else None,
                'usbReceiver':usb_receiver_key(self.usb), 'automatic': self.automatic}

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
                  present=False, names=summary.get('names', []), automatic=summary.get('automatic', CONTROLLER))


def is_bluetooth_gamepad(props, controller_addresses):
    # Bluetooth SIG HID Appearance and Classic Peripheral minor classes.
    cod = props.get('Class') or 0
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
            for hub in path.parents:
                if not hub.is_relative_to(self.sysfs/'devices'):
                    break
                if (read_text(hub/'bDeviceClass') != '09' or hub.name.startswith('usb')
                        or read_text(hub/'power/wakeup') not in WAKE_VALUES):
                    continue
                identity = self.usb_identity(hub)
                if identity is None:
                    continue
                if hub not in hubs:
                    key = device_key('hub',*identity)
                    status, note, value = self.usb_status(hub,identity)
                    hubs[hub] = Target(key,read_text(hub/'product') or 'USB hub','USB hub',value,status,
                                       note,usb=identity,path=hub,
                                       location=hub.name)
                break
        return hubs

    def dedicated_usb_hub(self, hub, receiver):
        # A multi-port hub can also serve a peripheral that is temporarily unplugged.
        return (receiver.parent == hub and read_text(hub/'maxchild') == '1'
                and {path for path in self.usb_nodes() if hub in path.parents} == {receiver})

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
            auto = bluetooth_class(props, addresses)
            if auto == UNCLASSIFIED and known.get(key,{}).get('automatic') == CONTROLLER:
                auto = CONTROLLER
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
                key, props.get('Alias') or props.get('Name') or 'Bluetooth device',
                'Bluetooth', value, status, note, connected=bool(props.get('Connected')), paired=paired,
                location=f"Adapter {adapter_path.rsplit('/', 1)[-1]}", path=path,
                adapter=device_key('bt', address.lower()), automatic=auto,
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
            return {path for path in paths if physical_input(path)}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        for link in (self.sysfs/'class/input').glob('js[0-9]*'):
            path = self.resolved_device(link)
            if path is not None and gamepad_buttons(path.parent):
                paths.add(path.parent)
        return {path for path in paths if physical_input(path)}

    def resume_devices(self, objects, settings, inputs=None):
        """Map physical joystick event nodes back to stable device keys."""
        if inputs is None:
            inputs = self.gamepad_inputs()
        bluetooth = {}
        for interfaces in objects.values():
            props = interfaces.get(DEVICE,{})
            address = props.get('Address','')
            if (props.get('Connected') and (props.get('Paired') or props.get('Bonded'))
                    and props.get('WakeAllowed') is not False):
                key = bluetooth_device_key(objects,props.get('Adapter',''),address)
                if key:
                    bluetooth[address.lower()] = (key,props)
        usb = self.usb_gamepads(inputs)
        result = {}
        for device, nodes in usb.items():
            identity = self.usb_identity(device)
            if identity is None:
                continue
            key = device_key('usb',*identity)
            if classification(settings,key,CONTROLLER) == CONTROLLER:
                for node, name in nodes.items():
                    for entry in node.glob('event[0-9]*'):
                        result[Path('/dev/input')/entry.name] = (key,name,'USB or wireless receiver')
        for node in inputs:
            if read_text(node/'id/bustype') != '0005' or not physical_input(node):
                continue
            peer = bluetooth.get((read_text(node/'uniq') or '').lower())
            if not peer:
                continue
            key, props = peer
            if classification(settings,key,CONTROLLER) == CONTROLLER:
                for entry in node.glob('event[0-9]*'):
                    result[Path('/dev/input')/entry.name] = (
                        key,props.get('Alias') or props.get('Name') or 'Bluetooth controller','Bluetooth')
        return result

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

    def usb_targets(self, inputs, known, *, discover=False):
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
            auto = CONTROLLER if names or path in steam_interfaces or receiver else usb_class(path)
            device_class = read_text(path/'bDeviceClass')
            candidate = (bool(product) and device_class is not None and device_class not in ('09','e0') and
                         (auto == UNCLASSIFIED or any(read_text(node/'bInterfaceClass') == '03'
                                                     for node in path.glob('*:*'))))
            if not (auto == CONTROLLER or model in models or (discover and candidate)):
                continue
            identity = self.usb_identity(path)
            if identity is not None:
                key = device_key('usb', *identity)
            else:
                key = device_key('usb', str(path))
            if not (auto == CONTROLLER or key in known or (discover and candidate)):
                continue
            if key in known and known[key]['connection'] == RECEIVER:
                receiver = True
            name = (product if receiver or not names else names[0]) or 'USB device'
            status, note, value = self.usb_status(path, identity)
            if receiver:
                note += ' One wake setting applies to the receiver and all of its controllers.'
            elif len(names) > 1:
                note += ' One wake setting applies to all inputs on this USB device.'
            target = Target(key, name, RECEIVER if receiver else 'USB', value, status, note,
                            names=names if receiver or len(names) > 1 else [], usb=identity, path=path,
                            location=identity[1] if identity else path.name, automatic=auto)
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
    return home/'.config/bazzite-companion-manager'/'wake-bluetooth.json'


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


def classification_inventory(settings):
    return {key: value['device'] for key, value in settings.get('classifications', {}).items()
            if isinstance(value, dict) and isinstance(value.get('device'), dict)}


def inventory(host, home, *, uid=None):
    if uid is None:
        uid = os.getuid()
    records = bt_records(home) | usb_records(host)
    known = known_targets(records, include_observed=True)
    monitor = wake_monitor_settings(home)
    known.update(classification_inventory(monitor))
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
        devices.update(host.usb_targets(inputs, known, discover=True))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        diagnostics.append('USB: Unknown. Linux USB devices could not be read. ' + str(exc))
    remember(devices | adapters)
    # A standby receiver may re-enumerate without gamepad interfaces. Retain its
    # row once known, using only the verified USB port, vendor and optional serial.
    # This display association never enters the resume evidence classifier.
    known.update({entry['key']:entry['device'] for entry in monitor.get('hubReceivers', {}).values()})
    known_receivers = {summary['usbReceiver']:key for key, summary in known.items()
                       if summary.get('usbReceiver') and classification(monitor,key,summary.get('automatic')) == CONTROLLER}
    standby = {}
    for key, target in devices.items():
        previous_key = known_receivers.get(usb_receiver_key(target.usb))
        if (previous_key and previous_key not in devices and target.automatic == UNCLASSIFIED
                and key not in monitor.get('classifications', {}) and target.value is None):
            standby[key] = previous_key
    hubs = host.usb_hub_targets(target for key, target in devices.items()
                               if key in standby or classification(monitor,key,target.automatic) == CONTROLLER)
    hub_receivers, restored_rows = set(), set()
    for key, target in tuple(devices.items()):
        if not (target.usb and isinstance(target.path, Path) and target.value is None
                and any(path in hubs for path in target.path.parents)):
            continue
        hub_receivers.add(usb_receiver_key(target.usb))
        if key in standby:
            previous_key = standby[key]
            summary = known[previous_key]
            devices.pop(key)
            target.key, target.name = previous_key, summary['name']
            target.connection, target.automatic = summary['connection'], summary['automatic']
            devices[previous_key] = target
            restored_rows.add(previous_key)
    for key, summary in known.items():
        if not key.startswith('hub-') and summary.get('usbReceiver') not in hub_receivers:
            targets = adapters if key.startswith('adapter-') else devices
            targets.setdefault(key, unavailable(key, summary))
    counters = wake_event_counters(host)
    classes = {key: classification(monitor, key, target.automatic) for key, target in devices.items()}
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
        selected = classes[target.key]
        if selected != CONTROLLER:
            row.update(state='Disabled', enabled=False, canToggle=False)
            row['diagnostic'] = 'Classify as Controller to allow Wake on Controller.'
        path = target.path
        if target.connection == 'Bluetooth' and path is not None:
            adapter = objects.get(str(path), {}).get(DEVICE, {}).get('Adapter', '')
            path = host.adapter_transport(adapter)[0] if adapter else None
        if path in counters:
            row['diagnostic'] += ' Kernel event counter readable.'
        hub = next((hubs[parent] for parent in path.parents if parent in hubs),None) if (
            selected == CONTROLLER and isinstance(path, Path) and target.key.startswith('usb-')
            and target.value is None) else None
        receiver = usb_receiver_key(target.usb) or known.get(target.key,{}).get('usbReceiver')
        allowed = game_mode_enabled(monitor,target.key,selected,receiver)
        hub_wake = None
        wake_allowed = receiver_wake_enabled(monitor,receiver)
        if hub and receiver and sleep['supported'] is True:
            shared = not host.dedicated_usb_hub(hub.path,path)
            control = hub.public(records.get(hub.key),uid)
            hub_wake = {'id':hub.key, 'name':hub.name, 'location':hub.location,
                        'hardwareId':device_key('usb',*target.usb), 'enabled':hub.value is True,
                        'shared':shared, 'canChange':control['canToggle']}
            row.update(enabled=bool(hub.value and wake_allowed),
                       canToggle=hub.value is True or control['canToggle'],
                       canRestore=control['canRestore'] and not shared, managed=control['managed'])
            if hub.value:
                row['state'] = 'Via USB hub' if hub.status == 'Enabled' else hub.status
                row['diagnostic'] = 'Wake uses the shared USB hub.' if shared else 'Wake uses the dedicated USB hub.'
                if not wake_allowed:
                    row['state'] = 'Disabled for this controller'
                    row['diagnostic'] += ' The hub may still wake the PC, but BCM ignores this receiver.'
                elif hub.status != 'Enabled':
                    row['diagnostic'] += ' ' + hub.note
            else:
                row['state'] = hub.status
                row['diagnostic'] = hub.note
        observed = observations.get(target.key)
        alias = monitor.get('aliases',{}).get(target.key)
        usb_model = (known[target.key]['usbModel'] if target.key in restored_rows else
                     list(target.usb[2:4]) if target.usb else known.get(target.key,{}).get('usbModel'))
        row.update(name=alias or target.name, originalName=target.name, alias=alias or '',
                   classification=selected, automaticClassification=target.automatic,
                   manualClassification=target.key in monitor.get('classifications',{}),
                   usbModel=usb_model,
                   canClassify=not target.key.startswith('usb-') or bool(target.usb) or
                               target.key in monitor.get('classifications',{}),
                   lastReconnection=monitor.get('reconnections', {}).get(target.key),
                   wakeVerified=bool(observed), lastWake=observed, hubWake=hub_wake,
                   canTest=bool(selected == CONTROLLER and sleep['supported'] and target.present and wake_allowed and
                                (target.status == 'Enabled' or (hub and hub.status == 'Enabled'))),
                   gameModeEnabled=allowed, usbReceiver=receiver,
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


def change_bluetooth(host, home, key, action, *, elevated=False):
    with locked_directory(state_file(home).parent):
        records = bt_records(home)
        record = records.get(key)
        if action == 'restore' and record is None:
            return 'Previous Bluetooth wake setting is already restored.'
        known = known_targets(records, include_observed=True)
        settings = wake_monitor_settings(home)
        known.update(classification_inventory(settings))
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
        if action != 'restore' and classification(settings,key,target.automatic) != CONTROLLER:
            raise ValueError('Classify this device as a controller before changing its wake policy.')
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
        '# Managed by Bazzite Companion Manager for Wake-on-Controller.\n'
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


def change_controller_hub_wake(home, row, action, *, confirmed=False, interactive=False):
    """Use the controller permission on shared hubs and hardware control when safe."""
    hub = row['hubWake']
    if action == 'restore' and not row['canRestore']:
        raise ValueError('No saved dedicated USB hub wake setting to restore.')
    if action != 'restore' and not row['canToggle']:
        raise ValueError('This controller wake setting is unavailable.')
    hardware_change = (action == 'restore' or action == 'enable' and not hub['enabled']
                       or action == 'disable' and hub['enabled'] and hub['canChange'] and not hub['shared'])
    if hardware_change:
        if action == 'enable' and hub['shared'] and not confirmed:
            raise ValueError('Confirm enabling wake on the shared USB hub.')
        if not interactive:
            raise PermissionNeeded('Changing USB hub wake requires administrator authorization.')
        cmd = privileged_usb_command(hub['id'],action,controller=hub['hardwareId'],confirmed=confirmed)
        if subprocess.run(cmd).returncode:
            raise ValueError('The USB hub wake setting could not be changed.')
    set_receiver_wake_permission(home,row,action != 'disable')
    if action == 'restore':
        return 'Previous USB hub wake setting restored.'
    if action == 'disable' and hub['enabled'] and not hardware_change:
        return 'Wake is disabled for this controller in BCM. Hardware wake remains enabled on the USB hub.'
    return f'Wake for this controller is {configured_status(action == "enable").lower()}.'


def change_usb(host, uid, key, action, *, controller=None, confirmed=False):
    if action == 'disable' and (key.startswith('adapter-') or key.startswith('hub-') and not controller):
        raise ValueError('A shared USB wake setting cannot be disabled for an individual device.')
    if action == 'restore' and not host.usb_state.exists():
        return 'Previous USB wake setting is already restored.'
    with locked_directory(host.usb_state, system=True):
        try:
            return change_usb_locked(host, uid, key, action,controller=controller,confirmed=confirmed)
        finally:
            # Empty after a completed restore. Other callers recheck the inode.
            if not any(host.usb_state.iterdir()):
                host.usb_state.rmdir()


def change_usb_locked(host, uid, key, action, *, controller=None, confirmed=False):
    records = usb_records(host)
    record = records.get(key)
    if record and record['owner'] != uid:
        raise ValueError('This USB wake setting is managed by another desktop account.')
    if action == 'restore' and not record:
        return 'Previous USB wake setting is already restored.'
    kind = key.split('-',1)[0]
    label = {'adapter':'Bluetooth adapter', 'hub':'USB hub', 'usb':'USB'}[kind]
    if kind != 'usb' and (action == 'enable' or controller):
        if controller and kind != 'hub':
            raise ValueError('Choose a USB hub associated with this controller.')
        if kind == 'adapter':
            target = host.adapter_wake_targets(host.bluez()).get(key)
        else:
            devices = host.usb_targets(host.gamepad_inputs(),{},discover=True)
            receiver = devices.get(controller)
            candidates = ([receiver] if receiver else []) if controller else devices.values()
            target = next((hub for hub in host.usb_hub_targets(candidates).values() if hub.key == key),None)
            if receiver and target and not host.dedicated_usb_hub(target.path,receiver.path):
                if action != 'enable' or not confirmed:
                    raise ValueError('The USB hub is shared. Only its per-controller wake permission can be disabled.')
        if target is None or target.usb is None or target.value is None:
            raise ValueError(f'Refresh devices and select a {label} with a verified USB wake control.')
        if action == 'enable' and target.status not in ('Enabled', 'Disabled'):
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
            target = host.usb_targets(host.gamepad_inputs(),{},discover=True).get(key)
        if target is None or target.usb is None or target.value is None:
            raise ValueError('Reconnect the USB controller or receiver and refresh its wake identity.')
        identity, path, current, summary = target.usb, target.path, target.value, target.remembered()
    if controller and path != target.path:
        raise ValueError('The USB hub changed before its wake setting could be applied.')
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


def privileged_usb_command(key, action, *, controller=None, confirmed=False):
    cmd = ['/usr/bin/sudo', '--', '/usr/bin/python3', '-I', '-B', str(Path(__file__).resolve()),
           '--usb', key, action]
    if controller:
        cmd.extend(['--controller',controller])
    if confirmed:
        cmd.append('--confirm-shared')
    return cmd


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
    mode.add_argument('--desktop-hub', nargs=2, metavar=('CONTROLLER', 'ACTION'))
    mode.add_argument('--bluetooth', nargs=2, metavar=('DEVICE', 'ACTION'))
    parser.add_argument('--controller')
    parser.add_argument('--confirm-shared',action='store_true')
    opts = parser.parse_args()
    key, action = opts.usb or opts.desktop_usb or opts.desktop_hub or opts.bluetooth
    valid_target = key.startswith('bt-') if opts.bluetooth else key.startswith(('usb-', 'adapter-', 'hub-'))
    if not KEY.fullmatch(key) or not valid_target or action not in ('enable', 'disable', 'restore'):
        parser.error('Invalid controller wake operation')
    if opts.controller and (not opts.usb or not key.startswith('hub-') or
                            not KEY.fullmatch(opts.controller) or not opts.controller.startswith('usb-')):
        parser.error('Invalid controller link for USB hub wake')
    try:
        if opts.usb:
            uid = os.environ.get('SUDO_UID', '')
            if os.geteuid() != 0 or not uid.isdecimal() or int(uid) == 0:
                raise ValueError('USB wake changes require authorization from the desktop user through sudo.')
            message = change_usb(Host(),int(uid),key,action,controller=opts.controller,confirmed=opts.confirm_shared)
        elif os.geteuid() != 0:
            from release_manager import installation_lock
            with installation_lock():
                if opts.desktop_usb:
                    return subprocess.run(privileged_usb_command(key, action)).returncode
                host, home = Host(), Path.home()
                if opts.desktop_hub:
                    row = next((row for row in inventory(host,home)['devices'] if row['id'] == key and row['hubWake']),None)
                    if row is None:
                        raise ValueError('Reconnect the receiver and refresh its USB hub association.')
                    message = change_controller_hub_wake(home,row,action,confirmed=opts.confirm_shared,interactive=True)
                else:
                    message = change_bluetooth(host,home,key,action,elevated=True)
        else:
            raise ValueError('Run this wake operation as the desktop user.')
        print(message, flush=True)
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f'Wake-on-Controller: {exc}', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
