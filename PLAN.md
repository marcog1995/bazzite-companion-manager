# Experimental Implementation Plan — Unified BSM Remote and Remote Desktop

> **Owners:** Alberto (`AlbiB97`) and Mugo (`marcog1995`)
>
> **Integration baseline:** Alberto's `experimental` at `31251ca` and the local 1.6.8 checkpoint `519631d`.
>
> **Current milestone:** 1.7.2 Experimental Integration. Product integration and reproducible test coverage are in place. Live hardware and network acceptance remains open.

---

## Background & Architectural Decision

Version 1.4.5 shipped a password-based LAN browser UI and a separate HTTPS remote app. Both contributors subsequently unified remote access. The integration uses a responsive BSM Remote frontend, one user service and shared Manager backends. The KDE UI manages connections and device permissions. Decky uses the same Manager components in Game Mode.

The local baseline `d188c74` and Alberto's baseline `3e5571f` have identical Git trees and different commit histories. The integration merge `bdda81a` records both parents. It reconciles the overlapping frontend, service, installer, DNS and authentication changes against that common tree. The 1.6.8 streaming engine, display journal and cleanup workflow are the local starting point.

| Mode | Setup | Browser and network behavior |
| --- | --- | --- |
| Local HTTP | Install BSM Remote and choose an active Ethernet or Wi-Fi interface | Pairing, preferences, sync, manual clipboard, QR photos and compatible WebRTC. Intended for trusted LANs. New installations use port 8765. |
| Local HTTPS | Trusted certificate or provider-assisted DNS-01 | Same-origin LAN access with offline app shell, live camera and browser clipboard where supported. Managed DNS targets a verified private IPv4. |
| Tailscale HTTPS | Private tailnet, MagicDNS and HTTPS Certificates | New setups use the local tailnet IPv4, a `tailscale cert` certificate and port 8766. Existing BSM Serve deployments retain port 8443 with their original origin. |

## Phase 1 — Unified BSM Remote, Instant LAN HTTP & Legacy LAN Web Retirement

- [x] Use token-only pairing, QR/link and one-time code, persistent device authorization, revocation and explicit capabilities. Use independent HTTP and HTTPS token scopes. Keep credentials out of permanent URLs, logs and exports.
- [x] Keep responsive desktop navigation, mobile menus, direct clipboard capability checks and the manual clipboard path. Show the pairing link field in insecure contexts alongside QR photography. Reuse the local camera and photo scanner with its bundled decoder.
- [x] Keep one listener and migrate compatible Local HTTPS settings, BSM Remote authorization and the old experimental HTTP port. Legacy password users and earlier experimental tokens whose transport was never recorded require new pairing.
- [x] Preserve visual display editing, profiles, custom actions, aliases, favorites, mappings, client drafts, conflict resolution, sync and the PWA update path.
- [x] Retry the Remote listener on the normal service interval when the network address is temporarily unavailable. The bind-failure fixture verifies socket cleanup and recovery.
- [ ] Verify device authorization, persistence, QR acquisition and offline behavior in physical Safari, iOS/iPadOS and Android web apps.

## Phase 2 — Tailscale HTTPS

- [x] Detect Tailscale and staged RPM installations, guide initial service activation and sign-in, and report pending device approval, MagicDNS and certificate availability. Require an explicit Tailscale setup action.
- [x] Provision and renew verified host certificates using Alberto's `tailscale cert` flow. Use the existing service and a shared atomic PEM publisher. On a PC with no operator, an administrator can explicitly grant the desktop user operator access in Konsole. Preserve an existing operator.
- [x] Restrict native TLS to the local tailnet IPv4. Keep the existing private Serve route compatible with upgraded installations. Match the exact origin and require BSM device authorization on either route. WebRTC binds to the same tailnet IPv4 and uses its own permitted UDP traffic.
- [x] Keep the current ownership-based installer cleanup and leave unrelated Tailscale routes, network preferences and accounts intact.
- [x] Launch the official browser consent flow for missing HTTPS Certificates and resume certificate setup when the tailnet reports approval. Keep the current mode available during approval and report unresolved prerequisites in the Remote panel.
- [ ] Validate certificate provisioning and renewal on a real tailnet, including a new sign-in, a preserved Serve installation, and WebRTC audio, video and input on both paths.

## Phase 3 — Router-Free Auto-IP DNS & Rebinding Diagnosis

- [x] Keep one private IPv4 DNS publisher for DuckDNS, deSEC, Cloudflare and DigitalOcean. Preserve provider suffix completion, explicit zone selection where needed, on-demand Lego, unattended renewal and DHCP address updates for managed records.
- [x] Diagnose disagreement between the local resolver and public DNS with a bounded Cloudflare/Google DNS-over-HTTPS check. Handle propagation and unreachable resolvers separately. Preserve local resolver settings and avoid exposing provider tokens.
- [x] Reuse the existing listener rebind and installation lock. Match deSEC zone minimum TTL and retain protections against replacing ambiguous DNS records.
- [ ] Exercise create, update and renewal with authorized live accounts for all four providers. Confirm DHCP changes, private DNS resolution and local resolver exceptions on representative routers.

## Ethernet and Controller Wake

- [x] Bring back Alberto's desktop-only Ethernet MAC, copy, enable and restore panel. Configure the active NetworkManager Ethernet profile and check `ethtool` support. Keep the original flags for restoration on selective removal, component reset or full uninstall.
- [x] Keep Wake-on-Controller independent, including USB and Bluetooth diagnostics and the per-device Game Mode option.
- [ ] Verify real Magic Packet wake with compatible adapter and firmware and verify rollback after a profile or hardware change. Recheck controller wake on supported hardware.

## Remote Desktop Streaming

- [x] Keep the pinned Sunshine and Moonlight Web Stream integration, authenticated same-origin viewer and direct WebRTC media. Maintain hardware capture and codec negotiation through Sunshine. Keep Desktop Mode and supported Game Mode paths.
- [x] Preserve Adaptive Streaming, Current Configuration and saved Display Profile modes, per-client quality defaults, primary capture selection and Switch Display for multiple eligible targets.
- [x] Preserve the PC-side recovery journal, display lock, one viewing lease, release-before-restore sequence and verified recovery after abrupt disconnection or startup failure. Keep the original snapshot until the outputs match or recovery can continue. Game Mode keeps its existing layout where KDE operations are unavailable.
- [x] Keep WebRTC playback recovery, Sunshine virtual-output filtering, keyboard input and composition, keyboard overlay geometry, touch, physical inputs, auto fullscreen/Immersive Mode and the repositionable Tools tab. Keep the Remote Desktop entry in Quick Access.
- [ ] Repeat live Sunshine audio/video, mobile controls and multiple-output recovery on the integration package. Test Gamescope, iOS/iPadOS and Android PWAs, and the actual tailnet media path. Confirm physical scaling, refresh rates, HDR/VRR and signal recovery.

## Installer, Dependencies & Verification

- [x] Keep one installer with Install All, component-specific uninstall and full uninstall with optional Manager-owned dependency and service cleanup. Preserve the existing package and Decky compatibility checks. Use only the bundled QR library and existing system tooling. Sunshine and Moonlight downloads remain verified and independent from connection mode.
- [x] Keep English documentation and the PWA asset cache tied to the Manager and Decky version. Verify the installer payload and exclude collaboration files from package assets.
- [x] Complete the isolated updater transaction using only the files staged by the Manager. Verify private BSM Remote pairing and invitation backups on success and restore them after a simulated installer failure.
- [x] Pass 136 Python unit and packaging tests, 12 JavaScriptCore tests and the Manager WebKitGTK smoke suite for 1.7.2. Both WebKitGTK smoke suites passed for 1.7.1. The 20-cycle automated streaming fixture covers lease and display recovery with simulated capture and display commands.
- [x] Verify Local HTTP against the host's physical LAN IPv4 with the package server in temporary state. Pair, reject a foreign origin, check token persistence after listener restart and revoke access.
- [x] Run 20 layout apply and restore cycles in an isolated two-output KWin Wayland compositor with real KScreen calls. Confirm the whole original output state and journal cleanup after each cycle. This test uses virtual outputs and exercises the display backend independently from capture.
- [ ] Complete real device and network acceptance before considering promotion. The integration host had no active Sunshine service, and its tailnet did not offer HTTPS Certificates during verification. The earlier physical or isolated checks listed in the product guides apply to the releases in which they ran.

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
| Experimental integration | Mugo and AlbiB97 | `bdda81a` and follow-ups | Joined both histories and verified the merged architecture with fixtures and browser smoke tests. Live acceptance is pending. |

## Promotion to Stable Checklist

- [x] Build and inspect the local experimental integration package with the existing builder.
- [ ] Complete real-device and network tests above and review results with both contributors.
- [ ] Promote only reviewed product changes when explicitly requested. Keep `PLAN.md`, `AGENTS.md` and `.agents/` on coordination branches and outside release packages.
