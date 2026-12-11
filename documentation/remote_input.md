# Remote Input

Remote Input lets an authorized paired device control the Bazzite PC's pointer and keyboard over BCM Remote. It works without video streaming and does not start or depend on Sunshine or Moonlight.

## Requirements and access

Install **BCM Remote** from **Install & updates**. It includes Remote Input, Remote Desktop, File Transfer and the Clipboard resources used by remote text exchange. Remote Input uses BCM's existing `ydotool`/uinput path; it does not add a network port. Check **Manager Settings** and Diagnostics if the input socket or its host dependency is unavailable.

Select the **Remote Input** permission when pairing a new device. Existing devices keep their saved permissions; change one under **BCM Remote → Paired devices**. The backend checks the paired token, connection origin, installed component, activation state and permission. Only one device can control Remote Input at a time.

## Connect and control

Open BCM Remote and select **Remote Input**. **Clipboard**, **Remote Input** and **File Transfer** are separate destinations with independent permissions. Select **Connect to PC** to start a session. Drag with one finger to move the pointer, tap to click, move two fingers vertically to scroll, or use **Left click** and **Right click**. Open **Pointer** and use **Pointer sensitivity** to choose a multiplier from 0.5× to 3×. It applies as you move the slider. The chosen value stays with this paired PC in the current browser or installed app, including after reconnects and app updates.

Choose either keyboard from the toolbar. **Close keyboard** returns the space to the touchpad.

- **BCM System Keyboard** provides Main, Navigation, Function, Numpad, Media and Linux / KDE key groups. Select Shift, Ctrl, Alt or Super in the shared modifier row, then choose a key in any group. A combination clears the selected modifiers. The Linux / KDE group includes common editing and desktop shortcuts.
- **Device Keyboard** focuses a normal text field so the phone or tablet can provide its native keyboard, suggestions and dictation. Committed text is sent through the same authenticated input session. Text typed while disconnected is not replayed after reconnection.

Switching keyboard modes does not reconnect or pair again. The system keyboard sends bounded Linux key codes; the active PC layout determines the resulting characters. Select **Stop input** or leave the Remote Input page to end the session.

## Connection behavior

An application heartbeat detects a stalled WebSocket, with a bounded timeout and exponential reconnect backoff. Short network interruptions reconnect using the existing paired session. When a mobile browser backgrounds BCM Remote, the socket pauses and reconnects when the app returns to the foreground. Input events are never queued for reconnection. Key combinations and clicks are emitted as complete down/up pulses so modifiers and buttons are not left held after a disconnect.

## Security and network

The authenticated WebSocket accepts bounded pointer, scroll, mouse-button, key and committed-text events. It uses a fixed Linux key map and sends committed text through standard input. The backend periodically revalidates the device token and checks feature activation before accepting each event. Closing the connection closes its transient input worker.

Local HTTP does not encrypt network traffic. Use Local HTTPS or Tailscale HTTPS on networks you do not fully trust. Do not expose BCM through a public port-forward or Tailscale Funnel.

## Limitations and troubleshooting

Remote Input relies on the host's ydotool/uinput support and appropriate access to its socket. A missing command or socket makes the input session unavailable; check the ydotool service in **Manager Settings** and the dependency status in Diagnostics. Physical keyboard and mouse input can be used at the same time; injected input is an additional virtual input device.

Touch labels use a common key arrangement. The active PC layout determines characters, so symbols can differ. Linux/KDE shortcuts depend on your desktop bindings. Device Keyboard uses the existing text insertion path. KDE Wayland uses the clipboard to paste committed text into the focused field. In Game Mode, Device Keyboard reads the keymap published by the local Gamescope seat and sends the matching physical chords. The BCM System Keyboard remains a physical keyboard with manual modifiers. Game Mode text requires a readable seat and characters available through the keymap. Italian and other accented characters work when the active layout provides them. Characters that require an unsupported input method, ambiguous multiple layouts or arbitrary Unicode such as emoji can be refused. Release physical modifiers and turn off Caps Lock before using Device Keyboard if they change the focused application's interpretation.

The feature targets KDE Plasma on Wayland, but input injection can be constrained by the compositor, sandbox or Bazzite image. Steam/Game Mode and Gamescope compatibility varies by version and requires verification on the target system. A network drop closes the old input worker; no queued action is replayed. No iOS, Android or live Bazzite hardware verification is claimed unless explicitly listed in the release test results.
