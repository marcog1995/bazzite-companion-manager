"""Configure Magic Packet wake on an active NetworkManager Ethernet profile."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path

import bcm_paths
import re
import shutil
import subprocess
import sys
import time

from wake_on_controller import PermissionNeeded, command, load_json, read_text, save_text, locked_directory

NMCLI = '/usr/bin/nmcli'
WOL = '802-3-ethernet.wake-on-lan'
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
IFACE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
MAC = re.compile(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', re.I)
FLAGS = re.compile(r'[pumbagsf]+|d')
ERRORS = (OSError, ValueError, subprocess.TimeoutExpired)


@dataclass(frozen=True)
class Profile:
    uuid: str
    interface: str
    mac: str


class Host:
    def __init__(self, sysfs=Path('/sys/class/net')):
        self.sysfs = sysfs
        self.ethtool = shutil.which('ethtool', path='/usr/sbin:/usr/bin')

    def nm(self, *args, write=False):
        try:
            return command(NMCLI, '--wait', '6', *args)
        except PermissionNeeded:
            if not write:
                raise
            return command('/usr/bin/sudo', '--', NMCLI, '--wait', '6', *args, interactive=True)

    def profiles(self):
        result = self.nm('--terse', '--escape', 'no', '--fields', 'UUID,TYPE,DEVICE',
                         'connection', 'show', '--active')
        profiles = {}
        for line in result.splitlines():
            parts = line.split(':', 2)
            if len(parts) != 3:
                continue
            uuid, kind, interface = parts
            if kind not in ('802-3-ethernet', 'ethernet') or not UUID.fullmatch(uuid) or not IFACE.fullmatch(interface):
                continue
            path = self.sysfs/interface
            if not (path/'device').is_dir() or (path/'wireless').exists() or read_text(path/'type') != '1':
                continue
            mac = read_text(path/'address') or ''
            if MAC.fullmatch(mac):
                profiles[uuid] = Profile(uuid, interface, mac.upper())
        return profiles

    def connection_ids(self):
        return set(self.nm('--get-values', 'UUID', 'connection', 'show').splitlines())

    def mode(self, uuid):
        mode = self.nm('--escape', 'no', '--get-values', WOL, 'connection', 'show', 'uuid', uuid).strip()
        if not re.fullmatch(r'[a-z0-9 ,_-]+', mode):
            raise ValueError('NetworkManager returned an unknown Wake-on-LAN profile setting.')
        return mode

    def set_mode(self, uuid, mode):
        self.nm('connection', 'modify', 'uuid', uuid, WOL, mode, write=True)
        if self.mode(uuid) != mode:
            raise ValueError('NetworkManager did not save the requested Wake-on-LAN setting.')

    def device_flags(self, profile):
        if not self.ethtool:
            raise ValueError('The host needs ethtool to check Ethernet wake support.')
        try:
            return ethernet_flags(command(self.ethtool, profile.interface))
        except ValueError:
            # ethtool can report an unprivileged partial response with exit 0.
            pass
        return ethernet_flags(command('/usr/bin/sudo', '--', self.ethtool, profile.interface, interactive=True))

    def apply_mode(self, profile, mode):
        if self.profiles().get(profile.uuid) != profile:
            raise ValueError('The Ethernet connection changed. Refresh and retry.')
        self.nm('device', 'modify', profile.interface, WOL, mode, write=True)

    def restore_flags(self, profile, flags):
        if self.profiles().get(profile.uuid) != profile:
            raise ValueError('The Ethernet connection changed before its wake policy could be restored.')
        command('/usr/bin/sudo', '--', self.ethtool, '-s', profile.interface, 'wol', flags, interactive=True)
        if self.device_flags(profile)[1] != flags:
            raise ValueError('The network driver did not restore the previous wake policy.')


def ethernet_flags(output):
    fields = dict(line.strip().split(': ', 1) for line in output.splitlines()
                  if line.lstrip().startswith(('Supports Wake-on: ', 'Wake-on: ')))
    supported, current = fields.get('Supports Wake-on', ''), fields.get('Wake-on', '')
    if not FLAGS.fullmatch(supported) or not FLAGS.fullmatch(current):
        raise ValueError('The Ethernet driver did not report Wake-on-LAN support.')
    return supported, current


def state_file(home):
    return bcm_paths.config_dir(home)/'wake-on-lan.json'


def records(home):
    data = load_json(state_file(home), {})
    if not isinstance(data, dict):
        raise ValueError('Invalid saved Wake-on-LAN preferences.')
    for uuid, record in data.items():
        if (not UUID.fullmatch(uuid) or not isinstance(record, dict)
                or not IFACE.fullmatch(record.get('interface', '')) or not MAC.fullmatch(record.get('mac', ''))
                or not re.fullmatch(r'[a-z0-9 ,_-]+', record.get('mode', ''))
                or not FLAGS.fullmatch(record.get('flags', ''))):
            raise ValueError('Invalid saved Wake-on-LAN preference.')
    return data


def write_records(home, data):
    path = state_file(home)
    if not data:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    save_text(path, json.dumps(data, indent=2) + '\n', 0o600)


def magic_configured(mode):
    return 'magic' in re.split(r'[, ]+', mode)


def profile_status(mode):
    if magic_configured(mode):
        return 'Enabled in profile'
    if mode == 'default':
        return 'System default'
    if mode == 'ignore':
        return 'Managed outside the profile'
    return 'Magic Packet disabled'


def inventory(home, host=None):
    host = host or Host()
    saved = records(home)
    diagnostics = []
    adapters = []
    try:
        active = host.profiles()
    except ERRORS as exc:
        active = {}
        diagnostics.append(f'NetworkManager could not list active Ethernet connections. {exc}')
    if not host.ethtool:
        diagnostics.append('ethtool is required to check and apply Ethernet wake on this host.')
    for uuid, profile in sorted(active.items(), key=lambda item: item[1].interface):
        try:
            mode = host.mode(uuid)
        except ERRORS as exc:
            diagnostics.append(f'{profile.interface}: {exc}')
            continue
        adapters.append({'id': uuid, 'interface': profile.interface, 'mac': profile.mac,
                         'state': profile_status(mode), 'canEnable': bool(host.ethtool),
                         'canRestore': uuid in saved})
    for uuid in saved.keys() - active.keys():
        item = saved[uuid]
        adapters.append({'id': uuid, 'interface': item['interface'], 'mac': item['mac'],
                         'state': 'Profile inactive', 'canEnable': False, 'canRestore': True})
    return {'adapters': adapters, 'diagnostics': diagnostics}


def verified_file(home):
    return state_file(home).with_name('wake-on-lan-observed.json')


def save_observation(home, profile, mode, flags):
    with locked_directory(state_file(home).parent):
        observations = load_json(verified_file(home), {})
        observations[profile.uuid] = {'interface':profile.interface,'mac':profile.mac,'mode':mode,
                                      'supported':'g' in flags[0],'enabled':'g' in flags[1],'checked':int(time.time())}
        save_text(verified_file(home),json.dumps(observations),0o600)


def public_inventory(host=None, *, home=None):
    """Read live Ethernet wake status without elevation or disclosing profile IDs."""
    host = host or Host()
    try:
        profiles = host.profiles()
    except ERRORS:
        return {'observed':False,'adapters':[]}
    history = load_json(verified_file(home or Path.home()), {})
    adapters = []
    for profile in sorted(profiles.values(),key=lambda entry:entry.interface):
        try:
            mode = host.mode(profile.uuid)
        except ERRORS:
            mode = None
        row = {'interface':profile.interface,'mac':profile.mac,'supported':None,'enabled':None,
               'profileMagic':magic_configured(mode) if mode is not None else None,'source':'unverified'}
        try:
            flags, current = ethernet_flags(command(host.ethtool,profile.interface)) if host.ethtool else ('','')
            if flags:
                row.update(supported='g' in flags,enabled='g' in current,source='driver')
        except ERRORS:
            pass
        old = history.get(profile.uuid,{})
        if (row['source'] == 'unverified' and mode is not None and
                (old.get('interface'),old.get('mac'),old.get('mode')) == (profile.interface,profile.mac,mode)):
            row.update(supported=old['supported'],enabled=old['enabled'],source='saved',checked=old['checked'])
        adapters.append(row)
    return {'observed':True,'adapters':adapters}



def enable(home, host, uuid):
    profile = host.profiles().get(uuid)
    if not profile:
        raise ValueError('Connect the Ethernet cable and select an active wired connection.')
    mode = host.mode(uuid)
    data = records(home)
    previous = data.get(uuid)
    supported, current = host.device_flags(profile)
    if 'g' not in supported:
        save_observation(home,profile,mode,(supported,current))
        raise ValueError('This Ethernet adapter does not support Magic Packet wake.')
    if magic_configured(mode):
        if 'g' in current:
            save_observation(home,profile,mode,(supported,current))
            return 'Magic Packet wake is enabled on this Ethernet connection.'
        host.apply_mode(profile, mode)
        verified = host.device_flags(profile)
        if 'g' not in verified[1]:
            raise ValueError('The network driver did not enable Magic Packet wake.')
        save_observation(home,profile,mode,verified)
        return 'Applied the saved Wake-on-LAN setting to this Ethernet connection.'
    if 's' in current:
        raise ValueError('An existing SecureOn policy protects this adapter. Configure its wake settings in NetworkManager.')
    data[uuid] = {'interface': profile.interface, 'mac': profile.mac, 'mode': mode, 'flags': current}
    write_records(home, data)
    try:
        host.set_mode(uuid, 'magic')
        host.apply_mode(profile, 'magic')
        verified = host.device_flags(profile)
        if 'g' not in verified[1]:
            raise ValueError('The network driver did not enable Magic Packet wake.')
    except ERRORS as exc:
        # Keep the prior setting available if NetworkManager saved the profile
        # but the cable, driver or applied connection changed during the job.
        if host.mode(uuid) != 'magic':
            if previous:
                data[uuid] = previous
            else:
                data.pop(uuid)
            write_records(home, data)
            raise
        return ('Magic Packet is saved in the Ethernet profile. '
                f'The driver setting could not be verified. {exc}')
    save_observation(home,profile,'magic',verified)
    return 'Magic Packet wake is enabled on this Ethernet connection and saved in its profile.'


def restore(home, host, uuid):
    data = records(home)
    record = data.get(uuid)
    if not record:
        return 'The previous Wake-on-LAN setting is already restored.'
    message = 'Previous Wake-on-LAN setting restored.'
    if uuid in host.connection_ids():
        current_mode = host.mode(uuid)
        if current_mode in ('magic', record['mode']):
            if current_mode != record['mode']:
                host.set_mode(uuid, record['mode'])
            profile = host.profiles().get(uuid)
            if profile and profile.mac == record['mac']:
                # Restore the previous active driver flags only while this
                # profile and its original Ethernet adapter are still in use.
                _, flags = host.device_flags(profile)
                if flags == 'g':
                    host.apply_mode(profile, record['mode'])
                    if host.device_flags(profile)[1] != record['flags']:
                        host.restore_flags(profile, record['flags'])
                save_observation(home,profile,record['mode'],host.device_flags(profile))
        else:
            message = 'The profile was changed outside the Manager. Its current Wake-on-LAN setting was kept.'
    else:
        message = 'The Ethernet profile was removed. Its saved Wake-on-LAN preference was cleared.'
    data.pop(uuid)
    write_records(home, data)
    return message


def cleanup(home):
    for uuid in records(home):
        print(restore(home, Host(), uuid), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('enable', 'restore'))
    parser.add_argument('profile', type=str)
    args = parser.parse_args()
    if not UUID.fullmatch(args.profile):
        parser.error('Choose an active Ethernet profile.')
    try:
        from release_manager import installation_lock
        with installation_lock():
            operation = enable if args.action == 'enable' else restore
            print(operation(Path.home(), Host(), args.profile), flush=True)
    except ERRORS as exc:
        print(f'Wake-on-LAN: {exc}', file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
