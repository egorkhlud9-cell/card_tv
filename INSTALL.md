# ZERO TV installation

## Current status

The current ARM64 release is an early Qt6 interface milestone, not a complete
Smart TV system. The phone remote is a separate prototype and is not yet
connected to the UI or player.

## Install / update on Cardputer Zero Lite

From the repository checkout:

```bash
cd ~/card_tv
systemctl --user disable --now zero-tv-ui.service 2>/dev/null || true
sudo apt-get update
sudo apt-get install -y libqt6widgets6 qt6-wayland fonts-dejavu-core
curl -fL https://github.com/egorkhlud9-cell/card_tv/releases/download/zero-tv-latest/zero-tv-linux-arm64.tar.gz -o /tmp/zero-tv.tar.gz
tar -xzf /tmp/zero-tv.tar.gz -C /tmp
sudo install -d -m 755 /opt/zero-tv
sudo install -m 755 /tmp/zero-tv /opt/zero-tv/zero-tv
mkdir -p ~/.config/systemd/user
curl -fL https://raw.githubusercontent.com/egorkhlud9-cell/card_tv/main/systemd/zero-tv-ui.service -o ~/.config/systemd/user/zero-tv-ui.service
systemctl --user daemon-reload
```

Start manually:

```bash
systemctl --user start zero-tv-ui.service
```

Stop:

```bash
systemctl --user stop zero-tv-ui.service
```

The service is not enabled for autostart. All `systemctl --user` commands
must be run as the normal logged-in user, without `sudo`.

## Logs

```bash
systemctl --user status zero-tv-ui.service --no-pager
journalctl --user -u zero-tv-ui.service -n 60 --no-pager
```

## Current keyboard controls

- Left / Right: change section
- Up / Down: move card focus
- Enter: open the currently supported action
- Esc: exit

YouTube currently opens a browser URL; it is not embedded playback. The local
media card currently opens the home folder; it is not a media library/player.

## Phone remote prototype

The Python remote is documented in [remote/README.md](remote/README.md). It
supports pairing and queues allow-listed actions, but the queue is not yet
connected to the HDMI UI or media player. Do not expose it to the public
internet; LAN mode uses plain HTTP and is intended only for a trusted home
network.

## Recovery

If the interface does not appear, do not repeatedly restart it. Read the
service status and journal once. Stopping the user service returns control to
the normal desktop; it does not disable SSH or networking.
