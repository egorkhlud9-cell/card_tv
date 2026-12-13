#!/bin/bash
set -eu
cd "$HOME/.local/share/zero-music"
/usr/bin/python3 -B - <<'PY'
import os,json,re
from pathlib import Path
import cinema
state=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music/now.json"
try:
    d=json.loads(state.read_text())
except (ValueError,OSError):
    raise SystemExit("Включи песню на телефоне.")
if not d.get("title") or not d.get("artist"):
    raise SystemExit("Жду название песни и исполнителя от телефона.")
cached=cinema.stream_file(state,d)
vid=None
if d.get("movie")=="Клип" and d.get("scene")=="video" and not cinema.local_clip(d):
    try:
        vid=json.loads(cached.read_text())[2]
    except (ValueError,TypeError,IndexError,OSError):
        pass
if isinstance(vid,str) and re.fullmatch("[a-zA-Z0-9_-]{11}",vid):
    cinema.SKIP.mkdir(parents=True,exist_ok=True)
    (cinema.SKIP/vid).touch()
    print("Пропускаю",vid)
else:
    print("Повторяю поиск",d["artist"],d["title"])
cached.unlink(missing_ok=True)
PY
"$HOME/.local/bin/zero-music" cover
sleep 1
"$HOME/.local/bin/zero-music" video
