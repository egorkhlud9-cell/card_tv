# Architecture

## Design principles

1. **Consent first:** HDMI hot-plug is an observation, not permission to start TV mode.
2. **Do not replace the host OS:** ZERO TV is an opt-in session/application.
3. **Small and predictable:** avoid Electron, heavyweight browser shells and background polling.
4. **Capability detection:** discover DRM connectors, audio devices and codecs at runtime.
5. **Recoverability:** stop ZERO TV without affecting SSH, Wi-Fi or the normal launcher.

## Proposed process model

- `zero-tv-hdmi-watch`: read-only observer for DRM connector status. It emits an event only.
- `zero-tv-session`: starts/stops the TV UI only after explicit confirmation.
- `zero-tv-ui`: native HDMI interface. The renderer is still under hardware evaluation.
- `zero-tv-remote`: small Python HTTP service for phone control.
- `zero-tv-media`: isolated media backend; no arbitrary shell command endpoint.
- `zero-tv-settings`: versioned settings store.

The first implementation milestone ships diagnostics and the phone remote. The native renderer
and the internal-LCD confirmation bridge are deliberately not guessed: Cardputer Zero builds can
use separate DRM devices/seats, and the correct input/display route must be verified on this unit.

## Rendering decision

Do not assume Chromium, Qt, OpenGL ES or a particular DRM card is available. The next
hardware-validation pass will compare:
- SDL2 on the existing Wayland session;
- a lightweight native DRM/KMS renderer if it can coexist with the existing display setup;
- the CardputerZero SDK / LVGL stack where its app lifecycle permits HDMI output.

The selected renderer must pass a 1080p30 smoke test and stay within a measured memory budget.
A polished interface is not worth destabilising the handheld's normal environment.

## Phone remote security

The service is intended for a trusted home LAN:
- bind to loopback by default;
- LAN access requires an explicit `--listen 0.0.0.0` option;
- first-run pairing uses a one-time code printed to the device console;
- paired clients receive a random bearer token;
- API actions are allow-listed and queued, never interpreted as shell commands;
- no port forwarding or internet exposure is supported.

Plain HTTP does not encrypt traffic on the LAN. Use only a trusted Wi-Fi network.
