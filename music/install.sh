#!/usr/bin/env bash
set -Eeuo pipefail
trap 'printf "\nОшибка на строке %d. Проверь вывод команды выше.\n" "$LINENO" >&2' ERR

if [[ "$EUID" == 0 ]]; then
    echo "Войди по SSH как пользователь рабочего стола и запусти без sudo." >&2
    exit 1
fi

src="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
export PYTHONUTF8=1
app="$HOME/.local/share/zero-music"
cli="$HOME/.local/bin/zero-music"
unit="$HOME/.config/systemd/user/zero-music.service"
wp_dir="$HOME/.config/wireplumber/wireplumber.conf.d"
wp_conf="$wp_dir/91-zero-music.conf"
if [[ ! -S "$XDG_RUNTIME_DIR/bus" ]]; then
    echo "Нет пользовательской сессии D-Bus. Войди напрямую по SSH под тем же пользователем, что и на экране." >&2
    exit 1
fi
if [[ -e "$cli" || -L "$cli" ]] && [[ "$(readlink "$cli" || true)" != "$app/receiver.py" ]]; then
    echo "Уже существует другая программа $cli. Файл оставлен без изменений." >&2
    exit 1
fi
deps=(mpv ffmpeg gcc libc6-dev libpulse-dev libwayland-dev libwayland-bin wayland-protocols python3-pil
      bluez pipewire-bin pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth pulseaudio-utils
      python3 python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 fonts-dejavu-core wlr-randr)
missing=()
for pkg in "${deps[@]}"; do
    if [[ "$(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null || true)" != installed ]]; then
        missing+=("$pkg")
    fi
done
if (( ${#missing[@]} )); then
    sudo apt-get update || echo "Часть индексов недоступна, пробую локальный кэш APT."
    sudo apt-get install -y --no-install-recommends --no-remove "${missing[@]}"
fi
native=$(mktemp -d)
trap 'rm -rf -- "$native"' EXIT
echo "Сборка ZERO Music 2"
bash "$src/build.sh" "$native"
/usr/bin/python3 -B - "$src" <<'PY'
import gi, sys
gi.require_version("Gtk", "3.0")
gi.require_foreign("cairo")
from gi.repository import Gio, Gtk
sys.path.insert(0, sys.argv[1])
import receiver, view, weather, route, blue, bridge, covers, focus
PY
if ! systemctl is-enabled --quiet bluetooth.service || ! systemctl is-active --quiet bluetooth.service; then
    sudo systemctl enable --now bluetooth.service
fi
if ! timeout 8 bluetoothctl power on; then
    if command -v rfkill >/dev/null; then sudo rfkill unblock bluetooth; fi
    sleep 1
    timeout 8 bluetoothctl power on
fi
systemctl --user start pipewire.service pipewire-pulse.service wireplumber.service

install -d "$app" "$HOME/.local/bin" "$(dirname "$unit")"
if systemctl --user is-active --quiet zero-music.service; then
    systemctl --user stop zero-music.service
fi
install -m 0644 "$src"/{coast,dusk}.png "$app/"
install -m 0644 "$src"/{blue,route,pocket,tags,view,weather,film,bridge,covers,focus,cinema,playcheck,video-link,upgrade,studio,studio_panel,studio_frontend,studio_fb,studio_window}.py "$app/"
install -m 0755 "$native"/{zero-pcm,screen.so,zero-film} "$src/engine.sh" "$app/"
mkdir -p "$app/covers"
install -m 0755 "$src/receiver.py" "$app/receiver.py"
ln -sfn "$app/receiver.py" "$cli"
install -m 0644 "$src/zero-music.service" "$unit"

systemctl --user daemon-reload
if [[ "${1:-}" == "--stable" ]]; then
    "$cli" auto
    bash "$app/engine.sh" buffered
fi
wait_for_sink() {
    local i
    for i in {1..5}; do
        if "$cli" check-sink; then return 0; fi
        sleep 1
    done
    return 1
}
if ! wait_for_sink; then
    echo "Роль Bluetooth Audio Sink пока недоступна. Проверяю WirePlumber."
    if [[ ! -e "$wp_conf" && ! -L "$wp_conf" ]]; then
        install -d "$wp_dir"
        cat > "$wp_conf" <<'WP'
# ZERO Music fallback for a dedicated receiver without an active local seat.
wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}
monitor.bluez.properties = {
  bluez5.roles = [ a2dp_sink a2dp_source bap_sink bap_source hfp_hf hfp_ag ]
}
WP
        if ! systemctl --user restart wireplumber.service || ! wait_for_sink; then
            rm -f -- "$wp_conf"
            systemctl --user restart wireplumber.service
        fi
    fi
    if ! "$cli" check-sink; then
        echo "BlueZ не зарегистрировал A2DP Sink. Проверь journalctl --user -u wireplumber -n 25 --no-pager" >&2
        exit 1
    fi
fi
pactl info >/dev/null
systemctl --user enable --now zero-music.service
sleep 1
systemctl --user is-active --quiet zero-music.service
echo "ZERO Music 2 установлен. Диагностика — ~/.local/bin/zero-music doctor"
if [[ -f "$HOME/.config/zero-music/buffered" ]]; then
    echo "Приём музыки через BlueALSA с отдельным буфером."
else
    echo "Приём музыки через PipeWire без отдельного буфера."
fi
if [[ -t 0 && -z "${1:-}" ]]; then
    "$cli" pair
else
    echo "Сопряжение — ~/.local/bin/zero-music pair"
fi
