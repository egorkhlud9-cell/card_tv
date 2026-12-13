#!/bin/bash
set -euo pipefail
src="$(cd -- "$(dirname -- "$0")" && pwd)"
cli="$HOME/.local/bin/zero-music"
cd "$HOME/.local/share/zero-music"
"$cli" cover
/usr/bin/python3 -B -c 'import sys;compile(open(sys.argv[1]).read(),sys.argv[1],"exec")' "$src/cinema.py"
if ! cmp -s cinema.py "$src/cinema.py"; then
    cp -p cinema.py "$(mktemp ./cinema-backup.XXXXXXXX)"
    install -m 644 "$src/cinema.py" cinema.py.new
    mv -f cinema.py.new cinema.py
fi
systemctl --user start zero-music.service
sleep 1
if /usr/bin/python3 -B - <<'PY'
import array,json,subprocess,time
import route,bridge
from receiver import STATE

def sample(sink):
    # Read only this HDMI output's monitor. Never open the microphone.
    with subprocess.Popen(["parec","--device="+sink+".monitor","--raw","--format=s16le",
                           "--channels=1","--rate=8000","--latency-msec=100"],
                          stdout=subprocess.PIPE) as p:
        try:
            raw=p.communicate(timeout=1.6)[0]
        except subprocess.TimeoutExpired:
            p.terminate()
            raw=p.communicate()[0]
    return max(map(abs,array.array("h",raw[:len(raw)//2*2])),default=0)

def verify():
    target=route.choose_sink(route.listing("sinks"),True)
    if not target or not route.hdmi_connected():
        print("Нет активного HDMI")
        return False
    sink=target["name"]
    route.pulse("set-default-sink",sink)
    route.pulse("set-sink-volume",sink,"55%")
    route.pulse("set-sink-mute",sink,"0")
    for _ in range(10):
        streams=[s for s in route.listing("sink-inputs") if
                 s.get("properties",{}).get("application.name")=="ZERO Music" and
                 s["properties"].get("media.name")=="Bluetooth Music"]
        if streams:
            break
        time.sleep(.4)
    if not streams:
        print("Нет потока ZERO Music")
        return False
    for s in streams:
        idx=str(s["index"])
        if str(s["sink"])!=str(target["index"]):
            route.pulse("move-sink-input",idx,sink)
        if s.get("mute"):
            route.pulse("set-sink-input-mute",idx,"0")
        volumes=[v["value"] for v in s.get("volume",{}).values() if isinstance(v,dict) and "value" in v]
        if volumes and max(volumes)==0:
            route.pulse("set-sink-input-volume",idx,"65%")
    peak=sample(sink)
    meter=bridge.meter() or {}
    print("HDMI",sink,"· пик",peak,"· буфер",meter.get("queue",0),"мс",flush=True)
    return peak>20 and max(meter.get("levels",b""),default=0)>0 and meter.get("queue",0)>=65

for attempt in range(2):
    if verify():
        break
    if attempt or not STATE.exists() or not json.loads(STATE.read_text()).get("playing") or not route.hdmi_connected():
        raise SystemExit(1)
    print("Нет подтверждения звука. Один перезапуск ZERO Music.",flush=True)
    subprocess.run(["systemctl","--user","restart","zero-music.service"],check=True)
    time.sleep(3)
PY
then
    "$cli" video
    echo "Есть сигнал на HDMI в PipeWire. Автопоиск клипов включён."
else
    echo "Остаётся обложка. Проверь воспроизведение на телефоне."
    "$cli" doctor | tail -7
    pactl list short sinks
    pactl list short sink-inputs
    exit 1
fi
