# AI Collaboration & Branch Guidelines (Experimental)

> **Living document rule.** Read this file and `PLAN.md` before editing. Every significant change that affects these documents must update both in the same milestone. Update the plan's checkboxes, status log, technical decisions, test results and next steps.
>
> **Release rule.** Keep `AGENTS.md`, `PLAN.md` and `.agents/` on collaboration branches and out of packages and the public stable branch.

## 1. Repository & Branch Policy

- Canonical repository: `https://github.com/marcog1995/bazzite-shortcuts-manager`.
- `experimental` coordinates Alberto (`AlbiB97`) and Mugo (`marcog1995`). `experimental-integration` is the local integration branch for review and manual acceptance. Confirm the remote URL and target ref before fetching or publishing. The repository may have other remotes.
- Review status, preserve uncommitted changes and use a separate worktree for an integration. Keep commits scoped to product work or coordination. Publish or update shared branches only when the user requests it.
- Public releases use the repository's verified stable workflow. Keep local ZIP archives and package backups outside Git. Build on a native case-sensitive filesystem so mixed-case assets and integrity checks work.

## 2. Active Work Partition & Architecture

| Area | Shared implementation |
| --- | --- |
| Manager, Decky and inputs (Mugo) | `sources/manager.py` and `sources/ui.html` are the native entry points. Controller, SSH, hotkeys and actions use the matching `sources/bazzite-complete/` toolkit modules. The Decky plugin lives in `sources/decky/` and uses the installed Manager backend. |
| Web app and pairing (shared) | `remote/public/` is the responsive browser/PWA frontend. `remote_server.py` owns the HTTP API, static files and same-origin viewer routes. `remote_access.py` owns listener settings, QR pairing, device scopes and revocation. `remote_sync.py` owns shared revisions and synchronization. |
| Networking, DNS and Wake-on-LAN (AlbiB97) | Keep connection checks in `remote_access.py`, tailnet activation and Serve ownership in `remote_tailscale.py`, provider record updates in `remote_dns.py`, and DNS-01 setup and renewal in `remote_acme.py`. `wake_on_lan.py` manages wired Ethernet wake through NetworkManager. `wake_on_controller.py` manages a separate controller wake path. |
| Streaming and display recovery (Mugo) | `remote_desktop.py` owns the pinned Sunshine/Moonlight bridge, capture, WebRTC signaling/media policy and scoped viewing lease. `remote_layout.py` and `display_discovery.py` share KDE display handling and a durable journal. The viewer, native keyboard and audio modules live in `remote/public/`. |
| Packaging and installation (shared) | `canonical_pyz_paths.json`, `build_release.py` and `release_manager.py` define packaged assets and integrity rules. `install_selected.py` and the toolkit installer own installation and rollback. `update_install.py`, `selective_uninstall.py`, `reset_tool.py` and `host_dependencies.py` own coordinated updates and cleanup. |

Prefer self-contained modules with small hooks in the Manager. Reuse the existing actions, services, profiles, display backend, installer and sync model. Update Decky, PWA and package validation with changes to shared resources. Track user-configured external dependencies separately from those installed by the Manager. Test the updater with the modules staged by the Manager. Keep rollback data in its private temporary transaction directory.

## 3. Mandatory Technical & Security Invariants

1. **English and Linux runtime.** Keep code, comments, UI, errors, docs and Git commit messages in English. Use Python's standard library and existing Bazzite tools. Build assets locally and preserve license notices and pinned verified third-party archives.
2. **Independent BSM Remote listeners.** The configuration stores HTTP, HTTPS and Tailscale under `connections` in `remote-settings.json`. One user service runs the shared application, configuration watcher, security limits and viewing lease. Reconcile only the listener that changed. Local HTTP binds to the trusted LAN, Local HTTPS serves its configured certificate and Tailscale Serve proxies to loopback. Keep the legacy native TLS read path restricted to preserving a pending migration. Authorize requests against their listener's current configuration. Check the installed backend release before writing the independent connection map from a portable Manager. Keep configuration health checks separate from desired enablement.
3. **Pairing and data.** Use random one-time QR/link invitations and hashed per-device tokens. Bind invitations to their endpoint. Preserve HTTP/HTTPS scope separation, revocation and per-device streaming permission. Bind the viewer cookie and lease to the originating connection and peer. Store credentials and journals atomically with private permissions. Exclude credentials, photos, typed text, clipboard content and pairing links from logs, backups and debugging traces. Use structured subprocess argument lists.
4. **Tailscale and DNS.** Verify tailnet status and local bind ownership. Use the official foreground Serve consent flow for missing HTTPS capability and keep consent URLs out of job logs. Treat listen failures as recoverable while the selected address is unavailable. Leave unrelated Serve configurations and tailnet settings under their respective owners. Reconfigure Tailscale explicitly confirms whole-device logout, removes the matching BSM route, leaves both local listeners intact and starts official sign-in again. Keep the Tailnet WebRTC candidates scoped to the authorized peer and the PC's Tailnet address. Verify the served application over trusted TLS before retiring any known BSM legacy certificate copy. Avoid Funnel, router changes, UPnP and public listeners. DNS providers receive an explicitly selected local IPv4 and a least-privilege token. Diagnose resolver mismatches with no credential forwarding.
5. **Streaming lifecycle.** Keep streaming on the authenticated same-origin viewer. WebRTC UDP still requires a direct trusted route. Retain the single physical viewing lease, token revalidation and network-specific client checks. Keep reused Sunshine settings and other user-installed applications intact.
6. **Display and audio recovery.** Write and verify the original layout journal before changing a display. Wait for capture shutdown, serialize concurrent changes, reread the physical state, and keep the journal until recovery is verified. Preserve intentional local edits. Current Configuration and unsupported display sessions leave the physical layout alone. Restore audio routing only when BSM still owns that change.
7. **Ethernet and uninstall.** Configure Ethernet wake from the Manager and show only authorized read-only physical adapter observations in the web app. Never send Magic Packets or ask for elevated access from the web API. Distinguish the saved NetworkManager profile, a previous authorized driver readback and a live driver read. Reuse configuration notifications for the Remote Settings panel. Ordinary uninstall keeps saved user data and certificates. Complete Cleanup uses the existing dependency and service ledger, exact unit identity and saved DNS changes. Preserve unknown external resources and keep the recovery records needed to retry.
8. **Native and web UI.** Keep one dismissible operation log above the native page views, preserve dismissal for the current job, filter sensitive output, and show verified listener state in Overview and BSM Remote. Clear the pairing preview on close and render only the current explicitly requested invitation. Offer QR camera and image handling only in secure HTTPS contexts. Use the existing Remote PC preference record for Quick Access and keep action Favorites independent. Search the current scoped aliased catalog from the main bar with the normal action execution path and Clipboard permission. Keep the PC picker in Settings and keep Clear local to the Clipboard text field.
9. **Viewer geometry.** Keep the media element contained in the stream frame and apply Move View as a local transform. Use the actual transformed element rectangle for input mapping. Keep panning gestures outside the remote input iframe and move Statistics with the visible viewport. Leave Sunshine quality and physical display settings independent of keyboard visibility and panning.
10. **ACME and controller discovery.** Use Lego's existing certificate and renewal state, enforce reported retry times and use isolated staging accounts or fixtures for development. Publish ownership before relying on DNS cleanup and compare the current provider record with the recorded result before restoring it. Decky uses one-shot HID and evdev discovery when opening an editor or reference. Use udev initialization timestamps when present, accept physical Bluetooth UHID, ignore virtual mirrors and preserve Preferred Controller as a separate fallback. Re-run discovery when a mapping page opens and keep any open draft.

11. **Controller wake.** Keep one monitor in the existing gamepad reader. Use verified kernel, USB and BlueZ paths first. Scope ambiguous fallback to a completed suspend and a short resume window with meaningful physical gamepad input. Reject known competing wake evidence, multiple controller candidates, late input and virtual mirrors. Store manual classification by stable paired device or USB identity with the original metadata for disconnected devices. Classification overrides affect matching and never apply hardware wake flags. Report generic and unclassified devices as disabled for Wake on Controller and keep them under a collapsed disclosure. Show the hub name and port path using the inventory's verified hub association. Keep the per-device Game Mode switch and display name independent. Use one decision per resume and log evidence without storing input events.

## 4. Verification Checklist

Run these checks on the integration branch before packaging or proposing a public release:

```bash
python3 remote/build.py
python3 remote/tests/jsc_model.py
python3 -m unittest discover -s tests -v
python3 remote/tests/webkit_smoke.py
python3 tests/webkit_manager_smoke.py
python3 build_release.py
```

With a headless graphical environment, run each WebKitGTK suite using `env -u WAYLAND_DISPLAY GDK_BACKEND=x11 xvfb-run -a`. Rebuild the PWA after changes to its sources or bundled guide. Bump Manager, Decky and PWA together using `python3 build_release.py --version X.Y.Z`. Verify the ZIP and PYZ, ensure collaboration files are excluded, and identify local integration ZIPs by the `-experimental-integration` filename. Local integration artifacts use the installer's existing stable channel metadata and payload format. The filename marks them for experimental review.

Use isolated accounts or test systems for service installation, display changes, external DNS and certificates. A fixture verifies only the behavior it exercises. Record physical devices, browser versions, graphical sessions and network modes tested in `PLAN.md`. Describe omissions and open work in both the plan and the relevant product guide.
