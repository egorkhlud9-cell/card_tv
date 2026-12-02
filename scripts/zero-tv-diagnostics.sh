#!/usr/bin/env bash
# Read-only diagnostics for Cardputer Zero Lite. Does not install or modify anything.
set -u
echo "ZERO TV diagnostics — $(date -Is)"
echo
echo "== OS / kernel =="
cat /etc/os-release 2>/dev/null | sed -n '1,8p'
uname -a
echo
echo "== memory =="
free -h 2>&1
grep -E 'MemTotal|MemAvailable|SwapTotal|SwapFree' /proc/meminfo 2>/dev/null
echo
echo "== DRM connectors =="
shopt -s nullglob
for d in /sys/class/drm/*; do
  [[ -e "$d/status" ]] || continue
  echo "--- $d"
  printf 'status: '; cat "$d/status" 2>/dev/null || true
  printf 'enabled: '; cat "$d/enabled" 2>/dev/null || true
  echo "modes:"
  cat "$d/modes" 2>/dev/null || true
done
echo
echo "== DRM nodes =="
ls -la /dev/dri 2>&1 || true
echo
echo "== session =="
printf 'XDG_SESSION_TYPE=%s WAYLAND_DISPLAY=%s DISPLAY=%s\n' \
  "${XDG_SESSION_TYPE-}" "${WAYLAND_DISPLAY-}" "${DISPLAY-}"
ps -eo pid,comm,args | grep -E 'labwc|wayfire|weston|sway|Xorg|Xwayland|APPLaunch' | grep -v grep || true
echo
echo "== wayland sockets (connect test) =="
RT="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
for f in "$RT"/wayland-*; do
  [[ -S "$f" ]] || continue
  if python3 -c 'import socket,sys;s=socket.socket(socket.AF_UNIX);s.settimeout(1);s.connect(sys.argv[1])' "$f" 2>/dev/null; then
    echo "$f: LIVE"; else echo "$f: STALE (connection refused)"; fi
done
for pid in $(pgrep -x labwc 2>/dev/null); do
  echo "labwc pid $pid env:"; tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -E '^(WAYLAND_DISPLAY|XDG_RUNTIME_DIR)=' || true
done
echo
echo "== audio / network / bluetooth =="
ls -la /dev/snd 2>&1 || true
ip -brief address 2>&1 || true
rfkill list 2>&1 || true
systemctl is-active bluetooth 2>&1 || true
echo
echo "== available media tools =="
for c in ffmpeg mpv chromium chromium-browser wayland-info kmsprint modetest; do command -v "$c" || true; done
echo
echo "== disk =="
df -h / 2>&1
echo
echo "Diagnostics complete. No system settings were changed."
