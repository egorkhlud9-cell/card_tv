#!/usr/bin/env bash
set -euo pipefail

ARCH="$(dpkg --print-architecture)"
if [[ "$ARCH" != "arm64" ]]; then
  echo "This build is for Debian arm64; detected: $ARCH" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo apt-get update
sudo apt-get install -y libqt6widgets6 libqt6network6 qt6-wayland fonts-dejavu-core

sudo install -d -m 0755 /opt/zero-tv
sudo install -m 0755 "$ROOT/zero-tv" /opt/zero-tv/zero-tv

install -d "$HOME/.config/systemd/user"
install -m 0644 "$ROOT/systemd/zero-tv-ui.service" "$HOME/.config/systemd/user/zero-tv-ui.service"
install -m 0644 "$ROOT/systemd/zero-tv-remote.service" "$HOME/.config/systemd/user/zero-tv-remote.service"

systemctl --user daemon-reload
systemctl --user disable --now zero-tv-ui.service 2>/dev/null || true
systemctl --user enable --now zero-tv-remote.service

echo
echo "ZERO TV UI installed. Start it with:"
echo "  systemctl --user start zero-tv-ui.service"
echo
echo "Phone remote is enabled on trusted local Wi-Fi:"
echo "  systemctl --user status zero-tv-remote.service"
echo "  journalctl --user -u zero-tv-remote.service -n 20 --no-pager"
echo "Open http://CARDPUTER-IP:8876 on your phone."
echo "On first setup, open the remote page and tap CONNECT THIS PHONE; no terminal code is needed."
echo "The remote uses plain HTTP on port 8876: never expose it to the public internet."
