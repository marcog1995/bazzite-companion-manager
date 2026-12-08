# Desktop Manager

**Overview** shows whether the KDE application is installed. **Manager services** lists the components managed by the app. **System dependencies** lists services provided by Bazzite and by the desktop session. If a capability has an active provider, the Overview hides its inactive alternative. D-Bus appears once, with separate system and user statuses when they differ.

Use **Refresh status** after changing the installation in Konsole. **Diagnostics & docs → Run checks** reports the status of each detected unit. **Install & updates** controls which editors and actions are available. The optional LAN service and controller readers can run after the desktop window closes.

The Manager opens maximized. You can restore and resize the window with the usual Plasma controls.

## Keyboard shortcuts

Install keyboard support and the feature you want to control. In **Action aliases**, give the target an alias. In **Keyboard shortcuts**, add a shortcut and choose an action. Its name follows the action until you edit it. Select a letter or F1–F12 with two or three of Ctrl, Alt and Shift. Enable the shortcut and save. The listener reloads saved changes automatically. Check overlap warnings against KDE global shortcuts if another application also responds.

Use **Export keyboard** to back up your shortcuts before restoring defaults.

## Audio, Steam and system actions

| Feature | What you can do |
| --- | --- |
| Audio and media | Cycle the output or microphone, adjust volume, mute, pause playback or change tracks. Use a display profile to select audio together with a screen layout. |
| Steam | Refresh the Steam interface, close the current game, restart Steam or restart its Gamescope session. Game Mode recovery actions require an identifiable active session. |
| Session | Switch between Plasma and Game Mode on supported Bazzite images. A session change can close the current game or application. |
| System and power | Control Wi-Fi and Bluetooth, suspend, reboot or power off. Restarting the display manager requires the separately installed authorization and ends the graphical session. |
| Clipboard | Copy a selection, paste the PC clipboard or send remote text into the focused application. Focus the intended field first. |

Open **Actions Test** to preview the command for a registered action. Running the action affects the current PC session. Review the confirmation shown for disruptive commands. The **SSH Commands** page lists full commands and assigned aliases for the installed modules.

[Steam Game Mode compatibility](GAMEMODE.md)
