#!/bin/bash
set -eu
cd "$(dirname "$0")"
units=$(ps -C bluealsa,bluealsa-aplay -o unit= | awk '/^[[:space:]]*bluealsa[a-zA-Z0-9@_.-]*\.service[[:space:]]*$/ {print $1}' | sort -u)
if [[ -n "$units" ]]; then
    echo "Temporary stop $units"
    sudo systemctl stop $units
fi
if pgrep -x 'bluealsa|bluealsa-aplay' >/dev/null; then
    ps -C bluealsa,bluealsa-aplay -o unit,comm,args
    echo "BlueALSA still active"
    exit 1
fi
systemctl --user stop zero-music.service
trap 'systemctl --user start zero-music.service' EXIT
systemctl --user restart pipewire.service pipewire-pulse.service wireplumber.service
sleep 4
bash check-hdmi.sh
hdmi=$(pactl list short sinks | awk '/hdmi/ {print $2; exit}')
test -n "$hdmi"
pactl set-default-sink "$hdmi"
pactl set-sink-mute "$hdmi" 0
pactl set-sink-volume "$hdmi" 55%
"$HOME/.local/bin/zero-music" auto
