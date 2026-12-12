#!/usr/bin/env bash
# Switch the A2DP owner. No radio resets, network restarts or global audio clock overrides.
set -Eeuo pipefail
umask 077
action="${1:-buffered}"
case "$action" in buffered|pipewire|restore) ;; *) exit 2 ;; esac
[[ "$EUID" != 0 ]] || { echo "Запусти под пользователем рабочего стола." >&2; exit 1; }
home="$HOME/.config/zero-music"
base="$HOME/.local/share/zero-music"
wp="$HOME/.config/wireplumber/wireplumber.conf.d"
rule="$wp/99-zero-music-receiver.conf"
marker="$home/buffered"
orig="$home/services.before"
mkdir -p "$home" "$wp"
exec 9>"$home/engine.lock"
flock -n 9 || { echo "Переключение уже запущено"; exit 1; }
if [[ -L "$rule" ]] || { [[ -e "$rule" ]] && ! grep -q '^# ZERO Music managed endpoint' "$rule"; }; then
    echo "Чужой файл $rule оставлен без изменений." >&2
    exit 1
fi

units=(bluealsa.service bluealsa-aplay.service)
snapshot() {
    local service enabled active
    for service in "${units[@]}"; do
        enabled=$(systemctl is-enabled "$service" 2>/dev/null || :)
        active=$(systemctl is-active "$service" 2>/dev/null || :)
        printf '%s %s %s\n' "$service" "${enabled:-not-found}" "${active:-inactive}"
    done
}
restore_units() {
    local service enabled active
    while read -r service enabled active; do
        case "$service" in bluealsa.service|bluealsa-aplay.service) ;; *) continue ;; esac
        case "$enabled" in
            enabled) sudo systemctl enable "$service" ;;
            disabled) sudo systemctl disable "$service" ;;
            static|indirect) ;;
            *) continue ;;
        esac
        if [[ "$active" == active ]]; then
            sudo systemctl start "$service"
        else
            sudo systemctl stop "$service"
        fi
    done < "$1"
}
stop_unit() {
    local service="$1" mode
    mode=$(systemctl is-enabled "$service" 2>/dev/null || :)
    if [[ "$mode" == enabled ]]; then
        sudo systemctl disable --now "$service"
    elif systemctl is-active --quiet "$service"; then
        sudo systemctl stop "$service"
    fi
}
wait_receiver() {
    for _ in {1..8}; do
        if "$base/receiver.py" check-sink 2>/dev/null && systemctl --user is-active --quiet wireplumber.service; then
            return 0
        fi
        sleep 1
    done
    return 1
}

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
snapshot > "$tmp/services"
if [[ "$action" == buffered ]] && ! grep -Eq '^bluealsa.service (enabled|disabled|static|indirect) ' "$tmp/services"; then
    echo "Стандартная служба bluealsa.service недоступна. Сохраняю режим PipeWire."
    if [[ ! -e "$marker" ]]; then exit 0; fi
    action=pipewire
fi
if [[ "$action" == restore && ! -f "$orig" ]]; then
    echo "Нет сохранённого состояния служб"; exit 1
fi
sudo -v
if [[ ! -f "$orig" ]]; then cp "$tmp/services" "$orig"; fi
if [[ -f "$rule" ]]; then cp "$rule" "$tmp/rule"; fi
if [[ -f "$marker" ]]; then touch "$tmp/buffered"; fi

rollback() {
    local rc=$?
    trap - EXIT
    set +e
    if (( rc )); then
        echo "Не удалось переключить приёмник. Возвращаю предыдущее состояние." >&2
        if [[ -f "$tmp/rule" ]]; then cp "$tmp/rule" "$rule"; else rm -f "$rule"; fi
        if [[ -f "$tmp/buffered" ]]; then touch "$marker"; else rm -f "$marker"; fi
        restore_units "$tmp/services"
        systemctl --user restart wireplumber.service
        systemctl --user start zero-music.service
    fi
    rm -rf -- "$tmp"
    exit "$rc"
}
trap rollback EXIT
systemctl --user stop zero-music.service
if [[ "$action" == restore ]]; then
    rm -f "$rule" "$marker"
    restore_units "$orig"
    systemctl --user restart wireplumber.service
    systemctl --user start zero-music.service
    rm -f "$orig"
    echo "Исходное состояние служб восстановлено."
    exit 0
fi
stop_unit bluealsa-aplay.service
if pgrep -x bluealsa-aplay >/dev/null; then
    echo "Отдельный bluealsa-aplay ещё работает, его настройки не меняю." >&2
    exit 1
fi
if [[ "$action" == buffered ]]; then
    # Keep headphone output available. Only one program should receive A2DP.
    cat > "$rule" <<'WP'
# ZERO Music managed endpoint
monitor.bluez.properties = {
  bluez5.roles = [ a2dp_source hfp_ag bap_source bap_sink ]
}
WP
    systemctl --user restart wireplumber.service
    if grep -q '^bluealsa.service disabled ' "$tmp/services"; then
        sudo systemctl enable bluealsa.service
    fi
    if sudo systemctl start bluealsa.service && /usr/bin/python3 -B "$base/bridge.py" && wait_receiver; then
        touch "$marker"
        echo "Выбран буферизированный приём BlueALSA."
    else
        echo "BlueALSA не подтвердил A2DP. Использую прежний приём PipeWire." >&2
        action=pipewire
    fi
fi
if [[ "$action" == pipewire ]]; then
    rm -f "$rule" "$marker"
    stop_unit bluealsa.service
    systemctl --user restart wireplumber.service
    wait_receiver || { echo "Нет A2DP Sink" >&2; exit 1; }
    echo "Выбран прежний приём PipeWire."
fi
systemctl --user start zero-music.service
sleep 1
systemctl --user is-active --quiet zero-music.service
echo "Подключи телефон к Cardputer и включи музыку."
