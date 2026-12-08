# Controller shortcuts

1. Install **Controllers** under **Install & updates → Input methods**.
2. Open **Controllers** and select a controller profile. The preferred controller appears first.
3. Add or expand a mapping. Select an **Action** and two or three buttons, then set the hold time and cooldown. A new shortcut uses the action's name until you edit it.
4. Select **Save controller mappings**. Enable **Synchronize mappings across controllers** to apply equivalent shortcuts to the other controller profiles.

A three-button combination may include a two-button shortcut. A yellow overlap warning is informational: the longer combination takes priority if its third button is pressed in time. Exact duplicate combinations are not allowed.

Use **Open dry-run reader** to check buttons without running actions. The saved-mappings preview includes **Download PDF**. Use **Export all controllers** to back up all four controller profiles as JSON.

In Game Mode, use **Decky → View Mappings** to consult shortcuts or **Open Mapping Editor** to edit them, if the plugin is installed. A shortcut whose feature is not installed stays saved but cannot run.

## Wake-on-Controller

In the desktop Manager, open **Controllers** and expand **Wake-on-Controller**. Pair a Bluetooth controller or connect its USB cable or receiver. Use **Refresh Devices** after pairing, reconnecting or moving a receiver. For each device, the panel shows its available wake control and any verification result. Use **Enable wake** where available and complete any authorization prompt in Konsole.

Wake-on-Controller can let a button press, controller power-on or reconnection wake a suspended PC. The trigger depends on the controller, adapter, firmware and current sleep mode. Installation keeps the host wake policy in effect. The controller reader is required for verification and Game Mode switching.

| Connection | How it works |
| --- | --- |
| Bluetooth | The Manager changes the paired device's BlueZ **WakeAllowed** setting. BlueZ stores it with the pairing. The adapter and its USB or PCI path must support wake. Some gamepads only identify themselves as controllers while connected. Turn one on and refresh if it is missing. |
| USB cable | The Manager uses the device's kernel wake control. When needed, a udev rule reapplies enabled wake on the identified USB port. If you move the device, remove the old setting and configure the new port. |
| Wireless receiver | Linux controls wake for the whole USB receiver. Controllers that share it use one switch. Some receivers become recognizable only after a controller connects. |

| Status | Meaning |
| --- | --- |
| Enabled | The device's wake setting is enabled and the detected path is usable. A real wake still needs a practical test. |
| Via USB hub | The controller uses a shared USB hub with wake enabled. Use **Verify wake** to check whether the Manager can identify this controller after suspend. |
| Disabled | The device's wake setting is off. |
| Requires Configuration | Read the diagnostic for a missing host component, a permission issue, a blocked adapter or a saved setting that differs from the current value. |
| Unsupported | The kernel, adapter or BlueZ exposes no required wake control, or the kernel reports no suspend state. |
| Unknown | The device is temporarily unavailable or there is insufficient information to determine its wake state. |

### Enable Bluetooth adapter wake

If the adapter blocks wake, look under **Bluetooth adapters and USB hubs**. Select **Enable Adapter Wake** for the detected adapter and authorize the change in Konsole. The Manager offers the action when Linux exposes an independent wake control for the adapter's USB device and the upstream wake path is available. The Manager saves a udev rule for that adapter's USB identity.

The adapter setting can let any paired device that BlueZ already allows wake the PC. The per-controller **Enable wake** switch still controls that controller's BlueZ policy. To undo both changes, restore the controller's previous setting first, then select **Restore Previous Setting** on the adapter.

### Wake through a shared USB hub

Some 2.4 GHz receivers, such as the GameSir Nova Lite receiver, change their USB product ID when the controller turns on. The Manager can identify this wake when the hub reports an event and Linux finds the gamepad on the same USB port. If the receiver has no individual wake setting, use **Enable wake via USB hub** when offered. This setting applies to the whole hub and can allow other devices on it to wake the PC.

### Switch to Game Mode after waking with a controller

The optional **Switch to Game Mode on Controller Wake** setting is off by default. It requires the controller reader, the **Desktop / Game Mode Switch** component and kernel wake reporting. Once enabled, use **Game Mode after wake** on each listed controller or receiver to choose which ones may switch sessions. A switch can close open desktop programs and discard unsaved work.

The reader observes logind’s suspend and resume events. During preparation it briefly holds logind’s standard delay so it can record wake evidence before userspace sleeps. It checks the kernel wake interrupt and Bluetooth Management events when available. It can also compare device event counters from before and after suspend. For Bluetooth, it correlates the adapter event with a paired gamepad connection using a short event window. A shared IRQ or a controller reconnect alone is insufficient. Conflicting sources and unsupported hardware leave the session unchanged. Some kernels restrict access to Bluetooth wake events. Shared receivers may also leave the source unknown. In these cases the current session stays active. The Wake-on-Controller panel shows the last decision, how a device was identified, the Plasma lock state when available and whether Bazzite accepted a session-switch request. Run `journalctl --user -u bazzite-controller-gamepads.service` for details.

With Plasma locked, the Manager requests Game Mode only through the supported Bazzite session switch. The desktop lock stays in place. If that path is unavailable or your login setup requires authentication, the ordinary sign-in flow still applies. [Bazzite's session switch](https://github.com/ublue-os/bazzite/blob/main/system_files/deck/shared/usr/bin/return-to-gamemode) · [BlueZ wake events](https://github.com/bluez/bluez/wiki/MGMT#controller-resume)

### Verify on real hardware

1. Enable the available wake setting and select **Refresh Devices**. With the controller connected, select **Verify wake** on its row. Leave **Switch to Game Mode on Controller Wake** off to test wake alone. To test the session switch too, turn it on and check **Game Mode after wake** for the selected controller.
2. Save your work and make sure you can resume with the PC's power button. For a controller power-on test, turn off the controller before suspending the PC from the desktop. Leave its USB receiver connected.
3. Wait until it is suspended. Try turning on the controller, pressing a button or reconnecting it. Use the power button if the PC stays asleep.
4. Select **Refresh Devices** after resuming. The controller's row shows the wake result and whether the Manager requested or confirmed Game Mode. Repeat with the connection and suspend mode you plan to use.

Some PCs keep the Bluetooth adapter or USB receiver powered during suspend and cut power to it after shutdown. Wake-on-Controller configures suspend wake. Power-on from shutdown and wake from hibernation are outside this feature. Automated tests use simulated devices and never change the PC's power state.

### Early Bluetooth reconnection

If a Bluetooth controller wakes your PC but **Verify wake** cannot identify it, enable **Game Mode on early reconnect** on its row. Keep **Switch to Game Mode on Controller Wake** and **Game Mode after wake** enabled. On resume from suspend, the Manager accepts a single paired, wake-enabled controller whose gamepad input reappears within four seconds. Known or competing wake evidence takes priority. A connection made later while the PC is awake is ignored.

Use **Practice wake** for an optional rehearsal. Suspend the PC and wake it with the selected controller alone. Refresh the list after resume. Practice reports the observed early reconnection or verified wake and keeps the current desktop session. The reconnect option works without a practice run.

A controller can reconnect early after another device wakes the PC. Enable this fallback only for controllers you want to use to start Game Mode in that situation. The row shows **Last early reconnection** separately from **Last verified wake**.

Choose **Rename** to give a detected controller a name in BSM. Clear the name to restore the detected label. The name belongs to the Manager and leaves the Bluetooth pairing, hardware identity and mapping unchanged.

### Disable or restore wake

Turn off **Enable wake** to disable wake for the device. This removes any USB enable rule created for it. If USB wake was already enabled before the Manager changed it, turning it off applies to the current connection and the kernel may re-enable it on reconnect or reboot.

Choose **Restore Previous Setting** to return to the policy the Manager found before its first change. You can restore a disconnected USB receiver to remove its rule. A Bluetooth controller may stay powered off if BlueZ still knows the pairing. Reconnect its adapter if it is unavailable. Removing Controllers, resetting components or fully uninstalling the Manager also restores managed wake settings. A cleanup diagnostic identifies an unavailable Bluetooth adapter or an externally modified rule that needs attention before removal can finish.
