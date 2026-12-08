"""Revision-checked adapter for the Manager's canonical configuration files."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import select
import socket
import struct
import threading
from pathlib import Path

import manager as bsm
import remote_access as access

CONTROLLER_FIELDS = {'name', 'buttons', 'action', 'hold_ms', 'cooldown_ms', 'enabled', 'sync_id'}
KEYBOARD_FIELDS = {'id', 'name', 'key', 'modifiers', 'action', 'enabled'}
OUTPUT_FIELDS = {'enabled', 'primary', 'mode', 'scale', 'orientation', 'hdr', 'position'}
JOURNAL = access.ROOT / 'remote-transaction.json'
BACKUP = access.ROOT / 'remote-last-backup.json'
PREFERENCE = access.ROOT / 'remote-controller-preference.json'
RECEIPTS = access.ROOT / 'remote-receipts.json'


class ConfigurationChanges:
    """Notify connected phones when any interface writes a shared configuration file."""
    events = struct.Struct('iIII')

    def __init__(self):
        self.lock = threading.Condition()
        self.cursor = str(secrets.randbits(64))
        self.hotplug_cursor = self.cursor
        self.closed = False
        self.slots = threading.BoundedSemaphore(4)
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), 'Cannot watch Manager configuration')
        self.add = libc.inotify_add_watch
        self.add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.interests = {
            bsm.CONF: {'controllers','displays.json','hotkeys.json','preferences.json',
                      'custom-actions.json','action-aliases.json','ssh-aliases.json',
                      'remote-controller-preference.json','components.json','version',
                      'wake-on-lan.json','wake-on-lan-observed.json'},
            bsm.UNIVERSAL_CONF: {'steam.json','generic.json'},
            bsm.BIN.parent: {bsm.BIN.name,bsm.CUSTOM_BIN.name},
            bsm.BIN: None, bsm.CUSTOM_BIN: None,
        }
        config_home = Path(os.environ.get('XDG_CONFIG_HOME') or bsm.HOME/'.config')
        data_home = Path(os.environ.get('XDG_DATA_HOME') or bsm.HOME/'.local/share')
        self.interests.setdefault(config_home,set()).update({'kwinoutputconfig.json','kscreen'})
        self.interests[data_home/'kscreen'] = None
        self.drm_socket = None
        try:
            uevents = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC,
                                     getattr(socket, 'NETLINK_KOBJECT_UEVENT', 15))
        except OSError:
            pass
        else:
            try:
                uevents.bind((0, 1))
            except OSError:
                uevents.close()
            else:
                self.drm_socket = uevents
        self.watches = {}
        try:
            self.watch_directories()
            self.stop_read, self.stop_write = os.pipe()
            self.worker = threading.Thread(target=self.monitor, daemon=True)
            self.worker.start()
        except Exception:
            os.close(self.fd)
            if self.drm_socket is not None:
                self.drm_socket.close()
            raise

    def watch_directories(self):
        for path, names in self.interests.items():
            # Close-write, move, create and delete, including atomic replacements.
            wd = self.add(self.fd, os.fsencode(path), 0x00000fc8)
            if wd >= 0:
                self.watches[wd] = names

    @staticmethod
    def drm_change(packet, sender):
        fields = packet.split(b'\0')
        return sender[0] == 0 and b'SUBSYSTEM=drm' in fields and (
            b'HOTPLUG=1' in fields or b'ACTION=add' in fields or b'ACTION=remove' in fields)

    def monitor(self):
        inputs = [self.fd, self.stop_read]
        if self.drm_socket is not None:
            inputs.append(self.drm_socket)
        while True:
            ready, _, _ = select.select(inputs, [], [])
            if self.stop_read in ready:
                return
            changed = hotplug = False
            if self.drm_socket in ready:
                try:
                    packet, sender = self.drm_socket.recvfrom(16384)
                    changed = hotplug = self.drm_change(packet, sender)
                except OSError:
                    changed = hotplug = True  # A dropped event requires a new inventory.
            if self.fd in ready:
                data = os.read(self.fd, 65536)
                pos = 0
                while pos < len(data):
                    wd, mask, _, size = self.events.unpack_from(data, pos)
                    pos += self.events.size
                    name = os.fsdecode(data[pos:pos+size].split(b'\0',1)[0])
                    pos += size
                    names = self.watches.get(wd)
                    if mask & 0x4000 or names is None or name in names:
                        changed = True
                if changed:
                    self.watch_directories()
            if changed:
                with self.lock:
                    self.cursor = str(int(self.cursor) + 1)
                    if hotplug:
                        self.hotplug_cursor = self.cursor
                    self.lock.notify_all()

    def wait(self, cursor):
        if not self.slots.acquire(blocking=False):
            return None
        try:
            with self.lock:
                self.lock.wait_for(lambda: self.closed or self.cursor != cursor, timeout=55)
                return None if self.closed else self.cursor
        finally:
            self.slots.release()

    def close(self):
        with self.lock:
            self.closed = True
            self.lock.notify_all()
        os.write(self.stop_write,b'x')
        self.worker.join()
        if self.drm_socket is not None:
            self.drm_socket.close()
        for fd in (self.fd, self.stop_read, self.stop_write):
            os.close(fd)


def only(fields, row):
    return {name: value for name, value in row.items() if name in fields}


def display_profiles(doc):
    return {name: only({'description', 'audio'}, profile) | {
        'outputs': {output: only(OUTPUT_FIELDS, options) for output, options in profile['outputs'].items()}
    } for name, profile in doc['profiles'].items()}


def model():
    return {
        'controllers': {kind: {bsm.remote_controller_id(kind, row): only(CONTROLLER_FIELDS, row)
                               for row in bsm.controller_bindings(kind)} for kind in bsm.CONTROLLER_KINDS},
        'keyboard': {row['id']: only(KEYBOARD_FIELDS, row) for row in bsm.get_hotkeys()['bindings']},
        'displays': display_profiles(bsm.get_screens()['doc']),
        'preferred': bsm.preferred_controller(),
        'controllerSync': access.read(PREFERENCE, {}).get('sync', True),
    }


def revision(document):
    raw = json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def catalog_stamp():
    paths = (bsm.ALIASES.MANIFEST, bsm.ALIASES.PREFERENCES, bsm.custom_actions_path(),
             bsm.BIN, bsm.CUSTOM_BIN, bsm.HOME/'.bashrc', bsm.CONF/'components.json')
    marks = []
    for path in paths:
        try:
            info = path.stat()
            marks.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        except FileNotFoundError:
            marks.append(None)
    return revision([bsm.APP_VERSION, marks])


def version_info(device):
    with bsm.controller_config_lock():
        return {'revision': revision(model()), 'catalogStamp': catalog_stamp(),
                'receipt': access.read(RECEIPTS, {}).get(device)}


def catalog():
    """Publish safe command references without copying fixed custom argv to a device."""
    ssh = bsm.ssh_command_catalog()['groups']
    menu = {entry['id']: entry for group in bsm.actions_test_catalog(ssh)['groups'] for entry in group['entries']}
    aliases = bsm.get_aliases()
    alias_targets = {row['name']:row['target'] for row in aliases['aliases']}
    for group in ssh:
        for entry in group['entries']:
            descriptor = alias_targets.get(entry['name'],'') if group['id'] == 'aliases' else ''
            entry['custom'] = group['id'] == 'custom' or descriptor.startswith('custom:')
            if entry['component'] == 'clipboard':
                if descriptor:
                    _, _, *arguments = bsm.ALIASES.target_descriptor(descriptor)
                else:
                    _, *arguments = bsm.shlex.split(entry['command'])
                operation = arguments[0] if arguments else ''
                entry['clipboard'] = {'':'insert','--text':'insert','--read':'read','--copy':'copy-selection',
                                      '--paste':'paste-pc','--probe':'probe'}.get(operation)
            entry['runnable'] = (entry['id'] in menu and entry['component'] != 'clipboard' and
                                 entry['name'] != 'Edit layouts on PC')
            entry['confirm'] = 'EXECUTE' if (entry['risk'] or entry['custom'] or menu.get(entry['id'], {}).get('highRisk')) else ''
            if entry['custom'] and group['id'] == 'custom':
                entry['command'] = entry.get('shortCommand') or ''
    supported = bsm.supported_actions()
    return {'groups': ssh, 'aliases': aliases['aliases'], 'targets': aliases['targets'],
            'selectable': bsm.selectable_actions(), 'supported': supported,
            'minHoldMs': {action: bsm.CONTROLLER.minimum_hold_ms(action) for action in supported}}


def snapshot(device=None):
    with bsm.controller_config_lock():
        recover()
        config = model()
        defaults = {}
        for kind in bsm.CONTROLLER_KINDS:
            doc = json.loads(bsm.controller_path(kind)[1].read_text())
            rows = doc['bindings'] if kind == 'steam' else doc['profiles'][kind]
            defaults[kind] = {bsm.remote_controller_id(kind, row): only(CONTROLLER_FIELDS, row) for row in rows}
        return {'protocol': 1, 'manager': bsm.APP_VERSION, 'configuration': config,
                'revision': revision(config), 'catalogStamp': catalog_stamp(),
                'receipt': access.read(RECEIPTS, {}).get(device),
                'catalog': catalog(), 'defaults': defaults,
                'components':{**bsm.installed_components(),'controllers':bsm.installed_universal()},
                'controllers': {kind: {'label': bsm.CONTROLLER_LABELS[kind],
                                      'buttons': list(bsm.CONTROLLER.STEAM_BUTTONS if kind == 'steam' else bsm.CONTROLLER.GENERIC_BUTTONS)}
                                for kind in bsm.CONTROLLER_KINDS},
                'glyphs': bsm.controller_glyphs()}


def strict(obj, fields, limit=None):
    if (not isinstance(obj, dict) or set(obj) - fields or
            (limit is not None and len(obj) > limit)):
        raise ValueError('Invalid configuration fields')


def clean_controllers(doc, source):
    result = {}
    seen = {}
    if not isinstance(doc, dict) or set(doc) != set(bsm.CONTROLLER_KINDS):
        raise ValueError('Four controller profiles are required')
    for kind, entries in doc.items():
        if not isinstance(entries, dict) or len(entries) > 80:
            raise ValueError('Maximum 80 controller bindings per profile')
        result[kind] = []
        for key, row in entries.items():
            strict(row, CONTROLLER_FIELDS)
            if (not re.fullmatch(r'[0-9a-f]{32}', key) or not isinstance(row.get('buttons'), list) or
                    not all(isinstance(button, str) for button in row['buttons']) or
                    not isinstance(row.get('action'), str) or
                    not isinstance(row.get('name', ''), str) or len(row.get('name', '')) > 70 or
                    any(ord(c) < 32 or ord(c) == 127 for c in row.get('name', '')) or
                    not isinstance(row.get('enabled', True), bool)):
                raise ValueError('Invalid controller binding')
            uid = row.get('sync_id')
            if uid is not None and (not isinstance(uid, str) or not re.fullmatch(r'[0-9a-f]{32}', uid) or
                                    (kind != source and seen.setdefault(uid, row['action']) != row['action'])):
                raise ValueError('Conflicting synchronized mapping identity')
            result[kind].append({**row, 'remote_id': key})
    return result


def files():
    return {'steam': bsm.controller_path('steam')[0], 'generic': bsm.controller_path('xbox')[0],
            'hotkeys': bsm.CONF / 'hotkeys.json', 'displays': bsm.CONF / 'displays.json',
            'preferences': bsm.PREFERRED_CONTROLLER_FILE, 'sync': PREFERENCE,
            'aliases': bsm.ALIASES.MANIFEST, 'receipts': RECEIPTS}


def copy_files():
    originals = {}
    for key, path in files().items():
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError('Configuration paths must be regular files')
        originals[key] = base64.b64encode(path.read_bytes()).decode() if path.exists() else None
    return {'files': originals, 'links': sorted(bsm.ALIASES._previous_aliases())}


def restore(previous):
    links = set(previous['links'])
    current = bsm.ALIASES._previous_aliases()
    for name in current - links:
        if bsm.ALIASES._owned_link(name):
            (bsm.BIN / name).unlink()
    for name in links:
        path = bsm.BIN / name
        if not path.exists() and not path.is_symlink():
            path.symlink_to('bsm-action')
    for key, path in files().items():
        data = previous['files'][key]
        if data is None:
            path.unlink(missing_ok=True)
        else:
            bsm.release_manager._atomic_bytes(path, base64.b64decode(data), 0o600)
    bsm.refresh_changed_controller_readers(bsm.CONTROLLER_KINDS, strict=False)


def sync_directories(*directories):
    for directory in set(directories):
        if directory.is_dir():
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def finish_transaction():
    sync_directories(bsm.BIN, *(path.parent for path in files().values()))
    JOURNAL.unlink()
    sync_directories(JOURNAL.parent)


def recover():
    previous = access.read(JOURNAL, None)
    if previous is not None:
        restore(previous)
        finish_transaction()


class RevisionConflict(Exception):
    pass


def apply(request, device):
    with bsm.controller_config_lock():
        recover()
        strict(request, {'revision', 'configuration', 'syncSource', 'transaction'})
        before = model()
        transaction = request.get('transaction')
        if not isinstance(transaction, str) or not re.fullmatch(r'[0-9a-f]{32}', transaction):
            raise ValueError('A synchronization ID is required')
        receipts = access.read(RECEIPTS, {})
        if receipts.get(device) == transaction:
            return snapshot(device)
        if request.get('revision') != revision(before):
            raise RevisionConflict
        after = request.get('configuration')
        if not isinstance(after, dict) or set(after) != set(before):
            raise ValueError('Incomplete configuration')
        source = request.get('syncSource')
        rows = clean_controllers(after['controllers'], source)
        if (after['preferred'] not in bsm.CONTROLLER_KINDS or type(after['controllerSync']) is not bool or
                not isinstance(after['keyboard'], dict) or len(after['keyboard']) > 64 or
                not isinstance(after['displays'], dict) or len(after['displays']) > 10):
            raise ValueError('Invalid configuration')
        for key, row in after['keyboard'].items():
            strict(row, KEYBOARD_FIELDS)
            if row.get('id') != key:
                raise ValueError('Invalid keyboard identity')
        for name, profile in after['displays'].items():
            strict(profile, {'description', 'outputs', 'audio'})
            if not isinstance(profile.get('description', ''), str) or len(profile.get('description', '')) > 300:
                raise ValueError('Invalid display description')
            if 'audio' in profile:
                bsm.DISPLAY_AUDIO.validate_audio_config(profile['audio'])
            outputs = profile.get('outputs')
            if not isinstance(outputs, dict) or len(outputs) > 32:
                raise ValueError('Invalid display outputs')
            for options in outputs.values():
                strict(options, OUTPUT_FIELDS)
        changed = [kind for kind in rows if before['controllers'][kind] != after['controllers'][kind]]
        if source is not None and (changed != [source] or not after['controllerSync']):
            raise ValueError('Choose a single changed controller for cross-controller synchronization')
        previous = copy_files()
        access.write(BACKUP, previous)
        access.write(JOURNAL, previous)
        sync_directories(JOURNAL.parent)
        try:
            if before['displays'] != after['displays']:
                bsm.save_screens({'version': 1, 'profiles': after['displays']})
            if source:
                bsm.save_controller_synchronized(source, rows[source])
            else:
                for kind in changed:
                    bsm.save_controller(kind, rows[kind], restart_reader=False)
            if before['keyboard'] != after['keyboard']:
                hotkeys = {'version': 2, 'bindings': list(after['keyboard'].values())}
                bsm.validate_hotkeys(hotkeys)
                old_combos = {(row['key'], frozenset(row['modifiers'])) for row in before['keyboard'].values()
                              if row.get('enabled', True)}
                edits = [row for row in hotkeys['bindings'] if (row['key'], frozenset(row['modifiers'])) not in old_combos]
                conflicts = bsm.keyboard_conflicts({'bindings': edits})
                if conflicts:
                    raise ValueError('KDE already uses ' + conflicts[0]['combination'])
                bsm.save_hotkeys(hotkeys)
            if before['displays'] != after['displays']:
                lost = {row['action'] for group in (*rows.values(), after['keyboard'].values())
                        for row in group if row['action'].startswith('target:profile:')} - bsm.aliased_target_ids()
                if lost:
                    raise ValueError('Reassign mappings that use the removed display profiles')
            if before['preferred'] != after['preferred']:
                bsm.set_preferred_controller(after['preferred'])
            if before['controllerSync'] != after['controllerSync']:
                access.write(PREFERENCE, {'sync': after['controllerSync']})
            if changed and not source:
                bsm.refresh_changed_controller_readers(changed)
            receipts = {key: value for key, value in receipts.items() if key in access.devices()}
            receipts[device] = transaction
            access.write(RECEIPTS, receipts)
            finish_transaction()
        except Exception:
            recover()
            raise
        return snapshot(device)
