# Steam Game Mode compatibility

Steam Game Mode on Bazzite runs Steam inside Gamescope. The desktop Manager and its KDE configuration tools run in Desktop Mode. Start there to install components, authorize services, pair devices or set up BCM Remote. An installed backend can keep working when the graphical session changes.

**Supported** indicates a working Game Mode path with evidence from code and prior testing. **Partially Supported** indicates a limited or conditional path. **Not Supported** indicates that BCM has no Game Mode path for the operation. **Not Yet Verified** means that the implementation is present but its Game Mode behavior awaits direct acceptance. An isolated browser, compositor or backend test covers only the layer it exercised.

| Feature | Game Mode | Requirements and differences from Desktop Mode |
| --- | --- | --- |
| KDE Manager and installation | Not Supported | Open **Install & updates**, **Diagnostics & docs** and the native editors in KDE. |
| Volume, mute and audio output | Supported | Install Audio. The same PipeWire/WirePlumber session is controlled through `pactl`. A live Game Mode test exercised **Cycle audio output**. Steam's volume indicator can lag behind the selected device. |
| Microphone, source and media actions | Not Yet Verified | The audio backend controls available sources through `pactl`. Media actions require a visible MPRIS player and `playerctl`. Desktop Mode supports the same controls. |
| Clipboard and text entry | Partially Supported | Install Clipboard and its input backend. Gamescope uses direct `ydotool` typing into the focused field. KDE Wayland uses `wl-copy` plus paste. Keyboard layout, focus and characters accepted by the target app can limit direct typing. Browser clipboard permission is a separate HTTPS feature. |
| Keyboard shortcuts | Not Yet Verified | The system reader uses Linux input devices. Install and configure **Keyboard** in KDE. The action and the target application's input handling still determine the result. |
| Controller shortcuts | Partially Supported | Install Controllers. Readers use Steam HID or physical evdev input. Input grabbing, Steam Input, permissions and the action's own requirements can limit a shortcut. Audio cycling was observed in a prior Game Mode session. |
| SSH commands | Supported | Install **Short SSH Commands** and enable SSH access. The shell dispatcher is independent of the compositor. Individual aliases inherit their action's session requirements. Configure in Desktop Mode. |
| Custom Actions | Partially Supported | The same installed action registry is used by shortcuts and the authorized Remote API. Commands that need KDE, a window or an interactive terminal depend on the session. Import or configure scripts in KDE. |
| Steam actions | Partially Supported | Some actions require a recognizable Steam or Gamescope session. Recovery and restart depend on the active Gamescope user service. Closing a game depends on how Steam launched it. |
| Session switch | Partially Supported | Use the supported Bazzite session switch with the **Desktop / Game Mode Switch** component. Switching logs out of the current graphical session and can close games or desktop applications. |
| Suspend, reboot, shutdown | Partially Supported | The Power component uses systemd/logind and its installed permissions. System state and sleep inhibitors can block requests. Acceptance should include each operation on the target PC. |
| Screen Lock | Not Supported | KDE provides a lock screen in Desktop Mode. BCM has no Gamescope lock-screen implementation. |
| Bluetooth adapter control | Partially Supported | Install System and use the BlueZ backend. Steam may take time to update its Bluetooth indicator. Manage pairing and wake settings in the native UI as appropriate. |
| Display layout, profiles and monitor switching | Not Supported | The editor and profile backend use KScreen. Apply and restore KDE layouts in Desktop Mode. |
| Physical resolution, refresh rate, HDR and VRR | Not Supported | Gamescope and Steam manage their display options. The KDE display backend does not change Gamescope output modes or HDR. Encoder capability and viewer support are separate from physical display settings. |
| Wake-on-LAN (Ethernet) | Partially Supported | Configure the active Ethernet profile in KDE. The driver, firmware and network determine Magic Packet wake. BCM Remote shows authorized read-only observations. |
| Wake-on-Controller | Partially Supported | Firmware, the input path and the sleep state determine hardware wake. Configure in KDE. **Game Mode after wake** can switch from Plasma on an identified controller wake or when an authorized physical controller reconnects within six seconds of resume. The software rule also applies when that controller has no verified hardware wake path. |
| BCM Remote | Partially Supported | Its three listeners share a user service. Pairing, preferences, search and Quick Access are browser features. Controls still depend on the active session and the client's permissions. Configure connections in KDE. |
| Remote Desktop Streaming and Sunshine | Not Yet Verified | The Game Mode path requires a compatible native Sunshine service configured for DRM/KMS. KDE Wayland capture, Adaptive Streaming layout changes and temporary Display Profile mode require KDE. In Gamescope use the current layout. |
| Decky Loader plugin | Not Yet Verified | Install Decky Loader separately, then install the BCM plugin and controller runtime from KDE. Prior builds were observed loading in Game Mode. BCM 1.0 still needs a live check of navigation and cleanup. |
| View Mappings and Mapping Editor | Not Yet Verified | Both pages start on **Preferred Controller**. Use the existing profile controls to browse other controllers. The editor uses the same saved mappings and permissions as KDE. The shared bridge is covered by automated tests. |

## Displays, capture and input

KScreen and KWin expose the KDE output layout and desktop capture interfaces. The Gamescope session owns its own modes and outputs. A monitor listed in Linux or visible to Sunshine is not necessarily a target BCM can rearrange. Use Steam's own Game Mode settings for display options it exposes. During Remote Desktop Streaming, the list of eligible capture targets depends on Sunshine. **Current Configuration** leaves the host display layout alone, and switching sessions ends the stream. A pending KDE display restore resumes when KDE Wayland is available. [Bazzite Game Mode](https://bazzite.app/guide/bazzite-ui/) · [Bazzite Sunshine guide](https://docs.bazzite.gg/Advanced/sunshine/)

Physical gamepad input and Steam Input's virtual devices are separate. A reader must have access to the physical device. Window focus, compositor permissions, keyboard layout and the focused app can also change the result of remote input. For session changes, use Steam's **Switch to Desktop** or Bazzite's supported return-to-Game-Mode action and save open work first.

## Verification

Past live journals confirm Bluetooth and USB receiver wake requests reaching Gamescope, Decky frontend loading, and audio output cycling. The rule for switching after a competing wake still needs physical acceptance with the two DualShock 4 units. Prior streaming checks used a separate X11 session or isolated KWin Wayland outputs on Bazzite. Local HTTP, fixture Local HTTPS and Tailscale Serve were exercised there, including concurrent listeners. Physical Gamescope capture, controller and mobile browser combinations, and Decky availability after both BCM 1.0 removal modes remain open.

[Controller setup and wake](controllers.md) · [Decky plugin](decky_loader.md) · [BCM Remote](bcm_remote.md) · [Remote Desktop Streaming](remote_desktop.md)
