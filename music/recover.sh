#!/bin/bash
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
app="$HOME/.local/share/zero-music"
cli="$HOME/.local/bin/zero-music"
cd "$app"
test -x "$cli" && test -x zero-pcm || { echo "Нужна установленная версия ZERO Music 2"; exit 1; }
"$cli" cover
"$cli" gestures-off
"$cli" focus-off
"$cli" covers-on
"$cli" standard
"$cli" lite
"$cli" auto
/usr/bin/python3 -B - "$src" <<'PY'
import sys
sys.path.insert(0,sys.argv[1])
import receiver, cinema, view, covers
try:
    import json
    d=json.loads(receiver.STATE.read_text())
    _,p=covers.source(d)
    if p and not p.exists():
        p.with_suffix(".miss").unlink(missing_ok=True)
except (OSError,ValueError):
    pass
PY
for file in receiver.py cinema.py weather.py view.py covers.py; do
    perm=644
    if [[ "$file" == receiver.py ]]; then perm=755; fi
    install -m "$perm" "$src/$file" "$file.new"
    mv -f "$file.new" "$file"
done
systemctl --user restart zero-music.service
sleep 4
/usr/bin/python3 -B - <<'PY'
from route import hdmi_connected,choose_sink,listing,pulse,vc4_sink
if hdmi_connected():
    sink=choose_sink(listing("sinks"),True) or vc4_sink()
    if sink:
        name=sink["name"]
        pulse("set-default-sink",name)
        pulse("set-sink-volume",name,"65%")
        pulse("set-sink-mute",name,"0")
        for item in listing("sink-inputs"):
            props=item.get("properties",{})
            if props.get("application.name")=="ZERO Music" and props.get("media.name")=="Bluetooth Music":
                idx=str(item["index"])
                if item["sink"]!=sink["index"]:
                    pulse("move-sink-input",idx,name)
                pulse("set-sink-input-mute",idx,"0")
        print("HDMI",name)
PY
"$cli" doctor | tail -6
pactl list short sink-inputs
