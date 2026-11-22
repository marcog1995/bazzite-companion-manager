# AI Workspace Rules — Bazzite Shortcuts Manager (BSM)

These instructions are **always active** for any conversation started in this workspace.

## 1. Project Context & Language Policy
* **Project:** **Bazzite Shortcuts Manager (BSM)** (`org.bazzite.ShortcutsManager`), GitHub repository: `https://github.com/AlbiB97/bazzite-shortcuts-manager`.
* **English-Only Repository Policy:** **Every file in the repository** (code, UI, documentation, `readme.md`, `changelog.md`, `build_release.py`, `agents.md`, and Git commit messages) **MUST be written 100% in English**. (You may still reply to the user in the chat in whatever language they speak to you).
* **No Nested ZIP in Repository:** Never commit `.zip` files inside the Git repository (`*.zip` is in `.gitignore`). `build_release.py` outputs `bsm-<version>.zip` to the parent directory `../bsm-<version>.zip` while keeping only `bazzite-shortcuts-manager-<version>.pyz` in the repo root.
* **Main Working Directory:** `/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.7`
* **Unpacked Sources:** All `.pyz` source files are unpacked in `bsm-4.0.7/sources/`. **Always edit files inside `sources/`**, never only the `.pyz`.
* **No Separate Native Mobile App:** Use only the integrated web interface `sources/mobile.html` (`:8765`), the Decky plugin (`sources/decky/`), and controller/SSH shortcuts.
* **NTFS Note:** The `/run/media/Albus/4C5AEBDD5AEBC236` mount normalizes on-disk filenames to lowercase. `build_release.py` uses `canonical_pyz_paths.json` to restore canonical case-sensitive paths inside the `.pyz`.

## 2. Mandatory Procedure on Every Update
Whenever you modify BSM, **always perform these steps in order**:
1. **Edit sources** inside `bsm-4.0.7/sources/`.
2. **Rebuild and verify the `.pyz` and `.zip`** by running:
   ```bash
   /usr/bin/python3 "/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.7/build_release.py"
   ```
   *(pass `--version X.Y.Z` when bumping the version, and `--install` to also update the local PC installation)*.
3. **Update the Changelog in English:**
   * Add a clear English description of the changes at the top of **`bsm-4.0.7/changelog.md`**.
   * Update the **`## 📋 Changelog`** table in **`bsm-4.0.7/readme.md`** in English.
4. **Sync with GitHub:**
   * Run `git add -A`, `git commit -m "..."` (in English), and `git push origin main` inside `bsm-4.0.7`.
