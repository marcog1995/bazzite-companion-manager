# Bazzite Companion Manager

![Bazzite Companion Manager icon](assets/bcm-icon.png)

Bazzite Companion Manager (BCM) is an independent community tool for managing, automating and remotely controlling a Bazzite PC. The KDE desktop app includes an offline manual and brings together system actions, display profiles, audio devices and controller mappings. Run actions from keyboard or controller shortcuts, custom commands or SSH. The optional Decky plugin provides controller mapping controls in Steam Game Mode.

- **BCM Remote** pairs trusted browsers for configuration, actions, clipboard and file transfers. Local HTTP, Local HTTPS and Tailscale HTTPS can run at the same time. [BCM Remote guide](documentation/bcm_remote.md)
- **Remote Desktop Streaming** adds a Sunshine and WebRTC viewer with adaptive display settings and keyboard, mouse and touch input. [Remote Desktop Streaming](documentation/remote_desktop.md)
- **Wake on Controller and Wake on LAN** help compatible hardware wake from suspend. Configure per-controller wake and Game Mode preferences in the desktop app. [Wake on Controller](documentation/controllers.md#wake-on-controller) · [Wake on LAN](documentation/bcm_remote.md#wake-on-lan)
- **Desktop Mode and Game Mode** support different sets of actions and display options. [Game Mode compatibility](documentation/GAMEMODE.md)

## Start in Desktop Mode

1. Use the standalone `.pyz` or extract it from the supplied release ZIP. This checkout builds **BCM 1.0.6**. Open it as your desktop user, or run it with `python3` in Konsole. [Project on GitHub](https://github.com/marcog1995/bazzite-companion-manager)
2. Open **Install & updates**, select your components and use **Preview selected components** to check dependencies. Choose **Install selected components** and follow the prompts in Konsole.
3. Choose **Install KDE Application** to add the permanent menu entry. Open **Action Aliases & SSH** to name an action, then assign it in the keyboard or controller editor.

For an existing BCM installation, open the new PYZ and choose **Update Installed Manager**. [Installation, updates and removal](documentation/installation_and_updates.md)

[User guide](documentation/readme.md) · [Release notes](changelog.md)

## Build from source

With Python 3 and ImageMagick installed, run `python3 build_release.py --experimental` from the experimental checkout. The build verifies both files, publishes the executable in the checkout and writes the ZIP to the parent directory. After success it removes superseded verified BCM experimental packages from those output directories. Use `--zip-dir` to select an existing output directory outside the checkout. Use `python3 sources/__main__.py` to launch the current sources. [Development checks](documentation/maintenance.md#development-checks)

## Credits

Marco G. ([marcog1995](https://github.com/marcog1995)) and Alberto ([AlbiB97](https://github.com/AlbiB97)) contributed to the integrated desktop, networking and streaming tools. Decky Loader, Sunshine, Moonlight Web Stream, Bazzite and third-party libraries are maintained by their respective projects. BCM is community maintained. See the component guides for licenses and source links.
