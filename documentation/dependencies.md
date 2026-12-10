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
| BCM Remote | `lego` 5 (automatic HTTPS certificate setup), OpenSSL, `qrencode-libs` (pairing QR codes) |

Only the portable Manager is needed to open Dashboard, installation, settings, diagnostics and the offline guides. The features and control methods below are optional. **Manager Settings** shows installed features and their activation state. **Diagnostics** shows the services and host tools. A missing host tool can affect a particular operation even when its component is installed.

| Component | Provides | BCM requirements and access |
| --- | --- | --- |
| Clipboard | Read, paste and send text through the installed control methods. | Included with System Features and reused by BCM Remote. The Remote text panel requires the device's Clipboard permission. |
| BCM Remote | Complete browser/PWA interface, including Remote Desktop, Remote Input, File Transfer and remote Clipboard support. | Installed as one interface package. Reuses Clipboard scripts and their shared ydotool dependency. File Transfer and each remote permission remain separately authorized. |
| Remote Input | Direct pointer and keyboard control over the authenticated BCM Remote connection. | Included with BCM Remote and uses the existing `ydotool`/uinput input path. Does not use Sunshine or Moonlight. |
| Input Methods | Controller Input, Keyboard Shortcuts and SSH Commands. | Independently installed control methods that reuse BCM's central action registry instead of installing duplicate action backends. |
| Remote Desktop Streaming | Sunshine and the Moonlight viewer, with temporary display and audio recovery. | Included with BCM Remote. The viewing lease requires Desktop streaming permission. Native text injection uses the installed Clipboard tools. |
| Audio, Displays, Steam, Session, Power, System | Installed together with System Features and enabled individually. | Remote actions require Action control. Editing keyboard shortcuts, mappings or profiles requires Configuration. |
| Keyboard shortcuts and controllers | Local input listeners with saved action mappings. | Each mapped action needs its corresponding component. Pausing a listener keeps the bindings. |
| Display Manager restart | An explicit privileged restart action. | Includes System controls and requires its own narrowly scoped authorization setup. |
| SSH | OpenSSH access and command aliases in compatible remote shells. | Install the action components to run their commands. |
| Decky Plugin | Manage controller shortcuts in Game Mode. | Includes the controller runtime. Decky Loader is shared and installed independently. |

Use **Install & updates → Preview install** to see needed packages. The installer stages missing supported packages and tells you if a Bazzite reboot is needed. Install Decky Loader separately to use the optional plugin.

The desktop window uses Qt 6 WebEngine through PySide6 or PyQt6, or GTK 4 with WebKitGTK 6 through PyGObject. If neither embedded engine is available, the Manager tries a Chromium-family app window. Use `--browser` to open the Manager in your regular browser.

The installer uses systemd, sudo and GNU tar. Controller and keyboard readers need access to the corresponding Linux input devices. Display capture uses an active Plasma session. Game Mode switching needs the session tools supplied on compatible Bazzite images. Steam actions need Steam, and audio actions use `wpctl` when available.

**Wake-on-LAN (Ethernet)** uses NetworkManager and the host's `ethtool` to configure and verify the wired adapter. Configure it under **BCM Remote**, or under **Manager Settings** when BCM Remote is absent.

**Wake-on-Controller** uses host systemd tools, the system D-Bus, udev and Linux sysfs. Bluetooth wake uses BlueZ. The Manager also detects `bluetoothctl`, which is optional for wake. **Controllers → Wake-on-Controller** reports missing components and only offers **Install Missing Dependencies** if the system has a Bluetooth interface and the BlueZ package is confirmed missing. It uses the existing Bazzite package installer for that explicit request. An unavailable system bus, missing kernel wake interface or disabled adapter needs its own diagnostic. A normal uninstall keeps system packages. The full-uninstall preview lists the RPM layers eligible for optional removal.

The source build uses ImageMagick to derive platform icons from the official artwork. Wake verification and the Game Mode switch use system PyGObject to receive logind events. The Decky plugin uses the API supplied by Decky Loader and ships with ready-to-run JavaScript.
