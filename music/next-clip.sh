#!/bin/bash
set -euo pipefail
cd "$HOME/.local/share/zero-music"
/usr/bin/python3 -B - <<'PY'
import os,json,re
from pathlib import Path
from cinema import SKIP,stream_file
state=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music/now.json"
try:
    d=json.loads(state.read_text())
    if d.get("movie")!="Клип" or d.get("scene")!="video":
        raise ValueError()
    cached=stream_file(state,d)
    vid=json.loads(cached.read_text())[2]
    if not re.fullmatch("[a-zA-Z0-9_-]{11}",vid):
        raise ValueError()
except (IndexError,ValueError,OSError):
    raise SystemExit("Дождись запуска онлайн-клипа.")
SKIP.mkdir(parents=True,exist_ok=True)
(SKIP/vid).touch()
cached.unlink(missing_ok=True)
print("Пропускаю",vid)
PY
"$HOME/.local/bin/zero-music" cover
sleep 1
"$HOME/.local/bin/zero-music" video
