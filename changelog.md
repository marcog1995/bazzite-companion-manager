# Release notes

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
