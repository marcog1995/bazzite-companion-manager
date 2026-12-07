"""Tests for 1-click Tailscale HTTPS provisioning, renewal, and Manager hooks."""
from contextlib import ExitStack, closing
from http.client import HTTPConnection
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_release import SRC_DIR, build_pyz, current_version

sys.path.insert(0, str(SRC_DIR))
import release_manager


class TailscaleRemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.archive = build_pyz(current_version(), directory)
        cls.payload = directory / 'payload'
        release_manager.extract_payload(cls.archive, cls.payload)
        sys.path.insert(0, str(cls.payload))
        cls.addClassCleanup(sys.path.remove, str(cls.payload))
        cls.backend = importlib.import_module('remote_server')
        cls.manager = cls.backend.bsm
        cls.access = cls.backend.access
        cls.tailscale = cls.backend.remote_tailscale
        cls.fqdn = 'bazzite.tail1234.ts.net'
        cls.ts_ip = '100.88.12.34'
        cls.short_cert = directory / 'short.crt'
        cls.short_key = directory / 'short.key'
        cls.long_cert = directory / 'long.crt'
        cls.long_key = directory / 'long.key'
        for cert, key, days in ((cls.short_cert, cls.short_key, '1'), (cls.long_cert, cls.long_key, '90')):
            subprocess.run([
                'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                '-keyout', str(key), '-out', str(cert), '-days', days,
                '-subj', '/CN=' + cls.fqdn, '-addext', 'subjectAltName=DNS:' + cls.fqdn,
            ], check=True, capture_output=True)
            key.chmod(0o600)

    def setUp(self):
        stack = self.enterContext(ExitStack())
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(Path, 'home', return_value=home))
        cfg = home / 'settings'
        cfg.mkdir()
        for obj, values in (
            (self.manager, {'HOME': home, 'CONF': cfg,
                            'TAILSCALE_HELPER': self.payload / 'remote_tailscale.py',
                            'CORE_INSTALLER': self.payload / 'Bazzite-Complete/Bazzite-Toolkit/install-components.py'}),
            (self.access, {'ROOT': cfg, 'SETTINGS': cfg / 'remote-settings.json',
                           'DEVICES': cfg / 'remote-devices.json', 'INVITE': cfg / 'remote-invite.json'}),
        ):
            for key, value in values.items():
                stack.enter_context(patch.object(obj, key, value))
        stack.enter_context(patch.object(self.manager.release_manager, 'runtime_dir', return_value=home))

    def _ready_status_json(self, **overrides):
        payload = {
            'BackendState': 'Running',
            'Self': {
                'DNSName': self.fqdn + '.',
                'TailscaleIPs': [self.ts_ip, 'fd7a:115c:a1e0::1'],
            },
            'CertDomains': [self.fqdn],
        }
        payload.update(overrides)
        return json.dumps(payload)

    def test_status_reports_all_tailscale_readiness_states(self):
        ts = self.tailscale
        booted = {'booted': True, 'requested-packages': []}
        staged = {'booted': False, 'staged': True, 'requested-packages': ['tailscale']}

        with patch.object(ts.shutil, 'which', side_effect=lambda cmd: '/usr/bin/rpm-ostree' if cmd == 'rpm-ostree' else None), \
             patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps({'deployments': [booted]}))):
            missing = ts.status()
            self.assertEqual((missing['state'], missing['available'], missing['canInstall']), ('missing', False, True))

        with patch.object(ts.shutil, 'which', side_effect=lambda cmd: '/usr/bin/rpm-ostree' if cmd == 'rpm-ostree' else None), \
             patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps({'deployments': [staged, booted]}))):
            restart = ts.status()
            self.assertEqual((restart['state'], restart['available']), ('restart', False))
            self.assertIn('Restart Bazzite', restart['message'])

        with patch.object(ts.shutil, 'which', side_effect=lambda cmd: '/usr/bin/' + cmd), \
             patch.object(ts, '_daemon_active', return_value=False), \
             patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, stdout='', stderr='failed to connect to local tailscaled')):
            stopped = ts.status()
            self.assertEqual((stopped['state'], stopped['available'], stopped['daemonActive']), ('stopped', False, False))

        with patch.object(ts.shutil, 'which', side_effect=lambda cmd: '/usr/bin/' + cmd), \
             patch.object(ts, '_daemon_active', return_value=True):
            with patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=self._ready_status_json(BackendState='NeedsLogin'))):
                login = ts.status()
                self.assertEqual((login['state'], login['available']), ('needs_login', False))

            with patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=self._ready_status_json(CertDomains=[]))):
                disabled = ts.status()
                self.assertEqual((disabled['state'], disabled['available'], disabled['hostname']), ('https_disabled', False, self.fqdn))

            with patch.object(ts.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=self._ready_status_json())):
                ready = ts.status()
                self.assertEqual((ready['state'], ready['available'], ready['hostname'], ready['ip']),
                                 ('ready', True, self.fqdn, self.ts_ip))
                self.assertEqual(ready['endpoint'], f'https://{self.fqdn}:8766')
                self.assertEqual(ready['app'], f'https://{self.fqdn}:8766/')

    def test_provision_and_renewal_publish_verified_private_pem_and_handle_operator_error(self):
        ts, access = self.tailscale, self.access
        real_run = subprocess.run
        cert_source = {'cert': self.short_cert, 'key': self.short_key, 'deny': False}
        cert_calls = []

        def fake_run(args, **kwargs):
            if args[0] != '/usr/bin/tailscale':
                return real_run(args, **kwargs)
            if args[1] == 'status':
                return subprocess.CompletedProcess(args, 0, stdout=self._ready_status_json(), stderr='')
            if args[1] == 'cert':
                cert_calls.append(args)
                if cert_source['deny']:
                    return subprocess.CompletedProcess(args, 1, stdout='', stderr='Access denied: cert access denied')
                cert_path = Path(args[args.index('--cert-file') + 1])
                key_path = Path(args[args.index('--key-file') + 1])
                cert_path.write_bytes(cert_source['cert'].read_bytes())
                key_path.write_bytes(cert_source['key'].read_bytes())
                return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
            return real_run(args, **kwargs)

        with patch.dict(os.environ, {'SSL_CERT_FILE': str(self.short_cert)}), \
             patch.object(ts.shutil, 'which', side_effect=lambda cmd: '/usr/bin/' + cmd), \
             patch.object(ts, '_daemon_active', return_value=True), \
             patch.object(ts, 'local_tailscale_address', return_value=self.ts_ip), \
             patch.object(ts.subprocess, 'run', side_effect=fake_run):
            cert_source['deny'] = True
            with self.assertRaises(ts.OperatorRequiredError):
                ts.provision()

            cert_source['deny'] = False
            fqdn, bind_ip, pem = ts.provision()
            self.assertEqual((fqdn, bind_ip), (self.fqdn, self.ts_ip))
            self.assertEqual(pem.stat().st_mode & 0o777, 0o600)
            self.assertEqual(pem.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(pem.read_bytes(), self.short_cert.read_bytes().rstrip(b'\n') + b'\n' + self.short_key.read_bytes())

            # Renewal triggers when certificate expires within 30 days (short cert = 1 day).
            managed = {
                'enabled': True, 'transport': 'https', 'tlsProvider': 'tailscale',
                'endpoint': f'https://{self.fqdn}:8766', 'app': f'https://{self.fqdn}:8766/',
                'origin': f'https://{self.fqdn}:8766', 'bind': self.ts_ip, 'name': 'Bazzite PC',
                'certificate': str(pem), 'key': str(pem), 'staticDirectory': '',
            }
            access.write(access.SETTINGS, managed)
            cert_source.update(cert=self.long_cert, key=self.long_key)
            with patch.dict(os.environ, {'SSL_CERT_FILE': str(self.long_cert)}):
                self.assertTrue(ts.renew(managed))
                self.assertEqual(pem.read_bytes(), self.long_cert.read_bytes().rstrip(b'\n') + b'\n' + self.long_key.read_bytes())
                # Now valid for 90 days (>30 days): renew skips tailscale cert.
                before_calls = len(cert_calls)
                self.assertFalse(ts.renew(managed))
                self.assertEqual(len(cert_calls), before_calls)

    def test_tailscale_cgnat_bind_validation_requires_tailscale_provider_and_local_interface(self):
        access = self.access
        app = access.app_directory()
        app.mkdir(parents=True, exist_ok=True)
        (app / 'index.html').touch()
        base = {
            'transport': 'https', 'name': 'Bazzite PC', 'bind': self.ts_ip,
            'endpoint': f'https://{self.fqdn}:8766', 'app': f'https://{self.fqdn}:8766/',
            'certificate': str(self.long_cert), 'key': str(self.long_key),
            'staticDirectory': str(app),
        }
        # CGNAT IP rejected when tlsProvider is not 'tailscale'.
        with self.assertRaisesRegex(ValueError, 'private IPv4'):
            access.configure(base)

        # Non-.ts.net hostname rejected in tailscale mode.
        with patch.object(access.socket, 'socket'):
            with self.assertRaisesRegex(ValueError, r'\*\.ts\.net'):
                access.configure({**base, 'tlsProvider': 'tailscale',
                                  'endpoint': 'https://pc.example.net:8766',
                                  'app': 'https://pc.example.net:8766/'})

        # Unowned local interface rejected in tailscale mode.
        with patch.object(access.socket, 'socket') as sock:
            sock.return_value.__enter__.return_value.bind.side_effect = OSError('cannot assign')
            with self.assertRaisesRegex(ValueError, 'active local interface'):
                access.configure({**base, 'tlsProvider': 'tailscale'})

        # Valid local Tailscale interface + *.ts.net succeeds.
        with patch.object(access.socket, 'socket'):
            cfg = access.configure({**base, 'tlsProvider': 'tailscale'})
        self.assertEqual(cfg['tlsProvider'], 'tailscale')
        self.assertEqual(cfg['bind'], self.ts_ip)
        self.assertEqual(cfg['endpoint'], f'https://{self.fqdn}:8766')

    def test_manager_tailscale_endpoints_and_packaging_integrity(self):
        manager, access, ts = self.manager, self.access, self.tailscale
        app = access.app_directory()
        app.mkdir(parents=True, exist_ok=True)
        for name in ('index.html', 'manifest.webmanifest', 'sw.js'):
            (app / name).touch()
        unit = manager.HOME / '.config/systemd/user' / access.UNIT
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.touch()
        pem = manager.HOME / 'tailscale.pem'
        pem.write_bytes(self.long_cert.read_bytes() + self.long_key.read_bytes())
        pem.chmod(0o600)

        server = manager.LocalServer(('127.0.0.1', 0), manager.Handler)
        server.secret = 'fixture-ts-session'
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None):
            headers = {'X-Bazzite-Token': server.secret, 'Content-Type': 'application/json'}
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=3)) as conn:
                conn.request(method, path, json.dumps(body) if body else None, headers)
                reply = conn.getresponse()
                return reply.status, json.load(reply)

        with closing(ts.socket.socket()) as probe:
            probe.bind(('127.0.0.1', 0))
            test_port = probe.getsockname()[1]

        ready_info = ts._status_payload('ready', 'Ready', hostname=self.fqdn, ip='127.0.0.1', daemon_active=True)
        with patch.object(manager, '_REMOTE_SETUP', {}), \
             patch.object(access, 'DEFAULT_PORT', test_port), \
             patch.object(access, 'tailscale_ipv4', return_value=True), \
             patch.object(ts, 'status', return_value=ready_info), \
             patch.object(ts, 'provision', return_value=(self.fqdn, '127.0.0.1', pem)), \
             patch.object(manager, 'script_check', return_value={'code': 0, 'output': 'disabled'}), \
             patch.object(manager, 'verify_remote_https') as verify:
            code, remote_info = call('GET', '/api/lan/remote')
            self.assertEqual(code, 200)
            self.assertEqual(remote_info['tailscale']['state'], 'ready')

            code, state = call('POST', '/api/lan/remote', {'operation': 'tailscale-provision'})
            self.assertEqual(code, 200, state)
            for _ in range(50):
                code, state = call('GET', '/api/lan/remote/setup')
                if not state['running']:
                    break
                time.sleep(0.02)
            self.assertEqual((code, state['running'], state['success']), (200, False, True), state)
            saved = access.settings()
            self.assertEqual(saved['tlsProvider'], 'tailscale')
            self.assertEqual(saved['endpoint'], f'https://{self.fqdn}:{test_port}')
            verify.assert_called_once_with(saved)

        with patch.object(manager, '_REMOTE_SETUP', {}), \
             patch.object(ts, 'status', return_value=ready_info), \
             patch.object(ts, 'provision', side_effect=ts.OperatorRequiredError('Operator needed')):
            code, _ = call('POST', '/api/lan/remote', {'operation': 'tailscale-provision'})
            self.assertEqual(code, 200)
            for _ in range(50):
                code, state = call('GET', '/api/lan/remote/setup')
                if not state['running']:
                    break
                time.sleep(0.02)
            self.assertEqual((code, state['success'], state['needsOperator']), (200, False, True), state)

        with patch.object(manager, 'terminal_action', return_value={'jobToken': 'ts-job'}) as term, \
             patch.object(manager.webbrowser, 'open', return_value=True) as open_browser:
            self.assertEqual(call('POST', '/api/lan/remote', {'operation': 'tailscale-setup'})[0], 200)
            self.assertEqual(term.call_args.args[0][-1], '--setup')
            self.assertEqual(call('POST', '/api/lan/remote', {'operation': 'tailscale-operator'})[0], 200)
            self.assertEqual(term.call_args.args[0][-1], '--operator')
            self.assertEqual(call('POST', '/api/lan/remote', {'operation': 'tailscale-install'})[0], 200)
            self.assertEqual(term.call_args.args[0][-1], '--tailscale-dependencies')
            self.assertEqual(call('POST', '/api/lan/remote', {'operation': 'install-acme-support'})[0], 200)
            self.assertEqual(term.call_args.args[0][-1], '--acme-dependencies')
            self.assertEqual(call('POST', '/api/lan/remote', {'operation': 'tailscale-console'})[0], 200)
            open_browser.assert_called_once_with(ts.TAILSCALE_DNS_CONSOLE_URL, new=2)

        # Verify remote_tailscale.py is bundled in the .pyz and enforced from 1.4.6+,
        # while existing 1.4.5 installations without remote_tailscale.py remain inspectable on upgrade.
        with ZipFile(self.archive) as source:
            self.assertIn('remote_tailscale.py', source.namelist())
        with tempfile.TemporaryDirectory() as work:
            legacy_145 = Path(work) / 'legacy-145.pyz'
            with ZipFile(self.archive) as source, ZipFile(legacy_145, 'w') as target:
                for member in source.infolist():
                    if member.filename != 'remote_tailscale.py':
                        target.writestr(member, source.read(member))
            self.assertEqual(release_manager.inspect_pyz(legacy_145)['version'], current_version())

            future_146 = Path(work) / 'missing-tailscale-146.pyz'
            with ZipFile(self.archive) as source, ZipFile(future_146, 'w') as target:
                for member in source.infolist():
                    if member.filename == 'remote_tailscale.py':
                        continue
                    data = source.read(member)
                    if member.filename == 'release.json':
                        meta = json.loads(data)
                        meta['version'] = '1.4.6'
                        data = json.dumps(meta).encode()
                    elif member.filename == 'Decky/BazziteShortcutsManager/package.json':
                        pkg = json.loads(data)
                        pkg['version'] = '1.4.6'
                        data = json.dumps(pkg).encode()
                    elif member.filename == 'release_manager.py':
                        data = data.replace(f"VERSION = '{current_version()}'".encode(), b"VERSION = '1.4.6'")
                    elif member.filename == 'BSM-Remote/sw.js':
                        data = data.replace(f"const VERSION = '{current_version()}-".encode(), b"const VERSION = '1.4.6-")
                    target.writestr(member, data)
            with self.assertRaisesRegex(ValueError, 'Tailscale'):
                release_manager.inspect_pyz(future_146)


if __name__ == '__main__':
    unittest.main()
