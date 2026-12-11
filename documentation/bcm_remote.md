# BCM Remote

BCM Remote lets you manage a Bazzite PC from a phone, tablet or computer. Install the web interface on the PC, enable at least one connection and pair the device you will use.

## Install BCM Remote and enable access

1. In the KDE Manager, open **Install & updates → Additional Interfaces**. Select **BCM Remote**, then **Install or repair selection**. The package includes Remote Desktop Streaming, Remote Input, Clipboard and File Transfer.
2. Open **BCM Remote** from the Manager navigation. **Connection Status** shows the backend and each access method. **Dashboard** provides a compact summary. **Active** means the address responded successfully from the PC. A guest Wi-Fi, firewall or tailnet policy can still prevent a client from reaching it.
3. Enable any combination of the following connections. Use **Disable** on an individual connection to close that access path. The Manager keeps its settings for reactivation. A fresh installation starts with all three access methods disabled.

| Connection | Where it works | Setup | Browser features |
| --- | --- | --- | --- |
| Local HTTP | Trusted local network | PC address. No DNS account or certificate. | Pair by link or by opening the QR from your device camera. Preferences, sync, manual clipboard and desktop streaming work in compatible browsers. The page and signaling are unencrypted. |
| Local HTTPS | Local network | A trusted certificate for a DNS hostname. The Manager supports DNS-01 setup. | Adds the integrated QR scanner, browser clipboard and cacheable app shell where the browser supports them. |
| Tailscale HTTPS | Private tailnet from home or away | Tailscale account, MagicDNS and HTTPS Certificates. Clients normally need Tailscale connected. | The same secure browser features as Local HTTPS. Serve handles TLS. Remote Desktop also requires direct UDP to the PC. |

The browser can store preferences and pairing on HTTP or HTTPS. An installed app or Home Screen shortcut can use separate storage from the browser that opened the link. HTTPS allows the interface to load from its cache when supported. Sync, PC actions, clipboard and streaming require an active connection with the PC.

### Local HTTP

1. On the **Local HTTP** card, choose the PC's Ethernet or Wi-Fi network. Select **Enable**.
2. On the client, use the displayed address on the same trusted local network. The usual port is 8765.
3. Use **Disable** to close the listener or **Enable** to reopen it. The HTTP address remains independent of Local HTTPS.

### Local HTTPS

1. On **Local HTTPS**, select **Configure**. In **Local HTTPS setup**, select the Ethernet or Wi-Fi connection. The Manager installs missing certificate support when you start setup. Restart Bazzite if the system staged an update.
2. Select your DNS provider and enter a hostname and API token. With **DuckDNS**, enter the subdomain and the Manager adds `.duckdns.org`. With **deSEC**, use the `dedyn.io` suffix or **Custom domain**. With **Cloudflare** or **DigitalOcean**, enter the full domain. Give the token the provider's DNS read and edit permissions for the appropriate zone.
3. Keep **Publish the selected private IPv4 address through the DNS provider** checked to let the Manager publish the PC's local address. Clear it if you already manage the record. The Manager uses DNS-01 verification. Your PC can remain private without port forwarding.
4. Read and accept the **Let’s Encrypt Subscriber Agreement**, then select **Set up HTTPS**. The Manager shows progress and verifies the HTTPS address. Accept any system authorization needed to install certificate support.
5. For a trusted certificate you already manage, open **Local HTTPS — Advanced Settings** and use **Apply manual HTTPS settings**. After disabling a saved configuration, select **Enable Local HTTPS** to reuse it. The button is disabled when it is already active. The connection card shows the certificate and renewal information.

If the Manager reports DNS rebinding protection, your local resolver may be blocking a public DNS name that returns a private address. Check the hostname in your router or resolver and use a per-host exception or local DNS record if supported. Local HTTP and Tailscale HTTPS remain available independently. [DuckDNS API](https://www.duckdns.org/spec.jsp) · [Let’s Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge)

### Tailscale HTTPS

1. On **Tailscale HTTPS**, choose **Set up Tailscale HTTPS**. The Manager starts the service and presents the official sign-in or approval flow when required. Follow the sign-in link in the setup terminal. An administrator may need to approve the PC or enable MagicDNS and HTTPS Certificates. Use **Tailnet DNS settings** if the card asks for this. Once approved, the Manager checks Serve and shows the address.
2. Open that address from a device connected to your tailnet. Pair it with BCM Remote as usual. Serve manages the certificate, renewal and HTTPS proxy. No router port forwarding is required. New setups use port 8443.
3. Use **Disable** to close the BCM access path while retaining your tailnet account. Use **Reconfigure Tailscale** to remove the BCM-owned Serve route, sign this PC out and sign in again. Confirm the warning before continuing. Signing out affects the whole PC and can interrupt other applications on the original tailnet. The Manager edits only its own Serve route and keeps both local BCM Remote access methods available. Services on the original tailnet depend on that account being connected. After signing in, use the new Tailscale address in **Connection Status** and pair again if the browser origin changed. If you cancel sign-in after logout, repeat setup to restore BCM Remote on the tailnet. [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)

## Pair and install the app on your device

1. On the PC, open **BCM Remote → Pair Device** in the Manager. Select an active connection, review the selected permissions, clear any access you want to withhold, and select **Create pairing QR and code**. Keep the section open. The invitation expires after five minutes, after redemption or when you close the pairing section. All available permissions start selected on a new invitation. They take effect when the remote device completes pairing.
2. On **Local HTTP**, use your device camera or QR reader and open the link it shows. On either HTTPS connection, open **Settings → Pair a PC → Scan QR code** when the browser supports scanning. Allow camera access or choose a saved image in the scanner. Photos stay on the device.
3. To pair without scanning, select **Copy link** in the Manager. Open **Settings → Pair a PC** on the device, paste the **Pairing link**, select **Continue**, then enter the Manager's **Pairing code**. On HTTPS, expand **Use a pairing link and code** to reach the link field. Choose a device name and select **Pair and synchronize**. A QR invitation already contains the one-time code.
4. To install, open the active address on the device. On iPhone or iPad, use Safari's **Share → Add to Home Screen** and enable **Open as Web App** when it appears. On Android, use the browser's **Install** action when available. If a QR opens a different browser or storage context, use the link and code inside the installed app. Switching between connections can also require a new pairing.

Choose a PC in **Settings → Paired PCs → Selected PC**. In the Manager, open **Paired devices** to revoke access or change File Transfer and Desktop access for an existing device. Pairing again is unnecessary to enable File Transfer. In the web app, **Remove PC from this device** removes the local pairing and drafts. Use **Export configuration** before switching origins if you want to move local preferences and drafts. Backups exclude device tokens.

## Let’s Encrypt limits and renewals

| Limit | Maximum | Approximate refill |
| --- | --- | --- |
| New certificates for the exact same identifiers | 5 in 7 days, shared across accounts | 1 every 34 hours |
| New certificates for a registered domain | 50 in 7 days, shared across accounts | 1 every 202 minutes |
| New orders for an account | 300 in 3 hours | 1 every 36 seconds |
| Failed authorizations for one identifier and account | 5 in 1 hour | 1 every 12 minutes |

Quota comes back progressively. Let’s Encrypt uses the Public Suffix List to determine a registered domain, so a provider's hostname can be grouped differently from its apparent parent domain. When capped, wait until the retry time reported by Let’s Encrypt. Correct DNS or token permissions before retrying failed validation. Uninstalling, deleting or revoking a certificate, or opening another account does not reset a shared domain or identifier limit. [Let’s Encrypt rate limits](https://letsencrypt.org/docs/rate-limits/) · [Public Suffix List](https://publicsuffix.org/)

Automatic setup bounds ACME requests at 20 seconds per HTTP call. Connecting and creating or discovering the order can take up to 60 seconds. Publishing the DNS-01 challenge gets up to 60 seconds, and DNS propagation gets up to 180 seconds, with a separate 60-second allowance for authorization. Certificate issuance gets 45 seconds in Lego. The Lego process has a six-minute ceiling even if its output stops. Publishing the optional IPv4 record and checking local DNS have their own limits of 60 and 50 seconds. The Manager allows up to nine minutes for the full setup status, including local certificate and listener checks.

On timeout, the local request and its helper processes stop. **Operation log** shows the last stage and a sanitized error. The previous ACME order may still exist at Let’s Encrypt. Lego's CLI cannot resume an unfinished order. The Manager checks Lego's saved certificate and key, honors a reported retry time, and waits at least ten minutes after a locally interrupted order before allowing a fresh request. A stale TXT record can remain when the DNS provider could not complete cleanup. Other BCM Remote connections stay available, and a valid certificate can still be reused.

BCM uses Lego 5 with DNS-01. It reuses a still-trusted managed certificate, keeps it during ordinary uninstall, and uses Lego's renewal path with existing ACME state when the certificate approaches expiry. ACME Renewal Info (ARI) renewals that qualify are exempt from the limits. Older renewal detection can still count exact-set and authorization failures. When Lego reports the retry time or a `Retry-After` value, the Manager holds off until that time. Tests use fixtures or an isolated staging account. Normal setup requires a trusted production certificate. **Complete Cleanup** can remove the managed certificate and private key, so another setup may require new issuance. [Lego command reference](https://go-acme.github.io/lego/references/ref-flags/) · [Let’s Encrypt staging](https://letsencrypt.org/docs/staging-environment/)

## Daily use

- The main PC card shows reachability, connection method, current desktop or Game Mode session, last sync and local configuration state.
- **Quick Access** links to app sections. Select **Edit** on the Dashboard to show, hide or reorder links, then select **Save**. Preferences are stored with that PC on this device and included in configuration backups. An optional feature appears only when available. Hiding a link keeps the feature installed.
- **Favorites** holds individual commands you chose to favorite. Use the star in **Actions** or **Search Actions**, or use **Add favorite** for the selected action in the Manager's **Actions Test**. Favorites follow the PC through synchronization. Quick Access follows this device.
- Open **Search Actions** using the magnifying glass in the main bar. Search by an action's alias, name, category or description. Use the star without leaving the results. **Run** performs the action and **Open Clipboard** opens the normal text field when the action needs text.
- **Controllers** and **Keyboard** edit shortcuts. **Save locally** keeps edits on your device. **Sync now** sends them to the PC. If both sides changed the same item, use **Sync Conflict** to choose which version to keep.
- **Clipboard** and **Remote Input** are separate destinations with independent permissions and controls. Clipboard exchanges text with the PC and keeps browser clipboard permission prompts. Remote Input controls the pointer and keyboard without video streaming. File Transfer remains a third, separate destination.
- In **Clipboard**, select **Read PC Clipboard** to bring text into BCM Remote. Select **Send Text to PC** to insert the text shown in the app. **Send Phone Clipboard** reads this device's clipboard when you use HTTPS and grant the browser permission.
- **Displays** opens with **Display Profiles** above **Connected Displays**. Select **Apply** beside a synchronized profile to use it on the PC. Select the profile name to open its editor.
- **Actions** uses the Manager's shared action catalog and category order. Open any combination of panels available to the paired device, including Clipboard when authorized. **Audio actions** includes the playback output scan and selector. Find commands by alias in Search Actions.
- **Settings** includes pairing, PC preferences, backups, PDF reference sheets, appearance and the app version. A PC that grants configuration access also exposes host status, Wake-on-LAN information, aliases and individual profile import or export. Diagnostics requires action control as well.
- Select **Check components and services** under **Host status** to see a live report. The report lists component installation and activation separately from service runtime and controller wake support. Select **Close** to return to Settings.
- Under **Action aliases**, select **Check aliases** to view and edit the aliases on the PC. Select **Save aliases** to apply your edits or **Close** to exit the editor.

BCM Remote checks at launch, when the app or tab regains focus, when a cached page returns and when the network reconnects. Host changes prompt a revision check. The app also checks about every 45 seconds while visible and backs off after failures. **Last sync** shows the last accepted snapshot or verified check. An in-progress edit stays open. Use **Send saved edits automatically while the app is open** in Settings to control whether locally saved changes are sent automatically. BCM keeps receiving host changes with this setting off. **Sync now** remains available.

## Automatic app updates

Open the existing BCM Remote app at the same address after updating the Manager. Over HTTPS, the app checks for a new build when it starts, returns to the foreground or gets back online. It verifies the complete new offline bundle before switching and waits for streams to finish stopping and for unsaved edits to be resolved in BCM Remote windows. BCM launches the validated installed build and keeps older executable assets only for windows completing an update. A missing resource is repaired against the installed build when the PC is reachable. The app shows a recovery screen when the installed shell cannot open. Pairing, Favorites, Quick Access, saved edits, device preferences and the Home Screen icon stay in place.

The first update from an older app that cannot report whether it is ready can wait until all copies of that app have been closed normally. Reopen BCM Remote from the same icon once the update is available. Local HTTP uses online resources and checks for a replacement page when the backend reports a different version.

## Offline access

Open BCM Remote over HTTPS while the PC is available to prepare the offline app. With configuration permission, you can consult the last synchronized controller and keyboard mappings, display profiles and action aliases. The BCM Remote guide and local preferences also remain accessible. Dashboard shows when the PC could not be reached. Host status checks, commands, streams, Clipboard and File Transfer need a connection. Local configuration drafts use the existing save-and-sync flow. The app never queues live actions to run later.

Live API requests go directly to the host. A failed or invalid response leaves the last valid configuration in place. If the browser clears or evicts the stored app or its essential files, reopen BCM Remote while the PC is reachable. Use the same address to repair the installed shell. Browser storage policies vary. Physical iOS, iPadOS and Android Home Screen checks remain open. Browser PDF previews also vary. **Back to BCM Remote** remains available in the file preview dialog.

The installed app and its storage are scoped to the origin and browser profile. A different hostname, port or protocol can open a different app or pairing context. Browser or OS site-data deletion and explicit Manager revocation can remove access. Turn on the app or bring it to the foreground to run an update check on a suspended mobile app. [WebKit Home Screen apps](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/) · [WebKit storage policy](https://webkit.org/blog/14403/updates-to-storage-policy/)

## File Transfer

Installing **BCM Remote** installs the complete remote bundle, including Remote Input, Remote Desktop, File Transfer and the Clipboard resources used by remote text exchange. The desktop Clipboard feature remains independently switchable in Manager Settings. Remote pages still require the corresponding saved device permission. Change a permission for an existing device under **BCM Remote → Paired devices**; BCM does not grant new permissions to existing devices automatically.

- To send to the PC, open **Send Files** from **File Transfer**. Choose one or more files, remove any you want to skip and select **Send Files**. The PC saves each completed file automatically. Duplicate names get a number. The Manager's **File Transfer → Receive Files** shows the destination. It defaults to a **BCM** subfolder of your XDG Downloads directory. An unavailable custom folder stops the transfer until that folder is available or you select another one.
- To send from the PC, use **File Transfer → Send Files** in the Manager. Choose files and one authorized device. The recipient sees the offer under **Incoming Files**, including after closing BCM Remote or restarting its backend. The Dashboard links to new offers. The PC stages its own copy and leaves the original in place. Select **Cancel** in **Active and pending files** to withdraw a waiting file.
- On the receiving device, select **Download** to open an in-app preview. **Back to BCM Remote** closes it and returns to the incoming list. Small images can be shown directly, and PDFs can preview when the browser supports the embedded viewer. Use **Share or Save File** to open the native share sheet for supported small files, the save picker or the browser's Downloads flow. Larger files stream without loading the whole file into JavaScript memory. Some mobile browsers restrict attachment downloads from embedded web apps. Save options and destinations depend on the browser and OS. **Download sent** records a server transfer, while the browser determines where the file is saved. The host sets each offer's expiry when sending it. [Browser save picker](https://developer.mozilla.org/en-US/docs/Web/API/Window/showSaveFilePicker)
- The server accepts files up to 8 GiB each and uses a shared 32 GiB reservation budget, a cap of 128 queued or active files and a 256 MiB free-space reserve. Actual space and browser limits still apply. Retry an interrupted file from the beginning. BCM sends one file at a time from the Remote selection and avoids browser-blocked bursts of automatic downloads. Revoking the device cancels its pending offers. Downloaded files remain where the user saved them.
- Use **Local HTTPS** or **Tailscale HTTPS** for sensitive files. **Local HTTP** sends traffic unencrypted over the trusted LAN. File content uses the current connection and stays outside the PWA cache. A closed or suspended app sees new offers at the next open or foreground refresh.


## Remote Desktop Streaming

1. Install **BCM Remote** in the Manager. Under **BCM Remote → Remote Desktop Streaming**, select **Configure and pair**. Approve capture locally if prompted. Pair the device with **Desktop streaming**, or grant **Desktop access** to an existing device. **Stop streaming services** stops Manager-owned streaming services and starts recovery when a temporary configuration needs restoration.
2. In the web app, open **Remote Desktop** and choose a **Display Configuration**. **Adaptive Streaming** chooses a temporary single-display layout when supported. **Current Configuration** uses the current layout. **Display Profile** temporarily uses a saved profile.
3. Choose quality and select **Start Streaming**. The browser requests fullscreen, with **Immersive Mode** as a fallback. Tap the floating **+** to open the controls. Tap it again or tap outside to close. Hold and drag **+** to dock at another edge. The browser remembers its position.
4. Select **Keyboard** for direct typing. It overlays the video. Open **Streaming Settings** for **Move View**, **Statistics**, audio, quality and **Switch Display** when available. Toggle **Move View** off to resume remote input. **Reset View** returns to the center, and closing the keyboard resets a shift made while it was open.
5. Select **Stop Streaming** to end the session. BCM checks the original layout after capture stops. If recovery is still pending, use **Retry Display Recovery** or **Keep Current Display Layout**. Adaptive Streaming can use the current layout in the meantime. [Remote Desktop guide](remote_desktop.md) · [Steam Game Mode compatibility](GAMEMODE.md)

## Remote Input

**Remote Input** controls the PC pointer and keyboard directly from an authorized paired device. It works independently of Remote Desktop Streaming and does not start Sunshine or Moonlight. Install **BCM Remote** under **Install & updates**. During pairing, select **Remote Input** to authorize that device; existing devices retain their saved permissions until the PC owner changes them under **BCM Remote → Paired devices**.

Select **Remote Input → Connect to PC**, then drag on the touchpad to move the pointer. A tap clicks, two fingers scroll, and **Left click** and **Right click** are available under the pad. Open **Pointer** to change sensitivity for this PC on this device. Select **BCM System Keyboard** or **Device Keyboard** from the toolbar. Both use the same authenticated session and reconnect after brief interruptions. **Stop input** or leaving the page ends the session. Only one paired device can control Remote Input at a time.

The feature sends bounded pointer and key events through BCM's authenticated connection and the existing ydotool/uinput daemon. It never accepts shell commands or arbitrary key codes. Local HTTP is not encrypted; use Local HTTPS or Tailscale HTTPS on networks you do not fully trust. Wayland input injection depends on host permissions and the active compositor. Steam/Game Mode behavior can vary by Bazzite and Gamescope version; verify it on the target system. See [Remote Input](remote_input.md) for troubleshooting and limitations.

## Wake-on-LAN

**Settings → Wake-on-LAN (Ethernet)** shows the active physical wired interfaces, their MAC addresses and whether the driver reports Magic Packet support and enablement. If Linux restricts the driver read, BCM Remote labels the most recent verified value or shows that the driver state is unverified. A saved NetworkManager profile can request Magic Packet wake separately from the driver. To check the driver in that case, select **Enable Wake-on-LAN** for the adapter in the KDE Manager and complete any authorization prompt. Use **Copy MAC** with a phone app, router, external automation or another device on the local network. The app labels saved information when the PC is unreachable. Use the KDE Manager to configure wake on a compatible adapter.

Wake depends on BIOS or UEFI, the wired adapter, the PC's power state and your network. To wake from another network, an online router or device at home must send the packet on the LAN. Tailscale on the powered-off PC cannot receive it.

## Operation Log

The KDE Manager shows one **Operation log** above the current page. Select **×** to hide it while a job runs or after it finishes. The job continues and a later operation can open the same panel again.

## Uninstall

Use **Install & updates → Uninstall Manager** to remove installed components and keep settings, certificates, pairings and copied custom actions. Use **Complete Cleanup** to also remove saved user data and certificates, restore confirmed Manager DNS changes when possible, and optionally remove tracked external dependencies. Review the preview before confirming. Tailscale accounts and unrelated Serve routes, reused Sunshine installations and original external action scripts are kept. Untracked DNS records and DuckDNS subdomains are kept. [Installation and updates](installation_and_updates.md)
