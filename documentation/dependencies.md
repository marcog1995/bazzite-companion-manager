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
| BSM Remote | `lego` 5 (automatic HTTPS certificate setup), OpenSSL, `qrencode-libs` (pairing QR codes) |

Use **Install & updates → Preview selected components** to see needed packages. The installer stages missing supported packages and tells you if a Bazzite reboot is needed. Install Decky Loader separately to use the optional plugin.

The desktop window uses Qt 6 WebEngine through PySide6 or PyQt6, or GTK 4 with WebKitGTK 6 through PyGObject. If neither embedded engine is available, the Manager tries a Chromium-family app window. Use `--browser` to open the Manager in your regular browser.

The installer uses systemd, sudo and GNU tar. Controller and keyboard readers need access to the corresponding Linux input devices. Display capture uses an active Plasma session. Game Mode switching needs the session tools supplied on compatible Bazzite images. Steam actions need Steam, and audio actions use `wpctl` when available.

**Wake-on-LAN (Ethernet)** uses NetworkManager and the host's `ethtool` to configure and verify the wired adapter. The Manager reports a missing utility or unsupported driver in the desktop BSM Remote panel.

**Wake-on-Controller** uses host systemd tools, the system D-Bus, udev and Linux sysfs. Bluetooth wake uses BlueZ. The Manager also detects `bluetoothctl`, which is optional for wake. **Controllers → Wake-on-Controller** reports missing components and only offers **Install Missing Dependencies** if the system has a Bluetooth interface and the BlueZ package is confirmed missing. It uses the existing Bazzite package installer for that explicit request. An unavailable system bus, missing kernel wake interface or disabled adapter needs its own diagnostic. A normal uninstall keeps system packages. The full-uninstall preview lists the RPM layers eligible for optional removal.

The source build uses ImageMagick to derive platform icons from the official artwork. Wake verification and the Game Mode switch use system PyGObject to receive logind events. The Decky plugin uses the API supplied by Decky Loader and ships with ready-to-run JavaScript.
