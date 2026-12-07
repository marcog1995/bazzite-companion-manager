#!/usr/bin/env python3
"""Provision, activate, and renew BSM Remote HTTPS certificates via Tailscale."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

import release_manager
import remote_access as access

TAILSCALE_DNS_CONSOLE_URL = 'https://login.tailscale.com/admin/dns'
USERNAME = re.compile(r'[A-Za-z_][\w.-]*')


class SetupError(ValueError):
    """An error safe to display in the Manager UI."""


class OperatorRequiredError(SetupError):
    """Raised when tailscale cert requires operator permission for the desktop user."""


def ts_hostname(value):
    """Return a canonical *.ts.net MagicDNS hostname or empty string."""
    if not isinstance(value, str):
        return ''
    host = value.strip().rstrip('.').lower()
    if not host.endswith('.ts.net') or host.count('.') < 2:
        return ''
    return host if access.setup_hostname(host) == host else ''


def _tailscale_in_next_deployment():
    ostree = shutil.which('rpm-ostree')
    if not ostree:
        return False
    try:
        report = subprocess.run([ostree, 'status', '--json'], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=5, check=True)
        default, *_ = json.loads(report.stdout)['deployments']
        return default.get('booted') is False and 'tailscale' in default.get('requested-packages', [])
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError):
        return False


def _daemon_active():
    if not shutil.which('systemctl'):
        return False
    try:
        result = subprocess.run(['systemctl', 'is-active', '--quiet', 'tailscaled.service'],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=2)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _status_payload(state, message, *, hostname='', ip='', can_install=False, daemon_active=False):
    endpoint = f'https://{hostname}:{access.DEFAULT_PORT}' if hostname else ''
    return {
        'available': state == 'ready',
        'state': state,
        'message': message,
        'hostname': hostname,
        'ip': ip,
        'endpoint': endpoint,
        'app': endpoint + '/' if endpoint else '',
        'canInstall': can_install,
        'daemonActive': daemon_active,
        'consoleUrl': TAILSCALE_DNS_CONSOLE_URL,
        'port': access.DEFAULT_PORT,
    }


def status():
    """Inspect local Tailscale readiness without modifying network or system state."""
    executable = shutil.which('tailscale')
    if not executable:
        if _tailscale_in_next_deployment():
            return _status_payload('restart', 'Restart Bazzite to activate Tailscale.')
        return _status_payload(
            'missing',
            'Tailscale is not installed on this system. Install Tailscale to use 1-click Tailscale HTTPS.',
            can_install=bool(shutil.which('rpm-ostree')),
        )

    daemon_active = _daemon_active()
    try:
        result = subprocess.run([executable, 'status', '--json'], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return _status_payload(
            'stopped',
            'Could not query Tailscale status. Select Enable & Sign In to Tailscale to start it.',
            daemon_active=daemon_active,
        )

    if result.returncode != 0:
        if not daemon_active:
            return _status_payload(
                'stopped',
                'Tailscale is installed, but its system service is disabled. Select Enable & Sign In to Tailscale to activate it.',
                daemon_active=False,
            )
        return _status_payload(
            'stopped',
            'Tailscale is not running. Select Enable & Sign In to Tailscale to start it.',
            daemon_active=daemon_active,
        )

    try:
        data = json.loads(result.stdout)
        if not isinstance(data, dict):
            raise ValueError('Invalid status payload')
    except (ValueError, TypeError):
        return _status_payload(
            'stopped',
            'Tailscale returned an unrecognized status. Check Tailscale and retry.',
            daemon_active=daemon_active,
        )

    backend_state = str(data.get('BackendState') or '')
    self_node = data.get('Self') if isinstance(data.get('Self'), dict) else {}
    hostname = ts_hostname(self_node.get('DNSName') or '')
    raw_ips = self_node.get('TailscaleIPs') if isinstance(self_node.get('TailscaleIPs'), list) else []
    tailscale_ip = next((ip for ip in raw_ips if isinstance(ip, str) and access.tailscale_ipv4(ip)), '')
    raw_domains = data.get('CertDomains') if isinstance(data.get('CertDomains'), list) else []
    cert_domains = {ts_hostname(item) for item in raw_domains if ts_hostname(item)}

    if backend_state in ('NeedsLogin', 'NeedsMachineAuth'):
        return _status_payload(
            'needs_login',
            'Sign in to Tailscale on this PC to enable 1-click Tailscale HTTPS.',
            hostname=hostname, ip=tailscale_ip, daemon_active=True,
        )
    if backend_state != 'Running':
        return _status_payload(
            'stopped',
            'Tailscale is stopped. Select Enable & Sign In to Tailscale to connect.',
            hostname=hostname, ip=tailscale_ip, daemon_active=daemon_active,
        )
    if not hostname or not tailscale_ip:
        return _status_payload(
            'https_disabled',
            'Enable MagicDNS and HTTPS Certificates in your Tailscale Admin Console (DNS tab), then refresh.',
            hostname=hostname, ip=tailscale_ip, daemon_active=True,
        )
    if hostname not in cert_domains:
        return _status_payload(
            'https_disabled',
            'Enable HTTPS Certificates in your Tailscale Admin Console (DNS tab), then refresh.',
            hostname=hostname, ip=tailscale_ip, daemon_active=True,
        )
    return _status_payload(
        'ready',
        'Tailscale HTTPS is ready. Works on home Wi-Fi and away from home with no router setup.',
        hostname=hostname, ip=tailscale_ip, daemon_active=True,
    )


def local_tailscale_address(ip):
    """Verify that a Tailscale CGNAT IPv4 address belongs to a local interface on this PC."""
    if not access.tailscale_ipv4(ip):
        raise SetupError('Tailscale did not report a valid local Tailscale IPv4 address.')
    try:
        with socket.socket() as probe:
            probe.bind((ip, 0))
    except OSError:
        raise SetupError('The Tailscale IPv4 address is not active on this PC. Check Tailscale and retry.') from None
    return ip


def profile_dir(hostname):
    return access.ROOT / 'remote-tailscale' / hostname


def _private_directory(path):
    release_manager._safe_parent(path / '.managed')
    path.chmod(0o700)


def _publish_certificate(hostname, directory, cert_bytes, key_bytes):
    if not 0 < len(cert_bytes) <= 512_000 or not 0 < len(key_bytes) <= 64_000:
        raise SetupError('Tailscale returned an invalid HTTPS certificate.')
    pem = cert_bytes.rstrip(b'\n') + b'\n' + key_bytes
    target = directory / 'server.pem'
    with tempfile.NamedTemporaryFile(dir=directory) as candidate:
        candidate.write(pem)
        candidate.flush()
        os.chmod(candidate.name, 0o600)
        try:
            access.tls_context({'certificate': candidate.name, 'key': candidate.name})
            result = subprocess.run(
                ['openssl', 'verify', '-verify_hostname', hostname,
                 '-untrusted', candidate.name, candidate.name],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=5,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            raise SetupError('Could not verify the issued Tailscale HTTPS certificate.') from None
        if result.returncode:
            raise SetupError('The issued Tailscale certificate is not trusted for this hostname.')
    if not target.is_file() or target.is_symlink() or target.read_bytes() != pem or target.stat().st_mode & 0o077:
        release_manager._atomic_bytes(target, pem, 0o600)
    return target


def _issue_certificate(executable, hostname, directory):
    with tempfile.TemporaryDirectory(prefix='.ts-cert-', dir=directory) as stage:
        stage_dir = Path(stage)
        stage_dir.chmod(0o700)
        cert_file = stage_dir / 'fullchain.crt'
        key_file = stage_dir / 'privkey.key'
        try:
            result = subprocess.run(
                [executable, 'cert', '--cert-file', str(cert_file), '--key-file', str(key_file), hostname],
                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=120, umask=0o077,
            )
        except subprocess.TimeoutExpired:
            raise SetupError('Tailscale certificate issuance timed out. Check Internet access and retry.') from None
        except OSError:
            raise SetupError('Could not execute the Tailscale CLI.') from None
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or '').lower()
            if any(token in detail for token in ('access denied', 'permission', 'must be root', 'operator', 'sudo')):
                raise OperatorRequiredError(
                    'Tailscale requires operator permission for your user to issue certificates. '
                    'Select Grant Tailscale Certificate Access and retry.'
                )
            if any(token in detail for token in ('https', 'cert', 'not enabled', 'magicdns')):
                raise SetupError(
                    'Enable HTTPS Certificates in your Tailscale Admin Console (DNS tab), then retry.'
                )
            raise SetupError('Tailscale could not issue the HTTPS certificate. Check Tailscale status and retry.')
        try:
            cert_bytes = cert_file.read_bytes()
            key_bytes = key_file.read_bytes()
        except OSError:
            raise SetupError('Tailscale did not write the certificate and private key.') from None
    return _publish_certificate(hostname, directory, cert_bytes, key_bytes)


def provision(hostname=None):
    """Issue and atomically publish a verified Let's Encrypt certificate via Tailscale."""
    executable = shutil.which('tailscale')
    if not executable:
        raise SetupError('Tailscale is not installed on this system.')
    info = status()
    if info['state'] != 'ready':
        raise SetupError(info['message'])
    fqdn = ts_hostname(hostname or info['hostname'])
    if not fqdn or fqdn != info['hostname']:
        raise SetupError('The Tailscale hostname changed. Refresh BSM Remote and try again.')
    bind_ip = local_tailscale_address(info['ip'])
    directory = profile_dir(fqdn)
    _private_directory(directory)
    pem = _issue_certificate(executable, fqdn, directory)
    return fqdn, bind_ip, pem


def renew(config):
    """Renew a Tailscale-managed certificate within 30 days of expiry."""
    if config.get('tlsProvider') != 'tailscale':
        return False
    hostname = ts_hostname(urlsplit(config.get('endpoint', '')).hostname or '')
    if not hostname:
        return False
    directory = profile_dir(hostname)
    if any(config.get(key) != str(directory / 'server.pem') for key in ('certificate', 'key')):
        return False
    try:
        valid = subprocess.run(
            ['openssl', 'x509', '-checkend', str(30 * 24 * 60 * 60),
             '-noout', '-in', config['certificate']],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        raise SetupError('OpenSSL is unavailable to check Tailscale certificate expiry.') from None
    if valid.returncode == 0:
        return False
    executable = shutil.which('tailscale')
    if not executable:
        raise SetupError('Tailscale is unavailable for certificate renewal.')
    with release_manager.installation_lock():
        if access.settings() != config:
            return False
        before = hashlib.sha256((directory / 'server.pem').read_bytes()).digest()
        pem = _issue_certificate(executable, hostname, directory)
        return hashlib.sha256(pem.read_bytes()).digest() != before


def interactive_setup(*, operator_only=False):
    """Enable tailscaled, grant user operator permission, and sign in interactively in Konsole."""
    if os.geteuid() == 0:
        raise SetupError('Run Tailscale setup as your desktop user, not root.')
    executable = shutil.which('tailscale')
    if not executable:
        raise SetupError('Tailscale is not installed. Use Install Tailscale first.')
    username = pwd.getpwuid(os.getuid()).pw_name
    if not USERNAME.fullmatch(username):
        raise SetupError('Unsupported desktop username.')

    print('Enabling the Tailscale system service…', flush=True)
    subprocess.run(['sudo', 'systemctl', 'enable', '--now', 'tailscaled.service'], check=True)
    print(f'Granting Tailscale operator permission to {username} for automatic certificate renewal…', flush=True)
    subprocess.run(['sudo', executable, 'set', f'--operator={username}'], check=True)

    current = status()
    if not operator_only and current['state'] in ('stopped', 'needs_login'):
        print('\nStarting Tailscale sign-in. Open the link shown below to connect this PC to your Tailnet…\n', flush=True)
        subprocess.run(['sudo', executable, 'up', f'--operator={username}'], check=True)
        current = status()

    print('\nTailscale status:', current['state'], '-', current['message'], flush=True)
    if current['state'] == 'https_disabled':
        print('Open ' + TAILSCALE_DNS_CONSOLE_URL + ' and enable MagicDNS and HTTPS Certificates.', flush=True)
    elif current['state'] == 'ready':
        print('Ready! Return to Bazzite Shortcuts Manager -> BSM Remote and click Enable Tailscale HTTPS.', flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description='Interactive Tailscale setup for BSM Remote HTTPS')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--setup', action='store_true', help='Enable tailscaled, set operator, and sign in')
    group.add_argument('--operator', action='store_true', help='Grant Tailscale operator permission to current user')
    args = parser.parse_args()
    try:
        return interactive_setup(operator_only=args.operator)
    except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt) as exc:
        print('ERROR:', exc, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
