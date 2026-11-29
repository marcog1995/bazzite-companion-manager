# Backup, import and PDF

Use **Export** or **Import** in **Display profiles**, **Controller shortcuts** or **Keyboard shortcuts** to save and restore a JSON configuration. **Import replaces the saved configuration for that section**; review the file before confirming.

For a printable summary, select **Download PDF** on Controller, Keyboard or SSH Commands, or choose sections on **Shortcut reference** and download one PDF. PDF contains saved shortcuts only; save edits first.

JSON exports do not include LAN passwords, SSH keys or imported script contents. A saved display layout is not applied until you explicitly select **Apply**. Keep backups in a safe location.

The release ZIP includes `profiles/controller-defaults.json`, an importable set of example controller mappings. Importing the controller section replaces the four saved controller profiles together. Export the current set first.

Settings are under `~/.config/bazzite-shortcuts-manager/`. Executables and imported scripts are under `~/.local/share/bazzite-shortcuts-manager/`. Include the managed `actions/` directory in a personal backup if your mappings invoke custom scripts. A PDF is for reading or printing. Use JSON for restoring mappings.
