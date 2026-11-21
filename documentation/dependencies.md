# Requirements

The desktop Manager requires Bazzite with KDE Plasma, Python 3 and Konsole. Selected components may use systemd, Steam/Game Mode, `rpm-ostree` and the following tools:

| Component | Tools checked by the installer |
| --- | --- |
| SSH | OpenSSH server (`sshd`) |
| Clipboard | `ydotool`, `wl-copy`, `wl-paste`, `xclip` |
| Audio | `pactl`, `playerctl` (and `wpctl` if available) |
| Displays | `kscreen-doctor` |
| Steam | `steam`, `xprop` |
| System controls | `bluetoothctl`, `nmcli` |

Use **Install & updates → Preview** to see needed packages. The installer stages missing supported packages and tells you if a Bazzite reboot is needed. Decky Loader itself is a separate prerequisite for the optional plugin.
