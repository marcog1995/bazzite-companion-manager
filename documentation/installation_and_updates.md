# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose the features, input methods and optional interfaces you want.
3. Select **Install selected components** and respond to any prompts in Konsole. After it closes, check the **Operation log** in **Install & updates**.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Install All** to install compatible missing components in one operation. The preview reports prerequisites that are unavailable, such as a missing Decky Loader. Use **Select All** or **Clear Selection** within a component group to build an individual selection. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Check the operation log for errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin. To deploy the included phone app, select **BSM Remote** under **Optional interfaces**. [BSM Remote guide](bsm_remote.md)

Select **Remote Desktop Streaming** separately if you want to view and control the active desktop from the locally hosted phone app. [Remote Desktop Streaming guide](remote_desktop.md)

Configure optional Wake-on-Controller in **Controllers**. A Manager update keeps controller choices for Game Mode and existing USB wake rules. [Wake-on-Controller](controllers.md#wake-on-controller)

## Update an existing installation

In **Install & updates → Update the complete Manager**, select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

If the installed Manager fails before updating the components, extract the new release and open its PYZ directly. Choose **Update Installed Manager** from that window to use the updater bundled with the new release.

The update refreshes the KDE app and installed components and keeps your settings. You can reapply the current release or install a newer one from the same channel. Follow any prompts in Konsole. For updates started in the Manager, the terminal closes when the update finishes and **Install & updates → Operation log** displays the result for five minutes. If an update is interrupted, correct the reported error and retry.

After updating an installed BSM Remote, reopen the phone app and select **Settings → Install update** when offered. Your pairings and saved local edits remain available. [BSM Remote guide](bsm_remote.md)

The update replaces the earlier browser editor with BSM Remote. An existing HTTPS configuration and compatible paired devices are carried over. Users of the previous password-based browser login pair from the Manager using a device token. When upgrading the earlier experimental build that issued the same kind of device token on HTTP and HTTPS, create a new pairing for those devices. The unified backend can preserve tokens that already record their connection scope. The previous experimental HTTP URL keeps its port on the same LAN address. The updater carries the active connection into the independent connection settings. Previously saved Local HTTPS settings remain available. It attempts to move an active native Tailscale connection to Serve and verifies the new listener before retiring the previous certificate copy.

## Remove

Select component checkboxes and choose **Uninstall selected components**. Use **Preview selected removal** to review the changes and **Operation log** to see the result. Shortcuts for removed features become available when you reinstall the feature.

Under **Cleanup & Restore**, choose **Reset Components** to remove managed components and settings but keep the KDE application, or **Uninstall Everything** to remove the application and managed files as well. These operations require confirmation and do not remove unrelated applications, Steam, KDE or Decky Loader.

Removing **Controllers**, resetting components or uninstalling the Manager restores managed controller wake settings and removes its USB wake rules. Removing **BSM Remote**, resetting components or uninstalling the Manager also restores the Ethernet wake settings it changed. A full uninstall continues with independent cleanup if a controller, service or package cannot be removed. The operation log lists anything kept for retry. Reopen the release package to retry after resolving the reported issue.

### Remove Installed Dependencies and External Services

**Uninstall Everything** normally keeps system packages and external services. To undo changes made by the Manager, select **Remove Installed Dependencies and External Services** before previewing the full uninstall. Review the files, services and RPM layers, then confirm. Konsole handles any administrator prompts. Native Bazzite packages and known pre-existing layers are kept. For older packages of unknown origin, Konsole offers a separate confirmation. Press Enter to keep them. Reboot after RPM changes are staged.

The cleanup removes the app’s local certificate and DNS files, its BSM Serve route and its own services. The optional external cleanup can restore recorded SSH, firewall, ydotool and Tailscale service changes. Tailscale used for other detected routes or network features is kept. Existing certificates, external ACME accounts and unrelated firewall rules stay in place. Selective component removal keeps system dependencies available to other components.
