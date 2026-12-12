#!/bin/bash
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/tone.wav"; rmdir "$tmp"' EXIT
/usr/bin/python3 - "$tmp/tone.wav" <<'PY'
import math, struct, sys, wave
import route
sink = route.vc4_sink()
if not sink:
    raise SystemExit("HDMI disconnected or no vc4hdmi")
print("HDMI →", sink["name"])
with wave.open(sys.argv[1], "wb") as w:
    w.setparams((2,2,48000,0,"NONE","NONE"))
    for hz in (440,660):
        w.writeframes(b"".join(struct.pack("<h",int(4200*math.sin(math.pi*i/18000)**2*math.sin(2*math.pi*i*hz/48000)))*2 for i in range(18000)))
route.run("paplay", "--device="+sink["name"], sys.argv[1], timeout=7)
PY
pactl list short sinks
ps -eo user,comm | grep -E 'wireplumber|bluealsa|pulseaudio|pipewire' || true
