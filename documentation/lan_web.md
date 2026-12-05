# LAN Web — browser control

1. Install **LAN Web Interface** in **Install & updates → Optional interfaces**. A new installation leaves the service disabled.
2. Open **LAN Web** in the sidebar. Enter a username and password in **LAN Web sign-in**, then select **Enable LAN Web**.
3. On any device with a compatible browser connected to the same trusted network, visit `http://PC_IP:8765` and sign in.
4. View or edit mappings, run available aliases under **SSH Commands** and download PDF references. New controller and keyboard shortcuts take the chosen action's name until you edit it.

LAN Web uses ordinary HTTP. **Do not expose it to the Internet or use it on untrusted networks.** Use **Disable LAN Web** in the **LAN Web** section to stop access.

## Wake-on-LAN

1. Connect the PC by Ethernet. In the desktop Manager, open **LAN Web → Wake-on-LAN** and select **Enable Wake-on-LAN** on the active Ethernet connection. Follow any authorization prompt in Konsole.
2. On another device on the same local network, open a Wake-on-LAN app and enter the Ethernet MAC address shown in the Manager. Send a **Magic Packet**, using UDP port 9 if the app asks for a port.
3. Keep the Ethernet cable connected and test from suspend. Firmware and standby power determine which power states can wake. An Ethernet profile may show the saved setting before a reconnection applies it to the driver.

Wake-on-LAN uses the Ethernet adapter independently of the LAN Web service. The setting is saved in the selected NetworkManager profile. Use **Restore Previous Setting** to undo the Manager's change to that profile.
