#!/usr/bin/env bash
# Optional CLI entrypoint. Components are always explicitly selected.
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if (( $# == 0 )); then
  echo 'Usage: bash install.sh --components audio,displays [--dry-run]'
  echo 'Available: ssh, clipboard, audio, displays, session, steam, power, keyboard, display-manager, controller-runtime'
  echo 'The graphical Manager offers checkboxes and resolves dependencies automatically.'
  exit 0
fi
exec python3 "$HERE/install-components.py" "$@"
