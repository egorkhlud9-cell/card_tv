# Security model

- The phone remote is designed for a trusted local network only.
- It binds to loopback by default. LAN binding requires an explicit command-line option.
- Pairing is a one-time six-digit code, followed by a random bearer token.
- Tokens are stored under the user's state directory with owner-only permissions.
- The API accepts a fixed set of action names and never executes user-provided shell commands.
- Cross-origin POST requests are rejected.
- HTTP traffic is not encrypted. Do not expose the port to the public internet or forward it on a router.
- Revoke a pairing by deleting `~/.local/state/zero-tv/remote-token` while the service is stopped.
- The future media backend must use fixed executable paths and validated argument lists; never pass
  remote strings to a shell.
