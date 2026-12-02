# ZERO TV — first build and run

The first implementation is a native SDL2/SDL_ttf Wayland application. It runs inside the existing labwc session; it does not replace the compositor, LightDM, SSH, NetworkManager, or the Cardputer desktop.

## Build
GitHub Actions workflow **Build ZERO TV (ARM64)** compiles on an ARM64 GitHub runner. Download the `zero-tv-linux-arm64` artifact and extract it. The executable is named `zero-tv`.

## Install on Cardputer
Copy the extracted `zero-tv` and this repository's `systemd/zero-tv-ui.service` plus `scripts/install-zero-tv.sh` into a local checkout, then run:
```bash
bash scripts/install-zero-tv.sh
```
The installer does not enable autostart and does not change desktop services. Start it manually:
```bash
systemctl --user start zero-tv-ui.service
```
Exit the interface with Escape, or stop it over SSH:
```bash
systemctl --user stop zero-tv-ui.service
```

## Controls
- Left / Right: switch sidebar sections
- Up / Down: move focus across featured cards
- Enter: open the selected destination
- Escape: exit

## Current implementation boundary
This is the first runnable UI milestone: native fullscreen shell, dark visual design, clock, navigation, focus states, and launch actions. YouTube opens the TV web experience; it is not a certified Google Cast receiver. The phone remote, real media backend, HDMI hotplug confirmation on the Cardputer display, and reversible background-service orchestration are subsequent integration milestones. Do not enable automatic TV-mode switching yet.
