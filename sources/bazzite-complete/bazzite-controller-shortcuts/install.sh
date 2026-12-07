#!/usr/bin/env bash
set -euo pipefail
SRC="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

BIN="$HOME/.local/share/bazzite-shortcuts-manager/bin";CONF="$HOME/.config/bazzite-shortcuts-manager/controllers";APP="$HOME/.local/share/bazzite-shortcuts-manager/controllers"
SERVICE_DIR="$HOME/.config/systemd/user"
DRY=0
CHECK=0
UPGRADE=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --check) CHECK=1 ;;
    --upgrade) UPGRADE=1 ;;
    *) echo 'Usage: bash install.sh [--check|--dry-run|--upgrade]' >&2;exit 2 ;;
  esac
done
python3 "$SRC/src/steam_hid.py" --check --summary --config "$SRC/src/steam.json"
python3 "$SRC/src/bazzite-controller-gamepads.py" --check --summary --config "$SRC/src/generic.json"
if ((CHECK || DRY));then echo 'PREVIEW ONLY: controller reader installation (shared scripts are not duplicated)';exit 0;fi
[[ "$(id -u)" != 0 ]] || { echo 'ERROR: Do not use sudo to launch the installer.' >&2;exit 1; }
CORE="$HOME/.config/bazzite-shortcuts-manager/version"
if [[ ! -f "$CORE" || ! -x "$HOME/.local/share/bazzite-shortcuts-manager/bin/bsm-action" || ! -f "$HOME/.local/share/bazzite-shortcuts-manager/bin/bsm_action_registry.py" ]];then
  echo 'ERROR: Install the shared Manager action dispatcher before enabling controller support.' >&2
  echo 'Open Install & updates in the Manager to install Controller Support.' >&2
  exit 1
fi

python3 "$SRC/src/steam_hid.py" --self-test
python3 "$SRC/src/bazzite-controller-gamepads.py" --self-test
mkdir -p "$CONF" "$APP" "$SERVICE_DIR" "$BIN"
python3 - "$CONF" "$SRC/src" <<'PYCODE'
import json,pathlib,sys
conf=pathlib.Path(sys.argv[1]);src=pathlib.Path(sys.argv[2])
for name in ('steam.json','generic.json'):
    path=conf/name
    if not path.exists():
        path.write_text(json.dumps(json.loads((src/name).read_text()),indent=2)+'\n')
        path.chmod(0o600)
        print('Created:',path)
    else:print('Keeping saved controller settings:',path)
PYCODE
python3 "$SRC/src/steam_hid.py" --check --summary --config "$CONF/steam.json"
python3 "$SRC/src/bazzite-controller-gamepads.py" --check --summary --config "$CONF/generic.json"
install -m 0755 "$SRC/src/steam_hid.py" "$BIN/steam_hid.py"
install -m 0755 "$SRC/src/bazzite-controller-gamepads.py" "$BIN/bazzite-controller-gamepads.py"
SERVICES=(bazzite-controller-steam bazzite-controller-gamepads)
# Preserve disabled/stopped readers during upgrades; new installs still start them.
declare -A HAD_UNIT=() WAS_ENABLED=() WAS_ACTIVE=()
for n in "${SERVICES[@]}"; do
  if [[ -f "$SERVICE_DIR/$n.service" ]];then HAD_UNIT[$n]=1;else HAD_UNIT[$n]=0;fi
  if systemctl --user is-enabled --quiet "$n.service";then WAS_ENABLED[$n]=1;else WAS_ENABLED[$n]=0;fi
  if systemctl --user is-active --quiet "$n.service";then WAS_ACTIVE[$n]=1;else WAS_ACTIVE[$n]=0;fi
done
for n in "${SERVICES[@]}";do
  install -m 0644 "$SRC/services/$n.service" "$SERVICE_DIR/$n.service"
done
if [[ "$SRC" != "$APP" ]];then
  install -m 0755 "$SRC/install.sh" "$APP/install.sh"
  install -m 0755 "$SRC/controller-dry-run.sh" "$APP/controller-dry-run.sh"
  cp -a "$SRC/src" "$APP/"
  cp -a "$SRC/services" "$APP/"
  cp -a "$SRC/docs" "$APP/"
fi
systemctl --user daemon-reload
for n in "${SERVICES[@]}";do
  if ((UPGRADE));then
    if [[ "${HAD_UNIT[$n]}" == 0 ]];then
      echo "New controller reader staged without starting: $n"
      continue
    fi
    if [[ "${WAS_ENABLED[$n]}" == 1 ]];then systemctl --user enable "$n.service";else systemctl --user disable "$n.service";fi
    if [[ "${WAS_ACTIVE[$n]}" == 1 ]];then systemctl --user restart "$n.service";fi
  else
    if ! systemctl --user enable --now "$n.service";then
      echo "ERROR: controller reader $n did not start. Inspect systemd --user logs." >&2;exit 1
    fi
  fi
done
echo "INSTALLED: Steam Controller, DualSense, DualShock 4 and Xbox readers."
echo 'Safe dry-run test: bash ~/.local/share/bazzite-shortcuts-manager/controllers/controller-dry-run.sh 30'
