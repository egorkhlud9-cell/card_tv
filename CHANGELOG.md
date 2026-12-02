# Changelog

## 0.1.0 — initial engineering foundation
- Created ZERO TV repository structure and hardware validation plan.
- Added read-only diagnostics for DRM, memory, audio, input and network.
- Added standard-library mobile remote prototype with one-time pairing and allow-listed action queue.
- Documented that media playback, Cast compatibility and native HDMI UI remain unverified.

## 0.4.0
- New Google-TV-style interface: top navigation, hero banner, card rows.
- Repaints only while something moves (idle CPU near zero).
- Library scans ~/Videos, ~/Movies, ~/Downloads and USB drives; Continue watching history.
- Video playback through mpv (if installed) with remote control over the mpv socket.
- Settings show real network, sound, storage and memory information.
- Wayland launcher picks a live compositor socket (fixes "Connection refused").
