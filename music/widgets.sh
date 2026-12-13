#!/bin/bash
set -euo pipefail
src="$(cd -- "$(dirname -- "$0")" && pwd)"
app="$HOME/.local/share/zero-music"
cli="$HOME/.local/bin/zero-music"
cfg="$HOME/.config/zero-music"
cd "$app"
test -x "$cli" && grep -q '^def selected_scene' receiver.py && systemctl --user is-active --quiet zero-music.service || {
    echo 'Нужна работающая версия ZERO Music с автопоиском.' >&2
    exit 1
}
command -v mpv >/dev/null
test -x "$HOME/.local/share/zero-music-video/bin/python"
/usr/bin/python3 -B - "$src" <<'PY'
import sys
sys.path.insert(0,sys.argv[1])
import cinema,weather,view,route
PY
mkdir -p "$cfg"
backup=$(mktemp -d "$app/previous-widgets.XXXXXXXX")
for f in weather.py view.py cinema.py route.py; do
    if [[ -f "$f" ]]; then cp -p "$f" "$backup/"; fi
    install -m 644 "$src/$f" "$f.new"
done
"$cli" cover
"$cli" hide
restore() {
    trap - ERR
    cp -p "$backup"/*.py "$app/"
    "$cli" show
}
trap restore ERR
sleep 1
for f in weather.py view.py cinema.py route.py; do mv -f "$f.new" "$f"; done
touch "$cfg/weather"
"$cli" covers-on
"$cli" gestures-on
"$cli" lite
"$cli" video
trap - ERR
echo "Видео → природа → обложка. На телефоне дважды поставь на паузу и возобнови за 5 секунд."
echo "Прежняя версия — $backup"
pactl get-default-sink
