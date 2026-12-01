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

The target is the Cardputer Zero Lite running Debian 13 (Trixie), ARM64, on the
RP3A0 / BCM2837 platform with 512 MB RAM. HDMI output is up to 1080p30. Exact
kernel, DRM connector names, display topology, GPU driver, audio routing and
available codecs must be detected on the target device rather than assumed.

## Repository map

- `docs/ARCHITECTURE.md` — system boundaries and process model.
- `docs/ROADMAP.md` — milestones and acceptance criteria.
- `docs/DEVICE_VALIDATION.md` — safe commands to collect hardware facts.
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
