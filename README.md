# ZERO TV

An opt-in HDMI entertainment shell for the M5Stack Cardputer Zero Lite.

> **Status: early development.** The current Qt6 screen is a rendering/build
> milestone, not a finished Smart TV product. Phone pairing currently queues
> remote actions; the UI/player is not yet connected to that queue. Embedded
> video playback, HDMI consent flow, service suspension, and casting are not
> implemented. Do not treat the current release as a complete media appliance.

## Target device

The measured target is a Cardputer Zero Lite reporting Raspberry Pi Compute
Module 0 Rev 1.0, Debian 13 ARM64, Linux 6.18.39+rpi-rpi-v8, four Cortex-A53
cores, and about 353 MiB of Linux-visible RAM. HDMI was detected at 1920x1080
60 Hz. The internal SPI panel and HDMI use separate DRM devices; this matters
for the future consent prompt and display routing.

## Current implementation

- Qt6 Widgets interface rendered with QPainter, running as a client inside the
  existing labwc Wayland session. It does not start a second compositor.
- ARM64 binary built by GitHub Actions; compilation is not performed on the
  Cardputer.
- User-level systemd service. It is not enabled for autostart.
- Keyboard navigation for the current interface.
- A separate Python standard-library phone-remote prototype with one-time
  pairing and authenticated, allow-listed actions. The action queue is not yet
  connected to the TV UI or media player.

## Research and design constraints

The official CardputerZero launcher uses LVGL 9.5 and a Linux framebuffer
backend for the small internal display. That is a useful reference for the
device-side consent UI, input handling, and native application lifecycle. It
does not by itself solve the separate HDMI Wayland display problem.

The TV UI currently uses Qt6/Wayland because the HDMI display is already
managed by labwc. This avoids taking DRM/KMS ownership away from the desktop.
Do not replace the renderer or claim hardware acceleration without testing on
the actual device.

## Planned product milestones

1. Reliable start/stop on HDMI with clear logs and no desktop/SSH disruption.
2. HDMI hot-plug observer plus explicit YES/NO consent on the internal display.
3. Real media library and player integration, with codec capabilities detected
   at runtime rather than assumed.
4. Authenticated phone remote connected to navigation and playback controls.
5. Safe, reversible suspension of selected nonessential services, restoring
   exactly the services that were active before TV mode.
6. Polished transitions, animations, settings, app catalogue, and further
   media handoff integrations.

Google Cast receiver compatibility is not claimed. A browser link or a
YouTube URL is not equivalent to a certified Cast receiver.

## Repository map

- `src/` — Qt6 HDMI interface.
- `remote/` — local phone remote prototype.
- `systemd/` — user services (not enabled automatically).
- `scripts/` — diagnostics and installation helpers.
- `docs/ARCHITECTURE.md` — process boundaries and rendering decisions.
- `docs/DEVICE_PROFILE.md` — measured hardware profile.
- `docs/MEMORY_FREEZE_POLICY.md` — reversible service suspension policy.
- `docs/ROADMAP.md` — milestones and acceptance criteria.

## Safety

ZERO TV must remain an opt-in session. It must not replace the host OS, disable
networking, stop SSH, or freeze the compositor. System changes require a
backup, explicit consent, and a tested recovery path.

## Build

GitHub Actions builds the ARM64 executable. See
`.github/workflows/build-arm64.yml` and `INSTALL.md`.
