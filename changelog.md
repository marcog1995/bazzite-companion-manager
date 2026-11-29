# 📋 Changelog — Bazzite Shortcuts Manager

> *This document tracks all changes across releases of **Bazzite Shortcuts Manager (BSM)**.*

---

## [v4.0.8 — LAN Activation and Installation Recovery] — 2026-11-29

- Identify Display Manager Restart by its installation marker and allow cleanup of its managed sudoers file after an interrupted installation.
- Install LAN Web with access disabled on new installations. Require sign-in credentials when access is enabled.
- Restore the previous component installation when an installer in the desktop selection fails.
- Track the portable Manager `.pyz` as executable so Git checkouts on filesystems that support Unix permissions can launch it directly.

## [v4.0.7 — Power Commands Fix, Brightness/Dimming Sync & Audio Hotplug Hardening] — 2026-11-22

### Power Commands Reliability (`power-ssh`, `install-components.py`, `manager.py`)
* **Passwordless `systemd-logind` Fallback + Accurate `NOPASSWD` Verification:**
  * Fixed a root cause where `PowerOff`, `PowerReboot`, and `PowerSuspend` failed with `sudo: a password is required` whenever `/etc/sudoers.d/bazzite-shortcuts-power-<user>` was not installed (including when invoked from sandboxed `NoNewPrivileges=yes` services such as LAN Web and controller readers).
  * `power-ssh` now uses passwordless sudoers when configured, falls back directly to passwordless `/usr/bin/systemctl --no-ask-password --no-block` via `systemd-logind`/Polkit (working out of the box in active Desktop and Game Mode sessions, even inside `NoNewPrivileges=yes`), and relays cleanly via `systemd-run --user --collect --wait --pipe --quiet` when needed for SSH or sandbox escape — propagating real errors instead of silently returning success.
  * Added `power-ssh --check` and integrated **Power commands authorization** into BSM **Diagnostics** (`manager.py`).
  * Fixed a false-positive `sudo -n -l <cmd>` check in `install-components.py` (`setup_power`, `setup_display_manager`) and `manager.py` (`display_manager_installed`): users with `(ALL) ALL` previously caused `sudo -n -l /usr/bin/systemctl poweroff` to exit `0` even without a `NOPASSWD:` rule. BSM now parses `LC_ALL=C sudo -n -l` explicitly for active `NOPASSWD:` rules and safely skips interactive `sudo` prompts during non-interactive updates.

### KDE Plasma 6 Brightness/Dimming & Wayland Discovery Fixes (`display_profiles.py`, `display_discovery.py`)
* **Cleared Stuck Idle Dimming & Software Brightness Desync on Display Switch:**
  * On KDE Plasma 6 Wayland, switching back to a previously disabled monitor can leave KWin's dimming factor stuck at 30% (idle dimming) or software brightness out of sync even while Plasma reports 100% brightness.
  * `display_profiles.py` now emits enabled outputs before disabled outputs, clears any stale KWin dimming (`output.<name>.dimming.100`), and performs a tiny non-destructive brightness sync (`B -> B-1 -> B`) on non-HDR outputs supporting brightness control so displays immediately wake at their exact configured brightness.
* **Eliminated `kscreen-doctor` Qt `xcb` Coredumps (`display_discovery.py`):**
  * Avoids passing raw X11 `DISPLAY` environments to `kscreen-doctor` when `kwin_wayland` is active (preventing `SIGABRT` crashes on missing `xcb` connection) and reads KDE Plasma 6's `"hdr"` JSON key alongside `"hdrEnabled"`.

### Audio Switch Stability & Keep-Alive Stream Protection (`display_audio.py`, `audio-control`)
* **Fixed Multi-Monitor GPU HDMI False Match During Hotplug (`_score_candidate`):**
  * Fixed a scoring bug where a saved TV/HDMI target (e.g. `HISENSE` on `HDMI-A-1`) could falsely match a different monitor sharing the same GPU audio card (e.g. `LG FULL HD` on `DP-3`) via the generic `card_description + port_type="hdmi"` fallback instead of waiting for the real TV HDMI audio handshake to finish. Distinct HDMI/DP monitors now score `0`, ensuring BSM waits cleanly for the target display's audio sink.
* **Post-Switch Hotplug Settle Guard:**
  * Added a short post-switch settle guard (`settle_seconds=1.6`) in `display_audio.apply_profile_audio()` and dual `pactl` + `wpctl` default-sink synchronization. When disabling a TV/HDMI output and waking a DisplayPort/HDMI monitor triggers delayed DRM/ALSA jack hotplug events 0.5–1.5s later, BSM detects if WirePlumber overrode the default sink or dropped links and automatically re-asserts the profile's target output and active streams (eliminating the need to run `AudioCycle` manually).
* **Protected Silent Anti-Suspend Keep-Alive Streams:**
  * Both `display_audio.py` and `audio-control cycle-output` now inspect `pactl --format=json list sink-inputs` and never move pinned/keep-alive streams (such as `node.dont-move=true`, `stream.dont-move=true`, `keepalive` streams, or `pacat -d <sink> ... /dev/zero` helpers), keeping analog speakers continuously active and buzz-free even while watching TV on HDMI.

### Portable Launcher Cache Cleanup Fix (`sources/__main__.py`)
* Fixed an `UnboundLocalError` on `shutil` during old payload cache pruning (`~/.cache/bazzite-shortcuts-manager/payload-*`) that could crash the `.pyz` launcher after accumulating more than 4 cached versions older than 7 days.

---

## [v4.0.6 — Automatic Display-Linked Audio Switching & SSH Capture] — 2026-11-21

### Resilient Audio Output Capture & Switching (`display_audio.py`, `display_profiles.py`, `manager.py`, `ui.html`)
* **Automatic Audio with Display Profiles (Automatic by Default):**
  * Added `sources/bazzite-complete/bazzite-toolkit/bin/display_audio.py` to discover PipeWire/PulseAudio sinks and switchable ALSA card ports using `pactl --format=json`, `/sys/class/drm/*/edid`, and `/proc/asound/card*/eld#*`.
  * Each display profile supports four audio behaviors (`mode`):
    * **`auto` (Automatic — default for newly captured and created profiles):** Restores the captured/selected audio output via multi-tier hardware matching, and automatically falls back to the enabled primary display's HDMI/DP audio if that device is unplugged or offline.
    * **`display` (Follow enabled display audio):** Dynamically resolves and switches to the HDMI/DisplayPort audio output of the enabled primary display (using DRM EDID + ALSA ELD + PipeWire card ports).
    * **`device` (Selected audio device only):** Targets only the selected/captured audio device without falling back.
    * **`keep` (Keep current audio):** Leaves audio output untouched.
  * **Why Linux output changes don't break switching:** Stores a hardware/EDID fingerprint (`sink_name`, `port_name`, `card_name`, `card_profile`, `device_serial`, USB vendor/product IDs, Bluetooth MAC, EDID `product_name`, `node_nick`, `display_output`) instead of volatile numeric sink IDs; automatically waits up to 4.5s for HDMI/DP hotplug after `kscreen-doctor` wakes a screen, switches ALSA card profiles (while preserving `+input:` duplex on analog cards), selects the right sink port (e.g. Headphones vs Line Out), updates default sink, and moves active audio streams (`move-sink-input`).

### SSH / CLI & Desktop UI Enhancements (`display_profiles.py`, `manager.py`, `ui.html`, `documentation/displays_and_audio.md`)
* **SSH & Terminal Capture Commands:**
  * Added `display-profiles capture NAME [--force] [--desc TEXT] [--audio auto|device|display|keep] [--no-move-streams]` to capture both the live KDE Plasma display layout and current active audio output in one command over SSH or terminal, syncing SSH aliases immediately.
  * Added `display-profiles capture-audio NAME` to capture/attach the current audio output to an existing display profile without altering display resolutions or positions.
  * Added `display-profiles audio-list` (and optional `AudioOutputs` built-in alias in `bsm_action_registry.py`) and updated `display-profiles configure` and `display-profiles preview`.
* **Desktop Displays UI:**
  * Added the **Audio output (applied with layout)** panel inside the **Displays** tab with audio mode selector, live + offline-preserved output selector, **Capture current audio**, **Refresh audio outputs**, **Test audio switch**, and **Move active audio streams** toggle.
  * **Capture current layout** now automatically captures the active audio output in `auto` mode.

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
