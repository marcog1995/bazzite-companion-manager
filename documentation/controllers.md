# Controller shortcuts

1. Install **Controllers** under **Install & updates → Input methods**.
2. Open **Controllers** and select a controller profile. The preferred controller appears first.
3. Add or expand a mapping. Select an **Action** and two or three buttons, then set the hold time and cooldown. A new shortcut uses the action's name until you edit it.
4. Select **Save controller mappings**. Enable **Synchronize mappings across controllers** to apply equivalent shortcuts to the other controller profiles.

A three-button combination may include a two-button shortcut. A yellow overlap warning is informational: the longer combination takes priority if its third button is pressed in time. Exact duplicate combinations are not allowed.

Use **Open dry-run reader** to check buttons without running actions. The saved-mappings preview includes **Download PDF**. Use **Export all controllers** to back up all four controller profiles as JSON.

In Game Mode, use **Decky → View Mappings** to consult shortcuts or **Open Mapping Editor** to edit them, if the plugin is installed. A shortcut whose feature is not installed stays saved but cannot run.

## Wake-on-Controller

In the desktop Manager, open **Controllers** and expand **Wake-on-Controller**. Pair a Bluetooth controller or connect its USB cable or receiver. The list updates when Linux reports hotplug events while the panel is open. Use **Refresh Devices** after changing the pairing or moving a receiver if the list has not updated. For each device, the panel shows its available wake control and any verification result. Use **Enable wake** where available and complete any authorization prompt in Konsole. The device's hardware wake setting is separate from the Manager's **Wake on Controller** switch.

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

The controller's row shows the associated USB hub's name and Linux port path. Compare them with the entries under **Bluetooth adapters and USB hubs** when several hubs are connected.

### Switch to Game Mode after waking with a controller

The optional **Wake on Controller** setting is off by default. It requires the controller reader, the **Desktop / Game Mode Switch** component and kernel wake reporting. Once enabled, use **Game Mode after wake** on each listed controller or receiver to choose which ones may switch sessions. A switch can close open desktop programs and discard unsaved work.

The controller reader captures the state before logind suspends the PC. It checks kernel wake IRQs, USB device and hub counters, and Bluetooth wake reports first. If the cause remains uncertain, it observes controller connections and physical gamepad button activity for about six seconds after resume. A single wake-enabled Bluetooth controller that was disconnected before suspend can qualify once its physical gamepad input appears. A controller already connected before suspend requires a button press or a new physical gamepad input corroborated by the adapter's wake counter. A competing hardware wake, a competing Bluetooth device or conflicting controller evidence leaves the session unchanged. If the controller consumed the power-on button and the adapter provided no usable evidence, press a gamepad button again shortly after resume.

The panel distinguishes a verified wake from an inference. It shows the last decision, the classification and whether Bazzite accepted the session switch. For details, read the journal for the user service `bazzite-controller-gamepads.service`.

With Plasma locked, the Manager requests Game Mode only through the supported Bazzite session switch. The desktop lock stays in place. If that path is unavailable or your login setup requires authentication, the ordinary sign-in flow still applies. [Bazzite's session switch](https://github.com/ublue-os/bazzite/blob/main/system_files/deck/shared/usr/bin/return-to-gamemode) · [BlueZ wake events](https://github.com/bluez/bluez/wiki/MGMT#controller-resume)

### Verify on real hardware

1. Enable the available wake setting and select **Refresh Devices**. With the controller connected, select **Verify wake** on its row. Leave **Wake on Controller** off to test wake alone. To test the session switch too, turn it on and check **Game Mode after wake** for the selected controller.
2. Save your work and make sure you can resume with the PC's power button. For a controller power-on test, turn off the controller before suspending the PC from the desktop. Leave its USB receiver connected.
3. Wait until it is suspended. Try turning on the controller, pressing a button or reconnecting it. Use the power button if the PC stays asleep.
4. Select **Refresh Devices** after resuming. The controller's row shows the wake result and whether the Manager requested or confirmed Game Mode. Repeat with the connection and suspend mode you plan to use.

Some PCs keep the Bluetooth adapter or USB receiver powered during suspend and cut power to it after shutdown. Wake-on-Controller configures suspend wake. Power-on from shutdown and wake from hibernation are outside this feature. Automated tests use simulated devices and never change the PC's power state.

### Device classification

**Recognized Controllers** shows the devices eligible for Wake on Controller. Expand **Other devices** to see **Unclassified Devices** and **Generic Devices**. Both groups show **Disabled** for Wake on Controller, regardless of the hardware wake policy. Open **Classification** on a row to choose **Controller**, **Generic Device** or **Unclassified**. Choose **Automatic** to remove the override. Automatic detection uses BlueZ class and appearance, USB interface and driver information, and Linux joystick inputs. Classification applies only to Wake on Controller.

A USB receiver may be present while all its controllers are off. Classify the receiver as **Controller** if its identity is uncertain and it belongs to a gamepad. A shared receiver still needs controller-specific evidence when its USB wake report could describe another input function. If the receiver exposes only keyboard or mouse events, those events do not count as gamepad activity. Overrides are stored across updates. Bluetooth uses the paired device identity. USB uses the device and physical port, including the serial where available. Devices without a unique serial on a different port or in a different USB mode may appear separately.

Choose **Rename** to give a detected controller a name in BSM. Clear the name to restore the detected label. The name belongs to the Manager and leaves the Bluetooth pairing, hardware identity and mapping unchanged.

### Disable or restore wake

Turn off **Enable wake** to disable wake for the device. This removes any USB enable rule created for it. If USB wake was already enabled before the Manager changed it, turning it off applies to the current connection and the kernel may re-enable it on reconnect or reboot.

Choose **Restore Previous Setting** to return to the policy the Manager found before its first change. You can restore a disconnected USB receiver to remove its rule. A Bluetooth controller may stay powered off if BlueZ still knows the pairing. Reconnect its adapter if it is unavailable. Removing Controllers, resetting components or fully uninstalling the Manager also restores managed wake settings. A cleanup diagnostic identifies an unavailable Bluetooth adapter or an externally modified rule that needs attention before removal can finish.
