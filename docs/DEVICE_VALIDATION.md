# Device validation

Run these commands on the Cardputer over SSH and send the complete output back before installing
or enabling any ZERO TV service. They are read-only.

```bash
echo '=== OS / KERNEL ==='
cat /etc/os-release
uname -a
uname -m

echo '=== MEMORY ==='
free -h
grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree' /proc/meminfo

echo '=== DRM DEVICES / CONNECTORS ==='
ls -la /dev/dri 2>&1
for d in /sys/class/drm/*; do
  [ -e "$d" ] || continue
  echo "--- $d"
  [ -r "$d/status" ] && cat "$d/status"
  [ -r "$d/enabled" ] && cat "$d/enabled"
  [ -r "$d/modes" ] && cat "$d/modes"
done

echo '=== DISPLAY / SESSION ==='
printf 'XDG_SESSION_TYPE=%s\nWAYLAND_DISPLAY=%s\nDISPLAY=%s\n' \
  "$XDG_SESSION_TYPE" "$WAYLAND_DISPLAY" "$DISPLAY"
ps -eo pid,comm,args | grep -E 'labwc|wayfire|weston|sway|Xorg|Xwayland|APPLaunch' | grep -v grep

echo '=== INPUT ==='
ls -la /dev/input/by-path 2>&1
for d in /sys/class/input/event*/device/name; do
  [ -r "$d" ] && printf '%s: ' "$d" && cat "$d"
done

echo '=== AUDIO ==='
command -v wpctl >/dev/null && wpctl status
command -v pactl >/dev/null && pactl list short sinks
ls -la /dev/snd 2>&1

echo '=== NETWORK / BLUETOOTH ==='
ip -brief address
rfkill list 2>&1
systemctl is-active bluetooth 2>&1
bluetoothctl show 2>&1

echo '=== MEDIA / GRAPHICS TOOLS ==='
for c in ffmpeg mpv chromium chromium-browser wayland-info kmsprint modetest; do
  command -v "$c" || true
done
lsmod | grep -E 'vc4|v3d|drm' || true

echo '=== DISK ==='
df -h /
```

Also report whether the HDMI TV is connected while running the commands. Repeat the DRM section once
with HDMI disconnected and once connected. Do not change boot configuration or install packages yet.
