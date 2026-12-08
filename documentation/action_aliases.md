# Action aliases

Open **Action aliases** to set short command names for available actions. Names must start with a letter, contain only letters and numbers, and be unique regardless of capitalization. Select **Save**.

Use these names in controller and keyboard mappings or run them from SSH. For example, enter `AudioCycle` in an SSH client's command field. Available aliases appear under **SSH Commands**; copy the exact command if your SSH app cannot find the short name.

**Restore Default Aliases** restores the included names after confirmation. Custom actions and saved controller mappings remain separate.

## SSH from a terminal

Install SSH support and the desired action module. Connect as the same desktop user. For example, with audio installed and its default alias assigned, run:

```sh
ssh USER@PC_ADDRESS '~/.local/share/bazzite-companion-manager/bin/AudioCycle'
```

The full path works in non-interactive SSH shells. For scripts and clients, `~/.local/share/bazzite-companion-manager/bin/bcm-action --catalog-json` prints the saved aliases, targets, availability and input requirements. Actions that accept text can read it from standard input. Changing Wi-Fi or switching sessions may interrupt a remote connection.
