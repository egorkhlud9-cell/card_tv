# Roadmap

## Milestone 0 — repository and diagnostics
- [x] Establish project structure and product constraints.
- [x] Add read-only device diagnostics.
- [x] Add HDMI connector status inspection.
- [x] Add phone-remote proof of concept.
- [ ] Run diagnostics on the actual Cardputer Zero Lite.

## Milestone 1 — hardware validation
- [ ] Confirm DRM connector names and hot-plug behaviour.
- [ ] Confirm whether the built-in LCD and HDMI are independent DRM devices.
- [ ] Identify the existing compositor/session manager and input devices.
- [ ] Measure idle RAM, free memory, GPU memory split and thermal behaviour.
- [ ] Confirm HDMI audio routing and Bluetooth audio profiles.
- [ ] Confirm available H.264 hardware decode path.

## Milestone 2 — native TV shell
- [ ] Select renderer based on measured hardware compatibility.
- [ ] Build 1080p layout with focus navigation and phone control.
- [ ] Add reduced-motion and low-memory modes.
- [ ] Implement startup animation with a static fallback.
- [ ] Add consent prompt on the internal display.

## Milestone 3 — media and phone integration
- [ ] Local media playback.
- [ ] YouTube playback path validated on-device.
- [ ] Phone URL hand-off.
- [ ] Investigate official/compatible YouTube Cast receiver support; do not claim Chromecast support until tested.
- [ ] Queue, playback state and seek controls.

## Milestone 4 — settings and polish
- [ ] Day/night theme schedule.
- [ ] App ordering, favourites and home-screen layout.
- [ ] Ambient mode and screensaver.
- [ ] Bluetooth device selection.
- [ ] Settings backup and restore.

## Milestone 5 — packaging
- [ ] Reversible installer and uninstaller.
- [ ] systemd user services, disabled by default.
- [ ] Logs and recovery mode.
- [ ] Release artifacts and installation guide.

## Release gate

A feature is not marked complete because a button exists. It must work on the target hardware,
survive restart, handle errors, and have a documented fallback.
