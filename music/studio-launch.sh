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
if [[ ! -x "$cli" ]]; then echo "ZERO Music is not installed"; exit 1; fi
systemctl --user start zero-music.service
"$cli" show
for _ in {1..50}; do
    [[ -S "$base/studio.sock" ]] && break
    sleep .2
done
[[ -S "$base/studio.sock" ]] || { echo "Studio receiver not ready"; exit 1; }
for _ in {1..60}; do
    [[ -s "$base/studio-panel-ready" ]] && break
    [[ -e "$base/studio-open" ]] || exit 0
    sleep .2
done
if [[ ! -s "$base/studio-panel-ready" ]]; then
    rm -f -- "$base/studio-open"
    echo "No internal display window; inspect zero-music.service logs"
    exit 1
fi
while [[ -e "$base/studio-open" ]] && systemctl --user is-active --quiet zero-music.service; do
    sleep 1
done
