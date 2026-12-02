# Cardputer Zero research notes

Research snapshot: 2026-12-02.

## Official CardputerZero launcher

Repository: https://github.com/CardputerZero/launcher

The official launcher repository describes an LVGL 9.5 application stack
built with the M5Stack_Linux_Libs SDK. APPLaunch has a native Linux framebuffer
configuration for the internal ST7789V panel and a separate SDL2 simulator
configuration. It includes a real app lifecycle, desktop-entry discovery,
input handling, LVGL animations, audio integration, and device-service
initialization.

Useful takeaways for ZERO TV:

- Reuse the official LVGL/device patterns for the small internal display,
  especially the HDMI YES/NO consent prompt and key handling.
- Do not assume the standard APPLaunch framebuffer target is the HDMI display.
  The measured Cardputer has separate DRM devices for its SPI panel and HDMI.
- The official launcher build uses SCons/Kconfig and an AArch64 cross-build
  path; a native ARM64 GitHub Actions runner is simpler for the Qt HDMI client.
- The official APPLaunch UI is designed around the small 320x170 screen. It
  should not be stretched into a 1920x1080 TV UI.

## Official AppStore

Repository: https://github.com/CardputerZero/Store

The official Store is an LVGL UI with a native backend. It reads the published
CardputerZero registry, downloads approved Debian packages, verifies package
checksums, and uses staged package transactions. Its approach is a useful
reference for a future ZERO TV app catalogue and update manager.

## Official package registry

Repository: https://github.com/CardputerZero/packages

The package repository separates small metadata and release manifests from
large Debian package release assets. The generated registry is the source of
app metadata. ZERO TV can consume the registry read-only for a catalogue, but
installing packages must be a separate explicit action with checksum and
package-state verification.

## Rendering decision for this project

The earlier SDL2/EGL renderer crashed inside Mesa on this hardware. The
current HDMI client is Qt6 Widgets using QPainter under the already-running
labwc Wayland compositor. This avoids starting a second compositor and keeps
the handheld desktop recoverable.

The Qt service now explicitly supplies the user runtime directory, Wayland
socket, and D-Bus session address. This addresses a common difference between
an SSH shell environment and the systemd user service environment, but the
change still needs a real-device launch test.

## Media playback and phone remote

The current phone remote has pairing and an authenticated action queue, but
the queue is not yet consumed by the UI. A real integration needs a defined
local control channel between the UI and media process, plus observable player
state. Do not claim the phone controls playback until that end-to-end path is
implemented and tested.

A YouTube URL opened in a browser is not embedded playback. Google Cast
receiver compatibility is not provided by a browser link or by yt-dlp alone.
