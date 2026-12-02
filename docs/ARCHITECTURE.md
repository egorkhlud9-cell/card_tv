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

**Current implementation choice: SDL2 as a native Wayland client under the existing
labwc compositor.** The device audit confirmed SDL2 runtime/development packages,
GTK4 and Qt6 libraries, one running labwc process, and two Wayland sockets under
`/run/user/1000`. The internal SPI panel and HDMI connector are separate DRM cards.

SDL2 is the first choice because it can provide a custom, GPU-backed 2D interface
without introducing a Chromium/Electron shell or a second display server. Qt6 and
GTK4 remain available as fallback technologies, but their UI stacks are not the
first choice for a tightly budgeted device. Do not launch a second DRM/KMS master
or assume that two Wayland sockets mean two independent seats/displays.

Before implementation is considered validated, inspect compositor outputs and
socket ownership, then build a small SDL2 Wayland probe in GitHub Actions. The
probe must identify the correct HDMI output, render at the TV's preferred mode,
keep the internal display usable for the consent prompt, and exit cleanly. The
selected renderer must pass a 1080p30 smoke test and stay within a measured
memory budget. A polished interface is not worth destabilising the handheld.

## Phone remote security

The service is intended for a trusted home LAN:
- bind to loopback by default;
- LAN access requires an explicit `--listen 0.0.0.0` option;
- first-run pairing uses a one-time code printed to the device console;
- paired clients receive a random bearer token;
- API actions are allow-listed and queued, never interpreted as shell commands;
- no port forwarding or internet exposure is supported.

Plain HTTP does not encrypt traffic on the LAN. Use only a trusted Wi-Fi network.
