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

import manager as bcm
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

    def __init__(self, *, local=False):
        self.lock = threading.Condition()
        self.cursor = str(secrets.randbits(64))
        self.initial_cursor = int(self.cursor)
        self.hotplug_cursor = self.cursor
        self.closed = False
        self.local = local
        self.recent = {}
        self.slots = threading.BoundedSemaphore(4)
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), 'Cannot watch Manager configuration')
        self.add = libc.inotify_add_watch
        self.add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.interests = {
            bcm.CONF: {'controllers','displays.json','hotkeys.json','preferences.json',
                      'custom-actions.json','action-aliases.json','ssh-aliases.json','action-favorites.json',
                      'remote-controller-preference.json','components.json','version',
                      'wake-on-lan.json','wake-on-lan-observed.json','component-state.json',
                      'file-transfer-changes.json', access.DEVICES.name},
            bcm.UNIVERSAL_CONF: {'steam.json','generic.json'},
            bcm.BIN.parent: {bcm.BIN.name,bcm.CUSTOM_BIN.name},
            bcm.BIN: None, bcm.CUSTOM_BIN: None,
        }
        if local:
            self.interests[bcm.CONF].update({'file-transfer-progress.json','manager-ui.json',
                                            'remote-settings.json','remote-stream-layout.json','remote-paused.json','wake-bluetooth.json',
                                            'controller-wake-devices.json','wake-session-switch.json'})
            systemd = bcm.HOME/'.config/systemd/user'
            self.interests[systemd] = {'default.target.wants'}
            self.interests[systemd/'default.target.wants'] = None
        # Keep a watch above the settings root so first install and Complete
        # Cleanup can create a new directory without stranding the old watch.
        self.interests.setdefault(bcm.HOME,set()).update({'.bashrc', '.config'})
        self.interests.setdefault(bcm.CONF.parent,set()).add(bcm.CONF.name)
        config_home = Path(os.environ.get('XDG_CONFIG_HOME') or bcm.HOME/'.config')
        data_home = Path(os.environ.get('XDG_DATA_HOME') or bcm.HOME/'.local/share')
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
        pipes = ()
        try:
            self.watch_directories()
            pipes = self.stop_read, self.stop_write = os.pipe()
            self.worker = threading.Thread(target=self.monitor, daemon=True)
            self.worker.start()
        except Exception:
            for fd in (self.fd, *pipes):
                os.close(fd)
            if self.drm_socket is not None:
                self.drm_socket.close()
            raise

    def watch_directories(self):
        for path, names in self.interests.items():
            # Close-write, move, create and delete, including atomic replacements.
            wd = self.add(self.fd, os.fsencode(path), 0x00000fc8)
            if wd >= 0:
                self.watches[wd] = path,names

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
            affected = set()
            if self.drm_socket in ready:
                try:
                    packet, sender = self.drm_socket.recvfrom(16384)
                    changed = hotplug = self.drm_change(packet, sender)
                    if hotplug:
                        affected.add('hardware')
                    elif self.local and bcm.wake_on_controller.controller_uevent(packet,sender):
                        changed = True
                        affected.add('controller-hardware')
                    elif self.local and sender[0] == 0 and any(
                            subsystem in packet.split(b'\0') for subsystem in
                            (b'SUBSYSTEM=sound',b'SUBSYSTEM=bluetooth',b'SUBSYSTEM=net')):
                        changed = True
                        affected.add('hardware')
                except OSError:
                    changed = hotplug = True
                    affected.add('*')
            if self.fd in ready:
                data = os.read(self.fd, 65536)
                pos = 0
                while pos < len(data):
                    wd, mask, _, size = self.events.unpack_from(data, pos)
                    pos += self.events.size
                    name = os.fsdecode(data[pos:pos+size].split(b'\0',1)[0])
                    pos += size
                    path,names = self.watches.get(wd,(None,None))
                    if mask & 0x4000 or names is None or name in names:
                        changed = True
                        if mask & 0x4000 or path is None:
                            affected.add('*')
                        elif ((path == bcm.CONF.parent and name == bcm.CONF.name) or
                              (path == bcm.HOME and name == '.config')):
                            affected.add('*')
                        elif path in (bcm.CONF,bcm.UNIVERSAL_CONF):
                            affected.add(name if names and name in names else '*')
                        elif 'systemd' in path.parts:
                            affected.add('services')
                        elif path.name == 'kscreen' or name in ('kwinoutputconfig.json','kscreen'):
                            affected.add('hardware')
                        else:
                            affected.add('actions')
                if changed:
                    self.watch_directories()
            if changed:
                with self.lock:
                    self.cursor = str(int(self.cursor) + 1)
                    if self.local:
                        self.recent.update(dict.fromkeys(affected,int(self.cursor)))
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

    def local_changes(self, cursor):
        current = self.wait(cursor) if cursor else self.cursor
        if current is None:
            return None
        with self.lock:
            if not cursor or not self.initial_cursor <= int(cursor) <= int(self.cursor):
                keys = ['*']
            else:
                keys = sorted(key for key,revision in self.recent.items() if revision > int(cursor))
            return {'cursor':self.cursor, 'keys':keys}

    def close(self):
        with self.lock:
            if self.closed:
                return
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
        'controllers': {kind: {bcm.remote_controller_id(kind, row): only(CONTROLLER_FIELDS, row)
                               for row in bcm.controller_bindings(kind)} for kind in bcm.CONTROLLER_KINDS},
        'keyboard': {row['id']: only(KEYBOARD_FIELDS, row) for row in bcm.get_hotkeys()['bindings']},
        'displays': display_profiles(bcm.get_screens()['doc']),
        'preferred': bcm.preferred_controller(),
        'controllerSync': access.read(PREFERENCE, {}).get('sync', True),
        'favorites': bcm.action_favorites(),
    }


def revision(document):
    raw = json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def catalog_stamp():
    paths = (bcm.ALIASES.MANIFEST, bcm.ALIASES.PREFERENCES, bcm.custom_actions_path(),
             bcm.BIN, bcm.CUSTOM_BIN, bcm.HOME/'.bashrc', bcm.CONF/'components.json',
             bcm.CONF/'component-state.json')
    marks = []
    for path in paths:
        try:
            info = path.stat()
            marks.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        except FileNotFoundError:
            marks.append(None)
    return revision([bcm.APP_VERSION, marks])


def version_info(device):
    with bcm.controller_config_lock():
        return {'revision': revision(model()), 'catalogStamp': catalog_stamp(),
                'receipt': access.read(RECEIPTS, {}).get(device)}


def catalog():
    """Publish safe command references without copying fixed custom argv to a device."""
    aliases = bcm.get_aliases()
    ssh = bcm.ssh_command_catalog(aliases)['groups']
    menu = {entry['id']: entry for group in bcm.actions_test_catalog(ssh)['groups'] for entry in group['entries']}
    alias_targets = {row['name']:row['target'] for row in aliases['aliases']}
    for group in ssh:
        for entry in group['entries']:
            descriptor = alias_targets.get(entry['name'],'') if group['id'] == 'aliases' else ''
            entry['custom'] = group['id'] == 'custom' or descriptor.startswith('custom:')
            if entry['component'] == 'clipboard':
                if descriptor:
                    _, _, *arguments = bcm.ALIASES.target_descriptor(descriptor)
                else:
                    _, *arguments = bcm.shlex.split(entry['command'])
                operation = arguments[0] if arguments else ''
                entry['clipboard'] = {'':'insert','--text':'insert','--read':'read','--copy':'copy-selection',
                                      '--paste':'paste-pc','--probe':'probe'}.get(operation)
            entry['runnable'] = (entry['id'] in menu and entry['component'] != 'clipboard' and
                                 entry['name'] != 'Edit layouts on PC')
            entry['confirm'] = 'EXECUTE' if (entry['risk'] or entry['custom'] or menu.get(entry['id'], {}).get('highRisk')) else ''
            if entry['custom'] and group['id'] == 'custom':
                entry['command'] = entry.get('shortCommand') or ''
    supported = bcm.supported_actions()
    return {'groups': ssh, 'aliases': aliases['aliases'], 'targets': aliases['targets'],
            'selectable': bcm.selectable_actions(), 'supported': supported,
            'minHoldMs': {action: bcm.CONTROLLER.minimum_hold_ms(action) for action in supported}}


def snapshot(device=None):
    with bcm.controller_config_lock():
        recover()
        config = model()
        defaults = {}
        for kind in bcm.CONTROLLER_KINDS:
            doc = json.loads(bcm.controller_path(kind)[1].read_text())
            rows = doc['bindings'] if kind == 'steam' else doc['profiles'][kind]
            defaults[kind] = {bcm.remote_controller_id(kind, row): only(CONTROLLER_FIELDS, row) for row in rows}
        return {'protocol': 1, 'manager': bcm.APP_VERSION, 'configuration': config,
                'revision': revision(config), 'catalogStamp': catalog_stamp(),
                'receipt': access.read(RECEIPTS, {}).get(device),
                'catalog': catalog(), 'defaults': defaults,
                'components':{**bcm.installed_components(),'controllers':bcm.installed_universal()},
                'controllers': {kind: {'label': bcm.CONTROLLER_LABELS[kind],
                                      'buttons': list(bcm.CONTROLLER.STEAM_BUTTONS if kind == 'steam' else bcm.CONTROLLER.GENERIC_BUTTONS)}
                                for kind in bcm.CONTROLLER_KINDS},
                'glyphs': bcm.controller_glyphs()}


def strict(obj, fields, limit=None):
    if (not isinstance(obj, dict) or set(obj) - fields or
            (limit is not None and len(obj) > limit)):
        raise ValueError('Invalid configuration fields')


def clean_controllers(doc, source):
    result = {}
    seen = {}
    if not isinstance(doc, dict) or set(doc) != set(bcm.CONTROLLER_KINDS):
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
    return {'steam': bcm.controller_path('steam')[0], 'generic': bcm.controller_path('xbox')[0],
            'hotkeys': bcm.CONF / 'hotkeys.json', 'displays': bcm.CONF / 'displays.json',
            'preferences': bcm.PREFERRED_CONTROLLER_FILE, 'sync': PREFERENCE,
            'aliases': bcm.ALIASES.MANIFEST, 'receipts': RECEIPTS,
            'favorites': bcm.CONF/'action-favorites.json'}


def copy_files():
    originals = {}
    for key, path in files().items():
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError('Configuration paths must be regular files')
        originals[key] = base64.b64encode(path.read_bytes()).decode() if path.exists() else None
    return {'files': originals, 'links': sorted(bcm.ALIASES._previous_aliases())}


def restore(previous):
    links = set(previous['links'])
    current = bcm.ALIASES._previous_aliases()
    for name in current - links:
        if bcm.ALIASES._owned_link(name):
            (bcm.BIN / name).unlink()
    for name in links:
        path = bcm.BIN / name
        if not path.exists() and not path.is_symlink():
            path.symlink_to('bcm-action')
    for key, path in files().items():
        if key == 'favorites' and key not in previous['files']:
            continue
        data = previous['files'][key]
        if data is None:
            path.unlink(missing_ok=True)
        else:
            bcm.release_manager._atomic_bytes(path, base64.b64decode(data), 0o600)
    bcm.refresh_changed_controller_readers(bcm.CONTROLLER_KINDS, strict=False)


def sync_directories(*directories):
    for directory in set(directories):
        if directory.is_dir():
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def finish_transaction():
    sync_directories(bcm.BIN, *(path.parent for path in files().values()))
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
    with bcm.controller_config_lock():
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
        if not isinstance(after, dict) or set(after) - {'favorites'} != set(before) - {'favorites'}:
            raise ValueError('Incomplete configuration')
        # Older clients omit favorites when applying a configuration.
        after = {**after, 'favorites':after.get('favorites',before['favorites'])}
        source = request.get('syncSource')
        rows = clean_controllers(after['controllers'], source)
        if (after['preferred'] not in bcm.CONTROLLER_KINDS or type(after['controllerSync']) is not bool or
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
                bcm.DISPLAY_AUDIO.validate_audio_config(profile['audio'])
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
                bcm.save_screens({'version': 1, 'profiles': after['displays']})
            if source:
                bcm.save_controller_synchronized(source, rows[source])
            else:
                for kind in changed:
                    bcm.save_controller(kind, rows[kind], restart_reader=False)
            if before['keyboard'] != after['keyboard']:
                hotkeys = {'version': 2, 'bindings': list(after['keyboard'].values())}
                bcm.validate_hotkeys(hotkeys)
                old_combos = {(row['key'], frozenset(row['modifiers'])) for row in before['keyboard'].values()
                              if row.get('enabled', True)}
                edits = [row for row in hotkeys['bindings'] if (row['key'], frozenset(row['modifiers'])) not in old_combos]
                conflicts = bcm.keyboard_conflicts({'bindings': edits})
                if conflicts:
                    raise ValueError('KDE already uses ' + conflicts[0]['combination'])
                bcm.save_hotkeys(hotkeys)
            if before['displays'] != after['displays']:
                lost = {row['action'] for group in (*rows.values(), after['keyboard'].values())
                        for row in group if row['action'].startswith('target:profile:')} - bcm.aliased_target_ids()
                if lost:
                    raise ValueError('Reassign mappings that use the removed display profiles')
            if before['preferred'] != after['preferred']:
                bcm.set_preferred_controller(after['preferred'])
            if before['controllerSync'] != after['controllerSync']:
                access.write(PREFERENCE, {'sync': after['controllerSync']})
            if before['favorites'] != after['favorites']:
                bcm.save_action_favorites(after['favorites'])
            if changed and not source:
                bcm.refresh_changed_controller_readers(changed)
            receipts = {key: value for key, value in receipts.items() if key in access.devices()}
            receipts[device] = transaction
            access.write(RECEIPTS, receipts)
            finish_transaction()
        except Exception:
            recover()
            raise
        return snapshot(device)
