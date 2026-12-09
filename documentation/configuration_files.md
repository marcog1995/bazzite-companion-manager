# Backup, import and PDF

Use **Export** in **Display profiles**, **Controller shortcuts** or **Keyboard shortcuts** to save a JSON backup. In the desktop app, choose the folder and filename in **Save File**. If you opened the Manager in a browser, the browser controls download prompts. **Import** replaces the saved configuration for the selected section.

For a printable summary, select **Download PDF** on Controller, Keyboard or Action Aliases & SSH, or choose sections on **Shortcut reference** and download one PDF. PDF contains saved shortcuts only; save edits first.

JSON exports contain saved profiles or mappings. Use **Apply this layout** to activate an imported display profile.

The release ZIP includes `profiles/controller-defaults.json`. A controller import replaces the four saved controller profiles together.

Settings are under `~/.config/bazzite-companion-manager/`. Executables and imported scripts are under `~/.local/share/bazzite-companion-manager/`. Back up the managed `actions/` directory if your mappings use custom scripts.


## File Transfer

BCM keeps the receive folder setting, device-scoped transfer metadata and outgoing staging copies in the private `file-transfers/` directory under its user configuration. The backend and Manager share this storage. The receive folder itself is a user directory and is kept during maintenance. The change marker tells BCM Remote that shared state changed and contains no file names or credentials.

Incoming transfers use an incomplete file on the same filesystem as their destination. After validating the length and completion, BCM publishes a new filename atomically. Cleanup removes tracked incomplete files where the destination is available. If a custom volume is unplugged, reconnect it so cleanup can finish.


## Local Manager settings

The private `manager-ui.json` stores the Manager theme and whether its native window starts maximized. Remote theme and device preferences stay in their respective browsers. The Manager records an explicit BCM Remote pause in `remote-paused.json` so connection setup can respect it. The systemd units retain their startup state across an update.

The file queue keeps its retention policy and the activity cutoff with its settings. Each waiting file has its own expiry. Clearing activity updates the cutoff. It leaves waiting files, transfer state and user files in place. Ordinary uninstall preserves these settings, and Complete Cleanup removes their BCM-owned storage.
