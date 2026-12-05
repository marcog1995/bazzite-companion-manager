# Requirements

The desktop Manager requires Bazzite with KDE Plasma, Python 3.11 or later and Konsole. Selected components may use systemd, Steam/Game Mode, `rpm-ostree` and the following tools:

| Component | Tools checked by the installer |
| --- | --- |
| SSH | OpenSSH server (`sshd`) |
| Clipboard | `ydotool`, `ydotoold`, `wl-copy`, `wl-paste`, `xclip` |
| Audio | `pactl`, `playerctl` |
| Displays | `kscreen-doctor` |
| Steam | `xprop` |
| System controls | `bluetoothctl`, `nmcli` |

Use **Install & updates → Preview** to see needed packages. The installer stages missing supported packages and tells you if a Bazzite reboot is needed. Decky Loader itself is a separate prerequisite for the optional plugin.

The desktop window uses Qt 6 WebEngine through PySide6 or PyQt6, or GTK 4 with WebKitGTK 6 through PyGObject. If neither embedded engine is available, the Manager tries a Chromium-family app window. Use `--browser` to open the Manager in your regular browser.

The installer uses systemd, sudo and GNU tar. Controller and keyboard readers need access to the corresponding Linux input devices. Display capture uses an active Plasma session. Game Mode switching needs the session tools supplied on compatible Bazzite images. Steam actions need Steam, and audio actions use `wpctl` when available.

The Python application and build script use the standard library. The Decky plugin uses the API supplied by Decky Loader. Its JavaScript ships ready to run. Node.js is useful for checking the plugin source during development.
