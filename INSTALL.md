# Installation status

ZERO TV is in early development. **Do not install it as a system replacement.**

## Current component: phone remote prototype

Requirements: Debian/Linux and Python 3.9+.

1. Copy or clone this repository to the Cardputer.
2. Start the remote in loopback mode first:

   ```bash
   python3 remote/server.py
   ```

3. To test from a phone on the same trusted Wi-Fi, stop it and explicitly bind to the LAN:

   ```bash
   python3 remote/server.py --listen 0.0.0.0
   ```

4. Open the printed address on the phone and pair using the one-time code printed in the terminal.
5. The interface currently queues commands only. No media player or desktop controls are connected yet.

Do not enable the example systemd service yet. It is a template for later packaging and assumes
the repository is located at `~/card_tv`.

## Device diagnostics

Run `bash scripts/zero-tv-diagnostics.sh` and follow
[`docs/DEVICE_VALIDATION.md`](docs/DEVICE_VALIDATION.md). These commands are read-only.

## Removal

The current prototype is not installed system-wide. Stop it with Ctrl+C. To revoke phone pairing,
remove `~/.local/state/zero-tv/remote-token` and restart the service. Remove the checkout directory
if desired.
