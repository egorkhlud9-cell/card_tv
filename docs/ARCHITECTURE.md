# Architecture

## Design principles

1. **Consent first:** HDMI hot-plug is an observation, not permission to start TV mode.
2. **Do not replace the host OS:** ZERO TV is an opt-in application/session.
3. **Keep the desktop recoverable:** never stop SSH, NetworkManager, labwc, or the user's session.
4. **Capability detection:** discover display outputs, audio devices, and codecs at runtime.
5. **No fake functionality:** a queued remote action, a browser link, and a media player are distinct capabilities.

## Current process model

- `zero-tv-ui`: Qt6 Widgets client inside the existing labwc Wayland session.
- `zero-tv-remote`: Python standard-library HTTP service with one-time pairing and allow-listed action queue.
- `zero-tv-media`: planned isolated media backend; not implemented.
- `zero-tv-hdmi-watch`: planned read-only HDMI observer; not implemented.
- `zero-tv-session`: planned consent-gated lifecycle controller; not implemented.

The UI and remote are currently separate. The remote action queue is not yet
consumed by the UI. No claim is made that phone buttons control playback.

## Rendering

The previous SDL2 experiment crashed in Mesa/EGL on the target device.
The current milestone uses Qt6 Widgets with QPainter and the Qt Wayland
platform plugin. It runs as a Wayland client under labwc; it must not start a
second DRM/KMS master or compositor.

The user service explicitly sets `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY`, and
the session D-Bus address because an SSH shell and the systemd user manager
may not share display environment variables. The expected Wayland socket is
`wayland-0`, measured under `/run/user/1000` on the current device. This
setting must be revisited if the compositor socket changes.

The official CardputerZero launcher repository is a useful reference for
LVGL 9.5, framebuffer input/display integration, device service lifecycle,
and native build conventions. Its standard APPLaunch framebuffer path targets
the internal 320x170 panel; it is not automatically the HDMI TV renderer.
Keep the internal display and HDMI display as separate outputs.

## Phone remote security

- Loopback by default; LAN binding requires explicit `--listen 0.0.0.0`.
- One-time pairing code and random bearer token.
- Allow-listed actions only; never expose arbitrary shell execution.
- No internet port forwarding.
- Plain HTTP is not encrypted. Use only a trusted home Wi-Fi network.

## Media and casting

A real media backend must use a supported local player process/API and report
its actual playback state. Hardware decoding is not assumed until tested on
this kernel and board. Google Cast receiver compatibility is not claimed:
official receiver support requires more than opening a YouTube URL.

## Service suspension

Freezing a process does not release its memory. Future TV-mode optimisation
must use an explicit allow-list of independent service cgroups, snapshot each
service's prior active state, and restore only services that were active before
TV mode. Never freeze the compositor, SSH, networking, audio services needed
for playback, or the TV controller itself.
