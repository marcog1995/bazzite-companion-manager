# Installation and updates

## Install

1. Extract the release ZIP and open its `.pyz` file in KDE Plasma.
2. Open **Install & updates**. Choose **Features**, **Input methods** and optional **LAN Web / Decky** interfaces. The preferred controller is configured under **Controller shortcuts**, not during installation.
3. Select **Install selected components**. Review the operations in Konsole and provide your password only when prompted.
4. Select **Install KDE Application** to create a permanent application and menu entry. Downloaded files may then be deleted.

Use **Select All** or **Clear Selection** within any component group. **Preview** is optional. If a system package is staged with `rpm-ostree`, restart Bazzite when instructed and finish the installation afterward.

The installer checks the entire selection before applying changes. If an installation step fails, it stops and restores the previous component files and service settings. Konsole reports any errors encountered during restoration.

Decky Loader must be installed separately before selecting its plugin.

## Update or migrate an existing installation

Use packages from the official `stable` distribution. Updates are selected locally. In **Install & updates → Update the complete Manager**, choose a stable release ZIP or its standalone PYZ. A repository ZIP from the stable branch also works when it contains a single Manager executable. Confirm and check the result in Konsole.

For the first move to stable, **open the incoming stable PYZ** and choose **Update Installed Manager**, or run the file with `--update` in Konsole. This runs the new updater even if the installed Manager uses a different version series. It refreshes the permanent launcher and the modules already installed, including Decky and LAN Web. Saved mappings, aliases, credentials, imported scripts and profiles stay in their managed locations. An interrupted update can be retried after correcting the error reported in Konsole.

Stable releases use major.minor.patch numbering. You can reapply the same release. Once on stable, the updater rejects a lower stable version or a package from another channel.

## Remove

Select component checkboxes and choose **Uninstall selected components** to remove only those components. A preview is optional. Stored shortcuts can be reused if a feature is reinstalled. A feature referenced by a shortcut may be removed; that shortcut will not work until the feature returns.

Under **Cleanup & Restore**, choose **Reset Components** to remove managed components and settings but keep the KDE application, or **Uninstall Everything** to remove the application and managed files as well. These operations require confirmation and do not remove unrelated applications, Steam, KDE or Decky Loader.
