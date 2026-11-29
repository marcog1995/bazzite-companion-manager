# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose **Features**, **Input methods** and optional **LAN Web / Decky** interfaces. The preferred controller is configured under **Controller shortcuts**, not during installation.
3. Select **Install selected components**. Review the operations in Konsole and provide your password only when prompted.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Select All** or **Clear Selection** within any component group. **Preview** is optional. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed and finish the installation afterward.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Konsole reports any errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin.

## Update

1. Open the installed Manager from the KDE application menu.
2. Select **Install & updates → Update Manager**.
3. Choose a **newer complete release ZIP** from any folder and confirm.
4. Watch Konsole for the result. The Manager reloads the updated interface when installation succeeds.

The updater replaces the existing KDE application and refreshes all installed components, including Decky and LAN Web. It keeps your profiles, aliases, scripts and service paths. Download release ZIPs only from a trusted source.

## Remove

Select component checkboxes and choose **Uninstall selected components** to remove only those components. A preview is optional. Stored shortcuts can be reused if a feature is reinstalled. A feature referenced by a shortcut may be removed; that shortcut will not work until the feature returns.

Under **Cleanup & Restore**, choose **Reset Components** to remove managed components and settings but keep the KDE application, or **Uninstall Everything** to remove the application and managed files as well. These operations require confirmation and do not remove unrelated applications, Steam, KDE or Decky Loader.
