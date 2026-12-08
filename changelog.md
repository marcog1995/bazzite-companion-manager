# Release notes

## 1.10.2 — Experimental integration

- Keep the Bluetooth wake observation window open when the kernel's wake attribution is incomplete or a USB counter resets. Correlate paired controllers with physical input and reject competing wake sources.

## 1.10.1 — Experimental integration

- Report generic and unclassified devices as disabled for Wake on Controller and place them under a collapsed Other devices panel.
- Show the associated USB hub name and port path on controller rows that use hub wake.

## 1.10.0 — Experimental integration

- Unified Wake on Controller detection across Bluetooth, USB and receivers. Added manual device classification and separated inferred wake from confirmed hardware signals.
- Fixed Decky mapping selection for physical Bluetooth gamepads exposed through Linux UHID.
- Added confirmed Tailscale sign-out and sign-in to Reconfigure Tailscale. Made the Manager's Operation log dismissible.
- Corrected Wake-on-LAN status reporting. Added Clipboard Clear and Clipboard alias search, moved the PC picker to Settings and updated the streaming Tools gear.

## 1.9.1 — Experimental integration

- Add optional Game Mode switching on early Bluetooth controller reconnection after suspend.
- Add a wake practice test and local names for detected controllers.

## 1.9.0 — Experimental integration

- Show live connection status in Overview, use one operation log and add verified Tailscale reconfiguration.
- Preserve settings on ordinary uninstall. Add Complete Cleanup for Manager data, certificates and owned external changes.
- Keep Local HTTP pairing through external QR links. Improve the HTTPS scanner flow and reuse valid Local HTTPS certificates.
- Add Move View and a responsive Statistics overlay. Refine the movable Tools tab.
- Customize Quick Access, search authorized actions and show read-only Ethernet wake information in BSM Remote.
- Detect the initial physical controller in Decky while preserving Preferred Controller and saved mappings.

## 1.8.0 — Experimental integration

- Manage Local HTTP, Local HTTPS and Tailscale HTTPS independently from Connection Status.
- Use Tailscale Serve for trusted HTTPS and keep the streaming media on the direct WebRTC path.
- Choose the active address when creating a pairing invitation. Preserve installed connections and their compatible device authorizations during the update.

## 1.7.2 — Experimental integration

- Fix complete Manager updates when BSM Remote is installed. Preserve the device registry and active invitation in the private rollback snapshot.

## 1.7.1 — Experimental integration

- Recover the Remote listener when the LAN address is temporarily unavailable at startup.
- Open the official Tailscale HTTPS consent flow during setup and continue after approval. Keep the specific result and next step in the BSM Remote panel.

## 1.7.0 — Experimental integration

- Combine the experimental connection and Ethernet wake work by AlbiB97 with the 1.6.8 Manager and Remote Desktop Streaming.
- Add native Tailscale HTTPS certificate provisioning and renewal for new setups. Existing BSM Serve addresses retain their connection and device authorization.
- Diagnose mismatches between public and local DNS. Keep private IPv4 publishing, LAN address updates and automatic certificate renewal through the selected provider.
- Add the Ethernet MAC and Wake-on-LAN controls to the desktop Manager. Restore the earlier settings during removal or reset.
- Keep the token-only BSM Remote interface, QR photo scanner, streaming permission and automatic display recovery. The legacy experimental HTTP origin keeps its port when upgraded on the same address.

## 1.6.8

- Fix standalone full and selective uninstall with Remote Desktop installed. Show the final cleanup result in the Manager.
- Continue independent cleanup when a device, service or host dependency needs attention. Retain the records needed to retry.
- Remove Manager-installed host dependencies and recorded external service changes on request.

## 1.6.7

- Open Tools from a small tab. Hold and drag it to any edge and keep its position on the client.
- Release managed capture before restoring a temporary display layout. Verify the full result with stable KScreen reads and preserve the original snapshot when an output or mode is unavailable.
- Serialize display changes and hold new streaming leases while earlier display recovery is pending.

## 1.6.6

- Prepare audio during Start Streaming, check WebRTC audio and playback progress, and retry stalled playback in the same stream.
- Keep the streaming geometry stable under the native keyboard and update it on rotation. Reveal Tools from the right edge, top-right corner or keyboard shortcut.
- Open Remote Desktop from Quick Access on authorized devices. Keep Sunshine's virtual sinks out of normal output selection and cycling.
- Open the native QR photo picker on supported HTTP mobile browsers. Decode full images and enlarged regions locally with a shared QR worker, and distinguish scan errors from expired invitations.

## 1.6.5

- Open the device keyboard directly from the streaming Tools menu and send text, corrections and paste in real time. Fit the viewer above the keyboard when the browser resizes the viewport.
- Set stream quality before starting and remember it per client. Keep quality adjustable from the same Tools menu during playback.
- Show Switch Display only when Current Configuration or Display Profile has at least two active Sunshine capture targets. Refresh the list when the host display configuration changes.

## 1.6.4

- Start streaming in native fullscreen or Immersive Mode and combine BSM and Moonlight controls in one Tools menu.
- Add Adaptive Streaming, Current Configuration and saved Display Profile modes with a per-client preference.
- Restore temporary KDE layouts from a PC-side recovery journal after a stream ends. Keep the same viewing lease when changing display or quality.

## 1.6.3

- Expand the remote desktop viewer to the available viewport and add native fullscreen with an immersive fallback.
- Start managed KDE capture on the primary display and reconnect automatically when switching displays or quality. Preserve the capture aspect ratio.
- Separate remote text entry from physical key events and send literal UTF-8 through the existing Clipboard component.

## 1.6.2

- Show progress, confirmation and errors when pairing Sunshine in the Manager.
- Open device permissions after configuring streaming when no paired device has desktop access.

## 1.6.1

- Restore in-app QR pairing with live camera access on HTTPS and on-device QR photo or image decoding on HTTP.
- Pair Sunshine before enabling BSM Remote and allow approved devices to stream over WebRTC on trusted HTTP LANs with compatible browsers.
- Handle signed-out Tailscale nodes, null CLI fields, missing MagicDNS or HTTPS Certificates, and ambiguous Serve configuration.

## 1.6.0

- Make BSM Remote the single browser interface and migrate earlier web installations and compatible paired devices.
- Add Local HTTP, Local HTTPS and private Tailscale HTTPS connection modes, including provider-managed private IPv4 DNS records.
- Adapt navigation and the display editor for larger screens. Add Manager tools for aliases, individual profiles and host diagnostics.
- Add Install All for compatible missing components and use selective removal for the Decky plugin.

## 1.5.1

- Show live certificate setup progress and report DNS provider, propagation and Let's Encrypt failures separately.
- Limit individual ACME HTTPS requests and recover certificate status reporting after temporary connection failures.

## 1.5.0

- Add the optional Remote Desktop Streaming component and the authenticated in-app WebRTC viewer.
- Pair Sunshine through the Manager, grant desktop access per device and stop streams when the app disconnects or changes sessions.
- Document display capture, Game Mode prerequisites and the remaining browser and hardware verification.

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
- Run authorized Remote actions on tap and report results inline.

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
