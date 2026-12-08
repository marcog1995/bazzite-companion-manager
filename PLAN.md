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

- [x] Allow Game Mode after a wake-enabled physical controller reconnects within six seconds of resume. A competing hardware event does not block this transition. Keep verified wake separate from reconnection.
- [ ] Repeat physical tests on both Bluetooth DualShock 4 units and with a separate wake trigger. Confirm one Game Mode request for each qualifying resume.
- [ ] Verify first-install and cleanup in an isolated physical Bazzite environment with Decky and another plugin. Inspect both the loader unit and the actual Game Mode interface.
- [ ] Finish the physical controller, display recovery, streaming device and DNS checks above.
- [ ] Record first-install, reboot, listener and update outcomes from the next physical acceptance round.

## Controller resume update

- On the live BCM 1.0.0 installation, Plasma was locked and the kernel used deep suspend (S3). One DualShock 4 started Steam in Gamescope at 19:27. Both DualShock 4 units returned a physical Bluetooth gamepad input after later resumes. The previous monitor left Plasma active after detecting a competing wake counter. Both paired devices had BlueZ WakeAllowed enabled and Game Mode after wake permitted. A DualSense reached Gamescope in the same session.
- The monitor checks for a physical input returning within six seconds, including when Linux reuses its evdev number. A second wake source or controller no longer prevents a switch through this path. Hardware permissions, per-controller opt-outs and the one-request guard still apply. Button activity alone still requires unambiguous evidence.
- All 162 Python tests passed. The wake fixtures covered ACPI and USB wake counters, unrelated IRQs, concurrent reconnections, a USB receiver on a shared hub, a reused evdev number, device exclusions and arrivals outside the resume window.
- The PWA build and 16 JavaScriptCore 2.54.3 tests passed. Both WebKitGTK 2.54.3 smoke suites passed in isolated X11 sessions under Xvfb. The Remote fixture used loopback HTTP and HTTPS. The temporary 1.0.0 PYZ and experimental ZIP passed integrity checks and included the updated monitor while excluding coordination files. The revised rule still needs a physical test with both DualShock 4 units.

## Local experimental milestone 1.0.1

- [x] Add the floating Streaming Settings, Keyboard and Stop Streaming controls, with a saved dock position and local input handling.
- [x] Consolidate dashboard connection details and add shared Favorites to the responsive action search.
- [x] Reuse authenticated configuration notifications and revision checks for saves, reconnects and foreground refresh. Keep Quick Access local and preserve unsaved editors.
- [x] Separate controller identity from the current USB route, reevaluate hardware wake controls, and add Retry Wake Setup and Remove Device.
- [x] Accept authorized physical reconnections within six seconds of resume, regardless of competing wake events. Record them separately from directly identified wakes.
- [x] Build and audit the local 1.0.1 experimental ZIP and executable.
- [ ] Exercise the full streaming lifecycle and standalone app on physical iOS and Android devices.
- [ ] Exercise port moves, long suspend and repeated wake cycles with physical wired, Bluetooth and wireless receiver controllers on the new package.

The device registry uses reliable serials first and distinctive USB descriptors when the match is unambiguous. The hardware ledger keeps the exact current route separately for configuration and restoration. Serial-less duplicates and conflicting legacy settings remain separate. A portable udev rule requires a verified serial. Other changes can require authorization on the current route. An enabled USB root hub is a possible wake path whose physical behavior still needs verification. Shared hub settings are preserved on individual removal. An explicitly enabled upstream PCI wake control is restored when no owned device depends on it.

Favorites sync uses the existing configuration revision and transaction journal. Clients request the extended snapshot format and older clients can continue saving configurations without changing Favorites. The desktop Manager and Remote edit the same saved Favorites. Live session and listener method come from the existing connection responses. The watcher maintains one active request and uses a 45-second check when notifications are unavailable.

Verification covered 170 Python tests and 17 JavaScriptCore tests. WebKitGTK 2.54.3 passed both smoke suites under Xvfb in isolated X11 sessions. Remote used loopback HTTP and HTTPS and simulated portrait and landscape layouts, network return and a backend restart. The wake tests simulated BlueZ, physical evdev inputs, USB and HID controls, root and shared hubs, a PCI host, receiver moves and legacy settings. A read-only start of the real monitor in an isolated profile exercised logind, Bluetooth Management and the Linux topology watch. No suspend was initiated for that check.

The local 1.0.1 PYZ and experimental ZIP passed CRC, version and payload checks. The ZIP is in the parent directory of the experimental worktree. The packaged Manager, Decky plugin and PWA share version 1.0.1.

## Automatic BCM Remote updates

- [x] Check for updated app resources at startup, on foreground return, after reconnect and on a same-origin backend version or protocol mismatch. The web app coalesces overlapping events and reuses the service worker registration.
- [x] Keep manifest identity, scope, start URL and storage stable. Include the build ID in stylesheet and JavaScript URLs, including QR workers and lazy imports. Verify the complete bundle before activating and clean up superseded BCM caches for the same scope.
- [x] Coordinate worker activation across app windows and wait for open drafts, saves and stream shutdown. A legacy window can defer initial activation until the browser closes its last client.
- [x] Check for active streaming before the Manager restarts the backend. Leave paired-device and invitation files under backend ownership during both update and rollback.
- [ ] Repeat the consecutive-version upgrade from the same Home Screen icon on a physical iPhone, iPad and Android device. Record the OS, browser and connection in the next acceptance round.

WebKitGTK 2.54.3 on X11 exercised two consecutive HTTPS builds with the same persisted profile. The test held a Clipboard draft in one window and an instrumented stream in another, then verified automatic activation after both released the update. The test also exercised the archived 1.0.1 worker and checked that a backend-authorized token, Favorites, Quick Access, theme and the dock value survived. The backend fixture recorded zero pairing requests. Chrome for Testing 159.0.8154.59 updated a PWA installed in an isolated Linux profile on a trusted loopback origin. A separate Chrome test recovered from a simulated protocol mismatch on an HTTP origin without service worker support. Brave 158.1.100.62 ran the update in the same standalone app window over loopback HTTPS.

The staged updater fixture verified existing token authorization, an active streaming refusal, byte-for-byte preservation of backend-authentication records on success, and preservation of an independent pairing revocation during rollback. The suite passed 170 Python and 17 JavaScriptCore tests, both existing WebKitGTK smoke tests, the update smoke test and isolated PYZ/ZIP validation. The 1.0.2 Manager, Decky plugin and PWA are packaged together in the experimental worktree. Live installation and physical mobile acceptance remain open.

The first 1.0.2 package applied the new PWA asset requirement to the installed 1.0.1 launcher during upgrade. The installer reported a missing asset and rolled back. Package validation now selects the required PWA assets by release version, including during maintenance of an older installed launcher.
