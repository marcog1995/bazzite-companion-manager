# Decky Loader — Controller shortcuts

1. Install **Controllers** and **Decky Loader Plugin** from **Install & updates** in the KDE Manager. Decky Loader must already be installed.
2. Open Decky in Steam Game Mode and choose **Bazzite Shortcuts Manager**.
3. Open **View Mappings** to see saved shortcuts, including disabled ones. Scroll with D-pad up/down or touch. Change controller profiles with L1/R1 (LB/RB), D-pad left/right or the two arrows beside the controller name. Press B or Circle to go back.
4. Choose **Open Mapping Editor** to add or edit shortcuts. A new shortcut uses the chosen action's name until you edit it. Select **Save changes** to apply your edits.

Both mapping pages start with the first connected recognized physical controller reported by Linux. Decky uses the oldest udev initialization timestamp available for each controller family. Where no timestamp is available, family order is Steam Controller, DualSense, DualShock 4, then Xbox. Steam Input virtual mirrors are ignored. If no physical controller can be identified, Decky uses **Preferred Controller** from the KDE Manager. This preference and any open edits stay independent of controller connections. Manual selection stays available in each page.

This one-shot detection uses the Manager's installed Linux readers. The Steamworks Steam Input API requires an initialized app and its own frame updates. Gamescope provides the compositor and the Decky navigation handles buttons. Neither supplies the connection order used by this feature. [Steam Input API](https://partner.steamgames.com/doc/api/ISteamInput) · [Gamescope](https://github.com/ValveSoftware/gamescope)

### Initial controller selection

**View Mappings** and **Open Mapping Editor** detect the physical controller when opened. BlueZ Bluetooth gamepads can use Linux UHID. Steam Input virtual mirrors are excluded. If several supported controllers are connected, the oldest udev initialization timestamp takes precedence. Ties and missing timestamps use a stable family order. The original connection order may be unavailable after a driver or receiver reset. If recognition is unavailable, the plugin uses **Preferred Controller** without changing the saved preference or mappings. The selection stays in place during editing.
