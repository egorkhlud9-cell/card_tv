#!/bin/bash
set -euo pipefail
src="$(cd -- "$(dirname -- "$0")" && pwd)"
app="$HOME/.local/share/zero-music"
bin="$HOME/.local/share/zero-music-video/bin"
cli="$HOME/.local/bin/zero-music"
cd "$app"
test -f "$app/receiver.py" && grep -q '^class VideoGuard' receiver.py || {
    echo 'Нужна версия с защитой звука. Сначала запусти recover.sh.' >&2
    exit 1
}
if [[ "${1:-}" == "--skip" ]]; then
    [[ "${2:-}" =~ ^[a-zA-Z0-9_-]{11}$ ]] || { echo "Invalid YouTube ID"; exit 1; }
    mkdir -p "$HOME/.config/zero-music/skip-clips"
    touch "$HOME/.config/zero-music/skip-clips/$2"
    echo "Пропускаю $2"
fi
if ! command -v mpv >/dev/null || ! "$bin/python" -c 'import yt_dlp' 2>/dev/null; then
    bash "$src/video-install.sh"
fi
mkdir -p videos
/usr/bin/python3 -B - "$src" <<'CHECK'
import sys
sys.path.insert(0,sys.argv[1])
import receiver,focus,cinema
CHECK
"$bin/python" -B -c 'import sys;sys.path.insert(0,sys.argv[1]);import cinema' "$src"
changed=no
for file in receiver.py focus.py cinema.py video-link.py; do
    if ! cmp -s "$src/$file" "$file"; then changed=yes; fi
done
if [[ "$changed" == yes ]]; then
    # Update the in-memory supervisor as well as future child processes.
    saved=$(mktemp -d "$app/previous-video.XXXXXXXX")
    for file in receiver.py focus.py cinema.py video-link.py; do
        if [[ -f "$file" ]]; then cp -p "$file" "$saved/"; fi
        perm=644
        if [[ "$file" == receiver.py ]]; then perm=755; fi
        install -m "$perm" "$src/$file" "$file.new"
    done
    echo "Обновление ZERO Music. Копия прежней версии — $saved"
    systemctl --user stop zero-music.service
    rollback() {
        trap - ERR
        cp -p "$saved"/*.py "$app/"
        systemctl --user restart zero-music.service
        echo 'Ошибка запуска. Возвращена прежняя версия.' >&2
        exit 1
    }
    trap rollback ERR
    for file in receiver.py focus.py cinema.py video-link.py; do mv -f "$file.new" "$file"; done
    "$cli" cover
    systemctl --user start zero-music.service
    sleep 2
    systemctl --user is-active --quiet zero-music.service
    trap - ERR
else
    "$cli" cover
    systemctl --user start zero-music.service
fi
if [[ "${1:-}" == "--retire-tv" ]]; then
    for unit in zero-tv-ui.service zero-tv-remote.service; do
        if [[ -f "$HOME/.config/systemd/user/$unit" ]]; then
            systemctl --user disable --now "$unit"
        fi
    done
    "$cli" auto
fi
install -m 755 "$src/next-clip.sh" "$HOME/.local/bin/zero-next-clip"
if [[ "${1:-}" == "--prefer" ]]; then
    [[ $# == 4 && "$4" =~ ^[a-zA-Z0-9_-]{11}$ ]] || { echo 'Usage: --prefer artist title video-ID'; exit 1; }
    /usr/bin/python3 -B - "$2" "$3" "$4" <<'PIN'
import sys,os,json
from pathlib import Path
import cinema
artist,title,vid=sys.argv[1:]
if not cinema.clean(artist) or not cinema.clean(title):
    sys.exit("Empty artist or title")
cinema.PREF.mkdir(parents=True,exist_ok=True)
cinema.preference_file(artist,title).write_text(vid)
(cinema.SKIP/vid).unlink(missing_ok=True)
runtime=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music"
for cached in runtime.glob("stream3-*"):
    try:
        if json.loads(cached.read_text())[2]==vid:
            cached.unlink()
    except (OSError,ValueError,IndexError,TypeError,KeyError):
        pass
print("Приоритет",artist,title,vid,"· свежая ссылка")
PIN
fi
mpv --version | head -1 || true
"$bin/yt-dlp" --version
"$bin/deno" --version | head -1 || true
"$cli" lite
"$cli" covers-on
sleep 1
since=$(date '+%Y-%m-%d %H:%M:%S')
"$cli" video
echo 'Автопоиск включён для всех треков. Проверяю первый запуск.'
/usr/bin/python3 -B - <<'PY'
import os,json,time
from pathlib import Path
state=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music/now.json"
last=None
song=None
start=time.monotonic()
while time.monotonic()-start<63:
    try:
        d=json.loads(state.read_text())
    except (OSError,ValueError):
        d={}
    track=(d.get("artist"),d.get("title"))
    if track!=song and all(track):
        print("Трек",*track,flush=True)
        song=track
    elapsed=time.monotonic()-start
    status=d.get("movie") or ("Ожидание музыки" if not d.get("playing") else "Проверка буфера")
    if status!=last:
        print(f"{elapsed:.1f} с · {status}",flush=True)
        last=status
    if status=="Клип":
        for _ in range(24):
            try:
                sample=(state.parent/"video-stats").read_text()
                if sample:
                    print(sample,flush=True)
                    break
            except OSError:
                pass
            time.sleep(.4)
        break
    if elapsed>3 and d.get("scene")=="cover" and d.get("tv"):
        print("На этой песне останется обложка. Следующий трек проверится автоматически.")
        break
    if elapsed>6 and d and not d.get("tv"):
        print("Автопоиск ждёт активного HDMI.")
        break
    if elapsed>6 and not d.get("playing"):
        print("Запусти песню на телефоне. Режим уже выбран.")
        break
    time.sleep(.4)
PY
journalctl --user -u zero-music.service --since "$since" --no-pager -o cat | grep -E 'Video|PCM empty|Receiver:|mpv:' | tail -22 || true
