# Bazzite Shortcuts Manager

![Bazzite Shortcuts Manager icon](assets/bsm-icon.png)

Use a keyboard chord, controller combination or SSH command to run the same action on Bazzite. Configure shortcuts in KDE Plasma, consult or edit controller mappings in Steam Game Mode with Decky Loader, or use the optional LAN interface from a browser. Install only the action modules and input methods you use.

## Start in Desktop Mode

1. Get the official package from the `stable` distribution. Extract the release ZIP and open its Manager `.pyz` as your desktop user. In Konsole you can also run `python3` followed by the path to the file.
2. Open **Install & updates**, make a selection and use **Preview** to see dependencies. Choose **Install selected components** and follow the prompts in Konsole.
3. Choose **Install KDE Application** to add the permanent menu entry. Open **Action aliases** to name an action, then assign it in the keyboard or controller editor.

For an existing installation, open the incoming stable package and use **Update Installed Manager**. The updater refreshes the installed components and keeps personal settings. [Installation, migration and removal](documentation/installation_and_updates.md)

## Guides

| Task | Guide |
| --- | --- |
| Check host and component requirements | [Dependencies](documentation/dependencies.md) |
| Configure keys and use Steam or system actions | [Desktop Manager](documentation/desktop.md) |
| Create button combinations or choose a preferred controller | [Controllers](documentation/controllers.md) |
| Capture a layout and restore its audio output | [Displays and audio](documentation/displays_and_audio.md) |
| Use short commands or import a script | [SSH and aliases](documentation/action_aliases.md) · [Custom actions](documentation/custom_actions.md) |
| Control the PC from a phone | [iPhone and iPad](documentation/ios_ssh.md) · [Android](documentation/android_ssh.md) · [LAN Web](documentation/lan_web.md) |
| View and edit mappings during a game | [Decky Loader](documentation/decky_loader.md) |
| Back up settings, export a PDF or diagnose a failure | [Configuration and PDF](documentation/configuration_files.md) · [Troubleshooting](documentation/maintenance.md) |

## Build from source

Run `python3 build_release.py` in the stable checkout. The executable is written to the checkout and the release ZIP to its parent directory. Both are validated against the release metadata. Use `python3 sources/__main__.py` to launch the current sources. [Release notes](changelog.md)
