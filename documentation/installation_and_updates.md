# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose the features, input methods and optional interfaces you want.
3. Select **Install selected components**. Review the operations in Konsole and provide your password only when prompted.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Select All** or **Clear Selection** within any component group. **Preview** is optional. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed and finish the installation afterward.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Konsole reports any errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin.

## Update an existing installation

In **Install & updates → Update the complete Manager**, select the release ZIP or standalone PYZ. You can also open the new PYZ and choose **Update Installed Manager**, or run it with `--update` in Konsole.

The update refreshes the KDE app and installed components and keeps your settings. You can reapply the current release or install a newer one from the same channel. Check the result in Konsole. If an update is interrupted, correct the reported error and retry.

## Remove

Select component checkboxes and choose **Uninstall selected components** to remove only those components. A preview is optional. Stored shortcuts can be reused if a feature is reinstalled. A feature referenced by a shortcut may be removed; that shortcut will not work until the feature returns.

Under **Cleanup & Restore**, choose **Reset Components** to remove managed components and settings but keep the KDE application, or **Uninstall Everything** to remove the application and managed files as well. These operations require confirmation and do not remove unrelated applications, Steam, KDE or Decky Loader.
