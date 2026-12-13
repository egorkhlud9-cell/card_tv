#!/bin/bash
set -euo pipefail
src="$(cd -- "$(dirname -- "$0")" && pwd)"
app="$HOME/.local/share/zero-music"
cli="$HOME/.local/bin/zero-music"
cfg="$HOME/.config/zero-music"
cd "$app"
test -x "$cli" && test -f screen.so && systemctl --user is-active --quiet zero-music.service || {
    echo 'Нужна активная служба ZERO Music с Wayland.' >&2
    exit 1
}
if ! /usr/bin/python3 -c 'import ctypes; ctypes.CDLL("libmpv.so.2")' 2>/dev/null; then
    sudo apt-get install -y --no-install-recommends --no-upgrade --no-remove libmpv2
fi
/usr/bin/python3 -B - "$src" <<'PY'
import sys,ctypes
sys.path.insert(0,sys.argv[1])
import cinema,film
ctypes.CDLL("libmpv.so.2").mpv_render_context_render
ctypes.CDLL("./screen.so").zm_present
PY
mkdir -p "$cfg"
backup=$(mktemp -d "$app/previous-film.XXXXXXXX")
for f in film.py cinema.py; do
    if [[ -f "$f" ]]; then cp -p "$f" "$backup/"; fi
    install -m 644 "$src/$f" "$f.new"
done
"$cli" cover
sleep 1
mv -f film.py.new film.py
mv -f cinema.py.new cinema.py
touch "$cfg/native-film"
since=$(date '+%Y-%m-%d %H:%M:%S')
"$cli" video
echo "Полноэкранный режим включён. Копия — $backup"
for ((i=0;i<45;i++)); do
    sleep 1
    log=$(journalctl --user -u zero-music --since "$since" --no-pager -o cat | grep -E 'Video |PCM empty' | tail -18 || true)
    if [[ "$log" == *"fullscreen first frame"* || "$log" == *"Video → cover"* ]]; then
        sleep 3
        break
    fi
done
journalctl --user -u zero-music --since "$since" --no-pager -o cat | grep -E 'Video |PCM empty' | tail -20 || true
