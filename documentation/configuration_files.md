# Backup, import and PDF

Use **Export** in **Display profiles**, **Controller shortcuts** or **Keyboard shortcuts** to save a JSON backup. In the desktop app, choose the folder and filename in **Save File**. If you opened the Manager in a browser, the browser controls download prompts. **Import** replaces the saved configuration for the selected section.

For a printable summary, select **Download PDF** on Controller, Keyboard or SSH Commands, or choose sections on **Shortcut reference** and download one PDF. PDF contains saved shortcuts only; save edits first.

JSON exports contain saved profiles or mappings. Use **Apply this layout** to activate an imported display profile.

The release ZIP includes `profiles/controller-defaults.json`. A controller import replaces the four saved controller profiles together.

Settings are under `~/.config/bazzite-companion-manager/`. Executables and imported scripts are under `~/.local/share/bazzite-companion-manager/`. Back up the managed `actions/` directory if your mappings use custom scripts.
