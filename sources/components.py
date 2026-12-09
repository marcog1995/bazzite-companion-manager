"""Shared component identifiers, script ownership and install dependencies."""
from pathlib import Path

COMPONENTS = (
    'ssh', 'clipboard', 'audio', 'displays', 'session', 'steam', 'power', 'system',
    'bcm-remote', 'remote-desktop', 'keyboard', 'display-manager', 'decky',
)
CONTROLLER_RUNTIME = 'controller-runtime'
SCRIPTS = {
    'clipboard': ('clipboard-ssh', 'clipboard_bridge.py'),
    'audio': ('audio-control',),
    'displays': ('display-profiles', 'display-ssh', 'display_profiles.py', 'display_audio.py'),
    'session': ('session-switch',),
    'steam': ('steam-ssh', 'steam-actions.py'),
    'power': ('power-ssh',),
    'system': ('system-control',),
    CONTROLLER_RUNTIME: ('controller-shortcuts-config', 'controller_configurator.py'),
}
REQUIRES = {
    'decky': {CONTROLLER_RUNTIME},
    'remote-desktop': {'bcm-remote'},
    'display-manager': {'system'},
}


def has_scripts(directory: Path, component: str) -> bool:
    return all((directory / name).is_file() and not (directory / name).is_symlink()
               for name in SCRIPTS[component])
