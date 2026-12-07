# Release notes

## 1.4.5

- Detect wakes from wireless USB receivers such as the GameSir Nova Lite by matching a hub wake event with a gamepad reappearing on the same USB port.
- Show shared USB hub wake settings, offer a wake test for each eligible controller, and let users choose which controllers can switch to Game Mode. Report whether Game Mode was requested or confirmed.
- Close expanded panels and return to the confirmation after saving or deleting controller and keyboard shortcuts in BSM Remote. Use the same behavior for settings, backup imports and other confirmed actions.

## 1.4.4

- Close expanded panels and return to the confirmation at the top of BSM Remote after saving, applying or deleting a display profile, or selecting a connected display.
- Verify DualSense Bluetooth wakes when Linux identifies the gamepad after it reconnects. Correlate the paired controller with the adapter's wake event before requesting Game Mode.

## 1.4.3

- Save display profiles with one tap and update Apply as soon as the PC has synchronized the profile. Clear successful action messages after four seconds or when leaving the page.
- Keep the phone clipboard permission prompt attached to the original button and send the copied text directly through the shared SSH insertion command.
- Restore the controller wake patch’s per-device USB event detection and short Bluetooth peer verification.
- Use one BSM Remote installation and usage guide in the Manager and the phone app.

## 1.4.2

- Complete BSM Remote HTTPS setup after a certificate is issued, using the current connection settings.

## 1.4.1

- Restore DNS hostname completion and the HTTPS address preview in BSM Remote setup. Show an inline error if the Manager cannot validate the hostname.

## 1.4.0

- Run both Remote clipboard sends through the same user-session command as SSH. Read the phone clipboard from the button gesture and report insertion failures.
- Scan and switch live audio outputs in Remote. Save audio choices with display profiles and synchronize them with the Manager.
- Preserve profile names, including capital letters and spaces. Apply saved layouts by name and translate a negative origin as one layout when handing coordinates to KWin.
- Keep open display edits during background sync and center rotated or scaled displays with the shared layout editor.
- Complete hosted DNS names for DuckDNS and deSEC. Accept pasted hostnames or clean web addresses and preview the Manager’s HTTPS endpoint.
- Reduce accidental zoom in BSM Remote while respecting browser accessibility controls. Use the existing SSH workflow for iPhone and iPad automation.
- Identify a controller wake through kernel IRQ or Bluetooth Management evidence when available. Compare physical device event counters as a fallback and correlate Bluetooth adapter events with paired gamepad connections.
- Select a connected physical display directly from Remote in KDE. Verify it is active before disabling other physical outputs, and report when Game Mode does not support direct switching.
- Run authorized Remote actions on tap and report results inline. Wake-on-LAN adapter setup remains in the desktop Manager.

## 1.3.0

- Simplify DuckDNS setup and show the final HTTPS address before requesting a certificate. Open the official Let’s Encrypt agreement in the desktop browser and require a separate acceptance.
- Explain the differences between LAN Web and BSM Remote, including what can be done offline and how local DNS and trusted HTTPS fit together.
- Add a dependency-removal option for full uninstall. Preview owned RPM layers and SSH changes, with separate confirmation for older layers of unknown origin.
- Add shared graphical display arrangement to KDE, LAN Web and BSM Remote. The layout editor supports touch, mouse, snapping and arrow keys, with advanced coordinates available.
- Improve Remote navigation, accessible dashboard icons and Favorites management. Add a direct phone clipboard transfer.
- Match controller wake evidence to the current suspend cycle and report why a session switch was skipped. Update the official icon and version the cached PWA icon URLs.

## 1.2.0

- Install BSM Remote from the Manager as an optional component. Pair with the in-app QR reader or a link and separate code. Leaving the Manager section cancels its pending invitation.
- Sync saved mobile edits in the foreground, watch shared configuration changes and check revisions before transferring unchanged data.
- Add distinct clipboard operations and improve access to favorite actions on mobile.
- Use the responsive Manager interface from the optional LAN service. Overview displays LAN Web and BSM Remote listener states independently.
- Offer an opt-in Game Mode switch on suspend resume when the kernel uniquely identifies the controller wake interrupt.
- Generate application icons from one official project asset.


## 1.1.6

- Show certificate support installation progress, restart requirements and readiness in BSM Remote. Enable **Set up HTTPS** when certificate support is active.

## 1.1.5

- Install LAN Web Interface and BSM Remote independently from **Optional interfaces**. Open Remote from its own Manager menu.
- Set up and renew trusted BSM Remote HTTPS certificates automatically through Duck DNS, Cloudflare, deSEC or DigitalOcean. Keep existing certificate support in **Advanced settings**.
- Update the PC, phone and DNS setup guides.

## 1.1.4

- Bundle BSM Remote as an optional Manager component with its own menu. Install the web app, import a compatible local certificate and fill the HTTPS settings from detected values.
- Remove the installed BSM Remote app and its PC-side state during a full uninstall, including Manager-owned TLS copies.

## 1.1.3

- Close the update terminal when the operation finishes. Show the final log in **Install & updates** for five minutes, including after a successful automatic restart.

## 1.1.2

- Prefill BSM Remote setup from detected network details, certificates and extracted web app files. Edit the DNS name in the main panel and open **Advanced settings** to override the defaults.
- Place BSM Remote below **LAN Web sign-in** and link to a guide for PC setup, phone installation and pairing.

## 1.1.1

- Add optional BSM Remote HTTPS access under **LAN Web**, with one-time QR or manual pairing, device permissions and revocation.
- Synchronize controller mappings, keyboard shortcuts and display profiles with the separate BSM Remote app. The Manager validates revisions and restores the previous configuration if applying changes fails.
- Expose authorized clipboard, audio, display, system and Steam controls through the versioned Remote API.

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
