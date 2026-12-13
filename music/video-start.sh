#!/bin/bash
set -euo pipefail
src="$(cd -- "$(dirname -- "$0")" && pwd)"
app="$HOME/.local/share/zero-music"
cli="$HOME/.local/bin/zero-music"
cd "$app"
case "${1:-}" in
    --skip|--prefer) args=(--retry) ;;
    --retire-tv|"") args=() ;;
    *) echo "Допустимы --skip, --prefer или --retire-tv" >&2; exit 1 ;;
esac
if [[ "${1:-}" == "--skip" ]]; then
    [[ "${2:-}" =~ ^[a-zA-Z0-9_-]{11}$ ]] || { echo "Invalid YouTube ID"; exit 1; }
    mkdir -p "$HOME/.config/zero-music/skip-clips"
    touch "$HOME/.config/zero-music/skip-clips/$2"
    echo "Пропускаю $2"
fi
if [[ "${1:-}" == "--retire-tv" ]]; then
    for unit in zero-tv-ui.service zero-tv-remote.service; do
        if [[ -f "$HOME/.config/systemd/user/$unit" ]]; then
            systemctl --user disable --now "$unit"
        fi
    done
    "$cli" auto
fi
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
exec bash "$src/upgrade.sh" "${args[@]}"
