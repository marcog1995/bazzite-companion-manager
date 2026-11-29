# Maintenance and recovery

- **Overview → Refresh:** recheck installed components and service state.
- **Overview → Restart All Managed Services:** restart the installed Manager services, recover from systemd start-limit errors, and leave intentionally disabled services off. Steam, SSH and the display manager are not restarted.
- **Diagnostics & documentation:** check dependencies and installation errors without making changes.
- **Controller shortcuts / Keyboard shortcuts / Action aliases → Restore Defaults:** restore only that category after confirmation.
- **Install & updates → Uninstall selected components:** remove the selected modules but keep the Manager and other installed modules.
- **Install & updates → Cleanup & Restore:** reset managed components or uninstall the whole Manager, with confirmation.

If an operation in Konsole fails, read its error message before retrying. Settings survive normal full-release updates. Avoid deleting service or configuration files manually.

**Steam Game Mode indicators:** audio mute may mute the selected device without changing Steam's volume bar; Bluetooth changes may not immediately update Steam's switch. Screen Lock depends on session support and may not display a lock screen in Game Mode.

| Symptom | Check |
| --- | --- |
| A controller shortcut is visible but does nothing | Check that its feature and alias are installed, the row is enabled, and the buttons and hold time match. Run **Test controller input** before changing the mapping. |
| A remote shell cannot find an alias | Copy the full executable path from **SSH Commands**. Connect as the account that owns the mappings. |
| LAN Web cannot be reached | Verify sign-in is configured and the LAN service is enabled. Check the PC address and that the client can reach port 8765 on the trusted network. Sign in again after changing credentials. |
| A display profile restores the wrong output | Inspect `display-profiles audio-list`, preview the profile and capture its audio again with the desired device active. |
| An update stops in Konsole | Read the failing step and any rollback message. If a backup was retained, keep the reported directory until the installation is recovered. Reopen the incoming stable package to retry. |
