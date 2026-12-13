#!/bin/bash
set -euo pipefail
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
export PYTHONUTF8=1
src="$(cd -- "$(dirname -- "$0")" && pwd)"
exec /usr/bin/python3 -B "$src/upgrade.py" "$@"
