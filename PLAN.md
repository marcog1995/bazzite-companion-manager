# BCM Experimental 1.0.10

## 1.0.10 installed shell, Gamescope text, automatic recovery and Actions

- [x] Replace 1.0.9's navigation fallback to a previous shell. Preserve same-build repairs, the application's origin and offline configuration. Guard activation with the highest activated release and migrate to a worker URL an older BCM server cannot supply.
- [x] Route Game Mode live edits through the Wayland seat keymap and libxkbcommon. Validate the complete edit before sending deletes or key presses. Keep the existing physical key path and KDE clipboard-based committed text.
- [x] Resume recovery in the existing user service after a reboot, including when KDE initially reports a different geometry with the original monitors present. Distinguish display readiness failures from a persisted limit on actual corrections. Reuse shared locks and change notifications.
- [x] Give each permitted group from the shared Manager catalog its own collapsed panel in Remote Actions. Keep the catalog order and titles, the audio output selector, action confirmations, Favorites and Search. Migrate old navigation links and Quick Access preferences.
- [x] Put Remote Display Profiles above Connected Displays and apply a synchronized profile directly from its collapsed row. Keep the saved-profile and live-connection checks.
- [x] Pass 226 Python tests, 17 JavaScriptCore tests and the Manager, Remote and PWA WebKitGTK suites. Reproduce the 1.0.8 to 1.0.9 regression with archived code and verify upgrades from both packages, failed updates, offline relaunch, same-build cache repair and stale server protection in 1.0.10.
- [x] Read an actual Italian keymap from an isolated headless Gamescope seat. Verify XKB mapping for Italian and US keys, unsupported characters, repeated characters, press and release order, and the unchanged KDE paste path in fixtures.
- [x] Verify staged dependency, installation, update, rollback and removal behavior. Check Python, JSON and shell syntax, and scan the additions for private keys and common credential patterns.
- [x] Verify category order, independent panels, live component filtering, profile ordering and application from a closed row in WebKitGTK. Verify the same-version PWA update from the preceding 1.0.10 package with its distinct build identifier.
- [x] Remove the alias-only Actions panel while retaining aliases in Search and Favorites. Give each visible category a distinct icon and open the Settings alias editor through **Check aliases**, with editing and an explicit **Close** control.
- [x] Fetch the detailed Host status report only when requested. Display installation, activation, service runtime and controller wake support separately. Use the live Controller Input installation marker and effective activation flag.
- [x] Pass 227 Python tests and 17 JavaScriptCore tests. Verify the explicit Host status check, alias editor with draft protection, alias search and Actions category icons in WebKitGTK. Check the report in phone portrait and landscape viewports. Pass the Manager and same-version PWA update smoke suites.
- [ ] Verify a physical Bazzite shutdown and reboot mid-stream, transition from Game Mode to KDE, real signal stability and live Game Mode keyboard input. Verify foregrounding and offline reopening on iOS Home Screen and Android PWA installations.

## 1.0.9 display recovery, automatic synchronization and offline Remote

- [x] Reconcile a pending display journal against stable, normalized KScreen observations even after the correction budget is exhausted. For a different boot, permit automatic changes only when the previous temporary layout is recognized.
- [x] Serialize verified Wayland profile application, accepting the current layout, temporary streaming layouts and restoration with the existing display lock. Preserve the journal on failure. Allow streaming without a modeset while a previous layout is pending.
- [x] Signal journal changes through the Manager and Remote change feeds. Keep the two recovery actions within the paired streaming scope. Read operational state from the host and guard the UI from earlier in-flight responses.
- [x] Use the existing revision and change feed on startup, return, reconnect and a visible 45-second fallback. Pull changes independently of the preference to send saved edits automatically. Timestamp only a verified revision or accepted snapshot.
- [x] Persist a validated configuration snapshot per PC. Keep live recovery, file bodies and Clipboard text out of the offline snapshot. Use a complete matching app shell or the most recent complete predecessor. Preserve the installed PWA identity and IndexedDB preferences.
- [x] Fit the touchpad and direct keyboard controls to the visible viewport. Keep keyboard scrolling inside its panel and put persistent sensitivity in the Pointer popover.
- [x] Inspect the host in read-only mode. The older journal records two corrections for the same topology. All original connectors are present, and the actual screen positions differ from the saved original.
- [x] Pass 221 Python tests and 17 JavaScriptCore tests. Run the Manager, Remote and PWA update WebKitGTK smoke suites on Xvfb. Verify a same-origin update from the packaged 1.0.8 build, reconnect and automatic recovery status refresh, cold launch on host failure, and fallback to the preceding shell after removing a current cache entry.
- [x] Exercise the existing dependency and maintenance contracts in isolated fixtures, including shared ownership, selective removal, rollback and payload validation of the 1.0.8 launcher and archive. Check Python, JSON and shell syntax and scan the changes for private keys and common token patterns.
- [ ] Verify physical monitor restoration through reboot, suspension and Game Mode on an isolated Bazzite installation. Verify physical mobile Home Screen resume, offline launch, file download and native keyboard behavior. Browser and simulated recovery tests cannot measure signal stability or predict storage eviction.

## 1.0.8 UI refinement and publication

- [x] Consolidate Manager Settings around installed feature switches, appearance and file storage. Keep detailed service information in Diagnostics. Present package selection, repair and removal together in Install & updates.
- [x] Keep only generic PC and Linux/KDE presets in the integrated keyboard. Use a common modifier row, preserve both keyboard modes and clear local input state on disconnect.
- [x] Store pointer sensitivity per paired PC in the existing IndexedDB settings. Use a full-width native range with a multiplier readout and pace cursor motion below the backend event limit.
- [x] Audit the component registry, staged maintenance, permission checks, transport, shared services, public guides and package inventory. Apply the Clipboard scope on the action route, limit the receive time for partial WebSocket frames, reject unverified input units and retain state and dependencies after a failed service stop.
- [x] Validate Python, Bash and JSON syntax, repository documentation links and common credential patterns. Retain the existing application version because 1.0.8 is the pending experimental release and the PWA build identity distinguishes updated resources.
- [x] Pass 216 Python tests and 17 JavaScriptCore checks. Run the Manager, Remote and PWA update smoke suites in isolated Xvfb profiles. Exercise native pointer clicks at both slider endpoints and verify the preference across navigation, reload and update from the preceding local 1.0.8 bundle.
- [x] Verify the standalone PYZ, its matching copy in the ZIP and the 19 offline guides. Check that the stable worktree remains clean at its original commit.
- [ ] Verify remaining physical mobile, KDE Wayland, Game Mode and target Bazzite service lifecycle behavior on isolated hardware.

## 1.0.8 package architecture and Remote Input

### Decisions and implementation

- [x] Organize install choices into System Features, Additional Interfaces and Input Methods. Resolve shared module requirements from the existing component registry and track the RPM consumers separately from package ownership.
- [x] Include Remote Desktop, Remote Input and File Transfer with BCM Remote and reuse the local Clipboard module. Keep Decky independent of BCM Remote and preserve the shared Decky Loader.
- [x] Persist feature deactivation separately from installation. Check the activation record for remote operations, the Manager, the action dispatcher and installed control commands. Keep remote permissions and paired credentials independent of activation. Reuse component-change notifications for available actions and UI state.
- [x] Repair one selected package from the open Manager build. Preserve pairings, certificates and pending file transfers on selective Remote removal. Leave the existing dependency ownership ledger and Complete Cleanup in charge of host package removal.
- [x] Separate Clipboard, Remote Input and File Transfer in BCM Remote. Keep an integrated grouped BCM System Keyboard and a separate Device Keyboard. Use the same authenticated WebSocket for both.
- [x] Fix idle input connections. The old buffered HTTP reader could remain unusable after a socket timeout. Read frames directly after the WebSocket upgrade, add lightweight heartbeat messages and reconnect with the saved pairing using a single backoff timer. Send key combinations as complete press and release events.
- [x] Require the new activation module in 1.0.8 packages and validate preceding launchers against their own release requirements. Preserve stable PWA installation identifiers.

### Verification and next steps

- [x] Pass 213 Python tests and 17 JavaScriptCore checks. Exercise idle ping followed by input, stale requests after deactivation, shared host dependency references, UTF-8 input forwarding and staged updater rollback in isolated fixtures.
- [x] Pass all three WebKitGTK smoke suites on Xvfb. Exercise both Remote Input keyboard modes, touchpad gestures, reconnect without input replay, live Manager File Transfer and the PWA update on the same origin. Verify upgrade from the preceding packaged 1.0.7 worker without re-pairing.
- [x] Validate the tracked 1.0.6 launcher and the previous 1.0.7 package with the new updater's release-aware payload checks.
- [x] Build and verify the 1.0.8 Manager PYZ and complete Experimental ZIP. Keep the executable in the experimental checkout and the ZIP in the projects directory.
- [ ] Verify iOS Safari and Home Screen, iPadOS, Android, real Wi-Fi loss and changes, physical input alongside Remote Input, KDE Wayland and Steam Game Mode.
- [ ] Verify real installation, repair and selective removal from a clean Bazzite deployment, including systemd, layered RPM activation and Decky in Game Mode.

Work on `experimental` coordinates Marco G. (`marcog1995`) and Alberto (`AlbiB97`). Alberto's independent listener, tailnet, DNS and Ethernet wake work remains part of the shared implementation. The desktop, Game Mode and streaming work use the same installed backend. The canonical repository is `marcog1995/bazzite-companion-manager`.

## Current scope

- [x] Keep the Manager, Decky and BCM Remote on version 1.0.10 with the shared BCM package and launcher identity.
- [x] Preserve one Remote backend with independent Local HTTP, Local HTTPS and Tailscale HTTPS listeners. Keep provider updates and certificate renewal scoped to owned records and the configured network.
- [x] Keep shared revisions and transaction receipts for controllers, keyboard, profiles and Favorites. Keep Quick Access local. Reuse change notifications and the existing foreground fallback.
- [x] Preserve the PWA manifest identity, pairing and browser preferences across releases. Verify each complete offline bundle before activation and wait for open drafts, saves and stream shutdown.
- [x] Keep the authenticated viewer on its paired origin. Preserve display and audio recovery, pinned Sunshine and Moonlight, input controls and local viewing preferences.
- [x] Keep the physical controller registry independent of the current USB route when identification is reliable. Retain Retry Wake Setup and Remove Device, recheck hardware support on the current route and preserve shared USB wake controls.
- [x] Allow one Game Mode request after an authorized physical controller reconnects within six seconds of resume. A competing event does not block this path. Button-only inference still requires a single unambiguous controller.
- [x] Validate the incoming update and the installed launcher against the required resources for their respective releases. Keep pairing records under backend ownership during update and rollback.

## 1.0.7 Remote Input

- [x] Add an optional Remote Input component that depends on BCM Remote and the existing ydotool/uinput path. Clipboard and File Transfer remain technically independent; Remote Desktop is unaffected.
- [x] Add the per-device `remote-input` pairing scope without changing permissions already stored for paired devices. The invitation UI offers this scope only when the component is installed.
- [x] Add a same-origin WebSocket endpoint with exact Origin and host checks, existing token authorization, permission revalidation, a single active client, bounded frames and event-rate limits.
- [x] Restrict events to bounded relative pointer motion, wheel movement, three mouse buttons and explicit Linux key codes. Launch a transient user worker with fixed ydotool argument lists; close it on disconnect, revocation or backend shutdown. No shell command or Sunshine/Moonlight path is exposed.
- [x] Add the responsive Remote Input page, relative touchpad, tap-click, two-finger scroll, click buttons, sensitivity control and a modifier-aware virtual keyboard. Stop sessions when leaving the page or backgrounding the PWA and defer PWA reload while a session is active. The page now hosts Clipboard in a distinct panel when both permissions are available; File Transfer has its own page and Clipboard authorization remains independent.
- [x] Stage the existing BCM ydotool daemon for the next boot when `rpm-ostree` has staged its package. Keep the shared daemon installed while Clipboard or Remote Input remains; selective removal keeps stock ydotool services and shared RPM dependencies.
- [x] Include the worker, backend and versioned PWA asset in the release and installed backend inventories. Add user guidance and dependency documentation.
- [x] Make Manager payload validation release-aware. Remote Input resources are mandatory for 1.0.7 and later, while a valid installed 1.0.6 launcher remains acceptable during a 1.0.7 maintenance update.
- [x] Rebuild the 1.0.7 PYZ and Experimental ZIP after the updater compatibility correction; retain the existing version number.
- [x] Pass 208 Python unit and integration tests, including WebSocket scope, event validation, one-client enforcement, revocation and disconnect cleanup. Pass 17 JavaScriptCore model checks and the BCM Remote, PWA update and Manager WebKitGTK smoke suites. The Manager UI smoke ran with a 4096 × 2304 Xvfb screen to cover its 4K resize case.
- [x] Build and verify the experimental 1.0.7 PYZ and ZIP, including the Remote Input helper, static PWA module, pairing scope and bundled guide.
- [ ] Exercise real KDE Wayland input, simultaneous physical input, mobile browsers, Wi-Fi loss, Game Mode and systemd service lifecycle on an isolated Bazzite host. No physical input was injected during implementation tests.
- [ ] Retry the 1.0.7 maintenance update on the user's Bazzite installation; this workspace does not modify or install packages on that host.

## 1.0.6 modular installation and interface

- [x] Share component script ownership and BCM dependencies between the installer, updater and selective removal. Connect Display Manager restart to System controls, Decky to the controller runtime, and streaming to BCM Remote.
- [x] Include File Transfer with BCM Remote and separate it from Clipboard and its Linux text tools. Preserve pairing scopes, pending offers, received files and destination settings. Fix missing modules in staged update and cleanup operations.
- [x] Use runtime component evidence for optional Manager pages and Remote navigation. Refresh catalogs on the existing change feed, scope Remote catalog entries and require the provider for direct display and audio operations. Preserve dormant mappings, aliases, Favorites and Quick Access preferences.
- [x] Combine action editing and SSH commands with copy controls for alias paths and full commands. Keep SSH export, validation and the existing action invocation paths. Keep archived configurations readable while components are absent.
- [x] Add one contextual offline guide link per page, improve intrinsic table sizing and confine horizontal overflow to tables and code. Use distinct light theme surfaces and an 860 × 600 logical-pixel native minimum bounded by the work area.
- [x] Offer one Share or Save File action from the Remote preview. Keep sharing, streamed save and a same-button authenticated attachment fallback.
- [ ] Record physical mobile attachment behavior, KDE scaling and complete live Bazzite lifecycle checks when hardware and an isolated installation are available.

### Manager navigation follow-up

- [x] Reset the Manager scroll position when switching sections. Opening Guides from the sidebar starts at the page heading. Direct links to a guide or chapter still reveal the selected content.
- [x] Verified navigation among long Install & Updates, BCM Remote and Guides pages in WebKitGTK. Selecting the current section keeps its scroll position.
- [x] Removed the clipped outline on pointer interaction with native selects and retained an inset keyboard focus indicator. Verified mouse and keyboard input on Theme and Display Profile in WebKitGTK on X11.
- [x] Added an authenticated BCM Remote action to retry restoration of the saved display snapshot after automatic recovery reaches its retry limit. A manual retry resets only the correction budget and retains the snapshot until KDE verifies the layout.
- [x] Confirmed the retry is serialized with display operations, requires the paired device's Streaming permission, and leaves the saved snapshot in place on failure. Added a Remote UI callback and regression coverage for retaining the journal and resetting only the explicit retry budget.
- [x] Passed 202 Python tests, 17 JavaScriptCore tests and both BCM Remote WebKitGTK smoke suites. Rebuilt and verified the version 1.0.6 PYZ and Experimental ZIP, including the Remote recovery action in the packaged app bundle.
- [ ] Verify manual recovery on the actual KDE display stack with the user's saved layout. No physical display recovery was triggered during these tests.

## 1.0.5 Manager settings, manual and live activity

- [x] Rename the local Overview to Dashboard and align the common navigation order with BCM Remote. Keep host administration and remote Quick Access and Favorites in their respective dashboards. Show recent transfers and pairing on the Manager Dashboard.
- [x] Keep profile names within their field and lay out New Profile, capture and deletion at the available width. Use a native minimum of 620 × 480 logical pixels, bounded by the available display area. Keep appearance independent of KDE and remote-client preferences. Let the compositor place windows instead of storing display coordinates.
- [x] Add System Default, Light and Dark with immediate application. Keep Start maximized and Reset Appearance in Manager Settings. Manage only verified BCM Remote, controller-reader and keyboard-listener units. Show installed, running and startup states independently. Preserve startup choices through updates and use capture recovery and the transfer lock for Remote maintenance.
- [x] Compile the 18 public Markdown documents into a searchable internal manual in the PYZ. Use formatted headings, sections, tables, links and selectable commands. Keep existing technical documentation resources for packaged component compatibility and exclude collaboration files from the integrated manual.
- [x] Keep a dedicated File Transfer page in the Manager and both Clipboard and File Transfer in BCM Remote. Preserve Clipboard permissions, aliases, Favorites and keyboard and controller workflows. Share a three-file recent activity view and keep a separate complete pending list. New outgoing offers receive their own expiry. Clear Activity changes display history while Clear Temporary Files cancels waiting outgoing offers.
- [x] Combine BCM Remote settings and scope-checked host tools in Settings. Preserve unsaved alias edits when saving PC preferences. Redirect existing Settings bookmarks that use the legacy tools hash.
- [x] Open a selected manual guide at the top. Keep explicit heading links targeted and coalesce concurrent manual loads.
- [x] Use the existing configuration and kernel watcher for a single authenticated local subscription, with keyed changes and bounded foreground fallback. Refresh only the visible page's relevant operations and protect active inputs, unsaved editors, focus and open controller groups.
- [x] Fix the packaged Manager's change feed. The portable launcher now shares its running extracted Manager with lazy backend imports. Keep watches across creation and replacement of the configuration root, and reread the transfer queue if an event arrives during an existing request.
- [x] Keep file previews within BCM Remote with a visible Back to BCM Remote button and return focus to the incoming list. Keep the existing authenticated download boundary, direct streaming save and small-file sharing where supported. Viewing a preview leaves the file offer pending.
- [ ] Verify save and return from the preview on physical iPhone and iPad Home Screen installations, and test Android with large files. Embedded PDF viewing and download destinations depend on the browser. Physical KDE scaling and stream and service transitions remain part of the hardware acceptance round.

## 1.0.4 Manager, File Transfer and display recovery

- [x] Inventory the existing Manager views and preserve their control identities, conditional visibility and backend routes. Overview retains application, service and status controls. Install & updates retains component and method selection, preview, update and the three removal modes. BCM Remote retains independent listeners, certificate setup, advanced TLS, pairing, revocation, streaming and Ethernet Wake. Displays retains profile management, preview, output geometry and audio controls. Controllers retains mappings, preference, test, reference and all Wake-on-Controller operations. Keyboard, Custom actions, Action aliases, SSH commands and Shortcut reference retain their editors, catalogs and imports or exports. Actions Test retains command, action and Clipboard text tests. Diagnostics & docs retains service checks and guides. The Operation Log remains global.
- [x] Adopt BCM Remote light and dark colors, shared surface and control styles, system typography and matching focus treatment in the existing Manager window. Use stacked cards at narrow widths, two or three columns for independent panels, and full-width editors and logs. Keep the existing navigation and the same Operation Log behavior.
- [x] Start install choices clear and keep Select All, Install All and individual selection. New invitations default to all available permissions. Send the reviewed permission list only on explicit invitation creation. Existing devices retain their scopes and can gain File Transfer explicitly.
- [x] Stream file bodies through the existing authenticated listeners. Keep outgoing copies and transfer state in a private SQLite-backed queue, scoped to the intended device. Publish completed incoming data with a no-replace link in the configured receive directory. Track length and SHA-256 during streaming. Keep received files and source originals outside cleanup. Use browser downloads or a detected save picker and retain sent files for retries within seven days.
- [x] Reuse Remote configuration notifications for incoming file offers, keep File Transfer outside PWA resource caches and defer shell reloads during file selection or active transfers. The native Manager keeps the existing PySide/PyQt and WebKitGTK file choosers and has a KDE dialog fallback for browser app mode.
- [x] Save a session-identified KScreen snapshot with exact mode ID, refresh and scale values. Wait for owned capture to stop, apply a delta and verify several stable observations. Persist a budget per observed topology and reject repeat commands for the same mismatch. Retain the journal for a missing output or unresolved layout. Show a recovery notice in the global Operation Log.
- [ ] Verify physical display signal stability on KDE Wayland across HDMI, DisplayPort, mixed refresh rates, HDR and VRR. The host journal did not establish the reported flicker's hardware cause.
- [ ] Verify the new file flows and browser downloads on physical iOS, iPadOS and Android and with real Tailscale Serve routing. Verify live streaming interference, KDE scaling and suspend, resume and hotplug recovery in an isolated installation.

## 1.0.3 audit changes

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

## Earlier release verification

### 1.0.6 verification

- [x] Passed 200 Python tests and 17 JavaScriptCore tests. Partial installation plans cover Remote and Clipboard independently and verify the actual dependencies of Decky and Display Manager restart. The authenticated transfer fixtures exercised Local HTTP, HTTPS and a simulated Tailscale proxy with Clipboard absent, alongside recipient isolation and revocation tests.
- [x] Verified Manager navigation after component removal and reinstallation in WebKitGTK, including all contextual guide links, guide-table sizing in three theme modes, alias and full SSH command display, and live File Transfer from a fresh-profile package. Tested layouts at 620 through 3840 CSS pixels and simulated scaling with browser zoom.
- [x] Launched the packaged native GTK window under X11 and checked its 860 × 600 minimum-size hint. Verified saving an alias and copying a full command in the interactive Manager fixture.
- [x] Verified the Remote menu's live Clipboard and File Transfer changes, authenticated attachment fallback, pairing, search and streaming controls in WebKitGTK. Reused a single profile with the 1.0.5 packaged PWA and 1.0.6 update fixtures. Pairing and browser preferences survived without a new invitation.
- [x] Reviewed public links, checked Python, Bash and JSON syntax, and scanned the checkout and package text for private key and common credential patterns. Preserved attribution and pinned third-party assets.
- [x] Verified the Experimental ZIP and the standalone 1.0.6 PYZ, their matching embedded executable, and the 18 built-in guides from an isolated, source-free directory. Removed the superseded Experimental 1.0.5 archives after verification.
- [ ] Physical iOS, iPadOS and Android share sheets and downloads, real native KDE scaling, live Bazzite component installation and removal, Game Mode hardware, production DNS, and the real Tailnet remain outside the isolated fixture results.

### 1.0.5 verification

- [x] Passed 198 Python tests and 17 JavaScriptCore tests. New coverage includes paused service transitions, persistent appearance, versioned manual generation, per-offer expiry, activity reset and prevention of treating previews as deliveries.
- [x] Passed all three WebKitGTK suites. The Manager verified guide selection and reopening at the top, File Transfer recipient focus, five pending files with a three-entry history, themes, and every view at 620 through 3840 CSS pixels including 620 × 480 and portrait windows. Native scaling was simulated with WebKit zoom. A standalone PYZ in a fresh profile received actual file transfer notifications from separate code writing the same spool. Both the open File Transfer page and Dashboard showed completed entries within the event test window without navigation or reload to reveal each new entry.
- [x] Verified the Remote Clipboard and File Transfer flows, the unified Settings page and its scoped controls, legacy navigation, draft preservation and preview return. Tested both a consecutive-version PWA fixture and the previous 1.0.5 packaged bundle with its unchanged origin, pairing and browser profile.
- [x] Checked Python, shell and JSON syntax and public documentation link targets.
- [x] Built and verified the 1.0.5 experimental PYZ and ZIP. Launched the standalone PYZ in an isolated source-free directory and fetched its 18-guide manual over loopback. Matched the embedded PYZ to the standalone file and verified the Stable artifact hashes after replacing the obsolete experimental 1.0.4 files.
- [ ] Physical iPhone, iPad and Android checks and isolated live systemd and KDE scaling acceptance remain open.


### 1.0.4 verification

- [x] Passed 193 Python tests. The added coverage exercises device scope and revocation, transfers over loopback HTTP and TLS fixtures and a simulated Tailscale proxy, multi-file naming, interrupted and concurrent transfers, zero-byte and Unicode files, private spool restart and expiry, no-replace publication and SHA-256 integrity. Display tests cover exact properties, partial application, repeat suppression across process replacement and bounded stability verification. The existing suite retains the simulated stream cycles and the install, rollback, cleanup and shared service checks.
- [x] Passed 17 JavaScriptCore tests and the Manager, Remote and PWA update WebKitGTK suites. The Manager ran at CSS widths from 620 to 3840 pixels, including a portrait window and zoom at 125%, 150% and 200%. The Remote suite exercised the File Transfer selection and decline UI with fixtures. The 1.0.3 packaged PWA upgraded in the same profile to 1.0.4, keeping its pairing and honoring a draft and an active stream replacement.
- [x] Compared the original 253 static Manager IDs, 103 data attributes and 64 API paths against the redesigned UI. Captured before-and-after views of Overview, Install & updates, and BCM Remote in an isolated graphical browser.
- [x] Checked Python, JSON, shell syntax and local documentation link targets.
- [x] Built and verified the versioned 1.0.4 PYZ and external Experimental ZIP. Checked both archive CRCs, the embedded versus standalone PYZ, its help command, manifest identity and compatibility validation of the 1.0.3 package. Removed the previous Experimental PYZ and ZIP after both new artifacts passed verification. The local Stable checkout and its package hashes matched their starting state.
- [ ] Physical iPhone, iPad and Android downloads, live tailnet transfers, physical HDR and VRR display signal stability, and end-to-end testing against a real KDE Desktop Mode or Game Mode session remain open. The 8 MiB data fixture checks bounded transfer code and integrity. Maximum-size files and simultaneous real streaming require hardware and network verification.


### Prior 1.0.3 evidence

- [x] Passed 176 Python tests, including the 20 simulated stream cycles across the three listener types and fixtures for controller wake, setup, rollback, cleanup and release identity.
- [x] Passed 17 JavaScriptCore tests and the Manager, Remote and PWA update smoke suites in isolated X11/WebKitGTK sessions. The update suite also migrated the packaged 1.0.2 assets. The two-window fixture exercised a draft, a held stream replacement and the final Stop.
- [x] Checked Python, shell and JSON syntax, unused Python imports, documentation links and the local package build. Screen recovery, service state and DNS provider tests used fixtures in this milestone.
- [x] Launched the 1.0.3 PYZ help entry point in a temporary profile and verified the updater preflight with the 1.0.2 executable. Verified both archive CRCs, matching bundled PYZ bytes and the exclusion of collaboration files. The build replaced the root 1.0.2 PYZ and removed the 1.0.0, 1.0.1 and 1.0.2 experimental ZIPs.
