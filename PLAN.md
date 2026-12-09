# BCM Experimental 1.0.3

Work on `experimental` coordinates Marco G. (`marcog1995`) and Alberto (`AlbiB97`). Alberto's independent listener, tailnet, DNS and Ethernet wake work remains part of the shared implementation. The desktop, Game Mode and streaming work use the same installed backend. The canonical repository is `marcog1995/bazzite-companion-manager`.

## Current scope

- [x] Keep the Manager, Decky and BCM Remote on version 1.0.3 with the shared BCM package and launcher identity.
- [x] Preserve one Remote backend with independent Local HTTP, Local HTTPS and Tailscale HTTPS listeners. Keep provider updates and certificate renewal scoped to owned records and the configured network.
- [x] Keep shared revisions and transaction receipts for controllers, keyboard, profiles and Favorites. Keep Quick Access local. Reuse change notifications and the existing foreground fallback.
- [x] Preserve the PWA manifest identity, pairing and browser preferences across releases. Verify each complete offline bundle before activation and wait for open drafts, saves and stream shutdown.
- [x] Keep the authenticated viewer on its paired origin. Preserve display and audio recovery, pinned Sunshine and Moonlight, input controls and local viewing preferences.
- [x] Keep the physical controller registry independent of the current USB route when identification is reliable. Retain Retry Wake Setup and Remove Device, recheck hardware support on the current route and preserve shared USB wake controls.
- [x] Allow one Game Mode request after an authorized physical controller reconnects within six seconds of resume. A competing event does not block this path. Button-only inference still requires a single unambiguous controller.
- [x] Validate the incoming update and the installed launcher against the required resources for their respective releases. Keep pairing records under backend ownership during update and rollback.

## Audit changes

- Stream Stop waits for the current start or replacement request before releasing its lease. The browser avoids repeated heartbeat timers while hidden and resumes its existing checks on return. The backend parks its lease watcher while idle.
- Local HTTP address discovery uses Linux link, IPv4 address and route notifications. The backend checks immediately on a connection change and retains a 30-second fallback while the event socket is available. If the socket is unavailable, the existing service loop still rechecks the address.
- Stream starts recheck listener activation and authorization under the lease lock. Change notifications recheck the pairing, configuration scope and listener after waiting. Configuration monitor cleanup closes its descriptors and can run more than once.
- The root keyboard service opens only bounded regular configuration files owned by the desktop user and reaps completed shortcut processes. The Manager prints its session URL only in an explicitly requested interactive `--no-browser` launch. Normal launch and restart logs report the listen address.
- Custom Action import validates the alias registry once. Removed unused imports and unused mapping work. Retained the existing dependencies, services, third-party versions and license attributions.
- The release ZIP includes explicit documentation and profile lists. The build checks both archive CRCs, the Remote static inventory and manifest identity, and component versions. Experimental builds publish the new PYZ and ZIP first, then prune older verified BCM outputs. The root PYZ is the executable published on `experimental`. The external ZIP and local build files are excluded from Git.

## Evidence and open acceptance

- Fixtures cover Bluetooth and USB classification, device identity and route changes, shared hubs, wake ownership, coexisting wake evidence and the resume deadline. Earlier live tests observed DualShock and DualSense reconnects and Game Mode on some resumes. A later wireless receiver test reached the session switch and Bazzite recovered to Plasma. Keep that recovery under the session launcher.
- The previous release's browser tests used a persisted profile in installed Chrome and standalone Brave. WebKitGTK also exercised draft protection, HTTPS resource updates and an archived worker. Repeat on physical mobile devices before recording mobile acceptance.
- Earlier isolated KWin and Chromium exercises checked direct WebRTC, audio and restoration over HTTP and HTTPS. A Windows Chrome LAN connection timed out resolving an mDNS candidate before the LAN fallback was added. Repeat on Windows with the current package.
- Ordinary uninstall and Complete Cleanup preserve shared Decky Loader, stock services and external scripts. Fixture and isolated KDE tests cover launcher cleanup. Earlier host logs contained a loader restart and crash-threshold shutdown. The upstream trigger remains unproven.

## Next acceptance round

- [ ] Repeat pairing and update in the same Home Screen app on physical iPhone, iPad and Android devices.
- [ ] Test wake after port moves, long suspend and service restarts with both DualShock 4 units, Xbox Bluetooth and wireless receivers. Check dedicated and shared hubs and one Game Mode request per qualifying resume.
- [ ] Exercise remote audio, video, input and recovery on real Tailscale and Gamescope sessions. Repeat Local HTTP with Windows Chrome.
- [ ] Verify first install, update, reboot and both removal modes in an isolated Bazzite installation. Confirm Decky Quick Access and another plugin after each removal mode.
- [ ] Verify Ethernet wake with a real Magic Packet and provider onboarding, renewal and restore in isolated environments. Keep repeat ACME testing on staging.

## Publication

Publish 1.0.3 to the existing `experimental` branch. The stable worktree, public stable branch and release refs are outside this milestone.

- [x] Passed 176 Python tests, including the 20 simulated stream cycles across the three listener types and fixtures for controller wake, setup, rollback, cleanup and release identity.
- [x] Passed 17 JavaScriptCore tests and the Manager, Remote and PWA update smoke suites in isolated X11/WebKitGTK sessions. The update suite also migrated the packaged 1.0.2 assets. The two-window fixture exercised a draft, a held stream replacement and the final Stop.
- [x] Checked Python, shell and JSON syntax, unused Python imports, documentation links and the local package build. Screen recovery, service state and DNS provider tests used fixtures in this milestone.
- [x] Launched the 1.0.3 PYZ help entry point in a temporary profile and verified the updater preflight with the 1.0.2 executable. Verified both archive CRCs, matching bundled PYZ bytes and the exclusion of collaboration files. The build replaced the root 1.0.2 PYZ and removed the 1.0.0, 1.0.1 and 1.0.2 experimental ZIPs.
