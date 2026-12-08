#!/usr/bin/env python3
"""Resilient PipeWire/PulseAudio output discovery, capture, and profile switching.

Audio sink numeric IDs, card profile names, and port indexes frequently shift
on Linux across reboots, PipeWire updates, monitor hotplugs, and USB/Bluetooth
reconnects. This module stores a multi-field hardware/EDID fingerprint and
resolves outputs dynamically at apply time.
"""
from __future__ import annotations
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

AUDIO_MODES = ('auto', 'device', 'display', 'keep')
TARGET_KEYS = (
    'sink_name', 'port_name', 'port_description', 'port_type',
    'card_name', 'card_profile', 'card_description', 'alsa_card_name',
    'product_name', 'node_nick', 'description', 'device_serial',
    'vendor_id', 'product_id', 'bus', 'display_output', 'label',
)
UNAVAILABLE_VALUES = frozenset({'not available', 'no', 'unavailable', 'non disponibile'})
BLUEZ_MAC_RE = re.compile(r'bluez_(?:output|sink)\.([0-9A-Fa-f]{2}(?:_[0-9A-Fa-f]{2}){5})')


def audio_env():
    """Return a clean user session environment with English pactl output."""
    uid = os.getuid()
    runtime = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{uid}'
    env = os.environ.copy()
    env['XDG_RUNTIME_DIR'] = runtime
    env.setdefault('DBUS_SESSION_BUS_ADDRESS', f'unix:path={runtime}/bus')
    env.setdefault('PULSE_SERVER', f'unix:{runtime}/pulse/native')
    env['LC_ALL'] = 'C.UTF-8'
    env['LANG'] = 'C.UTF-8'
    return env


def _pactl_available():
    return bool(shutil.which('pactl'))


def _run_pactl(args, timeout=6):
    if not _pactl_available():
        return 1, '', 'pactl command is not installed'
    try:
        proc = subprocess.run(
            ['pactl', *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            env=audio_env(),
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, '', str(exc)


def _pactl_json(args, timeout=6):
    rc, out, err = _run_pactl(['--format=json', *args], timeout=timeout)
    if rc != 0:
        raise RuntimeError((err or out or 'pactl failed').strip()[-300:])
    try:
        data = json.loads(out)
        return data if isinstance(data, list) else []
    except (ValueError, TypeError) as exc:
        raise RuntimeError('Unable to parse pactl JSON output: ' + str(exc)) from exc


def _clean_str(value, limit=256):
    if value is None:
        return ''
    text = str(value).strip()
    if len(text) > limit:
        text = text[:limit]
    return ''.join(c for c in text if ord(c) >= 32 and ord(c) != 127)


def _is_available(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return True
    return str(value).strip().lower() not in UNAVAILABLE_VALUES


def _is_profile_available(profile_obj):
    if not isinstance(profile_obj, dict):
        return True
    avail = profile_obj.get('available', True)
    if isinstance(avail, bool):
        return avail
    if isinstance(avail, int):
        return avail != 0
    return str(avail).strip().lower() not in ('0', 'false', 'no', 'not available', 'unavailable')


def _parse_edid(data: bytes) -> dict:
    if len(data) < 128 or data[:8] != b'\x00\xff\xff\xff\xff\xff\xff\x00':
        return {}
    mfg_le = int.from_bytes(data[8:10], 'little')
    prod_le = int.from_bytes(data[10:12], 'little')
    name = ''
    serial_str = ''
    for offset in (54, 72, 90, 108):
        block = data[offset:offset + 18]
        if block[0:3] == b'\x00\x00\x00' and block[3] == 0xfc:
            name = block[5:18].split(b'\n', 1)[0].decode('ascii', errors='replace').strip('\x00 ')
        elif block[0:3] == b'\x00\x00\x00' and block[3] == 0xff:
            serial_str = block[5:18].split(b'\n', 1)[0].decode('ascii', errors='replace').strip('\x00 ')
    return {
        'mfg_le': mfg_le,
        'prod_le': prod_le,
        'monitor_name': _clean_str(name, 64),
        'serial_str': _clean_str(serial_str, 64),
    }


def drm_display_edids() -> dict[str, dict]:
    """Read connected DRM connector EDIDs from /sys/class/drm."""
    result = {}
    drm_root = Path('/sys/class/drm')
    if not drm_root.is_dir():
        return result
    for connector in sorted(drm_root.glob('card*-*')):
        match = re.match(r'^(card\d+)-([A-Za-z0-9_-]+)$', connector.name)
        if not match:
            continue
        card_name, output_name = match.groups()
        try:
            status_val = (connector / 'status').read_text(encoding='utf-8', errors='replace').strip().lower()
            enabled_val = (connector / 'enabled').read_text(encoding='utf-8', errors='replace').strip().lower()
            edid_path = connector / 'edid'
            edid_bytes = edid_path.read_bytes() if edid_path.is_file() else b''
            gpu_dev_path = drm_root / card_name / 'device'
            gpu_pci = str(gpu_dev_path.resolve()) if gpu_dev_path.exists() else ''
        except OSError:
            continue
        if status_val != 'connected':
            continue
        parsed = _parse_edid(edid_bytes)
        result[output_name] = {
            'output': output_name,
            'connected': True,
            'enabled': enabled_val == 'enabled',
            'gpu_pci': gpu_pci,
            **parsed,
        }
    return result


def alsa_eld_entries() -> list[dict]:
    """Read active HDMI/DP ELD descriptors from /proc/asound/card*/eld#*."""
    entries = []
    for path_str in sorted(glob.glob('/proc/asound/card*/eld#*')):
        path = Path(path_str)
        card_match = re.match(r'^card(\d+)$', path.parent.name)
        eld_match = re.search(r'(\d+)$', path.name)
        if not card_match:
            continue
        card_num = card_match.group(1)
        eld_index = eld_match.group(1) if eld_match else ''
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        fields = {}
        for line in text.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                fields[parts[0].strip()] = parts[1].strip()
        if fields.get('monitor_present') != '1':
            continue
        sound_dev_link = Path(f'/sys/class/sound/card{card_num}/device')
        try:
            sound_dev = str(sound_dev_link.resolve()) if sound_dev_link.exists() else ''
        except OSError:
            sound_dev = ''
        try:
            mfg_id = int(fields.get('manufacture_id', '0'), 0)
        except ValueError:
            mfg_id = 0
        try:
            prod_id = int(fields.get('product_id', '0'), 0)
        except ValueError:
            prod_id = 0
        entries.append({
            'card_num': card_num,
            'eld_index': eld_index,
            'sound_dev': sound_dev,
            'monitor_name': _clean_str(fields.get('monitor_name', ''), 64),
            'connection_type': _clean_str(fields.get('connection_type', ''), 32),
            'manufacture_id': mfg_id,
            'product_id': prod_id,
        })
    return entries


def _same_pci_slot(path_a: str, path_b: str) -> bool:
    if not path_a or not path_b:
        return False
    pa, pb = Path(path_a), Path(path_b)
    return pa.parent == pb.parent and pa.name.rsplit('.', 1)[0] == pb.name.rsplit('.', 1)[0]


def _extract_bluez_mac(name: str, props: dict) -> str:
    mac = _clean_str(props.get('api.bluez5.address') or props.get('device.string') or '', 64)
    if re.fullmatch(r'[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}', mac):
        return mac.upper()
    m = BLUEZ_MAC_RE.search(name or '')
    if m:
        return m.group(1).replace('_', ':').upper()
    return ''


def _match_display_output(product_name: str, node_nick: str, card_num: str, card_port_idx: str,
                          card_sysfs: str, edids: dict, elds: list[dict]) -> str:
    """Resolve which DRM display connector (e.g. HDMI-A-1, DP-3) owns an audio port."""
    names = {n.casefold() for n in (product_name, node_nick) if n}
    for out_name, edid in edids.items():
        mon = (edid.get('monitor_name') or '').casefold()
        if mon and mon in names:
            if not card_sysfs or not edid.get('gpu_pci') or _same_pci_slot(card_sysfs, edid['gpu_pci']):
                return out_name
    for eld in elds:
        if card_num and eld['card_num'] != card_num:
            continue
        if card_port_idx and eld['eld_index'] and eld['eld_index'] != card_port_idx:
            continue
        for out_name, edid in edids.items():
            if eld['manufacture_id'] and eld['product_id'] and (
                eld['manufacture_id'] == edid.get('mfg_le') and eld['product_id'] == edid.get('prod_le')
            ):
                return out_name
            if eld['monitor_name'] and eld['monitor_name'].casefold() == (edid.get('monitor_name') or '').casefold():
                return out_name
    return ''


def _build_label(target: dict) -> str:
    primary = (
        target.get('product_name')
        or target.get('node_nick')
        or target.get('card_description')
        or target.get('description')
        or target.get('sink_name')
        or 'Audio Output'
    )
    port_desc = target.get('port_description') or ''
    if port_desc and port_desc.casefold() not in primary.casefold():
        return f'{primary} — {port_desc}'
    return primary


def _normalize_target(raw: dict) -> dict:
    clean = {}
    for key in TARGET_KEYS:
        val = _clean_str(raw.get(key, ''))
        if val:
            clean[key] = val
    return clean


def inventory() -> dict:
    """Return all live audio outputs (active sinks + switchable card ports)."""
    if not _pactl_available():
        return {'available': False, 'default_sink': '', 'outputs': [], 'current': None,
                'message': 'pactl is not installed on this system.'}
    rc, default_out, err = _run_pactl(['get-default-sink'], timeout=4)
    default_sink = _clean_str(default_out) if rc == 0 else ''
    try:
        sinks = [sink for sink in _pactl_json(['list', 'sinks'])
                 if isinstance(sink,dict) and not str(sink.get('name','')).startswith('sink-sunshine-')]
        cards = _pactl_json(['list', 'cards'])
    except RuntimeError as exc:
        return {'available': False, 'default_sink': default_sink, 'outputs': [], 'current': None,
                'message': 'Audio daemon unavailable: ' + str(exc)}

    edids = drm_display_edids()
    elds = alsa_eld_entries()
    cards_by_name = {c.get('name'): c for c in cards if isinstance(c, dict) and c.get('name')}
    sinks_by_card = {}
    for sink in sinks:
        if not isinstance(sink, dict):
            continue
        props = sink.get('properties') or {}
        cname = props.get('device.name', '')
        if cname:
            sinks_by_card.setdefault(cname, []).append(sink)

    outputs = []
    seen_keys = set()

    def add_output(item):
        key = (item['target'].get('card_name', ''), item['target'].get('sink_name', ''), item['target'].get('port_name', ''))
        if key in seen_keys:
            return
        seen_keys.add(key)
        outputs.append(item)

    # 1. Inspect every existing sink (and its ports if present).
    for sink in sinks:
        if not isinstance(sink, dict) or not sink.get('name'):
            continue
        sname = sink['name']
        sprops = sink.get('properties') or {}
        cname = _clean_str(sprops.get('device.name', ''))
        card = cards_by_name.get(cname, {})
        cprops = card.get('properties') or {}
        cports = card.get('ports') or {}
        active_profile = _clean_str(card.get('active_profile', ''))
        sink_active_port = _clean_str(sink.get('active_port', ''))
        s_ports = sink.get('ports') or []
        if isinstance(s_ports, dict):
            s_ports = list(s_ports.values())
        alsa_card_num = _clean_str(cprops.get('alsa.card') or sprops.get('alsa.card') or '')
        card_sysfs = _clean_str(cprops.get('sysfs.path') or '')
        if card_sysfs and not card_sysfs.startswith('/sys'):
            card_sysfs = '/sys' + card_sysfs
        if card_sysfs:
            try:
                card_sysfs = str((Path(card_sysfs) / 'device').resolve())
            except OSError:
                card_sysfs = ''
        serial = (
            _clean_str(sprops.get('device.serial') or cprops.get('device.serial') or '')
            or _extract_bluez_mac(sname, {**cprops, **sprops})
        )
        base_meta = {
            'sink_name': _clean_str(sname),
            'card_name': cname,
            'card_profile': active_profile or _clean_str(sprops.get('device.profile.name', '')),
            'card_description': _clean_str(cprops.get('device.description') or sprops.get('device.description') or ''),
            'alsa_card_name': _clean_str(cprops.get('alsa.card_name') or sprops.get('alsa.card_name') or ''),
            'product_name': _clean_str(sprops.get('device.product.name') or cprops.get('device.product.name') or ''),
            'node_nick': _clean_str(sprops.get('node.nick') or ''),
            'description': _clean_str(sink.get('description') or sprops.get('node.description') or ''),
            'device_serial': serial,
            'vendor_id': _clean_str(sprops.get('device.vendor.id') or cprops.get('device.vendor.id') or ''),
            'product_id': _clean_str(sprops.get('device.product.id') or cprops.get('device.product.id') or ''),
            'bus': _clean_str(sprops.get('device.bus') or cprops.get('device.bus') or ('bluetooth' if 'bluez' in sname else '')),
        }

        if s_ports:
            for port in s_ports:
                if not isinstance(port, dict) or not port.get('name'):
                    continue
                pname = _clean_str(port['name'])
                cport = cports.get(pname, {}) if isinstance(cports, dict) else {}
                pprops = cport.get('properties') or {}
                avail = _is_available(port.get('availability')) and _is_available(cport.get('availability'))
                port_prod = _clean_str(pprops.get('device.product.name') or '')
                port_type = _clean_str(pprops.get('port.type') or ('hdmi' if 'hdmi' in pname.lower() else port.get('type', '')))
                card_port_idx = _clean_str(pprops.get('card.profile.port') or '')
                prod_name = port_prod or base_meta['product_name']
                disp_out = _match_display_output(
                    prod_name, base_meta['node_nick'], alsa_card_num, card_port_idx, card_sysfs, edids, elds
                ) if ('hdmi' in port_type.lower() or 'hdmi' in pname.lower() or 'hdmi' in sname.lower()) else ''
                target = _normalize_target({
                    **base_meta,
                    'port_name': pname,
                    'port_description': _clean_str(port.get('description') or cport.get('description') or ''),
                    'port_type': port_type,
                    'product_name': prod_name,
                    'display_output': disp_out,
                })
                target['label'] = _build_label(target)
                is_active = (sname == default_sink) and (not sink_active_port or pname == sink_active_port)
                add_output({
                    'id': f'{sname}::{pname}',
                    'label': target['label'],
                    'available': avail,
                    'active': is_active,
                    'sink_exists': True,
                    'sink_index': sink.get('index'),
                    'node_id': _clean_str(sprops.get('object.id', '')),
                    'alsa_card_num': alsa_card_num,
                    'card_port_idx': card_port_idx,
                    'profiles': list(cport.get('profiles') or []),
                    'card_active_profile': active_profile,
                    'target': target,
                })
        else:
            disp_out = _match_display_output(
                base_meta['product_name'], base_meta['node_nick'], alsa_card_num, '', card_sysfs, edids, elds
            ) if 'hdmi' in sname.lower() else ''
            target = _normalize_target({
                **base_meta,
                'port_type': 'bluetooth' if 'bluez' in sname else ('hdmi' if 'hdmi' in sname.lower() else ''),
                'display_output': disp_out,
            })
            target['label'] = _build_label(target)
            add_output({
                'id': sname,
                'label': target['label'],
                'available': True,
                'active': (sname == default_sink),
                'sink_exists': True,
                'sink_index': sink.get('index'),
                'node_id': _clean_str(sprops.get('object.id', '')),
                'alsa_card_num': alsa_card_num,
                'card_port_idx': '',
                'profiles': [],
                'card_active_profile': active_profile,
                'target': target,
            })

    # 2. Inspect card output ports on inactive profiles (e.g. a connected second
    #    HDMI/DP monitor whose ALSA card profile isn't currently active).
    for cname, card in cards_by_name.items():
        cprops = card.get('properties') or {}
        cports = card.get('ports') or {}
        cprofiles = card.get('profiles') or {}
        active_profile = _clean_str(card.get('active_profile', ''))
        alsa_card_num = _clean_str(cprops.get('alsa.card') or '')
        card_sysfs = _clean_str(cprops.get('sysfs.path') or '')
        if card_sysfs and not card_sysfs.startswith('/sys'):
            card_sysfs = '/sys' + card_sysfs
        if card_sysfs:
            try:
                card_sysfs = str((Path(card_sysfs) / 'device').resolve())
            except OSError:
                card_sysfs = ''
        if not isinstance(cports, dict):
            continue
        for pname, cport in cports.items():
            if not isinstance(cport, dict):
                continue
            pprops = cport.get('properties') or {}
            ptype = _clean_str(pprops.get('port.type') or cport.get('type', ''))
            if ptype.lower() == 'mic' or 'input' in pname.lower():
                continue
            avail = _is_available(cport.get('availability'))
            if not avail:
                continue
            prof_list = [
                pr for pr in (cport.get('profiles') or [])
                if pr in cprofiles and (cprofiles[pr].get('sinks', 0) > 0) and _is_profile_available(cprofiles[pr])
            ]
            if not prof_list:
                continue
            # Skip if already added under an active sink on this card with the same port.
            if any(o['target'].get('card_name') == cname and o['target'].get('port_name') == pname for o in outputs):
                continue
            prod_name = _clean_str(pprops.get('device.product.name') or cprops.get('device.product.name') or '')
            card_port_idx = _clean_str(pprops.get('card.profile.port') or '')
            disp_out = _match_display_output(
                prod_name, '', alsa_card_num, card_port_idx, card_sysfs, edids, elds
            ) if ('hdmi' in ptype.lower() or 'hdmi' in pname.lower()) else ''
            preferred_prof = _pick_card_profile(cport.get('profiles') or [], cprofiles, active_profile)
            serial = _clean_str(cprops.get('device.serial') or '') or _extract_bluez_mac(cname, cprops)
            target = _normalize_target({
                'sink_name': '',
                'port_name': _clean_str(pname),
                'port_description': _clean_str(cport.get('description') or ''),
                'port_type': ptype or ('hdmi' if 'hdmi' in pname.lower() else ''),
                'card_name': _clean_str(cname),
                'card_profile': preferred_prof,
                'card_description': _clean_str(cprops.get('device.description') or ''),
                'alsa_card_name': _clean_str(cprops.get('alsa.card_name') or ''),
                'product_name': prod_name,
                'node_nick': _clean_str(pprops.get('device.product.name') or ''),
                'description': _clean_str(cprops.get('device.description') or ''),
                'device_serial': serial,
                'vendor_id': _clean_str(cprops.get('device.vendor.id') or ''),
                'product_id': _clean_str(cprops.get('device.product.id') or ''),
                'bus': _clean_str(cprops.get('device.bus') or ''),
                'display_output': disp_out,
            })
            target['label'] = _build_label(target)
            add_output({
                'id': f'card:{cname}::{pname}',
                'label': target['label'],
                'available': avail,
                'active': False,
                'sink_exists': False,
                'sink_index': None,
                'node_id': '',
                'alsa_card_num': alsa_card_num,
                'card_port_idx': card_port_idx,
                'profiles': list(cport.get('profiles') or []),
                'card_active_profile': active_profile,
                'target': target,
            })

    current = next((o for o in outputs if o['active']), None)
    return {
        'available': True,
        'default_sink': default_sink,
        'outputs': outputs,
        'current': current,
        'message': f'Detected {len(outputs)} audio output option(s).',
    }


def _pick_card_profile(port_profiles, card_profiles, current_profile=''):
    """Select the best stereo/compatible profile exposing the target port."""
    candidates = [
        p for p in port_profiles
        if p in card_profiles and card_profiles[p].get('sinks', 0) > 0 and p != 'off'
    ]
    if not candidates:
        return ''
    avail_cands = [p for p in candidates if _is_profile_available(card_profiles[p])]
    pool = avail_cands or candidates
    had_input = '+input:' in (current_profile or '')

    def rank(pname):
        is_pro = (pname == 'pro-audio')
        is_stereo = ('stereo' in pname)
        has_input = ('+input:' in pname)
        is_hdmi = ('hdmi' in pname)
        return (
            0 if not is_pro else 1,
            0 if is_stereo else 1,
            0 if (had_input == has_input) else 1,
            0 if is_hdmi else 1,
            len(pname),
        )

    return min(pool, key=rank)


def validate_audio_config(cfg):
    """Validate and canonicalize optional profile['audio'] settings."""
    if cfg is None:
        return None
    if not isinstance(cfg, dict):
        raise ValueError('Audio configuration must be an object')
    unknown = set(cfg) - {'mode', 'move_streams', 'target'}
    if unknown:
        raise ValueError('Unsupported audio configuration field: ' + ', '.join(sorted(unknown)))
    mode = cfg.get('mode', 'auto')
    if mode not in AUDIO_MODES:
        raise ValueError('Audio mode must be auto, device, display, or keep')
    move_streams = cfg.get('move_streams', True)
    if not isinstance(move_streams, bool):
        raise ValueError('Audio move_streams must be true or false')
    result = {'mode': mode, 'move_streams': move_streams}
    target = cfg.get('target')
    if target is not None:
        if not isinstance(target, dict):
            raise ValueError('Audio target must be an object')
        unknown_t = set(target) - set(TARGET_KEYS)
        if unknown_t:
            raise ValueError('Unsupported audio target field: ' + ', '.join(sorted(unknown_t)))
        clean_target = {}
        for k, v in target.items():
            if v is None:
                continue
            if not isinstance(v, str) or len(v) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in v):
                raise ValueError('Invalid audio target property: ' + k)
            if v.strip():
                clean_target[k] = v.strip()
        if clean_target:
            result['target'] = clean_target
    return result


def capture_current_audio(mode='auto', move_streams=True) -> dict:
    """Capture the current default audio output's resilient hardware fingerprint."""
    if mode not in AUDIO_MODES:
        raise ValueError('Invalid audio mode: ' + str(mode))
    inv = inventory()
    cfg = {'mode': mode, 'move_streams': bool(move_streams)}
    if inv.get('current') and inv['current'].get('target'):
        cfg['target'] = copy_dict(inv['current']['target'])
    return cfg


def copy_dict(d: dict) -> dict:
    return {k: v for k, v in d.items()}


def _score_candidate(target: dict, cand: dict) -> int:
    """Score how well a live audio output matches a saved resilient fingerprint."""
    if not cand.get('available'):
        return 0
    ct = cand.get('target') or {}
    t_sink = target.get('sink_name', '')
    t_port = target.get('port_name', '')
    c_sink = ct.get('sink_name', '')
    c_port = ct.get('port_name', '')
    score = 0

    if t_sink and c_sink == t_sink:
        if not t_port or c_port == t_port:
            score = max(score, 1000)
        elif not c_port:
            score = max(score, 900)

    if target.get('card_name') and ct.get('card_name') == target['card_name']:
        if t_port and c_port == t_port:
            score = max(score, 860)

    if target.get('device_serial') and ct.get('device_serial') == target['device_serial']:
        hw = 450 + (80 if t_port and c_port == t_port else 0) + (40 if target.get('port_type') == ct.get('port_type') else 0)
        score = max(score, hw)

    if (target.get('bus') == 'usb' and ct.get('bus') == 'usb' and
            target.get('vendor_id') and target.get('product_id') and
            ct.get('vendor_id') == target['vendor_id'] and ct.get('product_id') == target['product_id']):
        hw = 390 + (60 if target.get('port_type') == ct.get('port_type') else 0)
        score = max(score, hw)

    is_hdmi = (target.get('port_type', '').lower() == 'hdmi' or 'hdmi' in t_port.lower() or 'hdmi' in t_sink.lower())
    c_is_hdmi = (ct.get('port_type', '').lower() == 'hdmi' or 'hdmi' in c_port.lower() or 'hdmi' in c_sink.lower())
    if is_hdmi and c_is_hdmi:
        t_names = {n.casefold() for n in (target.get('product_name', ''), target.get('node_nick', '')) if n}
        c_names = {n.casefold() for n in (ct.get('product_name', ''), ct.get('node_nick', '')) if n}
        # Never confuse two distinct monitors/TVs sharing the same GPU HDMI audio card
        # (for example, matching a DP monitor while waiting for a TV HDMI handshake).
        if t_names and c_names and not (t_names & c_names):
            return 0
        if target.get('display_output') and ct.get('display_output') and ct.get('display_output') != target['display_output']:
            if not (t_names and c_names and (t_names & c_names)):
                return 0
        if t_names and c_names and (t_names & c_names):
            score = max(score, 400)
        if target.get('display_output') and ct.get('display_output') == target['display_output']:
            score = max(score, 370)

    if target.get('alsa_card_name') and ct.get('alsa_card_name') == target['alsa_card_name']:
        if t_port and c_port == t_port:
            score = max(score, 340)
        elif target.get('port_type') and ct.get('port_type') == target['port_type'] and (
            target.get('port_description') and ct.get('port_description') == target['port_description']
        ):
            score = max(score, 300)

    # Generic card_description + port_type fallback is only safe for non-HDMI cards;
    # multi-output GPU HDMI cards expose completely different monitors with the same
    # card_description and port_type="hdmi".
    if (not is_hdmi and not c_is_hdmi and
            target.get('card_description') and ct.get('card_description') == target['card_description'] and
            target.get('port_type') and ct.get('port_type') == target['port_type']):
        score = max(score, 260)

    if score < 250:
        return 0
    if cand.get('sink_exists'):
        score += 20
    if cand.get('active'):
        score += 5
    return score


def _find_best_target_match(target: dict, inv: dict):
    best = None
    best_score = 0
    for cand in inv.get('outputs', []):
        s = _score_candidate(target, cand)
        if s > best_score:
            best_score = s
            best = cand
    return best, best_score


def _find_display_audio(enabled_displays: list[str], inv: dict):
    """Find the available HDMI/DP audio output corresponding to an enabled display."""
    if not enabled_displays:
        return None, ''
    edids = drm_display_edids()
    elds = alsa_eld_entries()
    hdmi_cands = [
        c for c in inv.get('outputs', [])
        if c.get('available') and (
            c['target'].get('port_type', '').lower() == 'hdmi'
            or 'hdmi' in c['target'].get('port_name', '').lower()
            or 'hdmi' in c['target'].get('sink_name', '').lower()
        )
    ]
    if not hdmi_cands:
        return None, ''

    for disp in enabled_displays:
        for cand in hdmi_cands:
            if cand['target'].get('display_output') == disp:
                return cand, disp
        edid = edids.get(disp, {})
        mon_name = (edid.get('monitor_name') or '').casefold()
        if mon_name:
            for cand in hdmi_cands:
                cnames = {
                    cand['target'].get('product_name', '').casefold(),
                    cand['target'].get('node_nick', '').casefold(),
                }
                if mon_name in cnames:
                    return cand, disp
        if edid.get('mfg_le') and edid.get('prod_le'):
            for eld in elds:
                if eld['manufacture_id'] == edid['mfg_le'] and eld['product_id'] == edid['prod_le']:
                    exact = [
                        c for c in hdmi_cands
                        if c.get('alsa_card_num') == eld['card_num']
                        and (not eld['eld_index'] or c.get('card_port_idx') == eld['eld_index']
                             or c['target'].get('port_name', '').endswith('-' + eld['eld_index']))
                    ]
                    if exact:
                        return exact[0], disp
                    same_card = [c for c in hdmi_cands if c.get('alsa_card_num') == eld['card_num']]
                    if len(same_card) == 1:
                        return same_card[0], disp

    # If the profile uses a single enabled display and only one HDMI/DP output is
    # currently available across the GPU, it unambiguously belongs to that display.
    if len(hdmi_cands) == 1:
        return hdmi_cands[0], enabled_displays[0]
    return None, ''


def _is_pinned_keepalive_stream(stream_obj: dict) -> bool:
    """Return True for silent keep-alive or explicitly pinned streams that must not be moved.

    Prevents display/audio switches from detaching user anti-suspend keep-alive
    streams (such as `pacat -d <analog-sink> ... /dev/zero`) from analog speakers.
    """
    if not isinstance(stream_obj, dict):
        return False
    props = stream_obj.get('properties') or {}
    for flag_key in ('node.dont-move', 'stream.dont-move', 'bcm.dont-move'):
        if str(props.get(flag_key, '')).strip().lower() in ('true', '1', 'yes'):
            return True
    media = str(props.get('media.name', '')).strip().lower()
    app = str(props.get('application.name', '')).strip().lower()
    node = str(props.get('node.name', '')).strip().lower()
    binary = str(props.get('application.process.binary', '')).strip().lower()
    if media in ('/dev/zero', '/dev/null'):
        return True
    if any('keepalive' in s or 'keep-alive' in s for s in (media, app, node)):
        return True
    if binary in ('pacat', 'paplay', 'pw-play', 'pw-cat', 'aplay'):
        pid = str(props.get('application.process.id', '')).strip()
        if pid.isdigit():
            try:
                raw_cmd = Path(f'/proc/{pid}/cmdline').read_bytes().decode('utf-8', errors='replace')
                tokens = [tok.strip().lower() for tok in raw_cmd.split('\x00') if tok.strip()]
                if any(tok in ('/dev/zero', '/dev/null', '-d') or tok.startswith(('--device', '--target', '-d')) or 'keepalive' in tok or 'keep-alive' in tok for tok in tokens):
                    return True
            except OSError:
                pass
    return False


def _move_playback_streams(sink_name: str, target_index: str = '') -> tuple[int, int]:
    """Move active playback streams to sink_name while preserving keep-alive/pinned streams."""
    moved = 0
    skipped_pinned = 0
    try:
        streams = _pactl_json(['list', 'sink-inputs'], timeout=4)
    except RuntimeError:
        streams = None

    if isinstance(streams, list):
        for item in streams:
            if not isinstance(item, dict):
                continue
            idx = item.get('index')
            if idx is None:
                continue
            stream_id = str(idx).strip()
            if not stream_id.isdigit():
                continue
            if _is_pinned_keepalive_stream(item):
                skipped_pinned += 1
                continue
            cur_sink = str(item.get('sink', '')).strip()
            if target_index and cur_sink == target_index:
                continue
            rc_mv, _, _ = _run_pactl(['move-sink-input', stream_id, sink_name], timeout=4)
            if rc_mv == 0:
                moved += 1
        return moved, skipped_pinned

    # Fallback when pactl JSON is unavailable on older PulseAudio builds.
    rc_in, in_out, _ = _run_pactl(['list', 'short', 'sink-inputs'], timeout=4)
    if rc_in == 0:
        for line in in_out.splitlines():
            cols = line.split('\t')
            if len(cols) >= 2 and cols[0].strip().isdigit():
                stream_id = cols[0].strip()
                if target_index and cols[1].strip() == target_index:
                    continue
                rc_mv, _, _ = _run_pactl(['move-sink-input', stream_id, sink_name], timeout=4)
                if rc_mv == 0:
                    moved += 1
    return moved, skipped_pinned


def _set_default_sink(sink_name: str, live_sink: dict) -> str:
    """Set default sink in both PulseAudio compat layer and WirePlumber."""
    rc, _, err = _run_pactl(['set-default-sink', sink_name])
    if rc != 0:
        raise RuntimeError(f'Failed to set default audio output {sink_name}: {err.strip()}')
    node_id = _clean_str((live_sink.get('properties') or {}).get('object.id', ''))
    if node_id and shutil.which('wpctl'):
        try:
            subprocess.run(
                ['wpctl', 'set-default', node_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=audio_env(),
                timeout=4,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    effective = ''
    for _ in range(5):
        rc_g, out_g, _ = _run_pactl(['get-default-sink'], timeout=3)
        effective = _clean_str(out_g) if rc_g == 0 else ''
        if effective == sink_name:
            break
        time.sleep(0.12)
    return effective


def _activate_candidate(cand: dict, move_streams: bool = True) -> dict:
    target = cand['target']
    card_name = target.get('card_name', '')
    port_name = target.get('port_name', '')
    sink_name = target.get('sink_name', '')

    # 1. Switch ALSA card profile when the target port belongs to an inactive profile.
    if card_name and (not cand.get('sink_exists') or not sink_name):
        cards = _pactl_json(['list', 'cards'])
        card = next((c for c in cards if c.get('name') == card_name), None)
        if card:
            cprofiles = card.get('profiles') or {}
            cports = card.get('ports') or {}
            port_profiles = (cports.get(port_name, {}) if isinstance(cports, dict) else {}).get('profiles') or cand.get('profiles') or []
            chosen = _pick_card_profile(port_profiles, cprofiles, card.get('active_profile', ''))
            if chosen and chosen != card.get('active_profile'):
                rc, _, err = _run_pactl(['set-card-profile', card_name, chosen])
                if rc != 0:
                    raise RuntimeError(f'Failed to switch audio card profile ({card_name} -> {chosen}): {err.strip()}')
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    time.sleep(0.12)
                    sinks = _pactl_json(['list', 'sinks'])
                    matched = next((
                        s for s in sinks
                        if (s.get('properties') or {}).get('device.name') == card_name
                        and (not port_name or any(p.get('name') == port_name for p in (s.get('ports') or [])))
                    ), None)
                    if matched and matched.get('name'):
                        sink_name = matched['name']
                        break
                if not sink_name:
                    sinks = _pactl_json(['list', 'sinks'])
                    matched = next((s for s in sinks if (s.get('properties') or {}).get('device.name') == card_name), None)
                    if matched and matched.get('name'):
                        sink_name = matched['name']

    if not sink_name:
        raise RuntimeError(f'No active PipeWire/PulseAudio sink appeared for {cand.get("label", port_name or card_name)}.')

    # 2. Select exact port on multi-port sinks (e.g. Headphones vs Line Out).
    sinks = _pactl_json(['list', 'sinks'])
    live_sink = next((s for s in sinks if s.get('name') == sink_name), None)
    if not live_sink:
        raise RuntimeError(f'Audio sink is not currently available: {sink_name}')
    if port_name and live_sink.get('active_port') != port_name:
        sink_ports = live_sink.get('ports') or []
        if any(isinstance(p, dict) and p.get('name') == port_name for p in sink_ports):
            rc, _, err = _run_pactl(['set-sink-port', sink_name, port_name])
            if rc != 0:
                raise RuntimeError(f'Failed to select audio port {port_name}: {err.strip()}')

    # 3. Set default sink and align WirePlumber configured default.
    _set_default_sink(sink_name, live_sink)

    # 4. Move already-playing audio streams (excluding pinned keep-alive streams).
    moved = 0
    skipped_pinned = 0
    if move_streams:
        target_index = str(live_sink.get('index', ''))
        moved, skipped_pinned = _move_playback_streams(sink_name, target_index)

    label = cand.get('label') or target.get('label') or sink_name
    extra = f' (moved {moved} active stream(s))' if moved else ''
    return {
        'changed': True,
        'status': 'ok',
        'sink': sink_name,
        'port': port_name,
        'label': label,
        'moved_streams': moved,
        'skipped_pinned_streams': skipped_pinned,
        'message': f'Audio: switched to {label}{extra}.',
    }


def select_output(output_id, move_streams=True):
    """Select an exact candidate from a fresh inventory."""
    if not isinstance(output_id, str) or not 1 <= len(output_id) <= 512:
        raise ValueError('Choose a detected audio output.')
    current = inventory()
    candidate = next((item for item in current['outputs']
                      if item['id'] == output_id and item['available']), None)
    if candidate is None:
        raise ValueError('This audio output is no longer available. Scan again.')
    return _activate_candidate(candidate, move_streams)


def _settle_audio_after_switch(mode: str, target: dict | None, enabled_displays: list[str],
                               res: dict, move_streams: bool, settle_seconds: float) -> dict:
    """Guard against WirePlumber hotplug races right after kscreen-doctor switches displays.

    When switching displays (e.g. disabling TV HDMI and enabling a DisplayPort
    monitor that also exposes HDMI/DP audio), DRM/ALSA jack events often fire
    0.5-1.5 seconds AFTER kscreen-doctor exits. WirePlumber may react by
    switching the default sink to the newly connected monitor or dropping links
    from the vanishing HDMI sink. Re-verifying briefly keeps audio locked to
    the requested profile target without needing a manual AudioCycle.
    """
    if settle_seconds <= 0:
        return res
    sink_name = res.get('sink', '')
    port_name = res.get('port', '')
    if not sink_name:
        return res

    reasserted = False
    extra_moved = 0
    end_time = time.monotonic() + float(settle_seconds)
    while True:
        remaining = end_time - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.55, remaining))
        try:
            sinks = _pactl_json(['list', 'sinks'], timeout=4)
        except RuntimeError:
            continue
        live_sink = next((s for s in sinks if s.get('name') == sink_name), None)
        if not live_sink:
            # Target sink disappeared transiently during GPU HDMI/DP profile churn:
            # try re-resolving and re-activating once.
            inv = inventory()
            if inv.get('available'):
                chosen = None
                if mode == 'display' or (mode == 'auto' and not target):
                    chosen, _ = _find_display_audio(enabled_displays, inv)
                elif target:
                    chosen, _ = _find_best_target_match(target, inv)
                if chosen is not None:
                    try:
                        retry = _activate_candidate(chosen, move_streams=move_streams)
                        sink_name = retry.get('sink', sink_name)
                        port_name = retry.get('port', port_name)
                        res['sink'] = sink_name
                        res['port'] = port_name
                        extra_moved += retry.get('moved_streams', 0)
                        reasserted = True
                    except RuntimeError:
                        pass
            continue

        if port_name and live_sink.get('active_port') != port_name:
            sink_ports = live_sink.get('ports') or []
            if any(isinstance(p, dict) and p.get('name') == port_name for p in sink_ports):
                rc_p, _, _ = _run_pactl(['set-sink-port', sink_name, port_name], timeout=4)
                if rc_p == 0:
                    reasserted = True

        rc_g, out_g, _ = _run_pactl(['get-default-sink'], timeout=3)
        current_default = _clean_str(out_g) if rc_g == 0 else ''
        if current_default != sink_name:
            try:
                _set_default_sink(sink_name, live_sink)
                reasserted = True
            except RuntimeError:
                pass

        if move_streams:
            target_index = str(live_sink.get('index', ''))
            mv, _ = _move_playback_streams(sink_name, target_index)
            extra_moved += mv

    total_moved = int(res.get('moved_streams', 0)) + extra_moved
    res['moved_streams'] = total_moved
    res['reasserted'] = reasserted
    if extra_moved or reasserted:
        label = res.get('label') or sink_name
        notes = []
        if total_moved:
            notes.append(f'moved {total_moved} active stream(s)')
        if reasserted:
            notes.append('re-asserted after display hotplug')
        suffix = f' ({", ".join(notes)})' if notes else ''
        res['message'] = f'Audio: switched to {label}{suffix}.'
    return res


def _ordered_enabled_displays(profile: dict) -> list[str]:
    outs = profile.get('outputs') or {}
    enabled = [(name, opt) for name, opt in outs.items() if isinstance(opt, dict) and opt.get('enabled')]
    enabled.sort(key=lambda item: (0 if item[1].get('primary') else 1, item[0]))
    return [name for name, _ in enabled]


def apply_profile_audio(profile: dict, wait_seconds: float = 4.5, settle_seconds: float = 1.6) -> dict:
    """Apply the display profile's audio policy safely."""
    cfg = profile.get('audio')
    if cfg is None:
        return {'changed': False, 'status': 'unchanged',
                'message': 'Audio: no audio rule configured for this profile (kept current output).'}
    cfg = validate_audio_config(cfg)
    mode = cfg['mode']
    move_streams = cfg.get('move_streams', True)
    target = cfg.get('target')
    if mode == 'keep':
        return {'changed': False, 'status': 'kept', 'message': 'Audio: kept current output.'}
    if not _pactl_available():
        return {'changed': False, 'status': 'unavailable',
                'message': 'Audio warning: pactl is not installed; kept current output.'}

    enabled_displays = _ordered_enabled_displays(profile)
    should_wait_hotplug = (
        mode == 'display'
        or (mode == 'auto' and not target)
        or (isinstance(target, dict) and (
            target.get('port_type', '').lower() == 'hdmi'
            or 'hdmi' in target.get('port_name', '').lower()
            or 'hdmi' in target.get('sink_name', '').lower()
            or bool(target.get('display_output'))
            or target.get('bus') == 'usb'
        ))
    )

    deadline = time.monotonic() + (max(0.0, float(wait_seconds)) if should_wait_hotplug else 0.0)
    while True:
        inv = inventory()
        if not inv['available']:
            return {'changed': False, 'status': 'unavailable', 'message': 'Audio warning: ' + inv['message']}

        chosen = None
        note = ''
        if mode == 'display' or (mode == 'auto' and not target):
            chosen, matched_disp = _find_display_audio(enabled_displays, inv)
            if chosen:
                note = f' (matched display {matched_disp})' if matched_disp else ''
        elif target:
            chosen, score = _find_best_target_match(target, inv)
            if not chosen and mode == 'auto' and time.monotonic() >= deadline:
                chosen, matched_disp = _find_display_audio(enabled_displays, inv)
                if chosen:
                    saved_name = target.get('label') or target.get('sink_name') or 'saved output'
                    note = f' (saved output "{saved_name}" offline; fell back to {matched_disp} audio)'

        if chosen is not None:
            try:
                res = _activate_candidate(chosen, move_streams=move_streams)
                res = _settle_audio_after_switch(
                    mode, target, enabled_displays, res, move_streams=move_streams, settle_seconds=settle_seconds
                )
                if note:
                    res['message'] = res['message'].rstrip('.') + note + '.'
                return res
            except RuntimeError as exc:
                if time.monotonic() >= deadline:
                    return {'changed': False, 'status': 'warning',
                            'message': 'Audio warning: ' + str(exc)}
        elif time.monotonic() >= deadline:
            if mode == 'display' or (mode == 'auto' and not target):
                return {'changed': False, 'status': 'warning',
                        'message': 'Audio warning: no HDMI/DP audio output found for enabled displays; kept current output.'}
            saved_name = (target or {}).get('label') or (target or {}).get('sink_name') or 'target device'
            return {'changed': False, 'status': 'warning',
                    'message': f'Audio warning: "{saved_name}" is currently unavailable; kept current output.'}
        time.sleep(0.25)


def preview_profile_audio(profile: dict) -> str:
    """Describe what audio action would run for a profile without altering state."""
    cfg = profile.get('audio')
    if cfg is None:
        return 'Audio: not configured (keeps current audio output).'
    cfg = validate_audio_config(cfg)
    mode = cfg['mode']
    if mode == 'keep':
        return 'Audio: keep current output (no audio switch).'
    move_note = 'move active streams' if cfg.get('move_streams', True) else 'default sink only'
    target = cfg.get('target')
    if mode == 'display' or (mode == 'auto' and not target):
        displays = ', '.join(_ordered_enabled_displays(profile)) or 'enabled display'
        inv = inventory()
        cand, disp = _find_display_audio(_ordered_enabled_displays(profile), inv) if inv.get('available') else (None, '')
        live_note = f'currently matches "{cand["label"]}" ({disp})' if cand else 'will auto-detect HDMI/DP audio after display activation'
        return f'Audio ({mode}, {move_note}): follow display audio ({displays}) — {live_note}.'
    saved = target.get('label') or target.get('sink_name') or 'saved device'
    inv = inventory()
    cand, score = _find_best_target_match(target, inv) if inv.get('available') else (None, 0)
    status = f'currently matched -> "{cand["label"]}" (score {score})' if cand else 'currently offline (will wait for hotplug or fallback if auto)'
    return f'Audio ({mode}, {move_note}): target "{saved}" — {status}.'
