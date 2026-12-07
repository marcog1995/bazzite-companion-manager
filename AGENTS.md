# AI Collaboration & Branch Guidelines (`experimental`)

> **Branch Scope Notice:** `AGENTS.md`, `PLAN.md`, and `.agents/` live **exclusively on the `experimental` branch** to coordinate multi-developer AI-assisted work between **Mugo (`marcog1995`)** and **Alberto (`AlbiB97`)**.
> * **Living Document Rule:** Both contributors' AI assistants **must update `PLAN.md` continuously** (checkboxes, active progress log, decisions, and next steps) whenever changes are committed to `experimental`.
> * **Public Release Rule:** **Never merge, cherry-pick, or copy `AGENTS.md`, `PLAN.md`, or `.agents/` into `main`** (nor into `.pyz` / release `.zip` packages) — `main` must remain 100% clean for public end users.

---

## 1. Repository & Branch Policy

* **Canonical Repository:** `https://github.com/marcog1995/bazzite-shortcuts-manager`
* **`main` Branch (Public Stable):**
  * Contains only production-ready, verified releases (`channel: "stable"` in `sources/release.json`).
  * Must never contain internal AI coordination files (`AGENTS.md`, `PLAN.md`), `.zip` archives, or half-finished experimental features.
* **`experimental` Branch (Shared WIP & AI Coordination):**
  * Shared integration and testing branch for experimental features before promoting them to `main`.
  * Always read **`PLAN.md`** at the start of a session on `experimental` and update task checkboxes / notes in **`PLAN.md`** before pushing so both developers' AI assistants stay synchronized.

---

## 2. Active Work Partition (Conflict Prevention)

To avoid merge conflicts while both contributors work in parallel:

| Contributor | Active Scope | Primary Files / Modules |
| :--- | :--- | :--- |
| **Alberto (`AlbiB97`)** | **Unified `BSM Remote` (HTTP + Tailscale HTTPS + Auto-DNS HTTPS) & Ethernet Wake-on-LAN Panel** *(Phases 1–3 & WoL complete on `experimental`, see `PLAN.md`)*:<br>1. Retired legacy username/password `LAN Web` and unified remote access into one responsive `BSM Remote` web app (desktop + phone) using token/pairing-link auth only, with Zero-setup Instant LAN (HTTP) mode<br>2. 1-Click Tailscale HTTPS provisioning (`tailscale cert` / `*.ts.net`) & guided activation/install<br>3. Automatic private-IP DNS `A` publishing + DNS Rebinding Protection detector + DHCP IP drift sync for DuckDNS/deSEC/Cloudflare/DigitalOcean<br>4. Ethernet Wake-on-LAN MAC display + Copy MAC + enable/restore under Desktop Manager's `BSM Remote` tab | `sources/remote_tailscale.py` *(new)*,<br>`sources/remote_acme.py`,<br>`sources/remote_access.py`,<br>`sources/remote_server.py`,<br>`sources/lan_server.py`,<br>`sources/wake_on_lan.py`,<br>`remote/public/*`,<br>`tests/test_remote_tailscale.py` *(new)*,<br>`tests/test_wake_on_lan.py` |
| **Mugo (`marcog1995`)** | **Core Architecture, Wake-on-Controller & New Heavy Features** (e.g. Remote Desktop / streaming exploration & stable release curation) | Dedicated new modules + core Manager orchestration |

**Anti-Conflict Rule:** Prefer adding new self-contained modules (such as `sources/remote_tailscale.py`) with minimal, well-isolated hooks in `sources/manager.py` and `sources/ui.html`. Always run `git pull --rebase origin experimental` (and rebase/merge latest `origin/main` when needed) before starting new edits.

---

## 3. Mandatory Technical & Security Invariants

1. **100% English Repository Policy:**
   * Every file, UI label, error message, docstring, code comment, documentation page, changelog entry, and Git commit message **must be written 100% in English**.
2. **Case-Sensitive Linux Filesystem Required:**
   * Always work on a native case-sensitive Linux filesystem (ext4/btrfs, e.g. `/home/Albus/bsm-workspace/bazzite-shortcuts-manager`).
   * **Never** build or run packaging tests from an NTFS `lowntfs-3g` mount: NTFS lowercases mixed-case filenames such as `remote/public/vendor/jsQR-1.4.0.js` and `remote/LICENSE`, breaking PWA SRI integrity checks.
3. **Stdlib-Only Python Runtime:**
   * Do not introduce third-party `pip` dependencies. Rely only on Python's standard library and standard Bazzite host tools (`systemctl`, `pactl`, `wpctl`, `kscreen-doctor`, `tailscale`, `openssl`, `magick` at build time).
4. **Security Boundaries:**
   * Never execute untrusted shell strings (`shell=True` is forbidden for user/network input).
   * Keep all credentials, tokens, TLS private keys, and configuration files atomic and private (`0o600` files inside `0o700` directories; never log tokens, passwords, or clipboard contents).
   * Preserve strict Origin, Host, IP-range, CSRF/token, and rate-limit checks across `lan_server.py` and `remote_server.py`.
5. **Local Release Backups Outside Git:**
   * Store local `.pyz` and `.zip` version backups outside the Git working tree (e.g. `../backups/`). Never commit `.zip` files into the repository.

---

## 4. Verification Checklist Before Every Push

```bash
# 1. Rebuild BSM Remote static bundle (if remote/public/* or documentation/bsm_remote.md changed)
python3 remote/build.py

# 2. Rebuild and verify the portable .pyz and parent release .zip
python3 build_release.py

# 3. Run the full JS model, Python unit/packaging, and WebKitGTK smoke suites (all must pass)
python3 remote/tests/jsc_model.py
python3 -m unittest discover -s tests -v
python3 remote/tests/webkit_smoke.py
python3 tests/webkit_manager_smoke.py
```
