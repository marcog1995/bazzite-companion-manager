"""Decky Loader entry point. Minimal RPC forwarder; no background workers."""
import asyncio
import json
import os
from pathlib import Path
import pwd
import subprocess

import decky

BRIDGE = Path(__file__).resolve().parent / 'bridge.py'
MAX_STDOUT = 250_000


class Plugin:
    def __init__(self):
        self._lock = asyncio.Lock()

    async def _main(self):
        decky.logger.info('Bazzite Shortcuts Manager: controller editor available')

    def _target_user(self):
        user_home = Path(decky.DECKY_USER_HOME).resolve()
        details = pwd.getpwuid(user_home.stat().st_uid)
        if details.pw_uid == 0 or Path(details.pw_dir).resolve() != user_home:
            raise ValueError('Cannot determine a non-root desktop account')
        return details

    @staticmethod
    def _call_bridge(operation, data, details):
        if operation not in ('get', 'save', 'reference'):
            raise ValueError('Unsupported RPC')
        if BRIDGE.is_symlink() or not BRIDGE.is_file():
            raise ValueError('Decky bridge file missing')
        payload = json.dumps(data, ensure_ascii=False)
        if len(payload.encode('utf-8')) > 98_000:
            raise ValueError('Request too large')
        env = {
            'HOME': details.pw_dir, 'USER': details.pw_name, 'LOGNAME': details.pw_name,
            'PATH': '/usr/local/bin:/usr/bin:/bin',
            'XDG_RUNTIME_DIR': f'/run/user/{details.pw_uid}',
            'DBUS_SESSION_BUS_ADDRESS': f'unix:path=/run/user/{details.pw_uid}/bus',
            'LANG': 'C.UTF-8',
        }
        identity = {}
        if os.geteuid() == 0:
            # Popen's native uid/gid drop avoids preexec_fn in a threaded host.
            identity = {
                'user': details.pw_uid,
                'group': details.pw_gid,
                'extra_groups': os.getgrouplist(details.pw_name, details.pw_gid),
            }
        elif os.geteuid() != details.pw_uid:
            raise ValueError('Plugin cannot access the desktop account')
        proc = subprocess.run(
            ['/usr/bin/python3', str(BRIDGE), operation],
            input=payload, text=True, capture_output=True, timeout=25,
            cwd=details.pw_dir, env=env, **identity,
        )
        for line in proc.stderr.splitlines():
            if line.startswith('Decky '):
                decky.logger.info(line[:300])
        if len(proc.stdout) > MAX_STDOUT:
            raise ValueError('Response exceeds limit')
        try:
            response = json.loads(proc.stdout)
        except (json.JSONDecodeError, ValueError):
            raise ValueError('Controller backend did not return valid data')
        if not isinstance(response, dict):
            raise ValueError('Controller backend did not return a JSON object')
        if not response.get('ok'):
            raise ValueError(str(response.get('error', 'Controller backend error'))[:500])
        return response['result']

    async def get_mappings(self, which: str = 'steam'):
        async with self._lock:
            return await asyncio.to_thread(self._call_bridge, 'get', {'which': which}, self._target_user())

    async def get_reference(self):
        async with self._lock:
            return await asyncio.to_thread(self._call_bridge, 'reference', {}, self._target_user())

    async def save_mappings(self, which: str, bindings: list, revision: str):
        async with self._lock:
            return await asyncio.to_thread(self._call_bridge, 'save',
                {'which': which, 'bindings': bindings, 'revision': revision}, self._target_user())
