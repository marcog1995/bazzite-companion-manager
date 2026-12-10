# Desktop Manager

**Dashboard** shows whether the KDE application is installed. **Manager services** lists the components managed by the app. **System dependencies** lists services provided by Bazzite and by the desktop session. If a capability has an active provider, the Dashboard hides its inactive alternative. D-Bus appears once, with separate system and user statuses when they differ.

Use **Refresh status** after changing the installation in Konsole. **Diagnostics → Run checks** reports the status of each detected unit. **Install & updates** controls which editors and actions are available. The optional LAN service and controller readers can run after the desktop window closes.

The Manager starts maximized by default and follows the desktop light or dark preference. The sidebar highlights the current page. The native window normally keeps a minimum of 860 × 600 logical pixels, with a lower limit when the screen work area is smaller. Independent cards share a row when there is room. At smaller window widths the page uses fewer columns and keeps editors, display previews and logs readable. The **Operation Log** appears above the current page and can be dismissed.

## Keyboard shortcuts

Install keyboard support and the feature you want to control. In **Action Aliases & SSH**, give the target an alias. In **Keyboard shortcuts**, add a shortcut and choose an action. Its name follows the action until you edit it. Select a letter or F1–F12 with two or three of Ctrl, Alt and Shift. Enable the shortcut and save. The listener reloads saved changes automatically. Check overlap warnings against KDE global shortcuts if another application also responds.

Use **Export keyboard** to back up your shortcuts before restoring defaults.

## Audio, Steam and system actions

| Feature | What you can do |
| --- | --- |
| Audio and media | Cycle the output or microphone, adjust volume, mute, pause playback or change tracks. Use a display profile to select audio together with a screen layout. |
| Steam | Refresh the Steam interface, close the current game, restart Steam or restart its Gamescope session. Game Mode recovery actions require an identifiable active session. |
| Session | Switch between Plasma and Game Mode on supported Bazzite images. A session change can close the current game or application. |
| System and power | Control Wi-Fi and Bluetooth, suspend, reboot or power off. Restarting the display manager requires the separately installed authorization and ends the graphical session. |
| Clipboard | Use BCM Remote, SSH commands or configured shortcuts to copy, paste or send text. Focus the intended field before pasting. |

## Actions Test

Open **Actions Test** to preview the command for a registered action. Running the action affects the current PC session. Review the confirmation shown for disruptive commands. **Action Aliases & SSH** shows the saved alias or full command for each installed action.

## Shortcut reference

Open **Shortcut reference** to preview saved shortcuts. Select one or more installed control methods and use **Download selected PDF** to export their shortcuts together.

## File Transfer

Install **BCM Remote** to enable **File Transfer**. Under **Receive Files**, select **Choose Folder** to use an existing writable receive folder or **Open Folder** to see completed files. Under **Send Files**, select **Choose Files**, check the list, choose a paired recipient and select **Send Files**. Only paired devices with File Transfer permission appear as recipients.

[File Transfer and browser downloads](bcm_remote.md#file-transfer) · [Steam Game Mode compatibility](GAMEMODE.md)


## Manager Settings

**Installed Components** groups System Features, Additional Interfaces and Input Methods. Each group shows what is installed and what is enabled. Disabling a feature keeps its configuration and blocks its operations across BCM. Open **Install & updates** from this group to install, repair or remove packages.

Choose **System Default**, **Light**, or **Dark** under **Appearance**. The change applies immediately in the Manager. It keeps the KDE theme and BCM Remote's appearance independent. Use **Start maximized** to choose how the native window opens. **Reset Appearance** restores these two preferences. KDE and the compositor decide where to place windows and native file dialogs.

Use the switch beside BCM Remote, Controller Input or Keyboard Shortcuts to pause or resume that feature. Open **BCM Remote features** to manage Remote Input, Remote Desktop, remote Clipboard and File Transfer independently. BCM Remote closes capture and restores displays before stopping. Finish any active file transfers first. **Diagnostics** provides the detailed service and dependency status.

You can configure **Wake-on-LAN (Ethernet)** here when BCM Remote is absent. If BCM Remote is installed, its connection page shows the Ethernet settings alongside paired devices.

**File storage** controls the expiry of future outgoing offers. Seven days is the default. **Clear Temporary Files** cancels waiting outgoing offers and removes their staging copies. It leaves source files, received files and already saved downloads in place. The button is separate from **Clear Activity**.

## Transfer Activity and live updates

**Dashboard** shows connection status, paired devices, installed services and the latest transfer activity. Its three recent entries update automatically from the same queue as **File Transfer**, including activity from BCM Remote. The file page also lists every active or waiting file. **Clear Activity** clears the recent display while preserving the queue. Later events can appear again for a file that remains active.

The Manager listens for changes to pairing, device permissions, saved profiles, mappings, aliases and transfers while visible. Hardware events refresh the relevant display and controller sections. A bounded fallback rechecks service and connection status. Unsaved fields remain in the open editor.

## Guides

Open **Guides** to read the public manual inside the Manager. Use **Guide** at the top of any page to open the relevant topic. The index and search cover setup, permissions, controllers, shortcuts, profiles, audio, file exchange, streaming, maintenance and troubleshooting. Selecting a guide opens it at the top. Selecting a heading takes you straight to that section. You can select and copy commands. Wide tables and code blocks scroll within the guide when needed. The standalone PYZ contains the manual for offline use. Optional external links can open the system browser.
