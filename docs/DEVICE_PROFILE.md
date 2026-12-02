# Validated device profile

This document records observations from the Cardputer Zero Lite SSH audit on
2026-12-02. It is not a claim about every hardware revision.

## Confirmed

- Device-tree model: `Raspberry Pi Compute Module 0 Rev 1.0`.
- OS: Debian GNU/Linux 13.7 (Trixie), ARM64.
- Kernel: `6.18.39+rpt-rpi-v8`.
- CPU: four ARM Cortex-A53 cores, 600 MHz minimum / 1 GHz maximum.
- Linux-visible RAM: `MemTotal: 361392 kB` (about 353 MiB).
- Boot configuration: `gpu_mem=128`, `dtoverlay=vc4-kms-v3d,cma-64`.
- DRM: `card0-HDMI-A-1` was connected and advertised 1920x1080 modes
  while the TV was connected. The internal SPI panel was on a separate DRM card.
- Graphics session: `labwc` is running; APPLaunch runs as a separate user service.
- Networking: `wlan0` is managed by NetworkManager; SSH is active.
- Bluetooth: BlueZ is active and the controller reports Audio Sink and AVRCP roles.
- Audio: ALSA devices and PipeWire are present.
- Media tools already installed: FFmpeg, mpv, VLC, Chromium and yt-dlp.
- Hardware codec nodes are exposed through bcm2835 V4L2 devices in PipeWire's
  device inventory; exact codec formats and usable decode paths still require testing.
- Swap: 352 MiB zram (priority 100) and a 4 GiB swap file (priority -2).
  At audit time zram used about 139 MiB; the swap file showed 0 used.

## Memory interpretation

The system-visible `MemTotal` is not the same thing as the device's marketed
or board-level physical RAM. The current boot configuration reserves 128 MiB
for GPU memory, and Linux reports about 353 MiB available to the OS. Use
`MemAvailable`, memory pressure and per-process PSS/RSS measurements when
evaluating TV mode. Do not treat the page cache as garbage or routinely drop it.

## Display and process topology

The current Wayland compositor is `labwc` in the logged-in graphical session.
APPLaunch is a separate user service under `app.slice`. PipeWire and
WirePlumber are separate user services. The interactive desktop's panel and
file manager are children of the graphical session scope, not separate
systemd services.

Do not freeze the whole graphical session: doing so would also freeze the
compositor needed by a Wayland TV interface. TV mode must keep its compositor,
TV UI, APPLaunch confirmation bridge, network management and SSH path alive.
Other components can only be suspended after they are placed in independently
manageable units or otherwise given a tested, reversible lifecycle.

## Still unverified

- Whether the running kernel exposes cgroup v2 freezer support. The audit found
  no `/sys/fs/cgroup/cgroup.freeze` file, despite systemd 257 offering
  `freeze` and `thaw` commands. Check kernel config and cgroup mount details.
- Actual hardware video decode formats and whether mpv/FFmpeg can use them.
- HDMI audio output selection and hot-plug behaviour.
- Whether the TV supports CEC input/control.
- Internal-screen HDMI confirmation event path and display hand-off behaviour.
- Sustainable 1080p playback performance and thermal behaviour.
- Native Google Cast receiver compatibility. It must not be promised based
  only on Chromium or yt-dlp being installed.

## Design constraints

- No compiling on the Cardputer. Build and test on GitHub Actions runners.
- No automatic entry into TV mode merely because HDMI is connected.
- No destructive service changes during diagnostics.
- Preserve SSH and Wi-Fi management during all mode transitions.
- Record pre-TV service states and restore only services that were active before
  entering TV mode.
