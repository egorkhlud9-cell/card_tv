#!/usr/bin/env bash
# ZERO TV launcher. Picks a Wayland socket that really accepts connections
# (a socket file can exist but be stale -> "Connection refused"), then starts
# the UI. Never runs as root and never touches other services.
set -u
RUNTIME="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export XDG_RUNTIME_DIR="$RUNTIME"
BIN="${ZERO_TV_BIN:-/opt/zero-tv/zero-tv}"
WAIT_SECONDS="${ZERO_TV_WAIT:-30}"
log() { echo "[zero-tv-launch] $*" >&2; }

if [[ "$(id -u)" -eq 0 ]]; then
  log "refusing to run as root; use the desktop user's systemd --user session"
  exit 1
fi

probe() {
  python3 - "$1" <<'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(1)
try:
    s.connect(sys.argv[1])
except OSError:
    sys.exit(1)
PY
}

candidates() {
  local pid name f
  for pid in $(pgrep -u "$(id -u)" -x labwc 2>/dev/null); do
    name="$(tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n 's/^WAYLAND_DISPLAY=//p' | head -n1)"
    [[ -n "$name" ]] && echo "$name"
  done
  for f in "$RUNTIME"/wayland-*; do
    [[ -S "$f" ]] && basename "$f"
  done
}

chosen=""
for ((i = 0; i < WAIT_SECONDS; i++)); do
  while read -r name; do
    [[ -z "$name" ]] && continue
    if probe "$RUNTIME/$name"; then chosen="$name"; break; fi
    log "socket $name exists but refuses connections (stale?), skipping"
  done < <(candidates | awk '!seen[$0]++')
  [[ -n "$chosen" ]] && break
  sleep 1
done

if [[ -z "$chosen" ]]; then
  log "no live Wayland socket in $RUNTIME after ${WAIT_SECONDS}s; is labwc running for this user?"
  ls -l "$RUNTIME" 2>&1 | grep -i wayland >&2 || true
  exit 1
fi

log "using WAYLAND_DISPLAY=$chosen"
export WAYLAND_DISPLAY="$chosen"
export QT_QPA_PLATFORM=wayland
export QT_ENABLE_HIGHDPI_SCALING=1
[[ -S "$RUNTIME/bus" ]] && export DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME/bus"
unset DISPLAY XAUTHORITY
exec "$BIN"
