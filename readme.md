# Bazzite Shortcuts Manager

![Bazzite Shortcuts Manager icon](assets/bsm-icon.png)

Use a keyboard chord, controller combination or SSH command to run the same action on Bazzite. Configure shortcuts in KDE Plasma, consult or edit controller mappings in Steam Game Mode with Decky Loader, or use the optional LAN interface from a browser. Install only the action modules and input methods you use.

Wake compatible PCs from suspend with a controller or a Wake-on-LAN Magic Packet. [Wake-on-Controller](documentation/controllers.md#wake-on-controller) · [Wake-on-LAN](documentation/lan_web.md#wake-on-lan)

## Start in Desktop Mode

1. Download the latest stable package. Extract the release ZIP and open the `.pyz` as your desktop user, or run it with `python3` in Konsole. [GitHub Releases](https://github.com/marcog1995/bazzite-shortcuts-manager/releases/latest)
2. Open **Install & updates**, select your components and use **Preview selected components** to check dependencies. Choose **Install selected components** and follow the prompts in Konsole.
3. Choose **Install KDE Application** to add the permanent menu entry. Open **Action aliases** to name an action, then assign it in the keyboard or controller editor.

For an existing installation, open the new PYZ and choose **Update Installed Manager**. [Installation, updates and removal](documentation/installation_and_updates.md)

[User guide](documentation/readme.md) · [Release notes](changelog.md)

## Build from source

Run `python3 build_release.py` from the repository root. The build writes the executable to the checkout and the release ZIP to its parent directory, then validates both against the release metadata. Use `python3 sources/__main__.py` to launch the current sources and `python3 -m unittest discover -s tests` to run the regression checks.
