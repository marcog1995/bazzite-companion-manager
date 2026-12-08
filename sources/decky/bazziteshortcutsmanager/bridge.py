#!/usr/bin/env python3
"""One-shot, user-mode bridge to the installed Bazzite Shortcuts Manager.

No web port, daemon or alternative configuration is created. Decky calls this
program only when a user opens or saves the controller panel. All writes go
through the Manager's own synchronized save and reader validation.
"""
from __future__ import annotations
import hashlib
import json
import logging
import os
from pathlib import Path
import sys

KINDS = ('steam', 'dualsense', 'dualshock4', 'xbox')
MAX_INPUT = 100_000


def manager_module():
    # Never import the source from the Decky plugin directory as a writable
    # stand-in for the installed Manager: the latter is the authoritative API.
    base = Path.home() / '.local/share/bazzite-shortcuts-manager/backend'
    source = base / 'manager.py'
    if base.is_symlink() or source.is_symlink() or not source.is_file():
        raise ValueError('Install the Bazzite Shortcuts Manager core components first (Desktop Mode > Install).')
    sys.path.insert(0, str(base))
    import manager  # type: ignore
    return manager


def fingerprint(manager):
    # Recheck *all* controllers because edits are synchronized across profiles.
    profiles = {kind: manager.controller_bindings(kind) for kind in KINDS}
    compact = json.dumps(profiles, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(compact.encode('utf-8')).hexdigest()


def controller_options(manager, actions):
    # Do not probe KDE displays from Game Mode just to render action labels.
    targets = manager.ALIASES.alias_listing().get('targets', [])
    labels = {}
    for item in targets:
        if isinstance(item, dict) and item.get('target'):
            alias = (item.get('aliases') or [None])[0]
            label = str(item.get('label', item['target']))
            labels['target:' + item['target']] = {
                'name': label,
                'label': label + (f' ({alias})' if alias else ''),
            }
    return [{'id': action, 'minHoldMs': manager.CONTROLLER.minimum_hold_ms(action),
             **labels.get(action, {'name': action, 'label': action})}
            for action in actions]


def snapshot(manager, which):
    if which == 'auto':
        which = getattr(manager,'initial_controller',manager.preferred_controller)()
    if which not in KINDS:
        raise ValueError('Unsupported controller')
    data = manager.get_controller(which)
    # Saving without installed readers would bypass the full hardware-specific
    # checks; plugin edits deliberately require an installed runtime.
    ready = bool(data['installed'] and data['reader'] and manager.installed_core())
    actions = controller_options(manager, data["actions"])
    active_actions = {item['id'] for item in actions}
    dormant = sorted({item['action'] for item in data['bindings']
                      if item.get('action') and item['action'] not in active_actions})
    return {
        'dormantActions': dormant,
        'dormantHoldMs': {action: manager.CONTROLLER.minimum_hold_ms(action) for action in dormant},
        'which': which,
        'preferredController': manager.preferred_controller(),
        'controllerOrder': manager.controller_order(),
        'bindings': data['bindings'],
        'buttons': data['buttons'],
        'actions': actions,
        'installed': ready,
        'service': data['service'],
        'revision': fingerprint(manager),
    }


def mapping_reference(manager):
    """Read all saved controller mappings with their availability and glyphs."""
    installed=manager.installed_universal()
    live_actions=set(manager.selectable_actions()) if installed else set()
    sections={kind:{'title':manager.CONTROLLER_LABELS[kind],
                    'entries':manager.controller_reference_entries(kind,live_actions,include_inactive=True)
                    if installed else []}
              for kind in KINDS}
    return {'preferredController':manager.preferred_controller(),
            'initialController':getattr(manager,'initial_controller',manager.preferred_controller)(),
            'controllerOrder':manager.controller_order(),
            'sections':sections, 'glyphs':manager.controller_glyphs()}


def apply(manager, request):
    with manager.controller_config_lock():
        return save_mappings(manager, request)


def save_mappings(manager, request):
    which = request.get('which')
    if which not in KINDS:
        raise ValueError('Unsupported controller')
    if not isinstance(request.get('revision'), str) or request['revision'] != fingerprint(manager):
        raise ValueError('Mappings changed elsewhere. Reload before saving to avoid overwriting changes.')
    current = manager.get_controller(which)
    if not (current['installed'] and current['reader'] and manager.installed_core()):
        raise ValueError('Install the core and controller readers in the desktop Manager before editing.')
    incoming = request.get('bindings')
    if not isinstance(incoming, list) or len(incoming) > 80:
        raise ValueError('Invalid mapping list')
    allowed = {'remote_id', 'sync_id', 'name', 'buttons', 'action', 'hold_ms', 'cooldown_ms', 'enabled'}
    supported = set(manager.supported_actions())
    selectable = set(current["actions"])
    bindings = []
    for item in incoming:
        if not isinstance(item, dict) or not set(item) <= allowed:
            raise ValueError('Invalid mapping fields')
        # No commands or scripts are accepted from Decky. Action IDs are
        # checked against the same central alias registry as the desktop UI.
        if item.get('action') not in supported:
            raise ValueError('Unknown action alias')
        # A dormant mapping may be retained or edited, but it must not be
        # possible to bind a different shortcut to an uninstalled feature.
        if item.get('action') not in selectable and not any(
            previous.get('sync_id') == item.get('sync_id') and
            previous.get('action') == item.get('action')
            for previous in current['bindings']):
            raise ValueError('Install the required feature before assigning this action')
        bindings.append({key: value for key, value in item.items() if key in allowed})
    result = (manager.save_controller_synchronized(which, bindings)
              if manager.controller_sync_preference() else manager.save_controller(which, bindings))
    return {'message': result['message'], 'state': snapshot(manager, which)}


def run(op, request):
    if os.geteuid() == 0:
        raise ValueError('Decky bridge must run as the desktop user, never as root.')
    manager = manager_module()
    if op == 'reference':
        with manager.controller_config_lock():
            return mapping_reference(manager)
    if op == 'get':
        with manager.controller_config_lock():
            return snapshot(manager, request.get('which', 'steam'))
    if op == 'save':
        with manager.controller_config_lock():
            return apply(manager, request)
    raise ValueError('Unsupported operation')


def main():
    try:
        if len(sys.argv) != 2:
            raise ValueError('Expected get or save operation')
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError('Request too large')
        obj = json.loads(raw or b'{}')
        if not isinstance(obj, dict):
            raise ValueError('Expected JSON object')
        result = {'ok': True, 'result': run(sys.argv[1], obj)}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError, json.JSONDecodeError) as exc:
        result = {'ok': False, 'error': str(exc)[:500]}
    except Exception as exc:
        result = {'ok': False, 'error': 'Manager error: ' + type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 2


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO,format='%(message)s')
    raise SystemExit(main())
