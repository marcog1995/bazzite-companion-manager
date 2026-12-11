"""Shared component identifiers, script ownership and install dependencies."""
from pathlib import Path

COMPONENTS = (
    'ssh', 'clipboard', 'audio', 'displays', 'session', 'steam', 'power', 'system',
    'bcm-remote', 'remote-desktop', 'remote-input', 'keyboard', 'display-manager', 'decky',
)
CONTROLLER_RUNTIME = 'controller-runtime'
# Public install choices deliberately hide implementation modules. The installer
# still stages each module independently so ownership, repair and rollback stay
# precise.
SYSTEM_FEATURES = ('clipboard', 'audio', 'displays', 'session', 'steam', 'power', 'system', 'display-manager')
PACKAGE_CHOICES = {
    'system-features': SYSTEM_FEATURES,
    'bcm-remote': ('bcm-remote', 'remote-desktop', 'remote-input'),
    'decky': ('decky',),
    'input-controller': (CONTROLLER_RUNTIME,),
    'input-keyboard': ('keyboard',),
    'input-ssh': ('ssh',),
}
# Installation requirements include shared implementation modules, while the
# package choice above remains the ownership boundary used by selective
# removal. A shared module is retained if another selected package still uses
# it (see REQUIRES and the uninstaller's dependency check).
FEATURES = {
    'bcm-remote': ('bcm-remote',), 'decky': ('decky',),
    'clipboard': ('clipboard',), 'system-audio': ('audio',), 'display-hdr': ('displays',),
    'system-power': ('power',), 'system-session': ('session',), 'system-controls': ('system',),
    'steam-controls': ('steam',), 'display-manager': ('display-manager',),
    'file-transfer': ('bcm-remote',), 'remote-clipboard': ('bcm-remote', 'clipboard'),
    'remote-input': ('bcm-remote', 'remote-input'), 'remote-desktop': ('bcm-remote', 'remote-desktop'),
    'controller-input': (CONTROLLER_RUNTIME,), 'keyboard-shortcuts': ('keyboard',), 'ssh-commands': ('ssh',),
}
FEATURE_FOR_COMPONENT = {
    'bcm-remote': 'bcm-remote', 'decky': 'decky', 'clipboard': 'clipboard', 'audio': 'system-audio',
    'displays': 'display-hdr', 'power': 'system-power', 'session': 'system-session',
    'system': 'system-controls', 'steam': 'steam-controls', 'display-manager': 'display-manager',
    'remote-input': 'remote-input', 'remote-desktop': 'remote-desktop', 'keyboard': 'keyboard-shortcuts',
    'ssh': 'ssh-commands', CONTROLLER_RUNTIME: 'controller-input',
}
SCRIPTS = {
    'clipboard': ('clipboard-ssh', 'clipboard_bridge.py', 'gamescope_keyboard.py'),
    'remote-input': ('remote-input',),
    'audio': ('audio-control',),
    'displays': ('display-profiles', 'display-ssh', 'display_profiles.py', 'display_audio.py'),
    'session': ('session-switch',),
    'steam': ('steam-ssh', 'steam-actions.py'),
    'power': ('power-ssh',),
    'system': ('system-control',),
    CONTROLLER_RUNTIME: ('controller-shortcuts-config', 'controller_configurator.py'),
}
REQUIRES = {
    # Remote Clipboard calls the existing Clipboard implementation. Reuse its
    # scripts and shared ydotool dependency rather than adding a second path.
    'bcm-remote': {'clipboard'},
    'decky': {CONTROLLER_RUNTIME},
    'remote-desktop': {'bcm-remote'},
    'remote-input': {'bcm-remote'},
    'display-manager': {'system'},
}


def required_modules(modules):
    """Resolve the installed resources needed by the selected modules."""
    result = set(modules)
    remaining = list(result)
    while remaining:
        dependencies = REQUIRES.get(remaining.pop(), set()) - result
        result.update(dependencies)
        remaining.extend(dependencies)
    return result


PACKAGE_REQUIREMENTS = {package: tuple(sorted(required_modules(modules)))
                        for package, modules in PACKAGE_CHOICES.items()}


def has_scripts(directory: Path, component: str) -> bool:
    return all((directory / name).is_file() and not (directory / name).is_symlink()
               for name in SCRIPTS[component])
