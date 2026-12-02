# Validated device profile

Measured on the user's Cardputer Zero Lite over SSH on 2026-12-02.
These observations describe this unit and boot, not every hardware revision.

## Confirmed hardware and OS

- Device-tree model: `Raspberry Pi Compute Module 0 Rev 1.0`.
- OS: Debian GNU/Linux 13.7 (Trixie), ARM64.
- Kernel: `6.18.39+rpt-rpi-v8`.
- CPU: four ARM Cortex-A53 cores, 600 MHz minimum / 1 GHz maximum.
- Linux-visible RAM: `MemTotal: 361392 kB` (about 353 MiB).
- Boot configuration: `gpu_mem=128`, `dtoverlay=vc4-kms-v3d,cma-64`.
- GPU memory reported by `vcgencmd`: 128 MiB.
- CMA pool: 64 MiB total; only 56 KiB free at audit time. This is a snapshot,
  not proof of a leak. The graphics/video stack must be profiled under load.
- HDMI: `card0-HDMI-A-1` was connected and advertised 1920x1080 modes.
- Internal SPI display: separate DRM card, 320x170.
- Graphics session: `labwc` is running; APPLaunch is a separate user service.
- Networking: `wlan0` is managed by NetworkManager; SSH is active.
- Bluetooth: BlueZ is active; controller reports Audio Sink and AVRCP roles.
- Audio: ALSA devices and PipeWire are present; HDMI ALSA playback device exists.
- Media tools already installed: FFmpeg, mpv, VLC, Chromium and yt-dlp.
- Broadcom V4L2 codec nodes are exposed. Actual accelerated formats and stable
  mpv/FFmpeg decode paths still require playback tests.

## Memory snapshot

At audit time:
- RAM: 352 MiB total, 245 MiB used, 26 MiB free, 142 MiB buff/cache,
  about 107 MiB available.
- zram: 352 MiB, about 139 MiB used.
- Swap file: 4 GiB, 0 used.
- Slab: about 52 MiB, of which about 18 MiB was reclaimable.
- CMA: 64 MiB total, about 56 KiB free.

Do not label page cache as junk or routinely run `drop_caches`. The useful
measure is available memory plus PSI, swap activity, process PSS/RSS and CMA
headroom during a real video workload. The 4 GiB swap file is emergency
headroom, not extra RAM; sustained swapping would make the TV experience poor.

## Process and display topology

- The active Wayland compositor is `labwc` in the graphical session.
- APPLaunch is a separate user service under `app.slice`.
- PipeWire and WirePlumber are separate user services.
- The panel and desktop file manager are children of the graphical session
  scope, not independently managed systemd services.
- SSH, NetworkManager, system D-Bus, logind, udev and the user systemd manager
  are infrastructure and must remain responsive.
- Bluetooth can be powered down when not needed, but must be restored before
  Bluetooth audio/device use. Wi-Fi must stay active for phone remote and
  network streaming.

## Freezer support

The kernel config confirms:
- `CONFIG_CGROUPS=y`
- `CONFIG_CGROUP_FREEZER=y`
- `CONFIG_MEMCG=y`

The host uses cgroup v2. The root cgroup does not expose a root-level
`cgroup.freeze` file, but child service cgroups do expose freezer controls.
systemd 257 provides `systemctl freeze` and `systemctl thaw`. Therefore,
use systemd-managed service cgroups for controlled suspension; do not write
arbitrary freezer state into the root cgroup.

## Still unverified

- Actual hardware video decode formats and whether mpv can use them.
- HDMI audio selection, hot-plug and sink switching.
- CEC support and TV remote input.
- Internal-screen confirmation event path and display hand-off behaviour.
- Stable 1080p playback, frame drops, thermal behaviour and CMA pressure.
- Native Google Cast receiver compatibility. Chromium/yt-dlp alone do not
  provide a Google Cast receiver.

## Non-negotiable design constraints

- No compiling on the Cardputer; build/test on GitHub Actions runners.
- HDMI connection only prompts. It never silently enters TV mode.
- TV mode must be an explicit, reversible session.
- Freeze only independently managed, explicitly approved optional services.
- Never freeze SSH, NetworkManager, D-Bus, logind, udev, systemd user manager,
  the compositor needed by TV UI, TV UI, HDMI watcher, or the active remote.
- Record pre-TV service states and thaw only services that ZERO TV itself froze.
- Do not stop or freeze services while package upgrades or file operations are
  in progress; defer transition or ask the user.
