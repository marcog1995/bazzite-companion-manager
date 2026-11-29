# Requirements

The desktop Manager requires Bazzite with KDE Plasma, Python 3.11 or later and Konsole. Selected components may use systemd, Steam/Game Mode, `rpm-ostree` and the following tools:

| Component | Tools checked by the installer |
| --- | --- |
| SSH | OpenSSH server (`sshd`) |
| Clipboard | `ydotool`, `wl-copy`, `wl-paste`, `xclip` |
| Audio | `pactl`, `playerctl` (and `wpctl` if available) |
| Displays | `kscreen-doctor` |
| Steam | `steam`, `xprop` |
| System controls | `bluetoothctl`, `nmcli` |

Use **Install & updates → Preview** to see needed packages. The installer stages missing supported packages and tells you if a Bazzite reboot is needed. Decky Loader itself is a separate prerequisite for the optional plugin.

The dedicated window uses Qt 6 WebEngine through PySide6 or PyQt6 when available, with a Chromium-family app window fallback. Use `--browser` to open the desktop interface in your browser. Component installation uses systemd, sudo and GNU tar for service management and rollback. Controller and keyboard readers need access to the corresponding Linux input devices. Display capture uses an active Plasma session. Game Mode switching requires the session tools supplied on compatible Bazzite images.
