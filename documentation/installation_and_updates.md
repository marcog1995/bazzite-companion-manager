# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose the features, input methods and optional interfaces you want.
3. Select **Install selected components** and respond to any prompts in Konsole. Follow progress in the **Operation log** above the current page.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Install All** to install compatible missing components in one operation. The preview reports prerequisites that are unavailable, such as a missing Decky Loader. Use **Select All** or **Clear Selection** within a component group to build an individual selection. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Check the operation log for errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin. To deploy the included phone app, select **BSM Remote** under **Optional interfaces**. [BSM Remote guide](bsm_remote.md)

Select **Remote Desktop Streaming** separately if you want to view and control the active desktop from the locally hosted phone app. [Remote Desktop Streaming guide](remote_desktop.md)

Configure optional Wake-on-Controller in **Controllers**. A Manager update keeps controller choices for Game Mode and existing USB wake rules. [Wake-on-Controller](controllers.md#wake-on-controller)

## Update an existing installation

In **Install & updates → Update the complete Manager**, select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

If the installed Manager fails before updating the components, extract the new release and open its PYZ directly. Choose **Update Installed Manager** from that window to use the updater bundled with the new release.

The update refreshes the KDE app and installed components and keeps your settings. You can reapply the current release or install a newer one from the same channel. Follow any prompts in Konsole. For updates started in the Manager, the terminal closes when the update finishes and the global **Operation log** displays the result for five minutes. If an update is interrupted, correct the reported error and retry.

After updating an installed BSM Remote, reopen the phone app and select **Settings → Install update** when offered. Your pairings and saved local edits remain available. [BSM Remote guide](bsm_remote.md)

The update replaces the earlier browser editor with BSM Remote. An existing HTTPS configuration and compatible paired devices are carried over. Users of the previous password-based browser login pair from the Manager using a device token. When upgrading the earlier experimental build that issued the same kind of device token on HTTP and HTTPS, create a new pairing for those devices. The unified backend can preserve tokens that already record their connection scope. The previous experimental HTTP URL keeps its port on the same LAN address. The updater carries the active connection into the independent connection settings. Previously saved Local HTTPS settings remain available. It attempts to move an active native Tailscale connection to Serve and verifies the new listener before retiring the previous certificate copy.

## Remove

Select component checkboxes and choose **Uninstall selected components**. Use **Preview selected removal** to review the changes and **Operation log** to see the result. Shortcuts for removed features become available when you reinstall the feature.

Under **Cleanup & Restore**, choose **Uninstall Manager** to remove installed components and keep profiles, pairings, certificates and copied custom actions. Use **Complete Cleanup** to also erase those files. **Preview Component Reset** keeps the KDE application available and removes its installed components and settings.

Review the preview and type the confirmation shown for the selected operation. **Remove Manager-installed dependencies with Complete Cleanup** uses the existing package and service ownership records. It can restore tracked SSH firewall and external service changes and stage removal of Manager-installed RPM layers. Packages with unknown origins, base image packages and shared services are retained. Reboot Bazzite to complete any staged RPM changes.

Cleanup stops the shared Remote backend, removes its Serve route, restores temporary display and audio state, and reverts Ethernet and controller wake changes where recorded. It restores a verified Manager DNS record if it has not changed elsewhere. DuckDNS subdomains and externally managed DNS records remain with their owner. Failed restoration keeps the record needed for another attempt. Reopen the release package to retry and consult the global **Operation log**. Decky Loader, Steam, KDE, external Sunshine runtimes and original imported scripts remain in place.
