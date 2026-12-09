# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. The feature, input method and optional interface checkboxes start clear. Choose the components you want or select **Install All** for the full set of compatible components.
3. Select **Install selected components** and respond to any prompts in Konsole. Follow progress in the **Operation log** above the current page.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Install All** to install compatible missing components in one operation. The preview reports prerequisites that are unavailable, such as a missing Decky Loader. Use **Select All** or **Clear Selection** within a component group to build an individual selection. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Check the operation log for errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin. To deploy the included phone app, select **BCM Remote** under **Optional interfaces**. [BCM Remote guide](bcm_remote.md)

Select **Remote Desktop Streaming** if you want to view and control the active desktop from BCM Remote. It adds BCM Remote when needed. [Remote Desktop Streaming guide](remote_desktop.md)

Select **Clipboard** for text and clipboard commands. **BCM Remote** includes File Transfer and installs its server and web resources automatically. Each component can be installed independently. Use **Install All** for the complete set of features. [File Transfer guide](bcm_remote.md#clipboard--file-transfer) · [Component requirements](dependencies.md)

Configure optional Wake-on-Controller in **Controllers**. A Manager update keeps controller choices for Game Mode and existing USB wake rules. [Wake-on-Controller](controllers.md#wake-on-controller)

## Update an existing installation

To update an installed BCM copy, open **Install & updates → Update the complete Manager** and select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

If the installed Manager fails before updating the components, extract the new release and open its PYZ directly. Choose **Update Installed Manager** from that window to use the updater bundled with the new release.

The update refreshes the KDE app and installed components and keeps your settings. You can reapply the current release or install a newer one from the same channel. Follow any prompts in Konsole. For updates started in the Manager, the terminal closes when the update finishes and the global **Operation log** displays the result for five minutes. If an update is interrupted, correct the reported error and retry.

The updater checks for an active BCM Remote stream before changing the backend. Finish streaming before retrying an update that was deferred. For the first update from an older Manager, launch the updater from the new PYZ to use this check.

BCM Remote applies the new web app automatically when it is safe to reload. Keep using the same paired app and address. The update preserves paired devices, pending invitations, the receive folder, queued files and saved client preferences. [Automatic app updates](bcm_remote.md#automatic-app-updates)

## Remove

Select component checkboxes and choose **Uninstall selected components**. Use **Preview selected removal** to review the changes and **Operation log** to see the result. Shortcuts for removed features become available when you reinstall the feature.

Under **Cleanup & Restore**, choose **Uninstall Manager** to remove installed components and keep profiles, pairings, certificates and copied custom actions. Use **Complete Cleanup** to also erase those files and BCM's pending transfer copies and settings. The files you sent or saved in your receive folder remain in place. Reconnect any unavailable receive volume if cleanup reports a tracked incomplete file there. **Preview Component Reset** keeps the KDE application available and removes its installed components and settings.

Both removal modes remove the permanent executable, owned desktop and autostart entries, launcher links and application icons. They remove the Manager's references from the KDE application menu and ask Plasma to rebuild its index in the current session. Reinstall with **Install KDE Application** to recreate the same application ID and icon.

Review the preview and type the confirmation shown for the selected operation. **Remove Manager-installed dependencies with Complete Cleanup** uses the existing package and service ownership records. It can restore tracked SSH firewall and external service changes and stage removal of Manager-installed RPM layers. Packages with unknown origins and base image packages are retained. The system Bluetooth, NetworkManager and stock ydotool integrations are shared. Cleanup stops the Manager-specific ydotool unit where installed. Reboot Bazzite to complete any staged RPM changes.

Cleanup stops the shared Remote backend, removes its Serve route, restores temporary display and audio state, and reverts Ethernet and controller wake changes where recorded. It restores a verified Manager DNS record if it has not changed elsewhere. DuckDNS subdomains and externally managed DNS records remain with their owner. Failed restoration keeps the record needed for another attempt. Reopen the release package to retry and consult the global **Operation log**. The Manager removes only its own Decky plugin files and plugin-specific data. Decky Loader is shared even if an earlier Manager workflow initially helped install it. Both removals preserve the loader service, enablement, Steam integration, other plugins and their settings. Bazzite Portal reports installation state. Check Decky in Steam's Quick Access menu and open another plugin to verify operation. External Sunshine runtimes and original imported scripts remain in place. [Decky verification and recovery](decky_loader.md) · [Steam Game Mode compatibility](GAMEMODE.md)
