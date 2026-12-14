#!/bin/bash
# Install an opt-in, root-owned NetworkManager dispatcher.
set -euo pipefail
src="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/radio-coexistence.py"
dst=/etc/NetworkManager/dispatcher.d/91-zero-music-coexistence
if [[ $EUID != 0 ]]; then
    echo "Run with sudo: sudo bash music/radio-install.sh [--remove]" >&2
    exit 1
fi
if [[ -L "$dst" ]] || [[ -e "$dst" && ! -f "$dst" ]]; then
    echo "Refusing unexpected dispatcher path" >&2; exit 1
fi
if [[ -e "$dst" ]] && ! grep -Fxq '# ZERO Music managed CYW43439 coexistence dispatcher' "$dst"; then
    echo "Existing unmanaged dispatcher preserved" >&2; exit 1
fi
case "${1:-}" in
    --remove)
        rm -f -- "$dst"
        echo "Dispatcher removed. Runtime values reset on next reboot or driver reload."
        exit 0 ;;
    "") ;;
    *) echo "Usage: radio-install.sh [--remove]" >&2; exit 2 ;;
esac
[[ -d /etc/NetworkManager/dispatcher.d ]] || { echo "NetworkManager dispatcher missing" >&2; exit 1; }
systemctl is-active --quiet NetworkManager.service || { echo "NetworkManager not active" >&2; exit 1; }
# Apply the validated runtime workaround before installing any persistent hook.
python3 -B "$src" --apply
tmp="$(mktemp /etc/NetworkManager/dispatcher.d/.zero-music.XXXXXXXX)"
trap 'rm -f -- "$tmp"' EXIT
install -o root -g root -m 755 "$src" "$tmp"
mv -T -- "$tmp" "$dst"
echo "Coexistence will be applied when wlan0 connects, including after boot."
