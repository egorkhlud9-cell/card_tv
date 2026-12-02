#!/usr/bin/env bash
set -euo pipefail
ARCH="$(dpkg --print-architecture)"
if [[ "$ARCH" != "arm64" ]]; then echo "This build is for Debian arm64; detected: $ARCH" >&2; exit 1; fi
sudo apt-get update
sudo apt-get install -y libqt6widgets6 qt6-wayland fonts-dejavu-core
sudo install -d -m 0755 /opt/zero-tv
sudo install -m 0755 "$(dirname "$0")/../zero-tv" /opt/zero-tv/zero-tv
install -d "$HOME/.config/systemd/user"
install -m 0644 "$(dirname "$0")/../systemd/zero-tv-ui.service" "$HOME/.config/systemd/user/zero-tv-ui.service"
systemctl --user daemon-reload
echo "Installed. Start manually with: systemctl --user start zero-tv-ui.service"
echo "The service is not enabled for autostart."
