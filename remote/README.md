# ZERO TV phone remote (prototype)

A dependency-free Python remote-control service. It currently provides secure first-run pairing,
a responsive mobile web interface, status reporting and a bounded action queue. It does **not**
yet control a media player; playback integration will be added after the target's media stack is
validated.

## Run

Python 3.9+:

```bash
python3 remote/server.py
```

By default it binds to `127.0.0.1:8765`. For access from a phone on the same trusted Wi-Fi:

```bash
python3 remote/server.py --listen 0.0.0.0 --port 8765
```

The first-run pairing code is printed in the terminal and stored with restrictive permissions in
`~/.local/state/zero-tv/pairing-code`. Open `http://CARDPUTER-IP:8765` on the phone and enter
that code. The service issues a random token stored in
`~/.local/state/zero-tv/remote-token`.

The service uses plain HTTP. Do not expose it to the internet, forward the port, or use it on
untrusted Wi-Fi. To revoke existing pairing, stop the service and delete
`~/.local/state/zero-tv/remote-token`; restart to generate a new pairing code.

## API

- `GET /` — mobile remote UI.
- `GET /api/status` — public basic status and pairing state.
- `POST /api/pair` — exchange the one-time pairing code for a bearer token.
- `GET /api/actions/next` — authenticated long-poll of the next queued action.
- `POST /api/actions` — authenticated allow-listed action.

No endpoint executes shell commands or accepts arbitrary process arguments.
