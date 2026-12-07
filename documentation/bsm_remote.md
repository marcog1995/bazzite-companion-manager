# BSM Remote

BSM Remote is the Manager’s unified remote web app for smartphones and desktop browsers. All access uses one-time pairing links/codes and per-device tokens — no username or password is needed.

- **Instant LAN (HTTP):** Works immediately on your trusted local Wi-Fi or Ethernet network (`http://<PC-LAN-IP>:8766/`) with zero router or certificate setup. Ideal for quick live control, display/audio switching, mapping edits while the PC is online, and sending text via the clipboard box.
- **Tailscale HTTPS *(Recommended)*:** Uses Tailscale (preinstalled on Bazzite) to obtain and automatically renew a trusted Let’s Encrypt certificate for your PC’s `*.ts.net` MagicDNS name — no router configuration, no DNS API token, and no Bazzite reboot required. Unlocks the full offline PWA, in-app camera QR scanning, 1-tap phone clipboard reading, and access both on home Wi-Fi and away from home.
- **DNS-01 HTTPS *(No VPN app needed)*:** Uses DuckDNS, deSEC, Cloudflare or DigitalOcean for a full offline PWA on your local Wi-Fi.

## Prepare the PC

1. Open **Install & updates → Optional interfaces** in the KDE Manager. Select **BSM Remote** and finish the installation. Select **Clipboard** as well if you plan to transfer text.
2. **Option A — Instant LAN (HTTP, zero setup):** Open **BSM Remote** and select **Enable Instant LAN (HTTP)**. Use only on a trusted local network. Open the shown `http://<PC-LAN-IP>:8766/` address on your phone or desktop browser, then skip ahead to **Pair a PC**.
3. **Option B — Tailscale HTTPS *(Recommended)*:** Open **BSM Remote → HTTPS Setup → Tailscale HTTPS**.
   - If Tailscale is not yet active on Bazzite, select **Enable & Sign In to Tailscale** to activate `tailscaled.service`, grant certificate permission to your user, and sign in. (If Tailscale is missing on a custom host image, select **Install Tailscale** first.)
   - Ensure **MagicDNS** and **HTTPS Certificates** are enabled in your Tailscale Admin Console (`DNS` tab), then select **Enable Tailscale HTTPS**. Install the Tailscale app on your phone/laptop and sign into the same Tailnet, then skip ahead to **Install on the phone**.
4. **Option C — DNS-01 HTTPS (DuckDNS / deSEC / Cloudflare / DigitalOcean):** Open **BSM Remote → HTTPS Setup**. Install certificate support (`lego`) if prompted and restart Bazzite if the Manager asks.
5. Choose a DNS provider and get its API token. DuckDNS and deSEC offer free subdomains. For a domain you manage with Cloudflare, deSEC or DigitalOcean, create a token with DNS access to that zone. Keep the token private.
6. Keep **Automatically point DNS A record to this PC’s LAN IP** checked (default). During setup, the Manager publishes this PC’s private LAN IPv4 address via your DNS provider’s API and automatically updates it if DHCP changes your PC’s LAN IP later — so no manual router DNS record is needed on most home routers. If your router enforces **DNS Rebinding Protection** (common on Fritz!Box, OpenWrt and pfSense), the Manager detects it automatically and tells you to add your hostname to the router’s DNS Rebinding exceptions (or add a local DNS `A` record on the router), or you can switch to **Tailscale HTTPS**. If you prefer managing a local DNS `A` record on your router manually, uncheck the automatic DNS option and copy **LAN IPv4 bind address** from **Advanced settings**.
7. For **DuckDNS**, enter the subdomain, such as `my-bazzite`. The Manager adds `.duckdns.org`. For **deSEC**, choose `dedyn.io` and enter the subdomain, or choose **Custom domain** for a name you manage. For **Cloudflare** and **DigitalOcean**, enter the full hostname. You can also paste a full hostname or a web address without a path. Check the HTTPS address shown by the Manager.
8. Enter the DNS token, review and accept the **Let’s Encrypt Subscriber Agreement**, then select **Set up HTTPS**. Wait until the Manager shows that HTTPS is ready.

The Manager checks the local DNS address, uses a temporary DNS record to prove control of the name, installs the trusted certificate and renews it while the service runs. DNS-01 works without router port forwarding or changes to your phone’s security settings. [Let’s Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge)

If you already have a trusted certificate, use **Advanced settings**. Enter the LAN IPv4 address, HTTPS origin, certificate chain and private key paths. Use the certificate’s DNS name in the origin, for example `https://bazzite.example.net:8766`. Keep the app URL on this same address unless you host the app separately. A separately hosted app needs its exact HTTPS URL and an empty **App directory** field. Keep the certificate current in the client that issued it.

## Install on the phone

1. Join the same Wi-Fi network as the PC and open the **Phone address** shown in the Manager.
2. On **iPhone or iPad**, open the address in Safari and choose **Share → Add to Home Screen**. Turn on **Open as Web App** when shown, then add the icon. On **Android**, use Chrome’s **Install** option when available.
3. Launch BSM Remote from its Home Screen icon. Keep the PC on for the first sync.

## Pair a PC

1. On the PC, open **BSM Remote**, select the permissions you want to grant, and choose **Create pairing QR and code**. Keep the page open. The invitation expires after five minutes, after use or when you leave the page.
2. **In HTTPS mode**, open **Settings → Pair a PC** on the phone and choose **Scan QR code**, or paste the pairing link and code. **In Instant LAN (HTTP) mode**, point your phone’s native Camera app at the QR code on the PC screen to open the pre-filled pairing page directly in Safari or Chrome, or paste the pairing link and code in **Settings → Pair a PC** on any phone or desktop browser.
3. Tap **Pair and synchronize**. Check **Online** and **Last sync** on the Dashboard.

Use the PC picker to switch between paired computers. **Remove PC from this device** clears the phone’s local association and drafts for that PC. **Revoke** in the Manager invalidates that device’s access.

## Save and sync settings

Open **Controllers** or **Keyboard** to edit mappings and select **Save locally**. The app keeps saved changes while the PC is offline. By default, it synchronizes when you save, open or return to the app, and periodically while it stays open. Use **Sync now** for an immediate check, or manage automatic sync for each PC in **Settings**. Your phone may pause the app in the background.

If both devices change the same item, open **Sync Conflict** and choose the version to keep. Live actions such as power, Steam, audio, display switching and clipboard need the PC online and run when tapped. Add frequently used actions to **Favorites** on the Dashboard.

After saving or deleting a shortcut, saving, applying or deleting a display profile, or saving PC settings, the app closes the open panels and returns to the confirmation at the top. A local save can still show **Pending Changes** until it syncs to the PC. An editor stays open when the save or apply operation fails.

## Displays and audio

- A display profile is a saved layout. Use **Detect displays** while connected, then open a profile or choose **New profile**. Change resolution, rotation and scaling, arrange displays by dragging, and use **Coordinates** for exact positions. Tap **Save profile** once. With automatic sync enabled, the app syncs it to the PC and enables **Apply saved profile** once the PC has the saved version. Applying a profile requires KDE Plasma and control permission.
- Use **Displays → Connected Displays → Use this display** to switch KDE to a single connected physical display. Game Mode can list its physical outputs. Live connector switching is available in KDE.
- Use **Audio → Scan audio outputs** to set the current playback device, or open **Audio output** inside a display profile to save a playback choice with its layout.

## Clipboard

Focus the target text field on the PC. On the phone, copy text from the app you are using. In BSM Remote choose **Clipboard → Send Phone Clipboard**. If your browser asks, choose **Paste** or **Allow** in the browser prompt. BSM Remote reads the phone’s clipboard and sends it straight to the PC’s focused field. The text box in BSM Remote can stay empty.

**Send Text to PC** sends whatever you have typed or pasted into Remote’s text box. **Read PC Clipboard** fills the box from the PC, and **Copy to Phone Clipboard** copies the box to the phone. Both send buttons use the same insertion command as SSH. Desktop Mode pastes from the PC clipboard, and Game Mode types into the focused field. Game Mode text entry depends on the system keyboard layout and the focused app. Transfers need clipboard permission and a live connection. The app keeps clipboard text out of backups and its stored settings.

## Wake-on-LAN (Ethernet)

Web browsers cannot send raw UDP broadcast Magic Packets directly, so Wake-on-LAN is handled outside the browser web app. The Manager’s **BSM Remote → Wake-on-LAN (Ethernet)** panel shows each active wired Ethernet adapter’s **MAC address** (with one-click copy) and lets you enable Magic Packet Wake-on-LAN (or restore the previous setting) on its NetworkManager profile. Paste the MAC address into any Wake-on-LAN mobile app or your router to wake the PC, then use **BSM Remote** once it is online.

## Troubleshooting and removal

- **Phone address fails to open.** Check the Wi-Fi network, the browser’s local network permission and the Manager’s HTTPS status. On the PC, `getent ahostsv4 my-bazzite.duckdns.org` can verify local DNS. Substitute your own hostname. The result should contain the PC’s private IPv4 address.
- **Pairing code fails.** Create a fresh invitation with the Manager’s BSM Remote page open, then pair from the installed app.
- **A display profile cannot be applied.** Check that the PC is in KDE, the device has control permission, and the saved profile has synced to the PC.
- **Phone clipboard is unavailable.** Tap **Send Phone Clipboard** and choose **Paste** or **Allow** when the browser prompts. A browser without direct clipboard access can still use **Send Text to PC**.
- **An old version is still open.** Reopen the app or use **Settings → Install update** when offered.
- **Back up and remove.** Use **Settings** to export mappings and profiles or generate a PDF reference. Removing BSM Remote in the Manager stops its listener and removes the managed certificates, DNS token and device credentials. Remove the app and its website data on the phone if you also want to clear its local drafts and settings.
