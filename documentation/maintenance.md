# Maintenance and recovery

- Use **Overview → Refresh status** to recheck installed components and service states.
- Use **Overview → Restart managed services** to restart active or enabled Manager services and recover from systemd start-limit errors.
- Use **Diagnostics & docs → Run checks** to inspect dependencies and installation errors.
- Use **Restore Defaults** in the controller, keyboard or alias editor to restore that category after confirmation.
- Use **Install & updates → Uninstall selected components** to remove individual modules.
- Use **Install & updates → Cleanup & Restore** to reset managed components or uninstall the Manager.

Review installation, removal and reset results under **Operation log** in **Install & updates**. For a full release update, check the result in Konsole.

**Steam Game Mode indicators:** audio mute may mute the selected device without changing Steam's volume bar; Bluetooth changes may not immediately update Steam's switch. Screen Lock depends on session support and may not display a lock screen in Game Mode.

| Symptom | Check |
| --- | --- |
| A controller shortcut is visible but does nothing | Check that its feature and alias are installed, the row is enabled, and the buttons and hold time match. Run **Open dry-run reader** before changing the mapping. |
| A controller does not wake the PC | Open **Controllers → Wake-on-Controller**, refresh the device list and read the diagnostic. Check the connection and selected sleep mode, then follow the [hardware verification steps](controllers.md#verify-on-real-hardware). |
| The PC wakes and stays in Desktop Mode | Check **Switch to Game Mode on Controller Wake** and the controller's **Game Mode after wake** switch. Run **Verify wake**, then refresh the device list after the test to see the result. [Hardware verification steps](controllers.md#verify-on-real-hardware) |
| A remote shell cannot find an alias | Copy the full executable path from **SSH Commands**. Connect as the account that owns the mappings. |
| BSM Remote cannot be reached | Verify BSM Remote is enabled (Instant LAN HTTP or HTTPS) and its user service is active. Check the PC private LAN IPv4 or DNS address and that port 8766 is reachable on the trusted local network. |
| A display profile restores the wrong output | Inspect `display-profiles audio-list`, preview the profile and capture its audio again with the desired device active. |
| An update stops in Konsole | Read the failing step and any rollback message. If a backup was retained, keep the reported directory until the installation is recovered. Reopen the incoming stable package to retry. |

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
python3 tests/webkit_manager_smoke.py
```

`remote/dist/site` is generated from `remote/public` and the shared BSM Remote guide. The release builder packages the same sources directly.
