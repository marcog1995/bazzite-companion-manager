# Display profiles and audio

In **Display profiles**, select **New profile** or **Capture current layout**. Profile names can include capital letters and internal spaces. Review the displays and audio output, then select **Save profiles**. Use **Preview commands** to check the layout and **Apply this layout** to activate it.

Each profile can switch the audio output together with the display layout. In BCM Remote, open **Audio output** within the profile to scan for and select a device. Use **Audio → Scan audio outputs** to switch live playback independently of a profile.

| Audio mode | Behavior |
| --- | --- |
| Automatic | Restore the captured output if available. Otherwise, use the enabled display's HDMI or DisplayPort audio when available. |
| Follow enabled display audio | Use the audio output associated with the primary enabled display. |
| Selected audio device only | Use the selected device when connected. |
| Keep current audio | Apply the display layout while keeping the current audio output. |

Use **Capture current audio** to save the active device or **Test audio switch** to try the selected output. Enable **Move active audio streams** to move playback to the selected device.

From a terminal, use `display-profiles capture NAME` to capture a profile, `display-profiles capture-audio NAME` to update its audio and `display-profiles audio-list` to list live outputs. Use `display-profiles preview NAME` to review the commands and `display-profiles apply NAME` to apply the layout. Put names containing spaces in quotes, for example `display-profiles apply "Living Room"`.
