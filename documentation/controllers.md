# Controller shortcuts

1. Install **Controllers** under **Install & updates → Input methods**.
2. Open **Controller shortcuts** and select a controller profile. The preferred controller appears first.
3. Add or expand a mapping. Select an **Action** and two or three buttons, then set the hold time and cooldown. A new shortcut uses the action's name until you edit it.
4. Select **Save controller mappings**. Enable **Synchronize mappings across controllers** to apply equivalent shortcuts to the other controller profiles.

A three-button combination may include a two-button shortcut. A yellow overlap warning is informational: the longer combination takes priority if its third button is pressed in time. Exact duplicate combinations are not allowed.

Use **Open dry-run reader** to check buttons without running actions. The saved-mappings preview includes **Download PDF**. Use **Export all controllers** to back up all four controller profiles as JSON.

In Game Mode, use **Decky → View Mappings** to consult shortcuts or **Open Mapping Editor** to edit them, if the plugin is installed. A shortcut whose feature is not installed stays saved but cannot run.

## Wake-on-Controller

In the desktop Manager, open **Controllers** and expand **Wake-on-Controller** at the top. Pair a Bluetooth controller or connect a controller by USB or through its receiver. The panel detects devices when you expand it. Use **Refresh Devices** after pairing, reconnecting or moving a receiver. Choose **Enable wake** for the listed controller or receiver and complete any authorization prompt in Konsole.

Wake-on-Controller can let a button press, power-on or reconnection wake a suspended PC. The trigger depends on the controller, adapter, firmware and current sleep mode. Xbox, DualSense, Steam Controller and other gamepads can work when Linux identifies the device and exposes a wake control. Installation leaves the host's existing wake policy in effect until you change a setting. The shortcut readers are optional for wake.

| Connection | How it works |
| --- | --- |
| Bluetooth | The Manager changes the paired device's BlueZ **WakeAllowed** setting. BlueZ stores it with the pairing. The adapter and its USB or PCI path must support wake. Some gamepads only identify themselves as controllers while connected. Turn one on and refresh if it is missing. |
| USB cable | The Manager uses the device's kernel wake control. When needed, a udev rule reapplies enabled wake on the identified USB port. If you move the device, remove the old setting and configure the new port. |
| Wireless receiver | Linux controls wake for the whole USB receiver. Controllers that share it use one switch. Some receivers become recognizable only after a controller connects. |

| Status | Meaning |
| --- | --- |
| Enabled | The device's wake setting is enabled and the detected path is usable. A real wake still needs a practical test. |
| Disabled | The device's wake setting is off. |
| Requires Configuration | Read the diagnostic for a missing host component, a permission issue, a blocked adapter or a saved setting that differs from the current value. |
| Unsupported | The kernel, adapter or BlueZ exposes no required wake control, or the kernel reports no suspend state. |
| Unknown | The device is temporarily unavailable or there is insufficient information to determine its wake state. |

### Enable Bluetooth adapter wake

If the adapter blocks wake, look under **Bluetooth adapter wake**. Select **Enable Adapter Wake** for the detected adapter and authorize the change in Konsole. The Manager offers the action when Linux exposes an independent wake control for the adapter's USB device and the upstream wake path is available. The Manager saves a udev rule for that adapter's USB identity.

The adapter setting can let any paired device that BlueZ already allows wake the PC. The per-controller **Enable wake** switch still controls that controller's BlueZ policy. To undo both changes, restore the controller's previous setting first, then select **Restore Previous Setting** on the adapter.

### Verify on real hardware

1. Enable wake, select **Refresh Devices**, and confirm **Enabled** and the kernel's selected memory sleep mode.
2. Save your work and make sure you can resume with the PC's power button. Suspend the PC using the desktop or Game Mode.
3. Wait until it is suspended. Try turning on the controller, pressing a button or reconnecting it. Use the power button if the PC stays asleep.
4. Repeat with the controller connection and suspend mode you plan to use. Refresh after a reboot or USB reconnection to verify the setting is still applied.

Some PCs keep the Bluetooth adapter or USB receiver powered during suspend and cut power to it after shutdown. Wake-on-Controller configures suspend wake. Power-on from shutdown and wake from hibernation are outside this feature. Automated tests use simulated devices and never change the PC's power state.

### Disable or restore wake

Turn off **Enable wake** to disable wake for the device. This removes any USB enable rule created for it. If USB wake was already enabled before the Manager changed it, turning it off applies to the current connection and the kernel may re-enable it on reconnect or reboot.

Choose **Restore Previous Setting** to return to the policy the Manager found before its first change. You can restore a disconnected USB receiver to remove its rule. A Bluetooth controller may stay powered off if BlueZ still knows the pairing. Reconnect its adapter if it is unavailable. Removing Controllers, resetting components or fully uninstalling the Manager also restores managed wake settings. A cleanup diagnostic identifies an unavailable Bluetooth adapter or an externally modified rule that needs attention before removal can finish.
