#!/usr/bin/env bash
# Install / update ZERO TV for the current (non-root) user on Debian arm64.
set -euo pipefail

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run as your normal user (not root, no sudo in front)." >&2; exit 1
fi
ARCH="$(dpkg --print-architecture)"
[[ "$ARCH" == "arm64" ]] || { echo "Debian arm64 required; detected: $ARCH" >&2; exit 1; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$ROOT" != "$HOME/card_tv" ]]; then
  echo "Note: the remote service expects the repo at ~/card_tv (found: $ROOT)." >&2
fi

sudo apt-get update
sudo apt-get install -y libqt6widgets6 libqt6network6 qt6-wayland fonts-dejavu-core python3

BIN="$ROOT/zero-tv"
if [[ ! -x "$BIN" ]]; then
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  curl -fL https://github.com/egorkhlud9-cell/card_tv/releases/download/zero-tv-latest/zero-tv-linux-arm64.tar.gz -o "$TMP/zt.tgz"
  tar -xzf "$TMP/zt.tgz" -C "$TMP"
  BIN="$TMP/zero-tv"
fi

sudo install -d -m 0755 /opt/zero-tv
sudo install -m 0755 "$BIN" /opt/zero-tv/zero-tv
sudo install -m 0755 "$ROOT/scripts/zero-tv-launch.sh" /opt/zero-tv/zero-tv-launch

install -d "$HOME/.config/systemd/user"
install -m 0644 "$ROOT/systemd/zero-tv-ui.service" "$HOME/.config/systemd/user/zero-tv-ui.service"
install -m 0644 "$ROOT/systemd/zero-tv-remote.service" "$HOME/.config/systemd/user/zero-tv-remote.service"

systemctl --user daemon-reload
systemctl --user disable --now zero-tv-ui.service 2>/dev/null || true
systemctl --user enable --now zero-tv-remote.service

echo
echo "Start UI:  systemctl --user start zero-tv-ui.service"
echo "Logs:      journalctl --user -u zero-tv-ui.service -n 40 --no-pager"
echo "Remote:    http://CARDPUTER-IP:8876 (plain HTTP, trusted home Wi-Fi only; never expose to the internet)"
