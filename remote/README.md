# ZERO TV phone remote

A dependency-free Python remote service with one-time pairing, a responsive mobile
web interface, and an authenticated action queue. The Qt TV interface polls that
queue over localhost and currently applies navigation, home/back, YouTube/media
launch, and PipeWire volume/mute actions.

Playback actions (play/pause and seeking) are deliberately reported as unavailable
until a real media-player backend is installed and connected. The remote does not
pretend that queued commands have been executed.

## Install and run

The main installer copies and enables `systemd/zero-tv-remote.service`. To manage it:

```bash
systemctl --user status zero-tv-remote.service
journalctl --user -u zero-tv-remote.service -n 30 --no-pager
systemctl --user restart zero-tv-remote.service
```

The service binds to `0.0.0.0:8765` for a phone on the same trusted private Wi-Fi.
Find the Cardputer's LAN IP with `hostname -I`, then open
`http://CARDPUTER-IP:8765` on the phone. The one-time pairing code is printed in
the service journal:

```bash
journalctl --user -u zero-tv-remote.service -n 30 --no-pager
```

Enter the code on the phone. The server stores a random bearer token under
`~/.local/state/zero-tv/` with restrictive permissions.

**Network safety:** this prototype uses plain HTTP. Use only on a trusted private
Wi-Fi network. Do not expose port 8765 to the internet, forward it from a router,
or use it on an untrusted network. Revoke pairing by stopping the service and
removing `~/.local/state/zero-tv/remote-token`; restart to generate a new code.

## API

- `GET /` — mobile remote UI.
- `GET /api/status` — public basic status and pairing state.
- `POST /api/pair` — exchange the one-time pairing code for a bearer token.
- `GET /api/actions/next` — authenticated long-poll of the next queued action.
- `POST /api/actions` — authenticated allow-listed action.

No endpoint executes shell commands or accepts arbitrary process arguments.
