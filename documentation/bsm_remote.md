# BSM Remote

BSM Remote is the Manager’s web interface for phones, tablets and computers. Use it to edit and synchronize shortcuts and display profiles, review the PC and run permitted actions. A larger screen has persistent navigation and a wider display editor.

## Choose a connection

| Mode | Access | Requirements | Browser features |
| --- | --- | --- | --- |
| Local HTTP | Same trusted local network | PC address and device pairing | Persistent pairing, QR image import, saved preferences, synchronization, PC actions, manual text transfer and optional WebRTC desktop streaming in compatible browsers |
| Local HTTPS | Same local network | A trusted certificate, with optional automatic DNS setup | Local HTTP features plus offline app shell, compatible PWA installation, live camera scanning and direct clipboard access |
| Tailscale HTTPS | Private tailnet from home or another network | A Tailscale account, MagicDNS and HTTPS Certificates. The client normally needs Tailscale connected. | Local HTTPS features. Desktop streaming also needs a working direct WebRTC media path. |

Local HTTP sends traffic unencrypted. Use it only on a trusted network. App preferences and pairing can be saved on the client in all three modes. Using the cached interface offline lets you review and edit saved configuration. Sync, PC actions, clipboard transfer and streaming need the PC online.

## Install and configure

1. Open **Install & updates → Optional interfaces** and select **BSM Remote**. Select **Clipboard** for text transfer or **Remote Desktop Streaming** for the optional viewer.
2. Open **Manage connections**. **Connection Status** shows the shared backend and each access method. You can enable any combination of the three methods. A fresh installation leaves the network connections disabled until you choose one. If you launched a newer portable Manager over an older installation, update the installed Manager before changing connections.
3. An **Active** status means the configured listener responded on the host. A client on a different network, a guest Wi-Fi or a restricted tailnet may still be unable to connect.
4. Use **Disable** on an individual connection to close that access path. Saved addresses and certificate settings stay available for reactivation.

### Local HTTP

Choose a trusted Ethernet or Wi-Fi network in **Local HTTP** and select **Enable**. Use the displayed address, usually port 8765. The Manager needs no DNS, certificate or external account. Local HTTP stays available on its own address when you also enable HTTPS.

### Local HTTPS

1. Select **Configure** on **Local HTTPS** and choose your Ethernet or Wi-Fi interface. Install certificate support if prompted and restart Bazzite when required.
2. Choose a provider and enter the token for a dedicated DNS hostname. For **DuckDNS**, enter the subdomain and the Manager adds `.duckdns.org`. For **deSEC**, use the `dedyn.io` suffix or **Custom domain**. For **Cloudflare** and **DigitalOcean**, enter the full hostname and give the token read and edit access for that zone.
3. Leave **Publish the selected private IPv4 address** checked to create or update its DNS record through the provider. The Manager checks the system resolver after publishing the record and again after a LAN address change. If the system resolver disagrees, the Manager checks public DNS over HTTPS to help distinguish local filtering from propagation. If you already manage the DNS for this hostname, clear the checkbox.
4. Accept the Let’s Encrypt agreement and choose **Set up HTTPS**. The status shows DNS publication, validation and issuance. If you already have a trusted certificate, use **Advanced settings**. **Use saved Local HTTPS** reactivates an existing setup. The status shows the local certificate expiry and whether renewal is managed by the Manager. [DuckDNS API](https://www.duckdns.org/spec.jsp) · [Let’s Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge)

Some DNS resolvers block public names that return private IP addresses as a DNS rebind precaution. When the Manager reports this, use a per-host exception in the resolver, provide a local DNS record for that hostname, or select Tailscale HTTPS or Local HTTP. Keep unrelated router protections in place. DNS may take time to reflect an address change. A DHCP reservation can keep the address stable.

### Tailscale HTTPS

1. Choose **Set up Tailscale HTTPS** on the Tailscale card. The Manager starts the service and guides you through sign-in in Konsole if needed. [Bazzite ujust commands](https://docs.bazzite.gg/Installing_and_Managing_Software/ujust/)
2. Approve Tailscale's official HTTPS consent page if requested. If an administrator must enable MagicDNS or HTTPS Certificates, use **Tailnet DNS settings**. The Manager continues after the tailnet reports that these features are available. [Tailscale Serve consent](https://tailscale.com/docs/features/tailscale-serve#get-started-with-serve)
3. Open the address shown on the card from a device connected to your tailnet. Tailscale Serve owns the HTTPS certificate and forwards requests to a BSM Remote listener bound to loopback. BSM Remote device pairing still applies.
4. **Disable** closes this access path and removes the BSM-owned Serve route when Tailscale is available. The tailnet account and any other services can continue running.

The Manager uses an existing BSM Serve address when available. New setups use port 8443. For an older installation that used a certificate directly, the updater attempts to reuse that origin with Serve. If verification fails, the saved connection and its certificate remain available for retry. The Tailscale card shows **Migrate to Serve** while that transition is pending. [Tailscale Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve)

## Open or install on a device

1. Connect to the local network or tailnet for the chosen mode and open the address shown in the Manager.
2. On **iPhone or iPad**, open the address in Safari and choose **Share → Add to Home Screen**. Turn on **Open as Web App** when shown, then add the icon. On **Android**, use Chrome’s **Install** option when available.
3. Launch BSM Remote from the browser or its Home Screen icon. On HTTP, supported browsers can save a shortcut and keep your pairing. The cached offline interface is available on HTTPS.

## Pair a PC

1. On the PC, open **BSM Remote → Pair a device**, select the active connection you plan to use and the permissions you want to grant, then choose **Create pairing QR and code**. Keep the page open. The invitation expires after five minutes, after use or when you leave the page.
2. In BSM Remote, open **Settings → Pair a PC → Scan QR code**. On Local HTTPS or Tailscale HTTPS, allow camera access for live scanning. On Local HTTP, supported mobile browsers open the system camera or file picker directly. Take the picture and confirm it if the device asks. **Take QR photo** and **Choose QR image** remain available. Photos and screenshots are decoded on the device. HEIC and HEIF work when the browser can open the image. Keep the full white border visible around the code. The device camera app can also open the QR directly.
3. Use **Copy link** in the Manager and the **Pairing link** field if camera access is unavailable or your device opens pairing links in a different browser. Paste the link and code into the app you plan to use.
4. Tap **Pair and synchronize**. Check **Online** and **Last sync** on the Dashboard.

Use the PC picker to switch between paired computers. Browsers keep separate storage for each origin. After switching schemes, addresses or browser profiles, open the new address and pair there when needed. Each invitation works only for the selected address. A Local HTTP token is valid only over Local HTTP. HTTPS credentials stay inside their browser origin by default. Existing encrypted pairings remain valid for their original addresses when you return. **Remove PC from this device** clears the phone’s local association and drafts for that PC. **Revoke** in the Manager invalidates that device’s access.

To carry saved settings, favorites and appearance to another address, use **Settings → Export configuration** before switching. Pair at the new address and import the file. The backup excludes pairing tokens.

## Save and sync settings

Open **Controllers** or **Keyboard** to edit mappings and select **Save locally**. The app keeps saved changes while the PC is offline. By default, it synchronizes when you save, open or return to the app, and periodically while it stays open. Use **Sync now** for an immediate check, or manage automatic sync for each PC in **Settings**. Your phone may pause the app in the background.

If both devices change the same item, open **Sync Conflict** and choose the version to keep. Live actions such as power, Steam, audio, display switching and clipboard need the PC online and run when tapped. Add frequently used actions to **Favorites** on the Dashboard.

After saving or deleting a shortcut, saving, applying or deleting a display profile, or saving PC settings, the app closes the open panels and returns to the confirmation at the top. A local save can still show **Pending Changes** until it syncs to the PC. An editor stays open when the save or apply operation fails.

## Manager tools

Open **Manager tools** for component and service status, controller-wake diagnostics, action aliases and individual profile import or export. Use **Actions → Preview** for registered actions. The PC remains the source of shared settings.

## Displays and audio

- A display profile is a saved layout. Use **Detect displays** while connected, then open a profile or choose **New profile**. Change resolution, rotation and scaling, arrange displays by dragging, and use **Coordinates** for exact positions. Tap **Save profile** once. With automatic sync enabled, the app syncs it to the PC and enables **Apply saved profile** once the PC has the saved version. Applying a profile requires KDE Plasma and control permission.
- Use **Displays → Connected Displays → Use this display** to switch KDE to a single connected physical display. Game Mode can list its physical outputs. Live connector switching is available in KDE.
- Use **Audio → Scan audio outputs** to set the current playback device, or open **Audio output** inside a display profile to save a playback choice with its layout.

## Clipboard

Focus the target text field on the PC. On the phone, copy text from the app you are using. In BSM Remote choose **Clipboard → Send Phone Clipboard**. If your browser asks, choose **Paste** or **Allow** in the browser prompt. BSM Remote reads the phone’s clipboard and sends it straight to the PC’s focused field. The text box in BSM Remote can stay empty.

**Send Text to PC** sends whatever you have typed or pasted into Remote’s text box. **Read PC Clipboard** fills the box from the PC, and **Copy to Phone Clipboard** copies the box to the phone. Both send buttons use the same insertion command as SSH. Desktop Mode pastes from the PC clipboard, and Game Mode types into the focused field. Game Mode text entry depends on the system keyboard layout and the focused app. Transfers need clipboard permission and a live connection. The app keeps clipboard text out of backups and its stored settings.

## Remote Desktop

Install **Remote Desktop Streaming** separately in the Manager to add the desktop viewer to BSM Remote. You can configure Sunshine before enabling any connection mode. Approve desktop access for the paired device in the Manager. Open **Quick Access → Remote Desktop**, choose the display configuration and stream quality, then select **Start Streaming**. Tap the translucent arrow to show **Tools**. Hold and drag the tab to move it to any edge. **Keyboard** opens the device keyboard over the video, and **Resume Audio** is available from the menu when the browser needs a tap. [Remote Desktop Streaming guide](remote_desktop.md)

## Wake-on-LAN (Ethernet)

In the native Manager, open **BSM Remote → Wake-on-LAN (Ethernet)**. Connect the Ethernet cable and choose **Refresh Adapters**. **Copy MAC** copies the wired adapter address. **Enable Wake-on-LAN** saves Magic Packet wake to the active NetworkManager profile and checks the driver when possible. **Restore Previous Setting** returns the profile and driver to their earlier settings when they still belong to that change.

Send the Magic Packet using your router or a Wake-on-LAN utility on the local network, then open BSM Remote once the PC is online. Firmware and the Ethernet adapter must support wake in the selected power state.

## Troubleshooting and removal

- **Phone address fails to open.** Check the Wi-Fi network, the browser’s local network permission and the Manager’s HTTPS status. On the PC, `getent ahostsv4 my-bazzite.duckdns.org` can verify local DNS. Substitute your own hostname. The result should contain the PC’s private IPv4 address.
- **Certificate setup is waiting.** Check the status under **HTTPS Setup**. The Manager shows whether it is contacting Let’s Encrypt, publishing the DNS record or waiting for propagation. If DuckDNS rejects the record, use the token from the account that owns the selected subdomain.
- **Pairing code fails.** Create a fresh invitation with the Manager’s BSM Remote page open, then pair from the installed app.
- **A display profile cannot be applied.** Check that the PC is in KDE, the device has control permission, and the saved profile has synced to the PC.
- **Phone clipboard is unavailable.** Tap **Send Phone Clipboard** and choose **Paste** or **Allow** when the browser prompts. A browser without direct clipboard access can still use **Send Text to PC**.
- **An old version is still open.** Reopen the app or use **Settings → Install update** when offered.
- **Back up and remove.** Use **Settings** to export mappings and profiles or generate a PDF reference. Removing BSM Remote in the Manager stops its listener and removes the managed certificates, DNS token and device credentials. Remove the app and its website data on the phone if you also want to clear its local drafts and settings.
