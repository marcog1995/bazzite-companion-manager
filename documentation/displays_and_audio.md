# Display profiles and automatic audio switching

Each display profile in Bazzite Shortcuts Manager can automatically switch your PipeWire/PulseAudio output when the layout is activated (from KDE Desktop, SSH aliases, controllers, keyboard shortcuts, or LAN Web).

## Capture display layout + audio automatically

* **Desktop UI (**Displays** tab):** Select **Capture current layout**. BSM saves the active KDE Plasma display layout together with the current active audio output in **Automatic** (`auto`) mode. Select **Save profiles**.
* **SSH / Terminal (`display-profiles`):**
  ```bash
  # Capture current KDE Plasma layout and current audio output (creates SSH alias automatically)
  display-profiles capture tele

  # Update an existing profile in place
  display-profiles capture tele --force

  # Update only the audio output of an existing profile
  display-profiles capture-audio tele
  ```

## Audio modes per profile

* **Automatic (`auto`, default for new and captured profiles):** Restores the captured/saved audio output using resilient multi-tier hardware matching. If that output is unplugged or offline (for example, Bluetooth headphones turned off), BSM automatically falls back to the enabled display's HDMI/DP audio if available.
* **Follow enabled display audio (`display`):** Dynamically detects the HDMI/DisplayPort audio output belonging to the profile's primary enabled display using DRM EDID, ALSA ELD descriptors, and PipeWire card ports.
* **Selected audio device only (`device`):** Targets only the chosen/captured device without falling back to display speakers if disconnected.
* **Keep current audio (`keep`):** Leaves the current audio output unchanged when applying the display profile.

## Why Linux audio outputs stay matched across changes

PipeWire numeric node IDs, ALSA card profile names (`hdmi-stereo-extra2` vs `extra3`), and port numbers often shift after reboots, GPU port changes, monitor sleep, or PipeWire updates. Instead of relying solely on volatile IDs, BSM stores a hardware/EDID fingerprint (`sink_name`, `port_name`, `card_name`, `device_serial`, USB vendor/product IDs, Bluetooth MAC, EDID `product_name`, and matched `display_output`), waits briefly for HDMI/DP hotplug negotiation after `kscreen-doctor` runs, switches the ALSA card profile and sink port if needed, aligns both PulseAudio and WirePlumber defaults, moves active playback streams, and runs a brief post-switch settle guard so late monitor hotplug events cannot override your chosen audio device.

### Protected keep-alive streams & brightness sync

* **Anti-suspend keep-alive streams stay pinned:** Both display profile audio switching and `AudioCycle` automatically skip pinned or silent keep-alive streams (such as `node.dont-move=true`, `stream.dont-move=true`, `keepalive` streams, or `pacat -d <sink> ... /dev/zero`) so your analog speakers remain protected from hardware power-save noise even while using HDMI/TV audio.
* **KDE Plasma 6 brightness & dimming sync:** After activating a display profile, BSM clears stale KWin idle dimming (`dimming.100`) and refreshes non-HDR software/backlight brightness so monitors do not wake dim while reporting 100%.

Use `display-profiles audio-list` to inspect live outputs and `display-profiles preview NAME` to verify the planned display and audio actions before applying.
