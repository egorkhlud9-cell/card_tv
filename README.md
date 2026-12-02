# ZERO TV

An opt-in HDMI entertainment shell for the M5Stack Cardputer Zero Lite.

> **Status: active development.** The current build is an early functional interface milestone with a paired phone remote for navigation, app launch shortcuts, and PipeWire volume controls. It is not yet a complete Smart TV appliance: embedded video playback, the internal-display HDMI consent prompt and first-run personalization wizard, reversible service suspension, and certified Google Cast receiver support are not implemented.

## Target device

The measured target is a Cardputer Zero Lite reporting Raspberry Pi Compute
Module 0 Rev 1.0, Debian 13 ARM64, Linux 6.18.39+rpi-rpi-v8, four Cortex-A53
cores, and about 353 MiB of Linux-visible RAM. HDMI was detected at 1920x1080
60 Hz. The internal SPI panel and HDMI use separate DRM devices.

## Current implementation

- Qt6 Widgets interface rendered with QPainter inside the existing labwc
  Wayland session. It does not start a second compositor.
- Animated ambient background and keyboard navigation.
- ARM64 binary built by GitHub Actions; compilation is not performed on the
  Cardputer.
- User-level systemd UI service explicitly selects Wayland and clears stale
  X11 environment variables inherited by some user managers.
- Full-height phone remote designed not to scroll, with one-tap first pairing and authenticated actions.
- Authenticated TV heartbeat so the phone can distinguish a paired remote from a running TV interface.
- Branded launch splash and richer, colourful vector artwork on the HDMI home screen.
- Phone navigation actions are consumed by the TV UI; YouTube/media shortcuts
  open the configured system browser/file manager; volume and mute use
  `wpctl` when available.

## Cardputer Zero research

The official CardputerZero launcher is built around LVGL 9.5 and supports the
320x170 ST7789V internal display through Linux framebuffer, as well as SDL2
simulation. It provides useful reference code for the small-screen consent
flow, input handling, and process lifecycle. The HDMI UI remains a separate
Wayland client because labwc already owns the HDMI session.

## Planned product milestones

1. Validate reliable start/stop on the physical HDMI display.
2. HDMI hot-plug observer plus explicit YES/NO consent on the internal display.
3. Real media library and player integration, with codec capabilities detected
   at runtime rather than assumed.
4. Extend the phone remote to media playback after the player backend is real.
5. Safe, reversible suspension of selected nonessential services, restoring
   exactly the services that were active before TV mode.
6. Polished transitions, settings, app catalogue, and further media handoff
   integrations.

Google Cast receiver compatibility is not claimed. A browser link or a YouTube
URL is not equivalent to a certified Cast receiver.

## Install

Download the ARM64 release, extract it into the repository directory, then run
`scripts/install-zero-tv.sh`. The installer installs the UI and enables the
phone-remote user service. See `INSTALL.md` for the exact commands.

## Safety

ZERO TV must remain an opt-in session. It must not replace the host OS, disable
networking, stop SSH, or freeze the compositor. The phone remote uses plain
HTTP and is intended only for a trusted private Wi-Fi network; never expose
port 8765 to the public internet.

## Build

GitHub Actions builds the ARM64 executable. See
`.github/workflows/build-arm64.yml`.
