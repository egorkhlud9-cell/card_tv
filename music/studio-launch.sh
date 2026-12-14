#!/bin/bash
# ZERO Music Studio launcher; kept alive for APPLaunch.
set -euo pipefail
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
cli="$HOME/.local/bin/zero-music"
base="$XDG_RUNTIME_DIR/zero-music"
if [[ "${1:-}" == "--rollback" ]]; then
    exec /usr/bin/python3 -B "$HOME/.local/share/zero-music/studio_install.py" --rollback
fi
mkdir -p "$HOME/.local/state/zero-music"
exec >>"$HOME/.local/state/zero-music/studio-launch.log" 2>&1
echo "===== ZERO Music Studio $(date -Is) ====="
exec /usr/bin/python3 -B "$HOME/.local/share/zero-music/studio_frontend.py"
