# 📋 Changelog — Bazzite Shortcuts Manager

> *This document tracks all changes across releases of **Bazzite Shortcuts Manager (BSM)**.*

---

## [v4.0.5 — Dedicated Desktop Window & 1-Click Update] — 2026-11-21

### Dedicated Desktop Window on PC (`sources/manager.py`, `sources/release_manager.py`, `sources/ui.html`)
* **Native Qt6 Window (`PySide6.QtWebEngineWidgets` / `PyQt6`):**
  * On PC, BSM now opens in its own **dedicated desktop window** (`Bazzite Shortcuts Manager 4.0.5`) instead of a generic web browser tab, complete with the official window icon (`assets/bsm-icon.png`), KDE Plasma window association (`StartupWMClass=bazzite-shortcuts-manager`), dark theme background (`#10141c`), direct clipboard access, and native KDE file save dialogs for PDF and profile exports.
  * Closing the window with the top-right `X` button or clicking **Exit manager** cleanly terminates the local `127.0.0.1` server without leaving background processes running.
  * Includes automatic fallback to a standalone chromeless app window (`--app=URL`) for Chromium/Chrome/Brave (native or Flatpak) and a `--browser` CLI flag to force opening in the system browser if desired.

### Simplified Updating for Existing Installations (`sources/update_install.py`, `sources/manager.py`, `sources/release_manager.py`, `sources/ui.html`, `build_release.py`)
* **1-Click Update without selecting a file (`/api/update/self`):**
  * Opening a newer `bazzite-shortcuts-manager-4.0.5.pyz` on a system with a previous version installed immediately displays a **1-Click Update Available** banner in **Overview** (and a button under **Install & updates**) to update the permanent KDE app and all installed components in a single click.
* **Support for `.zip` (including GitHub Download ZIP) and `.pyz` in Update Manager:**
  * **Install & updates → Update the complete Manager** now accepts standalone release `.zip` packages, GitHub **Code → Download ZIP** archives (`bazzite-shortcuts-manager-main.zip`), and `.pyz` executables directly, without nesting a `.zip` inside the repository.
* **Single-Command Terminal Update:**
  * Added `./bazzite-shortcuts-manager-4.0.5.pyz --update` and `python3 build_release.py --install`.
* **Eliminated Redundant `sudo` Prompts During Upgrades (`install-components.py`, `decky_installer.py`):**
  * During `--upgrade`, if system-owned files (`keyboard_hotkeys.py`, `sudoers` rules, and Decky runtime files) are already installed and unchanged, BSM skips redundant `sudo` and `rpm-ostree` invocations.

---

## [v4.0.4 — Git Repository Setup & Unpacked Sources] — 2026-11-21

### Architecture & Git Collaboration
* **Unpacked Sources (`sources/`):** Extracted all 61 internal files of `bazzite-shortcuts-manager-4.0.4.pyz` (`manager.py`, `ui.html`, `mobile.html`, `lan_server.py`, `Decky`, `Bazzite-Toolkit`, `Bazzite-Controller-Shortcuts`) into `sources/` for line-by-line Git collaboration.
* **Automated Build & Verification (`build_release.py`):** Added build script that compiles `sources/` into `bazzite-shortcuts-manager-<version>.pyz` and `../bsm-<version>.zip`, verifying package integrity via `release_manager.inspect_archive()` and supporting automatic version bumping (`--version X.Y.Z`).
* **Workspace Rules (`.agents/rules/bsm-workflow.md` & `agents.md`):** Added permanent workspace rules for automated builds, testing, and changelog maintenance.

---

## [v4.0.4] — 2026-11-21

### Backend, LAN Web & SSH Improvements
* **LAN Web (`lan_server.py`):**
  * Added authentication support for both `bsm_session` cookies and token headers (`Authorization: Bearer <token>` / `X-BSM-Session`), returning `token`, `expiresIn`, and `version` from `/api/login`.
  * Reduced action cooldown in `/api/actions-test/run` to **`0.35s`** for fast `audio` and `clipboard` operations (keeping `2.0s` for other categories).
* **SSH Dispatcher (`bsm-action`):**
  * Added `--catalog-json` flag (`~/.local/share/bazzite-shortcuts-manager/bin/bsm-action --catalog-json`) to export installed actions, session state (`Plasma` / `Game Mode`), and `preferredController` in structured JSON.
* **Preferred Controller & Decky Loader:**
  * Synchronized controller display order starting from the chosen `preferred_controller` across KDE Desktop, LAN Web, and the Decky plugin (**View Mappings** with L1/R1 switching).
