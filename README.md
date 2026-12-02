# ZERO TV

A lightweight, consent-based Smart TV environment for the M5Stack Cardputer Zero Lite.

> **Status: early development / hardware validation required.**
>
> This repository is the engineering foundation for ZERO TV. It does not yet claim
> Chromecast receiver compatibility, a complete app store, or a finished TV launcher.
> Hardware-specific behaviour must be verified on a real Cardputer Zero Lite before
> enabling any system changes.

## Product direction

ZERO TV turns the Cardputer Zero Lite into an on-demand HDMI media appliance:

- HDMI connection is detected, but TV mode is **never entered automatically**.
- The user explicitly accepts or declines TV mode on the device.
- A dedicated TV interface is shown on the external display.
- A phone connects to a local, authenticated remote-control web app.
- Debian and the normal Cardputer environment remain recoverable.
- The interface is designed for low memory use and graceful degradation.

## Hardware target

The validated device reports **Raspberry Pi Compute Module 0 Rev 1.0**, four
ARM Cortex-A53 cores (up to 1 GHz), Debian 13 (Trixie) ARM64, and Linux
6.18.39+rpt-rpi-v8. Linux currently reports **361,392 kB (about 353 MiB) of
system-visible RAM**. The boot configuration reserves 128 MiB with
`gpu_mem=128`; do not confuse this with installed physical RAM. The HDMI
connector was detected and advertised 1920×1080 modes during validation.
See [the measured device profile](docs/DEVICE_PROFILE.md).

## Repository map

- `docs/ARCHITECTURE.md` — system boundaries and process model.
- `docs/ROADMAP.md` — milestones and acceptance criteria.
- `docs/DEVICE_VALIDATION.md` — safe commands to collect hardware facts.
- `docs/DEVICE_PROFILE.md` — measurements from the actual Cardputer Zero Lite.
- `docs/MEMORY_FREEZE_POLICY.md` — reversible service suspension and recovery policy.
- `remote/` — local phone remote service.
- `scripts/` — read-only diagnostics and safe HDMI status checks.
- `systemd/` — example user services (not enabled automatically).
- `ui/` — interface design and preview assets.

## Safety and installation policy

The first milestone is read-only diagnostics and a local remote prototype.
No installer will overwrite boot configuration, replace the desktop, disable
network services, or change display-manager configuration without an explicit
backup and a reversible uninstall path.

Never run an installer as root until its actions have been reviewed.

## Development

The initial remote service uses Python's standard library only. See
[`remote/README.md`](remote/README.md).

## License

MIT. See [LICENSE](LICENSE).


## Native ZERO TV interface

A first runnable native SDL2/SDL_ttf interface is included. It runs inside the existing labwc Wayland session and is built for ARM64 by GitHub Actions; the Cardputer does not compile the project. See [Build and first run](docs/BUILD_AND_FIRST_RUN.md) and the `Build ZERO TV (ARM64)` workflow. This is an early runnable UI milestone, not yet the complete media/casting or TV-mode orchestration system.
