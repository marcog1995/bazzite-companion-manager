# BCM 1.0 experimental plan

The release integrates the desktop and streaming work by Marco G. (`marcog1995`) with Alberto's (`AlbiB97`) Remote, networking, DNS and Ethernet wake work. The baseline merge is `bdda81a`. Alberto's independent listener, tailnet and DNS milestones are preserved in Git at `18cd6bc`, `9805f5c`, `8b93c9a`, `c0342c7`, `b35b979` and `31251ca`. The Ethernet configuration work is recorded at `566f7c0` and `59a2e35`.

## Release scope

- [x] Establish Bazzite Companion Manager 1.0, abbreviated BCM. Use 1.0.0 for package metadata and Decky. Keep experimental and stable package payloads identical.
- [x] Use BCM-owned configuration, service, launcher, installer, Decky and browser namespaces. Start with fresh pairing, settings and PWA storage. The updater accepts BCM packages and preserves BCM data.
- [x] Keep one shared backend and independent Local HTTP, Local HTTPS and Tailscale Serve listeners. Keep I/O bounded and protect ACME locks, certificate reuse, rate limits and DNS ownership.
- [x] Keep physical controller detection and classification in the shared controller reader. Decky starts mapping pages on Preferred Controller and preserves manual navigation, Delay, Cooldown and synchronized mappings.
- [x] Preserve the authenticated same-origin desktop viewer, pinned Sunshine and Moonlight Web Stream, display recovery and shared streaming dependencies. Keep LAN browser mDNS candidate handling scoped to the approved signaling address.
- [x] Keep launcher cleanup exact and repeatable. Preserve Decky Loader, its existing enablement and running state, other plugins and existing Steam integration in all BCM removal modes.
- [x] Document the architecture, installer, controller hardware options, Steam Game Mode and Remote connections in English.

## Evidence and open acceptance

- Earlier host logs identified a Decky loader restart during removal and a later crash-threshold shutdown. Portal still showed the service as installed. The precise upstream crash trigger remains unproven. BCM removal issues no loader service commands. A disposable Game Mode system still needs a visible Quick Access check and another-plugin check after both full removal modes.
- Bluetooth resume logs showed the old early rejection before controller HID appeared. The bounded receiver and physical-input inference separates missed attribution from a failed session switch. A wireless receiver test reached the Bazzite switch successfully, then Bazzite recovered to Plasma after short Gamescope sessions. The reader now confirms the Steam Game Mode process is using Gamescope. It sends one switch request per resume and leaves system recovery in charge.
- Shared USB hubs and receiver modes were exercised with fixtures. The per-device preference survives USB identity changes and never disables a shared hub. Physical testing is still needed for dedicated and shared hub toggles, stock Xbox Bluetooth and Wireless Adapter, long suspend and first wake after service restarts.
- Before the rebranding, isolated KWin and Chromium exercises checked display rollback, audio, direct WebRTC and independent connections. A Windows Chrome Local HTTP attempt timed out resolving a browser mDNS candidate. Isolated Chromium passed HTTP and HTTPS with forced unresolvable names after the fix. Repeat on Windows with the BCM package.
- Keep hardware and network verification separate from simulations. Physical tailnet streaming, a real Magic Packet wake, Gamescope capture, external DNS onboarding and renewal, and installed mobile PWAs remain open.

## BCM 1.0 verification

- 162 Python regressions cover package identities, installer and updater rollback, paired session authorization, all connection combinations, SSH rule ownership, cleanup repeatability and preservation of settings during ordinary removal. The 16 JavaScriptCore tests cover model and PWA behavior, including new browser storage. Both WebKitGTK smoke suites passed in isolated sessions.
- Real `kbuildsycoca6` indexed BCM in an isolated home, removed the launcher for both full removal modes and indexed one launcher after reinstall. No real system units were removed in that fixture.
- An isolated Chromium test downloaded and verified the pinned Sunshine and Moonlight components and streamed audio and video over Local HTTP and Local HTTPS. The browser opened the input channel, offered deliberately unresolvable LAN candidate names and released both streaming services after stopping. Tailscale concurrency and lease separation are covered by fixtures for this release.
- The package audit kept the official icon byte for byte. Historical name references remain in two license files for attribution. No release workflow or distributed artifact depends on the experimental coordination files.

## Publication

The canonical repository is `marcog1995/bazzite-companion-manager`. Publish experimental first. Synchronize main from the verified experimental tree and exclude only `AGENTS.md`, `PLAN.md` and `.agents/`. Both builds use version 1.0.0. Keep tags and GitHub Releases untouched for this milestone.

## Follow-up

- [ ] Verify first-install and cleanup in an isolated physical Bazzite environment with Decky and another plugin. Inspect both the loader unit and the actual Game Mode interface.
- [ ] Finish the physical controller, display recovery, streaming device and DNS checks above.
- [ ] Record first-install, reboot, listener and update outcomes from the next physical acceptance round.
