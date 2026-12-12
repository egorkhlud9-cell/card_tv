#!/usr/bin/python3
"""ZERO Music. The audio and Bluetooth supervisor survives a display session restart."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from gi.repository import GLib
import blue
from route import Audio, RUNTIME, displays, hdmi_connected, listing, pick_display, run

HERE = Path(__file__).resolve().parent
BASE = RUNTIME / "zero-music"
STATE = BASE / "now.json"
MODE = BASE / "output"
HIDDEN = BASE / "hidden"
REOPEN = BASE / "show"
ERRORS = (GLib.Error, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired)


def read(path, default=""):
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return default


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(data)
    tmp.replace(path)


def stamp(now, old, clock):
    """Use BlueZ's reported position as anchor. Some phones only send a seek event."""
    raw = now["position"]
    same = old and all(now[k] == old[k] for k in ("device", "title", "artist", "duration"))
    if same and raw == old["position"]:
        now["anchor"] = old["anchor"]
        now["since"] = old["since"]
        if now["playing"] != old["playing"]:
            if old["playing"]:
                now["anchor"] += max(0, int((clock-old["since"])*1000))
            now["since"] = clock
    else:
        now["anchor"] = raw or 0
        now["since"] = clock
    return now


def television(mode, plugged, options):
    if mode != "auto":
        return mode == "hdmi"
    known = [enabled for _, ports in options for name, enabled in ports.items()
             if name.upper().startswith("HDMI")]
    return any(known) if known else plugged


class Display:
    def __init__(self):
        self.proc = None
        self.key = None
        self.retry = 0

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None
        self.key = None

    def sync(self, env, tv, force=False):
        if self.proc and self.proc.poll() is not None:
            if self.proc.returncode == 0:
                HIDDEN.touch()
            else:
                print("Player closed, checking Wayland again.", flush=True)
                self.retry = time.monotonic() + 4
            self.proc = None
        if force:
            HIDDEN.unlink(missing_ok=True)
            self.retry = 0
            self.stop()
        if not env or HIDDEN.exists():
            self.stop()
            return
        key = (env["WAYLAND_DISPLAY"], tv)
        if self.proc and key == self.key:
            return
        if time.monotonic() < self.retry:
            return
        self.stop()
        self.key = key
        print("Player →", key[0], "TV" if tv else "LCD", flush=True)
        self.proc = subprocess.Popen([sys.executable, str(HERE / "view.py"), str(STATE),
                                      "tv" if tv else "lcd"], env=env)


def serve():
    running = True

    def stop(*_):
        nonlocal running
        running = False

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    screen, audio = Display(), Audio()
    bus = old = last_check = None
    options = []
    next_audio = next_display = 0
    last_error = None
    live = False
    HIDDEN.unlink(missing_ok=True)
    STATE.unlink(missing_ok=True)
    try:
        while running:
            try:
                if bus is None or bus.is_closed():
                    bus = blue.system_bus()
                now = blue.current(blue.objects(bus))
                clock = time.monotonic()
                if not now:
                    if live:
                        screen.stop()
                        audio.release()
                        STATE.unlink(missing_ok=True)
                        HIDDEN.unlink(missing_ok=True)
                        old = last_check = None
                        live = False
                        next_display = next_audio = 0
                    time.sleep(1.7)
                    continue
                live = True
                mode = read(MODE, "auto")
                plugged = hdmi_connected()
                force = REOPEN.exists()
                if force:
                    REOPEN.unlink(missing_ok=True)
                check = (mode, plugged, now["device"], now["active"], now["playing"])
                changed = check != last_check
                if changed or force or clock >= next_display:
                    options = displays()
                    next_display = clock + (4 if options else 2)
                tv = television(mode, plugged, options)
                if old and old["tv"] != tv:
                    changed = True
                if changed or clock >= next_audio:
                    try:
                        output = audio.apply(tv, now["device"].split("dev_")[-1])
                        waiting = not output or (tv and output != "HDMI")
                        next_audio = clock + (2 if waiting or changed else 9)
                    except ERRORS as exc:
                        if last_error != str(exc):
                            print("PipeWire:", exc, flush=True)
                            last_error = str(exc)
                        next_audio = clock + 3
                now.update(output=audio.output, tv=tv)
                stamp(now, old, clock)
                if now != old or not STATE.exists():
                    write(STATE, json.dumps(now, ensure_ascii=False))
                old = now
                last_check = check
                screen.sync(pick_display(options, tv), tv, force)
                time.sleep(1.0)
            except ERRORS as exc:
                if last_error != str(exc):
                    print("Receiver:", exc, flush=True)
                    last_error = str(exc)
                time.sleep(2)
    finally:
        screen.stop()
        audio.release()
        STATE.unlink(missing_ok=True)


def doctor():
    print("Маршрут", read(MODE, "auto"), "· HDMI", "подключён" if hdmi_connected() else "отключён")
    for args in (("systemctl", "--user", "is-active", "zero-music.service"),
                 ("pactl", "get-default-sink"), ("pactl", "list", "short", "sinks"),
                 ("pactl", "list", "short", "sink-inputs")):
        try:
            print(" ".join(args), "\n", run(*args))
        except ERRORS as exc:
            print(exc)
    print("ALSA", read(Path("/proc/asound/cards"), "нет данных"))
    for eld in Path("/proc/asound").glob("card*/eld*"):
        try:
            print(eld, " ".join(line for line in read(eld).splitlines()
                                 if line.startswith(("monitor_present", "eld_valid", "sad_count"))))
        except OSError as exc:
            print(exc)
    for card in listing("cards"):
        if card.get("name", "").startswith("alsa_card."):
            print(card["name"], "active", card.get("active_profile"))
            profiles = card.get("profiles") or {}
            if isinstance(profiles, dict):
                print({k: v.get("available") for k, v in profiles.items()})
    for env, ports in displays():
        print(env["WAYLAND_DISPLAY"], ports)
    tree = blue.objects(blue.system_bus())
    for item in tree.values():
        if blue.ADAPTER in item:
            a = item[blue.ADAPTER]
            print(blue.clean(a.get("Alias")), "Power", a.get("Powered"), "A2DP Sink", blue.has_uuid(a, blue.SINK))
    info = blue.current(tree)
    print("BlueZ transport", info["active"] if info else "нет", "playing", info["playing"] if info else "нет")
    if STATE.exists():
        print("Выход", json.loads(read(STATE))["output"] or "не найден")


def main():
    parser = argparse.ArgumentParser(prog="zero-music")
    parser.add_argument("action", nargs="?", default="doctor", choices=[
        "serve", "pair", "doctor", "auto", "local", "hdmi", "show", "hide",
        "play", "pause", "previous", "next", "check-sink"])
    action = parser.parse_args().action
    BASE.mkdir(mode=0o700, exist_ok=True)
    if action == "serve":
        serve()
    elif action == "pair":
        blue.pair(blue.system_bus())
    elif action == "check-sink":
        tree = blue.objects(blue.system_bus())
        return int(not any(blue.has_uuid(v.get(blue.ADAPTER, {}), blue.SINK) for v in tree.values()))
    elif action == "doctor":
        doctor()
    elif action in ("auto", "local", "hdmi"):
        write(MODE, action)
        REOPEN.touch()
        print("Режим", action)
    elif action == "hide":
        REOPEN.unlink(missing_ok=True)
        HIDDEN.touch()
    elif action == "show":
        REOPEN.touch()
    else:
        bus = blue.system_bus()
        now = blue.current(blue.objects(bus))
        if not now or not now["control"]:
            raise RuntimeError("Телефон не предоставил управление через AVRCP.")
        blue.command(bus, now["control"], action.capitalize())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as e:
        print(f"ZERO Music: {e}", file=sys.stderr)
        sys.exit(1)
