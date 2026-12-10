# Release notes

## 1.0.6

- Add contextual offline guides with wider tables and scrollable command blocks. Refine the light theme and the native window minimum.
- Adapt the Manager and BCM Remote menus to installed components and device permissions. Keep saved settings when features are temporarily unavailable.
- Include File Transfer with BCM Remote and keep Clipboard independently installable. Use one **Share or Save File** action from each Remote file preview.
- Combine action alias editing, SSH copy controls and SSH PDF export in **Action Aliases & SSH**.
- Add **Restore Saved Display Layout** to BCM Remote when display recovery is pending. Require an explicit confirmation, retry under the display-operation lock and retain the original snapshot unless KDE verifies the restored layout.

## 1.0.5

- Refine the Dashboard, profile layout and shared navigation. Add themes, window startup preferences and BCM service controls under Manager Settings.
- Open the built-in manual at the top of each selected guide. Give the desktop Manager a dedicated File Transfer page and keep Clipboard & File Transfer in BCM Remote.
- Combine BCM Remote's PC preferences and authorized host tools under Settings.
- Deliver live pairing, transfer and configuration changes from the standalone PYZ. Share a three-file activity history between the Dashboard and file page while keeping all pending offers available.
- Add configurable outgoing expiry and explicit temporary storage cleanup. Open file previews inside BCM Remote with a visible return button and browser-supported save options.

## 1.0.4

- Give the Manager the BCM Remote palette, typography and controls, with layouts that adapt to the window and keep the Operation Log above the current page.
- Start new pairing invitations with every available permission selected. Keep installation choices empty until the user selects components or chooses Install All.
- Send files in both directions through Clipboard & File Transfer. Keep PC-to-device offers available to one paired recipient for seven days, with a separate device permission and no new service.
- Preserve exact KScreen mode and scale values in a per-session journal. Confirm a stable layout after capture stops and bound automatic corrective changes across restarts.

## 1.0.3

- Complete stream shutdown after the current start or quality change settles, then release the viewer and allow pending PWA updates.
- Refresh Local HTTP addresses on Linux network events with a periodic fallback. Suspend idle stream checks while the viewer is hidden or the backend has no active lease.
- Recheck Remote authorization when a notification or stream request resumes. Restrict privileged keyboard settings reads and reap completed shortcut processes.
- Validate the shipped files and PWA identity. Replace verified experimental packages only after both new artifacts pass validation.

## 1.0.2

- Update BCM Remote automatically on launch and foreground return while preserving pairing and saved preferences.
- Verify new offline resources before activation and defer reload while an app window is streaming or has unsaved changes.
- Keep Manager updates from interrupting an active BCM Remote stream and preserve backend authentication records during rollback.

## 1.0.1

- Add a movable streaming overlay with Streaming Settings, Keyboard and Stop Streaming.
- Consolidate connection details on the dashboard and add Favorites to the responsive action search.
- Synchronize shared Favorites and configuration through Manager change notifications and foreground recovery.
- Recognize authorized physical controller reconnections during the resume window and retain wake preferences across identifiable USB port moves.
- Add Retry Wake Setup and Remove Device with current USB topology checks and ownership-aware restoration.

## 1.0

First release of Bazzite Companion Manager. BCM uses the same application version on both branches. The package uses semantic version 1.0.0.

- Manage system, audio, Bluetooth and display actions. Configure keyboard and controller shortcuts, SSH commands, aliases and custom actions.
- Use BCM Remote on Local HTTP, Local HTTPS and Tailscale HTTPS independently or simultaneously. Pair approved devices, synchronize mappings and settings, manage favorites and use the clipboard.
- Stream the desktop through Sunshine and Moonlight Web Stream. Use the approved LAN address for browser mDNS host candidates when establishing WebRTC. Preserve temporary layouts and audio routing through stop and recovery.
- Configure Ethernet wake, controller wake and per-receiver Game Mode preferences. Distinguish wake attribution from Steam Game Mode startup.
- Open the Decky mapping pages on Preferred Controller and navigate manually through the shared controller mappings.
- Install, update and remove BCM under its own launcher, service names, data, pairing, PWA and Decky identities. Preserve shared services and other plugins during cleanup.
- Use the User Guide, Game Mode compatibility guide and controller wake instructions for supported combinations and hardware limits.
