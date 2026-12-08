# Experimental Implementation Plan — Unified BSM Remote and Remote Desktop

> **Owners:** Alberto (`AlbiB97`) and Mugo (`marcog1995`)
>
> **Integration baseline:** Alberto's `experimental` at `31251ca` and the local 1.6.8 checkpoint `519631d`.
>
> **Current milestone:** 1.10.2 Experimental Integration. Product integration and reproducible test coverage are in place. Live hardware and network acceptance remains open.

---

## Background & Architectural Decision

Version 1.4.5 shipped a password-based LAN browser UI and a separate HTTPS remote app. Both contributors subsequently unified remote access. The integration uses a responsive BSM Remote frontend, one user service and shared Manager backends. The KDE UI manages connections and device permissions. Decky uses the same Manager components in Game Mode.

The local baseline `d188c74` and Alberto's baseline `3e5571f` have identical Git trees and different commit histories. The integration merge `bdda81a` records both parents. It reconciles the overlapping frontend, service, installer, DNS and authentication changes against that common tree. The 1.6.8 streaming engine, display journal and cleanup workflow are the local starting point.

| Mode | Setup | Browser and network behavior |
| --- | --- | --- |
| Local HTTP | Install BSM Remote and choose an active Ethernet or Wi-Fi interface | Pairing, preferences, sync, manual clipboard, external QR links and compatible WebRTC. Intended for trusted LANs. New installations use port 8765. |
| Local HTTPS | Trusted certificate or provider-assisted DNS-01 | Same-origin LAN access with offline app shell, live camera and browser clipboard where supported. Managed DNS targets a verified private IPv4. |
| Tailscale HTTPS | Private tailnet, MagicDNS and HTTPS Certificates | Serve manages HTTPS and forwards to loopback. The default external port is 8443. Existing origins are retained when their migration can be verified. |

## Phase 1 — Unified BSM Remote, Instant LAN HTTP & Legacy LAN Web Retirement

- [x] Use token-only pairing, QR/link and one-time code, persistent device authorization, revocation and explicit capabilities. Use independent HTTP and HTTPS token scopes. Keep credentials out of permanent URLs, logs and exports.
- [x] Keep responsive desktop navigation, mobile menus, direct clipboard capability checks and the manual clipboard path. Show the pairing link field and external camera instructions on Local HTTP. Use the bundled decoder for the integrated HTTPS camera and image picker.
- [x] Use independent listeners in one shared process and migrate compatible Local HTTPS settings, BSM Remote authorization and the old experimental HTTP port. Legacy password users and earlier experimental tokens whose transport was never recorded require new pairing.
- [x] Preserve visual display editing, profiles, custom actions, aliases, favorites, mappings, client drafts, conflict resolution, sync and the PWA update path.
- [x] Retry the Remote listener on the normal service interval when the network address is temporarily unavailable. The bind-failure fixture verifies socket cleanup and recovery.
- [ ] Verify device authorization, persistence, QR acquisition and offline behavior in physical Safari, iOS/iPadOS and Android web apps.

## Phase 2 — Tailscale HTTPS

- [x] Detect Tailscale and staged RPM installations, guide initial service activation and sign-in, and report pending device approval, MagicDNS and certificate availability. Require an explicit Tailscale setup action.
- [x] Use Tailscale Serve for new and existing setups. Serve handles TLS and renewal. The native certificate provisioning and renewal code has been removed. Detect an installed legacy listener and preserve it while a failed migration is retried.
- [x] Verify the Serve route before retiring its previous BSM certificate copy. Preserve the existing origin when the port and name can be reassigned to Serve. Leave unrelated routes and tailnet settings with their owners.
- [x] Launch the official browser consent flow for missing HTTPS capability. Report required authentication and prerequisites in the Tailscale connection card.
- [x] Verify real Serve HTTPS and WebSocket forwarding on Bazzite using a host-local tailnet endpoint with trusted TLS. Verify independent HTTP and HTTPS listener activity, concrete association and shared secure authorization.
- [ ] Verify playback from a separate physical tailnet client, certificate renewal over time and real-device migration of a native Tailscale installation.

## Independent Connections and Pairing

- [x] Activate and disable Local HTTP, Local HTTPS and Tailscale HTTPS independently. Keep the shared backend running for state and display recovery after the last listener closes.
- [x] Display the backend state, verified endpoint status, saved addresses and certificate information in **Connection Status**. Surface external changes while the page is visible.
- [x] Select an active connection for QR and link invitations. Keep one device registry, preserve separate HTTP and HTTPS credential scopes and bind the invitation to the selected endpoint.
- [x] Share configuration notifications, action limits and the viewing lease across listeners. A change to another listener keeps the active stream lease.
- [x] Test all eight listener configurations, including the all-disabled state, and verify shared authentication, invitation replay protection and token revocation.

## Phase 3 — Router-Free Auto-IP DNS & Rebinding Diagnosis

- [x] Keep one private IPv4 DNS publisher for DuckDNS, deSEC, Cloudflare and DigitalOcean. Preserve provider suffix completion, explicit zone selection where needed, on-demand Lego, unattended renewal and DHCP address updates for managed records.
- [x] Diagnose disagreement between the local resolver and public DNS with a bounded Cloudflare/Google DNS-over-HTTPS check. Handle propagation and unreachable resolvers separately. Preserve local resolver settings and avoid exposing provider tokens.
- [x] Reuse the existing listener rebind and installation lock. Match deSEC zone minimum TTL and retain protections against replacing ambiguous DNS records.
- [ ] Exercise create, update and renewal with authorized live accounts for all four providers. Confirm DHCP changes, private DNS resolution and local resolver exceptions on representative routers.

## Ethernet and Controller Wake

- [x] Keep Alberto’s Ethernet MAC, copy, enable and restore panel in the Manager. Show read-only physical adapter status and MAC addresses to approved Remote devices, with separately labeled saved observations. Configure the active NetworkManager Ethernet profile and check `ethtool` support. Label driver readbacks saved by the Manager when an unprivileged Web API query cannot verify the live driver. Report the profile setting separately. Keep the original flags for restoration on selective removal, component reset or full uninstall.
- [x] Keep Wake-on-Controller independent, including USB and Bluetooth diagnostics and the per-device Game Mode option.
- [x] Keep per-device names and use one automatic wake decision across Bluetooth, wired USB and wireless receivers. Prefer strong evidence and admit a single physical gamepad in the bounded resume window when activity or a corroborated Bluetooth connection supports inference.
- [x] Store manual Controller, Generic Device and Unclassified overrides separately from hardware settings. Exclude generic functions and virtual devices from controller evidence. The open Manager panel refreshes on kernel device events.
- [x] Report generic and unclassified devices as disabled for Wake on Controller. Keep them under **Other devices** and show the associated USB hub name and port path for controller rows that use hub wake.
- [x] Recover Bluetooth inference when a USB wake counter resets or the adapter has other paired devices. Correlate new gamepad input with a wake-enabled pairing and keep credible competing counters as vetoes. On the prior installed build, the DualShock 4 and DualSense reappeared after the reader had already rejected their wakes. The Steam Controller receiver still started Gamescope.
- [x] Confirm from the previous live journal that the DualShock 4 triggered the switch through the Bluetooth adapter counter and paired controller connection. An earlier reconnect without hardware evidence left Plasma active.
- [ ] Verify the new unified decision on physical DualShock 4, Steam, Xbox, generic pads and receiver devices. Check mouse, keyboard, power and Ethernet wakes with a pad reconnecting. Some systems cannot expose definitive wake-source evidence.
- [ ] Verify real Magic Packet wake with compatible adapter and firmware and verify rollback after a profile or hardware change. Recheck controller wake on supported hardware.

## Remote Desktop Streaming

- [x] Keep the pinned Sunshine and Moonlight Web Stream integration, authenticated same-origin viewer and direct WebRTC media. Maintain hardware capture and codec negotiation through Sunshine. Keep Desktop Mode and supported Game Mode paths. Limit Tailnet ICE signaling to the authorized Tailnet endpoints so LAN candidates cannot take priority in that connection.
- [x] Preserve Adaptive Streaming, Current Configuration and saved Display Profile modes, per-client quality defaults, primary capture selection and Switch Display for multiple eligible targets.
- [x] Preserve the PC-side recovery journal, display lock, one viewing lease, release-before-restore sequence and verified recovery after abrupt disconnection or startup failure. Keep the original snapshot until the outputs match or recovery can continue. Game Mode keeps its existing layout where KDE operations are unavailable.
- [x] Keep WebRTC playback recovery, Sunshine virtual-output filtering, keyboard input and composition, keyboard overlay geometry, touch, physical inputs, auto fullscreen/Immersive Mode and the repositionable Tools tab. Keep the Remote Desktop entry in Quick Access.
- [x] Run the pinned Sunshine and Moonlight bridge with Brave on Bazzite in an isolated X11 session. With all three connections active, verify decoded video, decoded audio samples and the open input data channel for each access method. Local HTTPS used a fixture certificate. Tailscale used the installed Serve implementation with trusted TLS. Closing Local HTTP preserved the live Tailscale stream.
- [ ] Verify playback and physical input from a separate computer or phone. Test Gamescope, iOS/iPadOS and Android PWAs, hardware encoding and physical multiple-output recovery. Confirm scaling, refresh rates, HDR/VRR and signal recovery.

## Manager and Web App Refinements

- [x] Put verified per-connection status in Overview and BSM Remote. Keep one dismissible operation log in the native page shell. A manually hidden log stays hidden for that operation while its output updates.
- [x] Separate ordinary uninstall from Complete Cleanup. Preserve settings, certificates, paired devices and copied actions on ordinary uninstall. Use the existing ownership ledger and verify Manager unit shutdown during Complete Cleanup. Retain recovery records after a failed restore. Keep unverified external dependencies and DNS records.
- [x] Track supported DNS provider IPv4 changes and preserve existing records changed outside BSM. Keep DuckDNS subdomains, imported external certificate originals and unrelated Tailscale routes under their owners.
- [x] Reuse valid Lego certificates, use renew for an existing ACME lineage, and persist the retry time reported by Let’s Encrypt. Install missing certificate support through Set up HTTPS. Keep production credentials and data out of development fixtures.
- [x] Enable Stop streaming services when either managed transient unit is active. Stop capture before layout and audio recovery. Reconfigure Tailscale after explicit sign-out confirmation. Remove only the owned Serve route, start sign-in again and preserve both local access methods.
- [x] Start the pairing panel empty. Generate a matched QR, pairing link and one-time code on request. Use the native camera or external QR reader on Local HTTP and retain the integrated scanner on secure HTTPS.
- [x] Render the video using one contained rectangle. Pan the local view through Move View, scope the pointer drag to the client and restore keyboard-related offsets on dismissal. Keep Statistics inside the visible safe area and retain the movable Tools gear.
- [x] Persist optional and ordered Quick Access links with the existing Remote PC preferences and backups. Keep Favorites independent. Search the existing action catalog by name, alias, category or description from the main bar. Include authorized Clipboard aliases and use the existing Clipboard UI for text input. Keep the PC picker in Settings and provide local-only Clipboard Clear.
- [x] Choose the initial Decky mapping family from installed Steam HID and evdev readers. Use the oldest available udev initialization timestamp and a stable family fallback. Distinguish physical Bluetooth UHID from Steam Input mirrors. Keep Preferred Controller and open editor drafts independent.
- [ ] Verify first-install and cleanup with an authorized production DNS profile, an external tailnet client, physical controllers in Game Mode, and mobile keyboard and pointer behavior on installed PWAs.

## Installer, Dependencies & Verification

- [x] Keep one installer with Install All, component-specific uninstall, settings-preserving uninstall and Complete Cleanup with optional Manager-owned dependency and service cleanup. Preserve the existing package and Decky compatibility checks. Use only the bundled QR library and existing system tooling. Sunshine and Moonlight downloads remain verified and independent from connection mode.
- [x] Keep English documentation and the PWA asset cache tied to the Manager and Decky version. Verify the installer payload and exclude collaboration files from package assets.
- [x] Complete the isolated updater transaction using only the files staged by the Manager. Verify private BSM Remote pairing and invitation backups on success and restore them after a simulated installer failure.
- [x] Pass 136 Python unit and packaging tests, 12 JavaScriptCore tests and the Manager WebKitGTK smoke suite for 1.7.2. Both WebKitGTK smoke suites passed for 1.7.1. The 20-cycle automated streaming fixture covers lease and display recovery with simulated capture and display commands.
- [x] Pass 140 Python tests, 12 JavaScriptCore tests and both WebKitGTK smoke suites for 1.8.0. Test restoration after a failed Tailscale certificate migration and block configuration changes when a portable Manager is newer than its installed backend.
- [x] Verify Local HTTP against the host's physical LAN IPv4 with the package server in temporary state. Pair, reject a foreign origin, check token persistence after listener restart and revoke access.
- [x] Run 20 layout apply and restore cycles in an isolated two-output KWin Wayland compositor with real KScreen calls. Confirm the whole original output state and journal cleanup after each cycle. This test uses virtual outputs and exercises the display backend independently from capture.
- [x] Pass 146 Python tests, 15 JavaScriptCore tests and both WebKitGTK smoke suites for 1.9.0. Use isolated paths and simulated command results for dependency and service removal, DNS recovery, rate limiting, Decky hotplug order and uninstall retries. Exercise HTTPS scanner capture and image import with a local fixture certificate, and verify HTTP external pairing links without the integrated scanner.
- [x] Repeat live Sunshine audio and video playback through Local HTTP, fixture Local HTTPS and installed Tailscale Serve on the Bazzite host. Use a temporary X11 session, Brave, a synthetic audio source and the pinned bridge. Verify the input data channel opens and that disabling Local HTTP preserves Tailscale playback.
- [x] Pass 151 Python tests, 16 JavaScriptCore tests and both WebKitGTK smoke suites for 1.10.0. Exercise confirmed wake, resume inference, missing and competing evidence, controller classification, an official Tailscale logout and login sequence with simulated commands, driver readback with restricted permissions, Clipboard search and clearing, and dismissal of an active operation log.
- [x] Pass 152 Python tests, 16 JavaScriptCore tests and both WebKitGTK smoke suites for 1.10.1. Verify the disabled state independently of the hardware wake flag, the collapsed device groups and the associated hub name and port.
- [x] Pass 152 Python tests, 16 JavaScriptCore tests and both WebKitGTK smoke suites for 1.10.2. The wake fixture covers paired reconnection, adapter-corroborated HID re-enumeration, unrelated USB wake, a competing Bluetooth mouse and an ordinary reconnection.
- [ ] Verify 1.10.0 on physical controllers and Decky in Game Mode, reconnect with a different Tailscale account, send an actual Magic Packet and repeat viewer checks in mobile Safari and installed PWAs. The earlier live wake logs and current read-only Ethernet profile check do not exercise the new build on physical wake hardware.
- [ ] Complete real-device and network acceptance before considering promotion. The current isolated runs used Tailscale 1.106.4 and did not update the existing Manager installation. The physical or isolated checks listed in the product guides apply to the releases in which they ran.

## Live Collaboration Status Log

| Milestone | Contributor | Commit | Result |
| --- | --- | --- | --- |
| Coordination setup | AlbiB97 | `59f26af`, `6568691` | Added the shared plan and branch rules. |
| Phase 1 | AlbiB97 | `18cd6bc` | Unified the responsive Remote app, enabled immediate HTTP and removed password-based LAN Web. Tested HTTP pairing on a phone on that branch. |
| Phase 2 | AlbiB97 | `9805f5c`, `8b93c9a`, `c0342c7` | Added native tailnet certificates, renewal and guided setup. |
| Upgrade and LAN address fixes | AlbiB97 | `a7621e1`, `5bd1672` | Kept 1.4.5 upgrade inspection compatible and preferred physical LAN interfaces to VPN tunnels. |
| Ethernet Wake-on-LAN | AlbiB97 | `566f7c0`, `59a2e35` | Added reversible Magic Packet configuration and MAC display in the Manager. |
| Phase 3 | AlbiB97 | `b35b979`, `31251ca` | Added private-IP publishing, DNS resolver diagnosis and address drift synchronization. |
| 1.6.8 local baseline | Mugo | `519631d` | Preserved the current streaming, PWA, controller and full uninstall changes, including files that had no earlier local commit. |
| Experimental integration | Mugo and AlbiB97 | `bdda81a` and follow-ups | Joined both histories and verified the merged architecture with fixtures and browser smoke tests. |
| Independent connections | Experimental Integration 1.8.0 | `74112d0` | Brought the three access methods into one shared runtime and exercised all three with isolated browser streaming. Real-device acceptance remains open. |
| Manager and Remote refinements | Experimental Integration 1.9.0 | This milestone | Added owned-resource cleanup, connection controls, Decky detection, local view panning and dashboard preferences. Mobile and Game Mode acceptance remains open. |
| Controller wake and Remote fixes | Experimental Integration 1.10.0 | This milestone | Unified controller detection, added device classification, fixed Bluetooth Decky discovery and refined Tailscale setup, Ethernet wake reporting and Remote controls. Physical acceptance remains open. |
| Controller wake inventory | Experimental Integration 1.10.1 | This milestone | Clarified the disabled state for other devices and identified the physical hub associated with controller wake. |
| Bluetooth wake recovery | Experimental Integration 1.10.2 | This milestone | Recovered the observation window for incomplete wake attribution and kept real competing wake sources as vetoes. Physical validation of the new build remains open. |

## Promotion to Stable Checklist

- [x] Build and inspect the local experimental integration package with the existing builder.
- [ ] Complete real-device and network tests above and review results with both contributors.
- [ ] Promote only reviewed product changes when explicitly requested. Keep `PLAN.md`, `AGENTS.md` and `.agents/` on coordination branches and outside release packages.
