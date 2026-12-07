# Bazzite Shortcuts Manager

![Bazzite Shortcuts Manager icon](assets/bsm-icon.png)

Use a keyboard chord, controller combination or SSH command to run the same action on Bazzite. Configure shortcuts in KDE Plasma, consult or edit controller mappings in Steam Game Mode with Decky Loader, or control your PC from a phone or desktop browser with **BSM Remote**. Install only the action modules and input methods you use.

Install **BSM Remote** from **Optional interfaces** to edit shortcuts and control this PC from a phone or desktop browser (Instant LAN HTTP or HTTPS with token pairing). [BSM Remote guide](documentation/bsm_remote.md)

Wake compatible PCs from suspend with a controller. [Wake-on-Controller](documentation/controllers.md#wake-on-controller)

## Start in Desktop Mode

1. Download the standalone `.pyz` from the repository root or extract it from a published release ZIP. Open it as your desktop user, or run it with `python3` in Konsole. [GitHub Releases](https://github.com/marcog1995/bazzite-shortcuts-manager/releases)
2. Open **Install & updates**, select your components and use **Preview selected components** to check dependencies. Choose **Install selected components** and follow the prompts in Konsole.
3. Choose **Install KDE Application** to add the permanent menu entry. Open **Action aliases** to name an action, then assign it in the keyboard or controller editor.

For an existing installation, open the new PYZ and choose **Update Installed Manager**. [Installation, updates and removal](documentation/installation_and_updates.md)

[User guide](documentation/readme.md) · [Release notes](changelog.md)

## Build from source

With Python 3 and ImageMagick installed, run `python3 build_release.py` from the repository root. The build writes the executable to the checkout and the release ZIP to its parent directory, then validates both. Use `python3 sources/__main__.py` to launch the current sources. [Development checks](documentation/maintenance.md#development-checks)
