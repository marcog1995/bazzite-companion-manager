---
trigger: always_on
description: Mandatory AI guide for Bazzite Shortcuts Manager (BSM): English-only repo policy, architecture, build script, and automated GitHub changelog updates.
---

# AI Workspace Rules — Bazzite Shortcuts Manager (BSM)

These instructions are **always active** for any conversation in this workspace. Follow them strictly.

---

## 1. Project Context, Language Policy & Architecture

* **Project:** **Bazzite Shortcuts Manager (BSM)** (`org.bazzite.ShortcutsManager`), developed on Bazzite Linux (`git@github.com:AlbiB97/bazzite-shortcuts-manager.git`).
* **English-Only Repository Policy:**
  * **All repository files** (`sources/`, `documentation/`, `readme.md`, `changelog.md`, `build_release.py`, `agents.md`, `.agents/rules/bsm-workflow.md`) and **all Git commit messages** MUST be written **100% in English**.
* **No Nested ZIP in Git Repository:**
  * Never commit a `.zip` file inside the Git repository (`*.zip` is ignored via `.gitignore`), so that downloading the repository from GitHub (**Code → Download ZIP**) never produces a ZIP inside a ZIP.
  * `build_release.py` generates `bazzite-shortcuts-manager-<version>.pyz` at the repository root and `../bsm-<version>.zip` in the parent directory.
* **No Separate Mobile App:**
  * Any mobile improvement belongs in `sources/mobile.html` or `sources/lan_server.py` (`:8765`).

---

## 2. Source Code Layout

> [!IMPORTANT]
> **NEVER edit the `.pyz` binary directly without modifying `sources/`!**

1. **Git Repository Directory:**
   `/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.7`
2. **Unpacked Sources (`sources/`):**
   * `sources/__main__.py` — Portable launcher entrypoint
   * `sources/manager.py` — Main desktop window, localhost API, action catalogs, controller/keyboard/alias management
   * `sources/ui.html` — Desktop UI
   * `sources/mobile.html` — LAN Web mobile UI (`:8765`)
   * `sources/lan_server.py` & `sources/lan_auth.py` — LAN HTTP server and authentication
   * `sources/release_manager.py` & `sources/update_install.py` — `.pyz`/`.zip` validation, KDE launcher installer, and Update Manager
   * `sources/decky/bazziteshortcutsmanager/` — Decky Loader plugin (`main.py`, `bridge.py`, `dist/index.js`, `package.json`, `plugin.json`)
   * `sources/bazzite-complete/` — `Bazzite-Toolkit` scripts and `Bazzite-Controller-Shortcuts` readers.
3. **NTFS (`lowntfs-3g`) Rule:**
   * Always create new on-disk files/folders in **lowercase**.
   * Register any new file that requires uppercase letters inside the `.pyz` in `canonical_pyz_paths.json`.

---

## 3. Mandatory Workflow on Every Change (Build + English Changelog + GitHub)

1. **Initial Sync:** Run `git pull --rebase` inside `bsm-4.0.7`.
2. **Build & Verify (`.pyz` and `../bsm-<version>.zip`):**
   ```bash
   /usr/bin/python3 build_release.py
   ```
   *(use `--version X.Y.Z` when bumping the version, and `--install` to update the local PC installation)*.
3. **Update Changelog (100% in English):**
   * Update the **`## 📋 Changelog`** table at the bottom of [`readme.md`](../../readme.md) in English.
   * Add the detailed release entry in English at the top of [`changelog.md`](../../changelog.md).
4. **Commit & Push to GitHub:**
   * Run `git add -A`, `git commit -m "..."` (in English), and `git push origin main`.
