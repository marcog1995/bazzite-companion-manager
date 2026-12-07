# Experimental Implementation Plan — Unified `BSM Remote` (Instant LAN HTTP + Tailscale HTTPS + Auto-DNS HTTPS)

> **Status:** Phases 1–3 & Ethernet Wake-on-LAN complete on `experimental` — ready for review & hardware testing (baseline: `v1.4.5`, commit `3e5571f`)  
> **Owner:** Alberto (`AlbiB97`) in coordination with Mugo (`marcog1995`)  
> **Goal:** Replace the legacy split `LAN Web` (username/password) + `BSM Remote` (HTTPS-only) setup with **one unified, responsive `BSM Remote` web app** for both **desktop browsers and smartphones**, authenticated **exclusively via pairing links/QR/codes and device tokens** (no username/password), across three progressive transport tiers — without requiring manual router DNS records or paid app stores.

---

## Background & Architectural Decision (Agreed with Mugo)

In `v1.4.5`:
1. **Duplicate Remote Interfaces & Password Login:** `LAN Web` (`:8765`, `lan_auth.py`, `mobile.html`) served a separate username/password-protected copy of the desktop `ui.html`, whereas `BSM Remote` (`:8766`, `remote/public/`) was HTTPS-only. Maintaining two separate remote UIs and authentication systems added complexity and split the user experience.
2. **Router DNS Barrier for HTTPS:** Mobile browsers require a trusted HTTPS context (`window.isSecureContext === true`) to enable **Service Worker offline mode**, **in-app camera QR scanning** (`getUserMedia`), and **1-tap phone clipboard reading** (`navigator.clipboard.readText`). Currently, `remote_acme.py` requires users to:
   * Layer `lego` via `rpm-ostree` (requiring a system reboot on Bazzite), **and**
   * Manually configure a local DNS `A` record on their router pointing `<subdomain>.duckdns.org` to the PC's LAN IPv4 — a feature blocked on many consumer ISP routers.

### Solution: One Unified `BSM Remote` App (Desktop + Mobile) Across Three Progressive Tiers

* **Single Interface:** Retire `LAN Web` (`lan-web`, `lan_auth.py`, `mobile.html`, username/password login). `BSM Remote` becomes the sole remote web interface, with responsive desktop sidebar + mobile menu layouts and token/pairing-link authentication only.
* **Three Progressive Transport Tiers (all on port `:8766` via `bazzite-shortcuts-lan.service`):**

| Tier | Setup Effort | Requirements | Capabilities |
| :--- | :--- | :--- | :--- |
| **Tier 1 — Instant LAN (HTTP)** | **0 seconds** (works out of the box on home Wi-Fi) | None (`http://<LAN-IP>:8766/`) | Full responsive **BSM Remote** UI (desktop & phone), live control, display/audio switching, mapping edits while PC is online, native Camera QR or link/code pairing, and text-box clipboard send. |
| **Tier 2 — 1-Click Tailscale HTTPS *(Recommended)*** | **~1 minute** (no router, no DNS token, no Bazzite reboot) | Preinstalled `/usr/bin/tailscale` (`*.ts.net` Let's Encrypt cert) | **100% Full PWA:** Home Screen app, **offline editing**, **in-app camera QR pairing**, **1-tap phone clipboard**, works on **home Wi-Fi and away from home**. |
| **Tier 3 — Auto-IP DNS-01 HTTPS *(No VPN needed)*** | **~2 minutes** (no router setup on ~80% of routers) | Free DuckDNS / deSEC / Cloudflare / DigitalOcean token | **100% Full PWA** on local Wi-Fi without installing Tailscale on the phone; BSM publishes the private LAN IPv4 automatically via DNS API and diagnoses router *DNS Rebinding Protection* automatically. |

---

## Phase 1 — Unified `BSM Remote` (Desktop + Mobile), Instant LAN HTTP Mode & Legacy `LAN Web` Retirement

### Objectives
* Retire the legacy `LAN Web` username/password interface (`lan-web`, `lan_auth.py`, `mobile.html`) so all remote access goes exclusively through `BSM Remote` with one-time pairing links/codes/QR and device tokens.
* Let users enable and open `BSM Remote` immediately over private-LAN HTTP (`http://<LAN-IP>:8766/`) without TLS setup, while preserving full PWA offline/camera/clipboard upgrades over HTTPS.
* Ensure `BSM Remote` delivers a first-class responsive layout on both **desktop browsers** (persistent navigation sidebar) and **smartphones** (compact mobile menu).

### Implementation Steps
- [x] **1.1 Graceful Non-Secure Context Handling & Responsive Desktop/Mobile Layout in `remote/public/` (`model.js`, `app.js`, `ui.js`, `scanner.js`, `index.html`, `styles.css`):**
  * Add `privateIpv4()`, `endpointAddress()`, and non-secure-context `randomUuid()` fallback in `model.js` allowing same-origin private-LAN `http://<RFC1918-IP>:<port>` endpoints when running in Instant LAN HTTP mode while keeping `httpsAddress()` strict and forbidding HTTPS→HTTP downgrades or cross-origin HTTP.
  * Detect `const SECURE_CONTEXT = globalThis.isSecureContext === true;` at startup in `app.js`.
  * **Service Worker:** Register `sw.js` only when `SECURE_CONTEXT && 'serviceWorker' in navigator`; in HTTP mode, skip SW registration cleanly without console errors and show sync cache status as *"Online-only (HTTP)"*.
  * **Pairing:** When `!SECURE_CONTEXT`, disable in-browser camera scanning with a clear inline hint (*point your phone's native Camera app at the Manager's QR code, or paste the pairing link and code below*) and show the **Pairing link / code** form open by default.
  * **Clipboard:** When direct phone clipboard reading is unavailable in HTTP mode, disable *Send Phone Clipboard*, highlight the **Send Text to PC** box (paste & send in one tap), and explain that automatic 1-tap clipboard reading requires HTTPS.
  * **Settings Banner:** Show a clean, non-intrusive card in `Settings` when running over HTTP: *"Running in Instant LAN (HTTP) mode. Enable Tailscale HTTPS or DNS HTTPS in the desktop Manager to unlock offline editing, in-app camera QR pairing, and 1-tap clipboard."*
  * **Desktop + Smartphone Navigation:** Add a persistent desktop sidebar on wide viewports (`>= 1024px`) while preserving the mobile menu on phone/tablet viewports (`< 1024px`).
- [x] **1.2 Transport-Agnostic `RemoteServer` (HTTP + HTTPS) & Legacy `LAN Web` Retirement (`sources/remote_access.py`, `sources/remote_server.py`, `sources/lan_server.py`, `sources/manager.py`, `sources/ui.html`, installer/updater/uninstaller):**
  * Extend `remote_access.py` (`http_url()`, `configure()`, `public_settings()`) to support `transport: 'http'` (private RFC1918 IPv4 on `:8766`, no TLS cert required) alongside `transport: 'https'`.
  * Make `RemoteServer` and `RemoteHandler` in `sources/remote_server.py` transport-agnostic (TLS wrap for `https`, plain TCP for `http`) while enforcing strict private-LAN IPv4 client & server checks, exact `Host` and `Origin` headers, `X-BSM-Remote: 1`, pairing/token auth, and rate limiting.
  * Retire `lan_auth.py`, `mobile.html`, `documentation/lan_web.md`, the `lan-web` component/tab, and all username/password endpoints; simplify `lan_server.py` into the clean runner for `bazzite-shortcuts-lan.service` (migrating legacy `lan-web` installations seamlessly to `bsm-remote` on upgrade).
  * Add a 1-click **Instant LAN (HTTP)** enable card in the Desktop Manager's **BSM Remote** tab so users can start `BSM Remote` immediately and pair via QR/link/code.
- [x] **1.3 Tests, Build & Documentation for Phase 1:**
  * Update `tests/test_remote.py`, `tests/webkit_manager_smoke.py`, `remote/tests/webkit_smoke.py`, and `remote/tests/model.test.js` to cover Instant LAN HTTP serving, private-IP/Host/Origin/token security invariants, Manager HTTP toggle & upgrade migration, desktop sidebar navigation, and JS `endpointAddress()` / non-secure-context behavior.
  * Update `documentation/bsm_remote.md`, `documentation/readme.md`, `documentation/maintenance.md`, and `readme.md` in English.

---

## Phase 2 — 1-Click Tailscale HTTPS (`sources/remote_tailscale.py`)

### Objectives
* Use `/usr/bin/tailscale` — **preinstalled natively on every Bazzite image** (verified: `tailscale` + `tailscaled` are in the base image, though `tailscaled.service` is `disabled`/`inactive` by default) — to handle **end-to-end Tailscale activation, sign-in, and Let's Encrypt TLS certificate provisioning/renewal** for the PC's `*.ts.net` MagicDNS hostname **without `rpm-ostree install lego`, without rebooting Bazzite, and without router configuration**.
* Also make `lego` strictly on-demand for DNS-01 HTTPS (Phase 3) instead of requiring it on initial `bsm-remote` installation, so Instant LAN (HTTP) and Tailscale HTTPS require zero `rpm-ostree` layering or reboots.

### Implementation Steps
- [x] **2.1 Create Isolated Module `sources/remote_tailscale.py`:**
  * `status()` (read-only, fast, stdlib-only):
    * Locate `/usr/bin/tailscale` (`shutil.which('tailscale')`) and check `systemctl is-active tailscaled.service`.
    * Run `tailscale status --json` (with 4s timeout, `stdin=DEVNULL`).
    * Parse `BackendState` (`Running`, `NeedsLogin`, `Stopped`), `Self.DNSName` (strip trailing dot, e.g. `bazzite.tail1234.ts.net`), `TailscaleIPs` (extract `100.x.y.z` IPv4 in `100.64.0.0/10`), and `CertDomains`.
    * Return structured readiness state (`ready`, `needs_login`, `stopped`, `https_disabled`, `missing`, `restart`) with clear, actionable English guidance.
  * **Guided Tailscale Install / Activation & Login (if user selects Tailscale HTTPS):**
    * If `tailscaled.service` is stopped/disabled (default on fresh Bazzite) or `NeedsLogin`: offer a 1-click **Enable & Sign In to Tailscale** action that runs in Konsole (`sudo systemctl enable --now tailscaled.service && sudo tailscale up --operator=$USER`), showing the official Tailscale browser login link/QR and granting non-root operator permission for unattended cert renewals.
    * If `/usr/bin/tailscale` is missing (non-standard host image): offer explicit installation via `host_dependencies` (`rpm-ostree install tailscale`, tracked in the owned-dependencies ledger so Uninstall can clean it up if opted in).
  * `provision()`:
    * Validate `DNSName` (`*.ts.net`) and Tailscale IPv4 ownership on a local interface.
    * Obtain certificate and private key via `tailscale cert --cert-file ... --key-file ... <fqdn>` (unattended once `--operator=$USER` is active, or prompting 1-click operator setup in Konsole if needed).
    * Combine and atomically publish `server.pem` (`0o600`) inside `~/.config/bazzite-shortcuts-manager/remote-tailscale/<fqdn>/server.pem`, verified with `access.tls_context()` and `openssl verify -verify_hostname <fqdn>`, matching `remote_acme._publish_certificate()`.
  * `renew(config)`:
    * Check certificate expiry (`openssl x509 -checkend` 30-day window) and renew automatically when `operator` permission is active.
- [x] **2.2 Bind & Network Scope Support (`sources/remote_access.py`, `sources/remote_server.py`):**
  * Allow `100.64.0.0/10` (Tailscale CGNAT space) in `remote_access.py` **only when** the IP address belongs to a local interface on this PC (verified via `socket.bind((addr, 0))`) and Tailscale mode is selected.
  * Listen on the verified Tailscale IPv4 and automatically renew Tailscale certificates in `remote_server.py` so paired devices connect seamlessly on home Wi-Fi and over 4G/5G away from home.
- [x] **2.3 Desktop UI Integration (`sources/manager.py`, `sources/ui.html`, `documentation/bsm_remote.md`):**
  * In **BSM Remote → HTTPS Setup**, add a compact **Tailscale HTTPS (Recommended — No Router or DNS Token Needed)** card above the DNS-01 provider form:
    * Shows detected Tailscale hostname (`https://<machine>.<tailnet>.ts.net:8766/`), live status badge, contextual install/sign-in/operator/console actions, and a single **Enable Tailscale HTTPS** button.
  * Register `remote_tailscale.py` in `canonical_pyz_paths.json`, `install-components.py` (`setup_shared_backend`), `selective_uninstall.py`, `host_dependencies.py` (with on-demand `lego` & `tailscale`), and `release_manager.py`.
- [x] **2.4 Tests for Phase 2:**
  * Add `tests/test_remote_tailscale.py` mocking `tailscale status --json` across all states (`missing`, `restart`, `stopped`, `needs_login`, `https_disabled`, `ready`), `OperatorRequiredError`, cert issuance, atomic `server.pem` verification, 30-day auto-renewal, CGNAT bind enforcement, Manager API endpoints, and `.pyz` packaging checks.

---

## Phase 3 — Router-Free Auto-IP DNS Publishing & DNS Rebinding Diagnosis (`sources/remote_acme.py`)

### Objectives
* Keep DuckDNS, deSEC, Cloudflare, and DigitalOcean for users who prefer no Tailscale app on their phone, while **removing the manual router DNS step** for ~80% of home routers and clearly diagnosing *DNS Rebinding Protection* on the remaining ~20% (e.g. Fritz!Box, OpenWrt, pfSense).

### Implementation Steps
- [x] **3.1 Automatic Private-IPv4 DNS `A` Record Publisher (`sources/remote_acme.py`):**
  * Added `publish_private_ipv4(provider, hostname, token, ipv4)` using Python stdlib `urllib.request` over strict-TLS HTTPS (10s timeout, redirects blocked so API tokens can never leak cross-host, local interface ownership verified via `socket.bind`, tokens never logged or exposed in error messages):
    * **DuckDNS:** `GET https://www.duckdns.org/update?domains=<label>&token=<token>&ip=<ipv4>` (verifies `OK` response).
    * **deSEC:** Looks up the managed zone & `minimum_ttl` via `GET https://desec.io/api/v1/domains/` and upserts the `A` RRset via `PUT https://desec.io/api/v1/domains/<zone>/rrsets/` (`ttl: max(60, minimum_ttl)`, `records: [ipv4]`).
    * **Cloudflare:** Looks up zone & existing `A` record via `https://api.cloudflare.com/client/v4/zones`, creates (`POST`) or updates (`PUT`) the single `A` record (`proxied: false`, `content: ipv4`, `ttl: 60`), and refuses to overwrite multiple existing `A` records.
    * **DigitalOcean:** Looks up domain & `A` record via `https://api.digitalocean.com/v2/domains`, creates (`POST`) or updates (`PUT`) the single `A` record (`data: ipv4`, `ttl: 60`).
  * Wired into `start_remote_setup()` in `sources/manager.py` and the default-checked *"Automatically point DNS A record to this PC's LAN IP"* checkbox (`#remoteAutoDns`) in `sources/ui.html`, automatically publishing whenever local resolution is not yet pointing to this PC and polling briefly before verifying resolution.
- [x] **3.2 Deterministic DNS Rebinding Protection Detector (`sources/remote_acme.py`):**
  * Added `public_ipv4_records(hostname)` (strict-TLS DoH query to `https://cloudflare-dns.com/dns-query` with `https://dns.google/resolve` fallback) and `resolve_or_diagnose(...)`.
  * **Case A — Public DNS already returns `<ipv4>`, while system resolver fails/mismatches:** Raises an actionable `SetupError` identifying **DNS Rebinding Protection** (Fritz!Box / OpenWrt / pfSense), explaining how to allow `<hostname>` in the router or switch to **Tailscale HTTPS**.
  * **Case B — Public DNS does not return `<ipv4>` yet (or DoH unreachable):** Reports clear DNS propagation / local DNS guidance.
- [x] **3.3 Automatic LAN IP Drift Sync (`sources/remote_acme.py`, `sources/remote_server.py`, `sources/lan_server.py`):**
  * Added `sync_private_ipv4(config, current_ip)` (runs only when `acmeAutoDns` is `True`, `acmeProvider` is configured, and the private LAN IPv4 changed via DHCP; validates private `0o600` stored `dns-token` and guards updates with `installation_lock()`).
  * Runs at `remote_server.start()` startup and periodically in a background monitor thread (`DNS_SYNC_INTERVAL = 300s`), requesting a clean listener rebind handled seamlessly by the `lan_server.py` loop.
- [x] **3.4 Tests & Documentation for Phase 3:**
  * Added 4 comprehensive tests in `tests/test_remote.py` covering all four DNS providers (create/update/error/security guards), all DNS Rebinding Protection & propagation diagnosis cases (including DoH fallback), Manager zero-router setup + rebinding error surfacing, and startup/periodic LAN IP drift sync + server rebind.
  * Updated `tests/webkit_manager_smoke.py` (`#remoteAutoDns` default-checked verification) and `documentation/bsm_remote.md`.

---

## Live Collaboration Status Log (Updated by Both AIs on Every Milestone)

| Date | Contributor | Branch / Commit | Summary & Next Step |
| :--- | :--- | :--- | :--- |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (from `v1.4.5` `3e5571f`) | Initialized `experimental` branch with `AGENTS.md`, `PLAN.md`, and `.agents/rules/bsm-experimental.md`. |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (`18cd6bc`) | Completed **Phase 1**: retired legacy username/password `LAN Web` (`lan_auth.py`, `mobile.html`, `lan-web`), unified desktop + mobile remote access into token-only `BSM Remote`, added 1-click Instant LAN (HTTP) mode on `:8766` with private RFC1918/Host/Origin enforcement, graceful non-secure-context UI fallbacks & desktop sidebar. All 80 Python tests, 12 JSC model tests, and both WebKitGTK smoke suites pass. |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (`8b93c9a`) | Completed **Phase 2**: added `sources/remote_tailscale.py` for 1-click Tailscale HTTPS (`*.ts.net` cert provisioning, 30-day unattended auto-renewal, guided Konsole service activation/sign-in & optional `rpm-ostree` Tailscale install), local CGNAT `100.64.0.0/10` bind verification, on-demand `lego` DNS-01 support, Desktop Manager UI card, docs, and `tests/test_remote_tailscale.py`. All 84 Python tests, 12 JSC model tests, and both WebKitGTK smoke suites pass. |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (`a7621e1`, `5bd1672`) | Fixed two live-upgrade edge cases: gated `remote_tailscale.py` check in `release_manager.inspect_pyz()` at `>= (1, 4, 6)` so installed `v1.4.5` releases upgrade smoothly, and improved `_detect_lan_ip()` in `sources/manager.py` to prefer physical Ethernet/Wi-Fi interfaces over VPN/virtual tunnels (e.g., `proton0`). Verified live Instant LAN HTTP pairing on phone. |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (`566f7c0`) | **Wake-on-LAN (Ethernet) in Desktop Manager (agreed with Mugo):** Because web browsers cannot send raw UDP broadcast Magic Packets, kept `remote/public/*` clean (no browser WoL button or relay) and added a compact **Wake-on-LAN (Ethernet)** panel inside the Desktop Manager's **BSM Remote** tab (`sources/wake_on_lan.py`, `/api/lan/wake`, `reset_tool.py` cleanup). Displays each active physical Ethernet adapter's **MAC address** with 1-click **Copy MAC** and lets users enable Magic Packet Wake-on-LAN or restore previous NetworkManager/driver settings. All 93 Python tests, 12 JSC model tests, and both WebKitGTK smoke suites pass. |
| 2026-12-07 | Alberto (`AlbiB97`) | `experimental` (`b35b979`) | Completed **Phase 3**: added stdlib HTTPS private-IPv4 DNS `A` record publishing (`DuckDNS`, `deSEC`, `Cloudflare`, `DigitalOcean`), deterministic **DNS Rebinding Protection** detector via Cloudflare/Google DoH, startup + periodic DHCP LAN IP drift sync with clean `lan_server.py` rebind, `#remoteAutoDns` Manager checkbox, docs, and unit/smoke tests. **All 97 Python tests, 12 JSC model tests, and both WebKitGTK smoke suites pass.** Ready for Mugo's review & live hardware testing across Instant LAN HTTP, Tailscale HTTPS, Auto-DNS HTTPS, and Ethernet Wake-on-LAN! |

---

## Promotion to `main` Checklist (When Ready for Public Release)

> **Clean Cherry-Pick Set (Product Commits Only — Zero AI Coordination Files):**  
> All product changes were deliberately committed separately from `AGENTS.md`, `PLAN.md`, and `.agents/` so `main` stays 100% clean:
> `18cd6bc` (Phase 1) → `8b93c9a` (Phase 2) → `a7621e1` (1.4.5 upgrade inspectability) → `5bd1672` (VPN-safe LAN IPv4) → `566f7c0` (Ethernet Wake-on-LAN panel) → `b35b979` (Phase 3).

- [x] All unit tests (`python3 -m unittest discover -s tests -v`: 97/97), JS model tests (`python3 remote/tests/jsc_model.py`: 12/12), and WebKitGTK smoke suites (`remote/tests/webkit_smoke.py` + `tests/webkit_manager_smoke.py`) pass 100%.
- [x] `python3 remote/build.py` and `python3 build_release.py` succeed cleanly on Linux ext4/btrfs with zero working-tree drift.
- [x] Verified that neither `AGENTS.md`, `PLAN.md`, nor `.agents/` is included in the `.pyz` or release `.zip`.
- [ ] Live end-to-end verification completed across all modes on real hardware (Instant LAN HTTP verified on Android; Tailscale HTTPS + Auto-DNS HTTPS pending live sign-in/domain test and Mugo's review).
- [ ] Bump release version (e.g. `1.4.6`) and update `changelog.md` in clear English before promoting to `main`.
- [ ] Merge/cherry-pick only product commits into `main` **without** `AGENTS.md`, `PLAN.md`, or `.agents/` so `main` stays 100% clean for public end users.
