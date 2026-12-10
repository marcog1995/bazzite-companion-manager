"""Persist explicit activation overrides separately from installed modules."""
from __future__ import annotations

import json
import fcntl
import os
from pathlib import Path
import threading

import bcm_paths
from components import FEATURES
from release_manager import _atomic_bytes

_LOCK = threading.RLock()


def state_path(home=None):
    return bcm_paths.config_dir(home or Path.home()) / 'component-state.json'


def read(home=None):
    path = state_path(home)
    if path.is_symlink() or path.parent.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Unsafe BCM component state file.')
    if not path.exists():
        return {'disabled': []}
    if path.stat().st_mode & 0o077:
        raise ValueError('BCM component state must be private.')
    data = json.loads(path.read_text(encoding='utf-8'))
    disabled = data.get('disabled') if isinstance(data, dict) else None
    if not isinstance(disabled, list) or any(not isinstance(key, str) or key not in FEATURES for key in disabled):
        raise ValueError('Invalid BCM component state.')
    return {'disabled': sorted(set(disabled))}


def enabled(key, home=None):
    if key not in FEATURES:
        raise ValueError('Unknown BCM feature.')
    return key not in set(read(home)['disabled'])


def set_enabled(key, value, home=None):
    if key not in FEATURES or type(value) is not bool:
        raise ValueError('Choose a valid BCM feature and activation state.')
    path = state_path(home)
    lock_path = path.with_name('.component-state.lock')
    if path.parent.is_symlink():
        raise ValueError('Unsafe BCM component state directory.')
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with _LOCK, os.fdopen(os.open(lock_path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'r+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
        current = set(read(home)['disabled'])
        if value:
            current.discard(key)
        else:
            current.add(key)
        _atomic_bytes(path, json.dumps({'disabled': sorted(current)}, sort_keys=True).encode() + b'\n', 0o600)
        fcntl.flock(lock.fileno(),fcntl.LOCK_UN)
    return {'feature': key, 'enabled': value}


if __name__ == '__main__':
    import sys

    try:
        if len(sys.argv) != 2 or sys.argv[1] not in FEATURES:
            raise ValueError('Unknown BCM feature.')
        if not enabled(sys.argv[1]) or (os.environ.get('SSH_CONNECTION') and not enabled('ssh-commands')):
            raise ValueError('This BCM operation is disabled in Manager Settings.')
    except (OSError,ValueError) as error:
        print(error,file=sys.stderr)
        raise SystemExit(1) from None
