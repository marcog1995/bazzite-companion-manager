# Controller shortcuts

1. Install **Controllers** under **Install & updates → Input methods**.
2. Open **Controllers** and select a controller profile. The preferred controller appears first.
3. Add or expand a mapping. Select an **Action** and two or three buttons, then set the hold time and cooldown. A new shortcut uses the action's name until you edit it.
4. Select **Save controller mappings**. Enable **Synchronize mappings across controllers** to apply equivalent shortcuts to the other controller profiles.

A three-button combination may include a two-button shortcut. A yellow overlap warning is informational: the longer combination takes priority if its third button is pressed in time. Exact duplicate combinations are not allowed.

Use **Open dry-run reader** to check buttons without running actions. The saved-mappings preview includes **Download PDF**. Use **Export all controllers** to back up all four controller profiles as JSON.

In Game Mode, use **Decky → View Mappings** to consult shortcuts or **Open Mapping Editor** to edit them, if the plugin is installed. A shortcut whose feature is not installed stays saved but cannot run.

## Wake-on-Controller

Hardware and firmware wake the suspended PC. Linux exposes independent USB wake settings when the device supports them. Bluetooth wake can also depend on a shared adapter and the BlueZ policy for the paired device. After resume, the reader checks which device woke the PC and whether an early physical reconnection corroborates the result. Classification gives that evidence a controller identity. **Game Mode after wake** authorizes the separate session switch.

A resume triggered by a mouse, keyboard, power button or Wake-on-LAN normally leaves the session where it was. The Manager vetoes credible competing wake evidence. If the hardware exposes no reliable wake source, an early reconnection can be ambiguous, so test generic-device wake with the controller nearby as well as controller-only wake.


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
| Via USB hub | The controller uses a USB hub with wake enabled. Use **Verify wake** to check whether the Manager can identify this controller after suspend. |
| Disabled | The device's wake setting is off. |
| Requires Configuration | Read the diagnostic for a missing host component, a permission issue, a blocked adapter or a saved setting that differs from the current value. |
| Unsupported | The kernel, adapter or BlueZ exposes no required wake control, or the kernel reports no suspend state. |
| Unknown | The device is temporarily unavailable or there is insufficient information to determine its wake state. |

### Enable Bluetooth adapter wake

If the adapter blocks wake, look under **Bluetooth adapters**. Select **Enable Adapter Wake** for the detected adapter and authorize the change in Konsole. The Manager offers the action when Linux exposes an independent wake control for the adapter's USB device and the upstream wake path is available. The Manager saves a udev rule for that adapter's USB identity.

The adapter setting can let any paired device that BlueZ already allows wake the PC. The per-controller **Enable wake** switch still controls that controller's BlueZ policy. To undo both changes, restore the controller's previous setting first, then select **Restore Previous Setting** on the adapter.

### Wake through a USB hub

The controller and its USB hub wake settings appear in one row. The hub name and port are shown beneath the controller. Use **Enable wake** for that row. When enabling the physical setting on a shared hub, the Manager asks for confirmation because other devices may be able to wake the PC too.

On a shared hub, turning **Enable wake** off excludes the receiver from BCM's wake logic. The shared hardware may still resume the PC, but that receiver cannot trigger an automatic switch. Wake settings for other controllers, keyboards and mice stay with their respective devices. The row shows **Disabled for this controller** while hardware wake remains enabled on the hub.

**Game Mode after wake** is a separate switch on the same row. Turn it off to keep hardware wake and resume to the current session. Changing **Enable wake** preserves the saved Game Mode preference. Both preferences follow the receiver on the same USB port across USB product ID changes. Turn on the controller once for initial detection if the receiver looks generic in standby. After detection, the same row can stay available when an identified receiver enters standby and keeps its USB port, vendor and serial identity.

If Linux confirms a single-port hub with only the controller attached, **Enable wake** also changes the dedicated hub's hardware wake setting when authorized. **Restore Previous Setting** returns that hub to its recorded policy. USB hardware can reset its wake setting on reconnect or reboot. The BCM exclusion remains saved, and the row reports when hardware wake is still enabled.

### Switch to Game Mode after waking with a controller

The optional **Wake on Controller** setting is off by default. It requires the controller reader, the **Desktop / Game Mode Switch** component and kernel wake reporting. Once enabled, use **Game Mode after wake** on each listed controller or receiver to choose which ones may switch sessions. A switch can close open desktop programs and discard unsaved work.

The controller reader captures the state before logind suspends the PC. It checks kernel wake IRQs, USB device and hub counters, and Bluetooth wake reports first. If the cause remains uncertain, it observes controller connections and physical gamepad button activity for about six seconds after resume. A single wake-enabled Bluetooth controller that was disconnected before suspend can qualify once its physical gamepad input appears. A controller already connected before suspend requires a button press or a new physical gamepad input corroborated by the adapter's wake counter. A competing hardware wake, a competing Bluetooth device or conflicting controller evidence leaves the session unchanged. If the controller consumed the power-on button and the adapter provided no usable evidence, press a gamepad button again shortly after resume.

The panel distinguishes a verified wake from an inference. It shows the last wake decision and whether the switch was requested, Steam started in Gamescope, or Bazzite returned to Desktop Mode during startup. For details, read the journal for the user service `bcm-controller-gamepads.service`. If wake is verified and the PC returns to Desktop Mode, also check the Gamescope session service journal. Bazzite can return to KDE when its short-session recovery is triggered.

With Plasma locked, the Manager requests Game Mode only through the supported Bazzite session switch. The desktop lock stays in place. If that path is unavailable or your login setup requires authentication, the ordinary sign-in flow still applies. [Bazzite's session switch](https://github.com/ublue-os/bazzite/blob/main/system_files/deck/shared/usr/bin/return-to-gamemode) · [BlueZ wake events](https://github.com/bluez/bluez/wiki/MGMT#controller-resume)

### Choose your controller and connection

Start with **Controllers → Wake-on-Controller** and locate the physical controller or receiver under **Recognized Controllers**. If it is missing, expand **Other devices**, compare its name and USB port or Bluetooth pairing, and use **Refresh Devices**. With **Wake on Controller** on, enable **Game Mode after wake** for that row to test the automatic transition. Use **Verify wake** and repeat the hardware check below for each connection you use.

| Controller or connection | Connect and find it | Hardware setting and known limits |
| --- | --- | --- |
| Steam Controller, wireless receiver | Plug in the paired receiver, turn on the controller and look for the Steam Controller or receiver row. | Use **Enable wake** where available, or the hub option if offered. Prior Bazzite journal evidence confirms a wired receiver woke the PC and started Gamescope. |
| Steam Controller, Bluetooth | If the controller firmware supports Bluetooth LE, pair in Desktop Mode and select its Bluetooth row. | Use the device's **Enable wake** and check the adapter if needed. Bluetooth wake for this controller still needs a hardware test. |
| DualShock 4 | Pair in Desktop Mode or attach a USB data cable. Identify the Bluetooth **Wireless Controller** by pairing it with other controllers off. | Use the Bluetooth row or the USB row appropriate to the connection. Prior Bluetooth tests include both successful switches and an early wake that stayed in Plasma. USB wake still needs a hardware test. |
| DualSense | Pair in Desktop Mode or attach a USB data cable, then look for the DualSense row. | Enable wake for the active connection and check the Bluetooth adapter if needed. Bluetooth hardware wake and a successful transition appear in the prior journal. USB wake still needs a hardware test. |
| Xbox Controller, Bluetooth | Pair a Bluetooth-capable model in Desktop Mode and look for its Bluetooth row. | Use **Enable wake** if BlueZ exposes the paired device's control. The original controller's Bluetooth wake remains unverified. |
| Xbox Controller, Xbox Wireless Adapter | Connect the supported adapter, pair the pad through the adapter, then locate the USB receiver while the pad is active. | Linux needs a working driver and a usable wake path for the receiver. Use **Enable wake** on the receiver row. Original Xbox Wireless Adapter wake remains unverified. |
| Wired USB controller | Use a data cable. Connect directly first and look for the name and USB connection. | Use the device's **Enable wake** if Linux exposes it. Test after reconnecting and with your normal hub topology. USB recognition itself does not verify physical wake. |
| Generic Bluetooth controller | Pair in Desktop Mode, confirm the row belongs to the pad, and identify it once with the controller powered on. | Use **Enable wake** if available, then check the adapter. A generic name or a working mapping alone is insufficient evidence of hardware wake. |
| Proprietary 2.4 GHz receiver | Use its matched receiver, connect and turn on the pad once so Linux can enumerate both states. Find its USB port and detected name. | Follow the shared hub procedure if there is no device-level control. A prior test demonstrates this path for one receiver. Other receivers and firmware remain unverified. |
| Any USB controller through a hub | Find the hub name and port in the controller row. | Use **Enable wake** to control the receiver and **Game Mode after wake** to choose whether its wake starts Game Mode. On a shared hub, BCM can exclude the receiver individually while keeping shared hardware wake enabled. |

Driver recognition of an XInput-compatible controller does not verify wake with an original Xbox controller, either over Bluetooth or through the Xbox Wireless Adapter.

### Verify on real hardware

1. Enable the available wake setting and select **Refresh Devices**. With the controller connected, select **Verify wake** on its row. Leave **Wake on Controller** off to test wake alone. To test the session switch too, turn it on and check **Game Mode after wake** for the selected controller.
2. Save your work and make sure you can resume with the PC's power button. For a controller power-on test, turn off the controller before suspending the PC from the desktop. Leave its USB receiver connected.
3. Wait until it is suspended. Try turning on the controller, pressing a button or reconnecting it. Use the power button if the PC stays asleep.
4. Select **Refresh Devices** after resuming. The controller's row shows the wake result and whether the Manager requested or confirmed Game Mode. Repeat with the connection and suspend mode you plan to use.

Some PCs keep the Bluetooth adapter or USB receiver powered during suspend and cut power to it after shutdown. Wake-on-Controller configures suspend wake. Power-on from shutdown and wake from hibernation are outside this feature. Automated tests use simulated devices and never change the PC's power state.

### Device classification

**Recognized Controllers** shows the devices eligible for Wake on Controller. Expand **Other devices** to see **Unclassified Devices** and **Generic Devices**. Both groups show **Disabled** for Wake on Controller, regardless of the hardware wake policy. Open **Classification** on a row to choose **Controller**, **Generic Device** or **Unclassified**. Choose **Automatic** to remove the override. Automatic detection uses BlueZ class and appearance, USB interface and driver information, and Linux joystick inputs. Classification applies only to Wake on Controller.

Use **Generic Device** for an identified non-controller, such as a keyboard or a receiver used only for a mouse. Use **Unclassified** for a device you prefer to exclude while its role is uncertain. Correct an incorrect manual classification with the matching option, or select **Automatic** to restore normal detection.

A USB receiver may be present while all its controllers are off. Classify the receiver as **Controller** if its identity is uncertain and it belongs to a gamepad. A shared receiver still needs controller-specific evidence when its USB wake report could describe another input function. If the receiver exposes only keyboard or mouse events, those events do not count as gamepad activity. A manual **Controller** override admits the device to the wake decision. It does not add a wake capability to the hardware. Overrides are stored across updates. Bluetooth uses the paired device identity. USB uses the device and physical port, including the serial where available. Devices without a unique serial on a different port or in a different USB mode may appear separately.

Choose **Rename** to give a detected controller a name in BCM. Clear the name to restore the detected label. The name belongs to the Manager and leaves the Bluetooth pairing, hardware identity and mapping unchanged.

### Disable or restore wake

Turn off **Enable wake** to disable wake for the device. This removes any USB enable rule created for it. If USB wake was already enabled before the Manager changed it, turning it off applies to the current connection and the kernel may re-enable it on reconnect or reboot.

Choose **Restore Previous Setting** to return to the policy the Manager found before its first change. You can restore a disconnected USB receiver to remove its rule. A Bluetooth controller may stay powered off if BlueZ still knows the pairing. Reconnect its adapter if it is unavailable. Removing Controllers, resetting components or fully uninstalling the Manager also restores managed wake settings. A cleanup diagnostic identifies an unavailable Bluetooth adapter or an externally modified rule that needs attention before removal can finish.

[Steam Game Mode compatibility](GAMEMODE.md)
