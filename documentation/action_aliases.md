# Action Aliases & SSH

Open **Action Aliases & SSH** to set short command names for installed actions. Names must start with a letter, contain only letters and numbers, and be unique regardless of capitalization. Select **Save aliases** to apply your changes.

Use these names in controller and keyboard mappings or run them from SSH. Select **Copy command** to copy the saved alias path or the complete command if the action has no alias. Paste it into the remote command field in your SSH app. You can also enter a bare alias such as `AudioCycle` if BCM's bin directory is on the remote shell's PATH.

**Restore default aliases** restores the included names after confirmation. **Additional commands** lists other supported invocations and explains any inputs. **Download SSH PDF** exports the saved commands. [iPhone and iPad SSH](ios_ssh.md) · [Android SSH](android_ssh.md)

## SSH from a terminal

Install SSH support and the desired action module. Connect as the same desktop user. For example, with audio installed and its default alias assigned, run:

```sh
ssh USER@PC_ADDRESS '~/.local/share/bazzite-companion-manager/bin/AudioCycle'
```

The full path works in non-interactive SSH shells. For scripts and clients, `~/.local/share/bazzite-companion-manager/bin/bcm-action --catalog-json` prints the saved aliases, targets, availability and input requirements. Actions that accept text can read it from standard input. Changing Wi-Fi or switching sessions may interrupt a remote connection.
