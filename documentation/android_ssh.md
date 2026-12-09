# Android — SSH shortcuts

1. Install the **SSH** input method in the Manager. Connect Android and the PC to the same trusted network.
2. In an SSH app that supports saved commands, connect using the PC address, user name and SSH credentials.
3. Save an action alias displayed under **Action Aliases & SSH** (for example `VolumeMute`). Tap the command to run it.

To send clipboard text using Termux and Termux:API:

```bash
termux-clipboard-get | ssh USER@PC_ADDRESS '~/.local/share/bazzite-companion-manager/bin/ClipboardSend'
```

Replace `USER` and `PC_ADDRESS` with your values. If a short alias is unavailable in your SSH shell, use its full command as listed in the Manager. Use SSH only on trusted connections.
