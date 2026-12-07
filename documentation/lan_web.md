# LAN Web — browser control

LAN Web is a browser view of the Manager for use while the PC is on. The basic setup needs the LAN address and a sign-in, with no DNS name or HTTPS certificate. Choose BSM Remote for an installed phone app that can keep edits offline and sync them later. [BSM Remote guide](bsm_remote.md)

1. Install **LAN Web Interface** in **Install & updates → Optional interfaces**. A new installation leaves the service disabled.
2. Open **LAN Web** in the sidebar. Enter a username and password in **LAN Web sign-in**, then select **Enable LAN Web**.
3. On another device on the same trusted network, open the exact numeric **LAN address** shown in the Manager and sign in.
4. Use the same editing screens for controllers, keyboard, display profiles and aliases. The browser also offers component and service status, registered actions, diagnostics, documentation, profile backups and PDF references.

LAN Web uses ordinary HTTP. **Do not expose it to the Internet or use it on untrusted networks.** The session uses an authenticated cookie and protects writes against cross-origin requests. Use the local KDE Manager for software installation, upgrades, service changes, Custom Action imports and other operations that require local authorization. Manage or revoke BSM Remote pairings from the PC.

In **Overview**, **LAN Web Interface** and **BSM Remote** show their own states. The service list identifies their shared systemd unit. Use **Disable LAN Web** to stop browser access without interrupting BSM Remote.

## Wake-on-LAN

1. Connect the PC by Ethernet. In the desktop Manager, open **LAN Web → Wake-on-LAN** and select **Enable Wake-on-LAN** on the active Ethernet connection. Follow any authorization prompt in Konsole.
2. On another device on the same local network, open a Wake-on-LAN app and enter the Ethernet MAC address shown in the Manager. Send a **Magic Packet**, using UDP port 9 if the app asks for a port.
3. Keep the Ethernet cable connected and test from suspend. Firmware and standby power determine which power states can wake. An Ethernet profile may show the saved setting before a reconnection applies it to the driver.

Wake-on-LAN uses the Ethernet adapter independently of the LAN Web service. The setting is saved in the selected NetworkManager profile. Use **Restore Previous Setting** to undo the Manager's change to that profile.
