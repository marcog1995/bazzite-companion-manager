# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose the features, input methods and optional interfaces you want.
3. Select **Install selected components** and respond to any prompts in Konsole. After it closes, check the **Operation log** in **Install & updates**.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Select All** or **Clear Selection** within any component group. **Preview selected components** shows what will be installed. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed and finish the installation afterward.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Check the operation log for errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin.

Configure optional Wake-on-Controller in **Controllers** or Wake-on-LAN in **LAN Web**. A Manager update keeps saved wake settings, including existing controller device rules and Ethernet profiles. [Wake-on-Controller](controllers.md#wake-on-controller) · [Wake-on-LAN](lan_web.md#wake-on-lan)

## Update an existing installation

In **Install & updates → Update the complete Manager**, select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

The update refreshes the KDE app and installed components and keeps your settings. You can reapply the current release or install a newer one from the same channel. Check the result in Konsole. If an update is interrupted, correct the reported error and retry.

## Remove

Select component checkboxes and choose **Uninstall selected components**. Use **Preview selected removal** to review the changes and **Operation log** to see the result. Shortcuts for removed features become available when you reinstall the feature.

Under **Cleanup & Restore**, choose **Reset Components** to remove managed components and settings but keep the KDE application, or **Uninstall Everything** to remove the application and managed files as well. These operations require confirmation and do not remove unrelated applications, Steam, KDE or Decky Loader.

Removing **Controllers**, resetting components or uninstalling the Manager restores managed wake settings and removes its USB wake rules. If BlueZ cannot reach a Bluetooth adapter with a saved wake setting, reconnect the adapter and retry cleanup.

Reset and full uninstall restore the Wake-on-LAN settings the Manager changed in NetworkManager Ethernet profiles.
