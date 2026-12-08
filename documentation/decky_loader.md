# Decky Loader — Controller shortcuts

1. Install **Controllers** and **Decky Loader Plugin** from **Install & updates** in the KDE Manager. Decky Loader must already be installed.
2. Open Decky in Steam Game Mode and choose **Bazzite Companion Manager**.
3. Open **View Mappings** to see saved shortcuts, including disabled ones. Scroll with D-pad up/down or touch. Change controller profiles with L1/R1 (LB/RB), D-pad left/right or the two arrows beside the controller name. Press B or Circle to go back.
4. Choose **Open Mapping Editor** to add or edit shortcuts. A new shortcut uses the chosen action's name until you edit it. Select **Save changes** to apply your edits.

Both pages open on **Preferred Controller** from the KDE Manager. Switch profiles using the navigation controls in each page. An in-progress editor draft remains available when returning from a picker. Changing profiles in Decky leaves the saved preference intact.

Both **Uninstall Manager** and **Complete Cleanup** remove the BCM plugin files and preserve Decky Loader, its active and enabled state, Steam integration and other plugins. If the plugin is currently open, Decky can keep its existing entry in memory until its next startup. For immediate removal from an active Decky session, use Decky's own uninstall action for **Bazzite Companion Manager** before running the Manager cleanup.

If Decky is absent from Steam's Quick Access menu, use `systemctl status plugin_loader.service` in Desktop Mode and inspect `journalctl -b -u plugin_loader.service`. Use `--user` on those commands if Decky was installed as a user service. If the service is inactive and its unit is installed, an authorized administrator can start that existing service with `sudo systemctl start plugin_loader.service` (or `systemctl --user start plugin_loader.service`). If it is already active, return to Game Mode through the normal session controls and check whether the Steam frontend attaches. Keep `~/homebrew/plugins`, `~/homebrew/settings` and the global loader configuration in place. A live Quick Access check and opening another plugin verify more than Bazzite Portal's installation status. [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader)

[Steam Game Mode compatibility](GAMEMODE.md)
