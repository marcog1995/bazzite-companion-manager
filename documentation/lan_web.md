# LAN Web — browser control

LAN Web is a browser view of the Manager for use while the PC is on. The basic setup needs the LAN address and a sign-in, with no DNS name or HTTPS certificate. Choose BSM Remote for an installed phone app that can keep edits offline and sync them later. [BSM Remote guide](bsm_remote.md)

1. Install **LAN Web Interface** in **Install & updates → Optional interfaces**. A new installation leaves the service disabled.
2. Open **LAN Web** in the sidebar. Enter a username and password in **LAN Web sign-in**, then select **Enable LAN Web**.
3. On another device on the same trusted network, open the exact numeric **LAN address** shown in the Manager and sign in.
4. Use the same editing screens for controllers, keyboard, display profiles and aliases. The browser also offers component and service status, registered actions, diagnostics, documentation, profile backups and PDF references.

LAN Web uses ordinary HTTP. **Do not expose it to the Internet or use it on untrusted networks.** The session uses an authenticated cookie and protects writes against cross-origin requests. Use the local KDE Manager for software installation, upgrades, service changes, Custom Action imports and other operations that require local authorization. Manage or revoke BSM Remote pairings from the PC.

In **Overview**, **LAN Web Interface** and **BSM Remote** show their own states. The service list identifies their shared systemd unit. Use **Disable LAN Web** to stop browser access without interrupting BSM Remote.
