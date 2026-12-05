# Release notes

## 1.1.0

- Configure **Wake-on-Controller** from a compact panel at the top of **Controllers**. The Manager detects eligible Bluetooth and USB controllers, groups devices that share a wireless receiver, and reports what the system can verify.
- Enable wake on a compatible USB Bluetooth adapter independently of the BlueZ wake policy for each paired controller.
- Configure **Wake-on-LAN** in **LAN Web** for active Ethernet profiles. The panel shows the MAC address and explains how to send a Magic Packet from the local network.
- Restore previous wake settings from the Manager. Reset and full uninstall also restore the settings the Manager changed.

## 1.0.3

- Show KDE installation status and separate Manager services from system dependencies in Overview. Show the active OpenSSH and ydotool units and combine the system and user D-Bus entries.
- Show installation and removal results in the operation log in **Install & updates**. Keep Konsole available for confirmation and password prompts.
- Include the service discovery modules in the installed backend so LAN Web can start independently of the desktop window.
- Update the installation, service and recovery guides for the new reference repository.

## 1.0.2

- Detect Xbox-compatible controllers that use Linux's `xpad` driver, including the GameSir Nova Lite, and use the correct Xbox face-button mapping.
- Choose where to save display, controller and keyboard profile exports in the desktop app.
- Open the desktop Manager maximized and scale its layout and controls to the window.
- Browse all saved Decky mappings with L1/R1 or D-pad left/right to switch controllers and up/down to scroll.
- Suggest the action's name for new controller and keyboard shortcuts and preserve manually edited names.
- Consolidate packaged guides and UI assets, and update the dependency and installation guides.

## 1.0.1

- Consolidate keyboard shortcuts into one system service. Updates replace the two legacy units and keep saved bindings.
- Add a dedicated LAN Web menu for credentials and service controls. Install the optional interface from Install & updates.
- Open the Manager in a dedicated desktop window using GTK and WebKitGTK when Qt WebEngine is unavailable. The window uses the Manager's KDE launcher identity on Wayland and X11.

## 1.0.0

First stable distribution of Bazzite Shortcuts Manager.

- Manage controller and keyboard shortcuts, display and audio profiles, SSH aliases and custom actions in KDE Plasma.
- Use LAN Web for authenticated browser access and Decky Loader for controller mappings in Game Mode.
- Export saved configurations as JSON and download printable shortcut references as PDF.
- Install selected components, migrate an existing installation or update from a local stable ZIP or PYZ. The updater validates the channel and release version before changing installed files.
