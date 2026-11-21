#!/usr/bin/env bash
set -euo pipefail
n="${1:-30}";[[ "$n" =~ ^[0-9]+$ ]] && ((n>0 && n<=3600)) || exit 2
s1=bazzite-controller-steam.service;s2=bazzite-controller-gamepads.service
r1=0;r2=0
if systemctl --user is-active --quiet "$s1";then systemctl --user stop "$s1";r1=1;fi
if systemctl --user is-active --quiet "$s2";then systemctl --user stop "$s2";r2=1;fi
p1='';p2=''
restore(){ [[ -n "$p1" ]] && kill "$p1" 2>/dev/null || true;[[ -n "$p2" ]] && kill "$p2" 2>/dev/null || true;wait 2>/dev/null || true;((r1)) && systemctl --user start "$s1" || true;((r2)) && systemctl --user start "$s2" || true; }
trap restore EXIT
python3 "$HOME/.local/share/bazzite-shortcuts-manager/bin/steam_hid.py" --preview "$n" --config "$HOME/.config/bazzite-shortcuts-manager/controllers/steam.json" & p1=$!
python3 "$HOME/.local/share/bazzite-shortcuts-manager/bin/bazzite-controller-gamepads.py" --monitor "$n" --config "$HOME/.config/bazzite-shortcuts-manager/controllers/generic.json" & p2=$!
wait "$p1";wait "$p2"
