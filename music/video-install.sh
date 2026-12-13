#!/bin/bash
set -euo pipefail
app="$HOME/.local/share/zero-music-video"
sudo apt-get install -y --no-install-recommends --no-remove mpv python3-venv
/usr/bin/python3 -m venv "$app"
"$app/bin/python" -m pip install --no-cache-dir --upgrade --only-binary=:all: yt-dlp yt-dlp-ejs deno
"$app/bin/yt-dlp" --version
"$app/bin/deno" --version
