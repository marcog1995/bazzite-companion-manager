# Maintenance and recovery

## Diagnostics

- Use **Dashboard → Refresh status** to recheck installed components and service states.
- Use **Dashboard → Restart managed services** to restart active or enabled Manager services and recover from systemd start-limit errors.
- Use **Diagnostics → Run checks** to inspect dependencies and installation errors.
- Use **Restore Defaults** in the controller, keyboard or alias editor to restore that category after confirmation.
- Use **Install & updates → Uninstall selected components** to remove individual modules.
- Use **Install & updates → Cleanup & Restore** to reset managed components or uninstall the Manager.

Review installation, removal and reset results in the global **Operation Log**. For a full release update, check the result in Konsole.

**Steam Game Mode indicators:** audio mute may mute the selected device without changing Steam's volume bar; Bluetooth changes may not immediately update Steam's switch. Screen Lock depends on session support and may not display a lock screen in Game Mode.

| Symptom | Check |
| --- | --- |
| A controller shortcut is visible but does nothing | Check that its feature and alias are installed, the row is enabled, and the buttons and hold time match. Run **Open dry-run reader** before changing the mapping. |
| A controller does not wake the PC | Open **Controllers → Wake-on-Controller**, refresh the device list and read the diagnostic. Check the connection and selected sleep mode, then follow the [hardware verification steps](controllers.md#verify-on-real-hardware). |
| The PC wakes and stays in Desktop Mode | Check **Wake on Controller** and the controller's **Game Mode after wake** switch. Run **Verify wake**, then refresh the device list after the test to see the result. [Hardware verification steps](controllers.md#verify-on-real-hardware) |
| A remote shell cannot find an alias | Copy the full executable path from **Action Aliases & SSH**. Connect as the account that owns the mappings. |
| BCM Remote cannot be reached | Check the active mode and its address in the Manager. For Local HTTP, make sure the device is on the same local network. |
| A display profile restores the wrong output | Inspect `display-profiles audio-list`, preview the profile and capture its audio again with the desired device active. |
| An update stops in Konsole | Read the failing step and any rollback message. If a backup was retained, keep the reported directory until the installation is recovered. Reopen the incoming BCM package to retry. |

## Installed resources

| Resource | Location or name | Removal behavior |
| --- | --- | --- |
| Permanent desktop app | `~/.local/opt/bazzite-companion-manager/Bazzite-Companion-Manager.pyz` | Both full removal modes remove the verified app bundle, KDE launcher and owned icon. |
| User settings | `~/.config/bazzite-companion-manager` | Ordinary uninstall keeps profiles, mappings, pairings, ACME data and managed certificates. Complete Cleanup removes them after any required restore. |
| Installed user data | `~/.local/share/bazzite-companion-manager` | Contains the shared backend, action and controller tools, web assets and pinned streaming downloads. Ordinary uninstall keeps user actions. Complete Cleanup removes the managed copies. |
| Cache and state | `~/.cache/bazzite-companion-manager` and `~/.local/state/bazzite-companion-manager` | Cleanup removes the app cache and keeps any recovery record needed for an outstanding restore. Runtime locks belong to the desktop login session. |
| Launcher and icon | `bazzite-companion-manager.desktop` and the matching icon in the user's data directory | Both full modes refresh the KDE application index. Existing unrelated desktop entries are preserved. |
| User services | `bcm-remote.service`, `bcm-controller-steam.service`, `bcm-controller-gamepads.service` | BCM stops and removes its installed units. Wake on Controller runs inside the existing gamepad reader. |
| File Transfer | Private queue, staging and configuration under the BCM user configuration directory | Updates and ordinary uninstall keep the queue. Complete Cleanup stops BCM Remote, removes owned staging and leaves originals and completed received files in place. |
| Streaming services | Transient `bcm-remote-desktop.service` and `bcm-remote-sunshine.service` | Stop capture and restore temporary display and audio state before removing streaming files. External Sunshine installations are preserved. |
| Optional system services and grants | `bcm-keyboard-hotkeys.service`, `bcm-ydotoold.service`, exact per-user BCM sudoers rules and `90-bazzite-companion-manager-wake-*.rules` | Remove verified BCM resources. Restore recorded USB wake changes. Preserve stock services and rules assigned to other owners. |
| Decky | `~/homebrew/plugins/BazziteCompanionManager` and its matching Decky data, settings and logs | Remove verified plugin files while preserving Decky Loader, Steam and the other plugins. |
| Network resources | BCM-owned Tailscale Serve route, tracked DNS records and optional tracked SSH firewall changes | Remove the owned route, restore eligible DNS records and apply selected dependency cleanup. |

## Development checks

Run the Python regression suite and Remote JavaScript tests from the repository root.

```sh
python3 -m unittest discover -s tests
node --test remote/tests/model.test.js
```

With the JavaScriptCore 6.0 bindings installed, `python3 remote/tests/jsc_model.py` runs the Remote cases without Node.js. The browser checks require GTK 4, WebKitGTK 6, PyGObject and a graphical session. Build the disposable Remote site before running its browser check.

```sh
python3 remote/build.py
python3 remote/tests/webkit_smoke.py
python3 remote/tests/webkit_update_smoke.py
python3 tests/webkit_manager_smoke.py
```

`remote/dist/site` is generated from `remote/public` and the shared BCM Remote guide. The release builder packages the same sources directly.

See [Steam Game Mode compatibility](GAMEMODE.md) for session limitations and [Decky verification and recovery](decky_loader.md) if the Quick Access entry is unavailable.
