# Experimental Implementation Plan — Zero-Friction BSM Remote & Unified LAN UX

> **Status:** Planned on `experimental` (baseline: `v1.4.5`, commit `3e5571f`)  
> **Owner:** Alberto (`AlbiB97`) in coordination with Mugo (`marcog1995`)  
> **Goal:** Make BSM's mobile experience effortless for **100% of public Bazzite users** (both iOS and Android, across any home ISP router) through three progressive tiers — without requiring manual router DNS records or paid app stores.

---

## Background & Problem Statement

In `v1.4.5`:
1. **Split Mobile Experience:** Port `:8765` (`lan_server.py`) serves a login page (`mobile.html`) followed by the desktop responsive `ui.html`, whereas the purpose-built mobile web app (`BSM Remote` in `remote/public/`, served by `remote_server.py` on `:8766`) is **TLS-only**. Users opening `:8765` do not see the modern `BSM Remote` UI.
2. **Router DNS Barrier for HTTPS:** Mobile browsers require a trusted HTTPS context (`window.isSecureContext === true`) to enable **Service Worker offline mode**, **camera QR scanning** (`getUserMedia`), and **1-tap phone clipboard reading** (`navigator.clipboard.readText`). Currently, `remote_acme.py` requires users to:
   * Layer `lego` via `rpm-ostree` (requiring a system reboot on Bazzite), **and**
   * Manually configure a local DNS `A` record on their router pointing `<subdomain>.duckdns.org` to the PC's LAN IPv4 — a feature blocked on many consumer ISP routers.

### Solution: Three Progressive Tiers for All Users

| Tier | Setup Effort | Requirements | Capabilities |
| :--- | :--- | :--- | :--- |
| **Tier 1 — Instant LAN (HTTP)** | **0 seconds** (works out of the box on home Wi-Fi) | None (`http://<LAN-IP>:8765`) | Full modern **BSM Remote** UI for live control, display/audio switching, mapping edits while PC is online, and text-box clipboard send. |
| **Tier 2 — 1-Click Tailscale HTTPS *(Recommended)*** | **~1 minute** (no router, no DNS token, no Bazzite reboot) | Preinstalled `/usr/bin/tailscale` (`*.ts.net` Let's Encrypt cert) | **100% Full PWA:** Home Screen app, **offline editing**, **camera QR pairing**, **1-tap phone clipboard**, works on **home Wi-Fi and away from home**. |
| **Tier 3 — Auto-IP DNS-01 HTTPS *(No VPN needed)*** | **~2 minutes** (no router setup on ~80% of routers) | Free DuckDNS / deSEC / Cloudflare / DigitalOcean token | **100% Full PWA** on local Wi-Fi without installing Tailscale on the phone; BSM publishes the private LAN IPv4 automatically via DNS API and diagnoses router *DNS Rebinding Protection* automatically. |

---

## Phase 1 — Instant LAN HTTP Mode & Unified `BSM Remote` Mobile UI

### Objectives
* Let users open `BSM Remote` immediately over local HTTP on trusted private LANs without TLS setup, while preserving full PWA offline/camera/clipboard upgrades when opened over HTTPS.
* Begin unifying `LAN Web` (`:8765`) and `BSM Remote` so mobile users always get the modern `BSM Remote` interface.

### Implementation Steps
- [ ] **1.1 Graceful Non-Secure Context Handling in `remote/public/` (`app.js`, `ui.js`, `scanner.js`):**
  * Detect `const SECURE_CONTEXT = window.isSecureContext === true;` at startup.
  * **Service Worker:** Register `sw.js` only when `SECURE_CONTEXT && 'serviceWorker' in navigator`; in HTTP mode, skip SW registration cleanly without console errors and mark offline sync cache as *"Online-only (HTTP)"*.
  * **Pairing:** When `!SECURE_CONTEXT` (or `navigator.mediaDevices?.getUserMedia` is unavailable), hide/disable the *Scan QR with Camera* button with a clear inline hint and default directly to **Pairing Link / Code** (or automatic same-origin LAN session bootstrap when opened from an authenticated LAN session).
  * **Clipboard:** When `navigator.clipboard?.readText` is unavailable in HTTP mode, highlight the **Send Text to PC** box (paste & send in one tap) and explain that 1-tap automatic clipboard reading requires HTTPS.
  * **Settings Banner:** Show a clean, non-intrusive card in `Settings` when running over HTTP: *"Running in Instant LAN (HTTP) mode. Enable Tailscale HTTPS or DNS HTTPS on your PC to unlock offline editing, camera QR pairing, and 1-tap clipboard."*
- [ ] **1.2 Serve `BSM Remote` & `/remote/v1/*` Cleanly on Private LAN HTTP (`sources/lan_server.py`, `sources/remote_server.py`, `sources/remote_access.py`):**
  * Extract the HTTP request/route handling of `RemoteHandler` in `sources/remote_server.py` so it is transport-agnostic (usable over both TLS `RemoteServer` on `:8766` and private-LAN HTTP on `:8765/remote/` — or directly at `:8765/` for mobile clients with a switch link to the full desktop Manager view if desired).
  * Maintain strict security invariants:
    * Require private LAN client & server IPv4 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), strict `Host` and `Origin` header validation, pairing/token authentication (or authenticated LAN session exchange), and rate limiting.
    * Update `canonical_pyz_paths.json` / `build_release.py` only if any new file is added, and ensure `BSM-Remote` assets are staged whenever `lan-web` or `bsm-remote` is installed.
- [ ] **1.3 Tests for Phase 1:**
  * Add unit tests in `tests/test_remote.py` and `remote/tests/model.test.js` verifying HTTP vs HTTPS capability flags, Origin/Host checks on HTTP, and clean fallback when `isSecureContext` is `false`.

---

## Phase 2 — 1-Click Tailscale HTTPS (`sources/remote_tailscale.py`)

### Objectives
* Use `/usr/bin/tailscale` — **preinstalled on every Bazzite image** — to provision and renew real Let's Encrypt TLS certificates for the PC's `*.ts.net` MagicDNS hostname **without `rpm-ostree install lego`, without rebooting Bazzite, and without router configuration**.

### Implementation Steps
- [ ] **2.1 Create Isolated Module `sources/remote_tailscale.py`:**
  * `status()` (read-only, fast, stdlib-only):
    * Locate `/usr/bin/tailscale` (`shutil.which('tailscale')`).
    * Run `tailscale status --json` (with 4s timeout, `stdin=DEVNULL`).
    * Parse `BackendState` (`Running`, `NeedsLogin`, `Stopped`), `Self.DNSName` (strip trailing dot, e.g. `bazzite.tail1234.ts.net`), `TailscaleIPs` (extract `100.x.y.z` IPv4 in `100.64.0.0/10`), and `CertDomains`.
    * Return structured readiness state (`ready`, `needs_login`, `stopped`, `https_disabled`, `missing`) with clear, actionable English guidance.
  * `provision()`:
    * Validate `DNSName` (`*.ts.net`) and Tailscale IPv4 ownership on a local interface.
    * Obtain certificate and private key via `tailscale cert --cert-file ... --key-file ... <fqdn>` (using Konsole/polkit/sudo elevation only if `tailscaled` requires operator permission, or configuring `tailscale set --operator=$USER` once during interactive setup so background renewals run completely unattended without root!).
    * Combine and atomically publish `server.pem` (`0o600`) inside `~/.config/bazzite-shortcuts-manager/remote-tailscale/<fqdn>/server.pem`, verified with `access.tls_context()` and `openssl verify -verify_hostname <fqdn>`, matching `remote_acme._publish_certificate()`.
  * `renew(config)`:
    * Check certificate expiry (`openssl x509 -checkend` 30-day window) and renew automatically when `operator` permission is active.
- [ ] **2.2 Bind & Network Scope Support (`sources/remote_access.py`, `sources/remote_server.py`):**
  * Allow `100.64.0.0/10` (Tailscale CGNAT space) in `remote_access.py` **only when** the IP address belongs to a local interface on this PC (verified via `socket.bind((addr, 0))`) and Tailscale mode is selected.
  * Support listening on the Tailscale IPv4 (and optionally the local LAN IPv4 if split-horizon / dual-bind is active) so paired phones connect seamlessly both on home Wi-Fi and over 4G/5G away from home.
- [ ] **2.3 Desktop UI Integration (`sources/manager.py`, `sources/ui.html`, `documentation/bsm_remote.md`):**
  * In **BSM Remote → HTTPS Setup**, add a compact **Tailscale HTTPS (Recommended — No Router or DNS Token Needed)** card above the DNS-01 provider form:
    * Shows detected Tailscale hostname (`https://<machine>.<tailnet>.ts.net:8766`), current status, and a single **Enable Tailscale HTTPS** button.
  * Register `remote_tailscale.py` in `canonical_pyz_paths.json`, `install-components.py` (`setup_shared_backend`), and `release_manager.py`.
- [ ] **2.4 Tests for Phase 2:**
  * Add `tests/test_remote_tailscale.py` mocking `tailscale status --json` across all states (`Running` with `CertDomains`, `Stopped`, `NeedsLogin`, `CertDomains` empty, cert issuance, atomic `server.pem` verification, and 30-day auto-renewal).

---

## Phase 3 — Router-Free Auto-IP DNS Publishing & DNS Rebinding Diagnosis (`sources/remote_acme.py`)

### Objectives
* Keep DuckDNS, deSEC, Cloudflare, and DigitalOcean for users who prefer no Tailscale app on their phone, while **removing the manual router DNS step** for ~80% of home routers and clearly diagnosing *DNS Rebinding Protection* on the remaining ~20% (e.g. Fritz!Box, OpenWrt, pfSense).

### Implementation Steps
- [ ] **3.1 Automatic Private-IPv4 DNS `A` Record Publisher (`sources/remote_acme.py`):**
  * Add `publish_private_ipv4(provider, hostname, token, ipv4)` using Python stdlib `urllib.request` over HTTPS (strict TLS verification, 10s timeout, never logging tokens):
    * **DuckDNS:** `GET https://www.duckdns.org/update?domains=<label>&token=<token>&ip=<ipv4>` (verify `OK` response).
    * **deSEC:** `PUT/PATCH https://desec.io/api/v1/domains/<zone>/rrsets/` setting `A` record (`ttl: 60`, `records: [ipv4]`).
    * **Cloudflare:** Lookup zone & existing `A` record via `https://api.cloudflare.com/client/v4/zones`, create/update `A` record (`proxied: false`, `content: ipv4`, `ttl: 60`).
    * **DigitalOcean:** Lookup domain & `A` record via `https://api.digitalocean.com/v2/domains`, create/update `A` record (`data: ipv4`, `ttl: 60`).
  * Call `publish_private_ipv4()` automatically during **Set up HTTPS** (unless the user unchecks *"Automatically point DNS A record to this PC's LAN IP"*) and wait briefly (polling up to ~10s) before verifying resolution.
- [ ] **3.2 Deterministic DNS Rebinding Protection Detector (`sources/remote_acme.py`):**
  * If system resolver `local_address(hostname)` fails after publishing `ipv4`:
    * Query a public DNS resolver directly (e.g. Cloudflare `https://cloudflare-dns.com/dns-query?name=<hostname>&type=A` with `Accept: application/dns-json`, or direct UDP `:53` to `1.1.1.1` / `8.8.8.8`).
    * **Case A — Public DNS already returns `<ipv4>`, but local resolver returns empty/NXDOMAIN/refused:**
      * Raise a specific, friendly `SetupError`:
        *"Your DNS record (`<hostname>` → `<ipv4>`) was configured automatically, but your router is blocking private LAN addresses in public DNS responses (DNS Rebinding Protection, common on Fritz!Box / OpenWrt / pfSense). Add `<hostname>` to your router's DNS Rebinding exceptions (or add a local DNS entry on your router), or use Tailscale HTTPS instead."*
    * **Case B — Public DNS does not return `<ipv4>` yet:**
      * Retry briefly for propagation, then report clear DNS propagation / token scope guidance.
- [ ] **3.3 Automatic LAN IP Drift Sync:**
  * During `remote_acme` startup/periodic check in `lan_server.py`, if the PC's private LAN IPv4 changed via DHCP and an `acmeProvider` token is stored, automatically update the provider's `A` record and rebind cleanly.
- [ ] **3.4 Tests for Phase 3:**
  * Extend `tests/test_remote.py` with mocked provider API responses (DuckDNS, deSEC, Cloudflare, DigitalOcean) and verify both happy-path zero-router setup and exact *DNS Rebinding Protection* detection.

---

## Live Collaboration Status Log (Updated by Both AIs on Every Milestone)

| Date | Contributor | Branch / Commit | Summary & Next Step |
| :--- | :--- | :--- | :--- |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (from `v1.4.5` `3e5571f`) | Initialized `experimental` branch with `AGENTS.md`, `PLAN.md`, and `.agents/rules/bsm-experimental.md`. Ready to push `experimental` to `origin` and start **Phase 1 (Instant LAN HTTP Mode & Unified BSM Remote UI)**. |

---

## Promotion to `main` Checklist (When Ready for Public Release)

- [ ] All unit tests (`python3 -m unittest discover -s tests -v`) and JS model tests (`remote/tests/`) pass 100%.
- [ ] `python3 remote/build.py` and `python3 build_release.py` succeed cleanly on Linux ext4/btrfs with zero working-tree drift.
- [ ] Verify that neither `AGENTS.md`, `PLAN.md`, nor `.agents/` is included in the `.pyz`, release `.zip`, or the PR/cherry-pick targeting `main`.
- [ ] Live end-to-end test completed on real hardware (KDE Desktop + Phone browser on Android/iOS).
- [ ] Documentation (`documentation/bsm_remote.md`, `documentation/lan_web.md`, `changelog.md`) updated in clear English.
- [ ] Merge/cherry-pick only product commits into `main` **without** `AGENTS.md`, `PLAN.md`, or `.agents/` so `main` stays 100% clean for public end users.
