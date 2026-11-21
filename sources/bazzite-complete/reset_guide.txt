# Maintenance and recovery

- **Overview → Refresh:** recheck installed components and service state.
- **Overview → Restart All Managed Services:** restart the installed Manager services, recover from systemd start-limit errors, and leave intentionally disabled services off. Steam, SSH and the display manager are not restarted.
- **Diagnostics & documentation:** check dependencies and installation errors without making changes.
- **Controller shortcuts / Keyboard shortcuts / Action aliases → Restore Defaults:** restore only that category after confirmation.
- **Install & updates → Uninstall selected components:** remove the selected modules but keep the Manager and other installed modules.
- **Install & updates → Cleanup & Restore:** reset managed components or uninstall the whole Manager, with confirmation.

If an operation in Konsole fails, read its error message before retrying. Settings survive normal full-release updates. Avoid deleting service or configuration files manually.

**Steam Game Mode indicators:** audio mute may mute the selected device without changing Steam's volume bar; Bluetooth changes may not immediately update Steam's switch. Screen Lock depends on session support and may not display a lock screen in Game Mode.
