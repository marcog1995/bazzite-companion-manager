# Bazzite Shortcuts Manager 4.0.6

Manage shortcuts for controllers, keyboard and SSH from a dedicated KDE Plasma desktop window. Optional Decky and LAN Web interfaces use the same saved mappings.

## Start

1. Extract this ZIP and open `Bazzite-Shortcuts-Manager-4.0.6.pyz` in KDE (opens in its own dedicated desktop window).
2. Open **Install & updates**. Select the features and input methods you want, then choose **Install selected components**.
3. Choose **Install KDE Application** to add one permanent launcher. You can then delete the downloaded ZIP and extracted files.
4. Open **Action aliases**, **Controller shortcuts** or **Keyboard shortcuts** to configure shortcuts. Select **Save**.

### Easy Update for Existing Users (`v4.0.3` – `v4.0.5` → `v4.0.6`)

* **Option 1 (1-Click directly from the new `.pyz`):** Open `Bazzite-Shortcuts-Manager-4.0.6.pyz` and click **`Update Installed Manager Now (1-Click)`** in the top banner on **Overview** (or under **Install & updates**).
* **Option 2 (From your currently installed BSM):** Open your existing BSM, go to **Install & updates → Update the complete Manager**, and select either the release `.zip` (including a GitHub **Code → Download ZIP** archive) or `Bazzite-Shortcuts-Manager-4.0.6.pyz`.
* **Option 3 (From Terminal / Git):**
  ```bash
  python3 build_release.py --install
  # or directly:
  ./bazzite-shortcuts-manager-4.0.6.pyz --update
  ```
Installed components, including optional Decky and LAN Web interfaces, are updated together while preserving all saved settings and mappings.

The **Preferred Controller** is set only under **Controller shortcuts** (Steam Controller by default). Its mappings appear first in KDE, LAN Web and Decky. The Decky **View Mappings** page can scroll through every saved entry, with on-screen scroll controls and L1/R1 controller switching.

See [documentation/readme.md](documentation/readme.md) for short guides on daily use, SSH, installation and recovery.

---

## 🛠️ Collaborative Development & Building (Git / GitHub)

All source files that make up the application are unpacked in **[`sources/`](sources/)** for collaborative development via Git:

* **Edit source code:** modify files directly inside `sources/` (for example `sources/manager.py`, `sources/ui.html`, `sources/mobile.html`, `sources/lan_server.py`).
* **Test directly without rebuilding:**
  ```bash
  python3 sources/__main__.py
  ```
* **Rebuild and verify the `.pyz` package and release `.zip`:**
  ```bash
  python3 build_release.py
  ```
* **Rebuild and install/update locally on your PC:**
  ```bash
  python3 build_release.py --install
  ```
* **Bump version automatically (e.g. `4.0.6`):**
  ```bash
  python3 build_release.py --version 4.0.6
  ```

---

## 📋 Changelog

> *This section is updated automatically with every release. For the complete release history see **[`changelog.md`](changelog.md)**.*

| Date | Version | Summary of Changes |
| :--- | :--- | :--- |
| **2026-11-21** | **`v4.0.6`** | **Automatic Display-Linked Audio Switching & SSH Capture:** Added resilient PipeWire/PulseAudio output capture and automatic switching to display profiles (`sources/bazzite-complete/bazzite-toolkit/bin/display_audio.py`, `display_profiles.py`, `ui.html`). Capturing a layout via UI or SSH (`display-profiles capture NAME` / `capture-audio NAME`) automatically saves the active audio output in `auto` mode alongside hardware/EDID/ELD fingerprints, supporting card profile switches, HDMI/DP hotplug wait, port selection, stream moving, and fallback to enabled display audio. |
| **2026-11-21** | **`v4.0.5`** | **Dedicated Desktop Window & 1-Click Update:** BSM on PC now opens in a dedicated native Qt6 desktop window (`PySide6.QtWebEngineWidgets` with chromeless `--app` fallback) instead of a generic browser tab; added 1-Click self-update from the running package (`/api/update/self`, `--update`, and `build_release.py --install`), support for `.zip` (including GitHub Download ZIP archives) and `.pyz` in Update Manager, and elimination of redundant `sudo` prompts during upgrades. |
| **2026-11-21** | **`v4.0.4` (Git Setup)** | Unpacked all 61 source files into `sources/`, added `build_release.py` with automated `.pyz`/`.zip` verification, configured project rules (`.agents/rules/bsm-workflow.md` and `agents.md`), and created [`changelog.md`](changelog.md). |
| **2026-11-21** | **`v4.0.4`** | Added JSON catalog over SSH (`bsm-action --catalog-json`), Bearer token support on LAN Web (`:8765`), fast `0.35s` cooldown for audio/clipboard actions, and preferred controller alignment across Desktop, LAN Web, and Decky. |
