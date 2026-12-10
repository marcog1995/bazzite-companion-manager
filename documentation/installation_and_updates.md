# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. The checkboxes start clear. Choose the packages and input methods you want, or select **Install All** for all compatible items.
3. Select **Install or repair selection** and respond to any prompts in Konsole. Follow progress in the **Operation log** above the current page.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Install All** to install compatible missing components in one operation. The preview reports prerequisites that are unavailable, such as a missing Decky Loader. Use **Select All** and **Clear** to build a selection. The controls next to each category affect only that category. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Check the operation log for errors encountered during restoration.

- **System Features** installs local Clipboard, System Audio, Display & HDR, power, session, Steam and system controls together. Enable or disable individual features in **Manager Settings → Installed Components**. BCM keeps their settings and dependencies.
- **Additional Interfaces** offers **BCM Remote** and the **Decky Plugin** separately. BCM Remote includes [Remote Desktop Streaming](remote_desktop.md), [Remote Input](remote_input.md), [File Transfer](bcm_remote.md#file-transfer) and remote Clipboard. Decky requires an existing Decky Loader.
- **Input Methods** offers **Controller Input**, **Keyboard Shortcuts** and **SSH Commands**. Install and enable them independently. A shortcut for a disabled feature remains saved until you enable its target again.

The installer resolves dependencies for each selection. Local and remote Clipboard share the host tools they use, and the same ydotool daemon can serve Clipboard and Remote Input. See [Component requirements](dependencies.md).

Configure optional Wake-on-Controller in **Controllers**. A Manager update keeps controller choices for Game Mode and existing USB wake rules. [Wake-on-Controller](controllers.md#wake-on-controller)

## Update an existing installation

To update an installed BCM copy, open **Install & updates → Update the complete Manager** and select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

If the installed Manager fails before updating the components, extract the new release and open its PYZ directly. Choose **Update Installed Manager** from that window to use the updater bundled with the new release.

The complete update refreshes the KDE app and installed packages and keeps your settings. A previously installed BCM Remote receives the complete Remote bundle. To repair or update just one package from the open Manager build, select only that package and choose **Install or repair selection**. You can reapply the current release or install a newer one from the same channel. Follow any prompts in Konsole. For updates started in the Manager, the terminal closes when the update finishes and the global **Operation log** displays the result for five minutes. If an update is interrupted, correct the reported error and retry.

The updater checks for an active BCM Remote stream before changing the backend. Finish streaming before retrying an update that was deferred. For the first update from an older Manager, launch the updater from the new PYZ to use this check.

BCM Remote applies the new web app automatically when it is safe to reload. Keep using the same paired app and address. The update preserves paired devices, pending invitations, the receive folder, queued files and saved client preferences. [Automatic app updates](bcm_remote.md#automatic-app-updates)

## Remove

Select packages and expand **Remove selected packages**. Use **Preview removal** to review the plan, then choose **Remove selection**. Shortcuts for removed features become available again after reinstallation. Removing BCM Remote preserves saved pairings, certificates and file transfers. Selective removal keeps package dependencies in place. Complete Cleanup can remove verified BCM owned RPM layers.

Under **Cleanup & Restore**, choose **Uninstall Manager** to remove installed components and keep profiles, pairings, certificates and copied custom actions. Use **Complete Cleanup** to also erase those files and BCM's pending transfer copies and settings. The files you sent or saved in your receive folder remain in place. Reconnect any unavailable receive volume if cleanup reports a tracked incomplete file there. **Preview Component Reset** keeps the KDE application available and removes its installed components and settings.

Both removal modes remove the permanent executable, owned desktop and autostart entries, launcher links and application icons. They remove the Manager's references from the KDE application menu and ask Plasma to rebuild its index in the current session. Reinstall with **Install KDE Application** to recreate the same application ID and icon.

Review the preview and type the confirmation shown for the selected operation. **Remove Manager-installed dependencies with Complete Cleanup** uses the existing package and service ownership records. It can restore tracked SSH firewall and external service changes and stage removal of Manager-installed RPM layers. Packages with unknown origins and base image packages are retained. The system Bluetooth, NetworkManager and stock ydotool integrations are shared. Cleanup stops the Manager-specific ydotool unit where installed. If an owned BCM service fails to stop, cleanup keeps its dependencies for a retry. Reboot Bazzite to complete any staged RPM changes.

Cleanup stops the shared Remote backend, removes its Serve route, restores temporary display and audio state, and reverts Ethernet and controller wake changes where recorded. It restores a verified Manager DNS record if it has not changed elsewhere. DuckDNS subdomains and externally managed DNS records remain with their owner. Failed restoration keeps the record needed for another attempt. Reopen the release package to retry and consult the global **Operation log**. The Manager removes only its own Decky plugin files and plugin-specific data. Decky Loader is shared even if an earlier Manager workflow initially helped install it. Both removals preserve the loader service, enablement, Steam integration, other plugins and their settings. Bazzite Portal reports installation state. Check Decky in Steam's Quick Access menu and open another plugin to verify operation. External Sunshine runtimes and original imported scripts remain in place. [Decky verification and recovery](decky_loader.md) · [Steam Game Mode compatibility](GAMEMODE.md)
