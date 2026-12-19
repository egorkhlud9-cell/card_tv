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

if __name__=="__main__" and sys.argv[1:]==["watch"]:
    from playcheck import watch
    sys.exit(watch())

from gi.repository import GLib, Gio
import bridge
import focus
import cinema
import blue
import pocket
import tags
import studio
from route import Audio, RUNTIME, displays, hdmi_connected, listing, pick_display, run

HERE = Path(__file__).resolve().parent
BASE = RUNTIME / "zero-music"
STATE = BASE / "now.json"
SCENE = BASE/"scene"
DEFAULT_SCENE = bridge.CONFIG/"scene"
GESTURES = bridge.CONFIG/"gestures"
MODE = BASE / "output"
HIDDEN = BASE / "hidden"
AUDIO_ONLY = bridge.CONFIG/"audio-only"
LITE = bridge.CONFIG/"lite"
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


def select_scene(mode):
    bridge.CONFIG.mkdir(parents=True,exist_ok=True)
    write(DEFAULT_SCENE,mode)
    write(SCENE,mode)


def selected_scene():
    mode=read(SCENE) or read(DEFAULT_SCENE)
    return mode if mode in cinema.MODES else "cover"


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
        self.failures = 0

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
                if self.proc.returncode == 3:
                    self.retry = time.monotonic() + .6
                else:
                    self.failures += 1
                    self.retry = time.monotonic() + 2
            self.proc = None
        if force:
            HIDDEN.unlink(missing_ok=True)
            self.retry = 0
        if not env or HIDDEN.exists() or AUDIO_ONLY.exists():
            self.stop()
            return
        key = (env["WAYLAND_DISPLAY"], tv, LITE.exists())
        if self.proc and key == self.key:
            return
        if time.monotonic() < self.retry:
            return
        self.stop()
        self.key = key
        if key[2]:
            env=dict(env,ZERO_LITE="1")
        if self.failures>=2:
            env=dict(env,ZERO_USE_GTK="1")
        print("Player →", key[0], "TV" if tv else "LCD", flush=True)
        self.proc = subprocess.Popen([sys.executable, "-B", str(HERE / "view.py"), str(STATE),
                                      "tv" if tv else "lcd"], env=env)


class Watch:
    """Coalesce D-Bus events. A full snapshot also heals missed events."""
    def __init__(self, bus, buffered):
        self.buffered = buffered
        self.until = 0.0
        self.now = self.pcm = None
        self.context = GLib.MainContext.default()
        self.pending = False
        for service in (("org.bluez", bridge.SERVICE) if buffered else ("org.bluez",)):
            for interface in (blue.PROPS, "org.freedesktop.DBus.ObjectManager"):
                bus.signal_subscribe(service, interface, None, None, None, Gio.DBusSignalFlags.NONE,
                                     self.changed, None)

    def changed(self, bus, sender, path, iface, name, params, extra):
        if name == "PropertiesChanged":
            kind, keys, removed = params.unpack()
            if kind not in (blue.DEVICE,blue.CONTROL,blue.PLAYER,blue.TRANSPORT,bridge.PCM):
                return
            if kind == blue.DEVICE and not (set(keys) & {"Connected","Alias","UUIDs"}) and not removed:
                return
            if kind == blue.PLAYER and list(keys)==["Position"] and not removed:
                if self.now and self.now["control"] == path:
                    self.now = dict(self.now,position=blue.ms(keys["Position"]))
                return
            if kind == blue.TRANSPORT and "State" not in keys and not removed:
                return
        self.pending = True

    def snapshot(self, bus, now):
        for _ in range(64):
            if not self.context.pending():
                break
            self.context.iteration(False)
        if self.pending or now >= self.until:
            self.pending = False
            self.until = 0
            tree = blue.objects(bus)
            streams = bridge.sources(bridge.pcm_objects(bus)) if self.buffered else {}
            self.now = bridge.merge(tree,streams)
            self.pcm = streams.get(self.now["device"]) if self.now else None
            self.until = now+(2 if self.now and self.buffered and not self.pcm else 12)
        return (self.now.copy() if self.now else None), self.pcm


class VideoGuard:
    """Let PCM settle before starting a search. Never retry a failed movie in a loop."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.key=self.since=self.empty=None
        self.missing=None
        self.blocked=False
        self.recovered=False
        self.delay=2

    def fallback(self,now,audio=False):
        self.key=cinema.track(now)
        self.since=self.empty=None
        self.missing=None
        if audio and not self.recovered:
            self.recovered=True
            self.delay=7
        else:
            self.blocked=True

    def check(self,now,clock,stats,running):
        key=cinema.track(now)
        if self.key!=key:
            self.reset()
            self.key=key
        if self.blocked:
            return "hold"
        if not now["playing"]:
            self.missing=self.empty=self.since=None
            return "play" if running else "wait"
        if stats is not None:
            self.missing=None
            if self.empty is not None and stats["empty"]!=self.empty:
                self.since=None
                if running:
                    return "stop"
            self.empty=stats["empty"]
            if stats["queue"]<65:
                self.since=None
                return "stop" if running else "wait"
        elif now.get("buffered") or (bridge.ENABLED.exists() and not now.get("studio_track")):
            self.since=None
            if self.missing is None:
                self.missing=clock
            if not running:
                return "wait"
            # A single missing sample is not an actual PCM underrun.
            return "stop" if clock-self.missing>=.65 else "play"
        if running:
            return "play"
        if self.since is None:
            self.since=clock
        return "play" if clock-self.since>=self.delay else "wait"


def serve():
    running = True

    def stop(*_):
        nonlocal running
        running = False

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    screen, audio, player = Display(), Audio(), bridge.Player()
    movie=cinema.Movie(STATE)
    mobile=pocket.Pocket(STATE.parent)
    deck=studio.Studio(BASE) if (bridge.CONFIG/"studio-enabled").exists() else None
    deck_panel=studio.Panel(BASE) if deck else None
    inserted=False
    retry_bus=0
    guard=VideoGuard()
    gesture=cinema.Gesture()
    background=focus.Focus()
    background.sync(False)
    buffered = bridge.ENABLED.exists()
    print("ZERO Music 2 ·", "BlueALSA + PCM" if buffered else "PipeWire", flush=True)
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
                clock=time.monotonic()
                plugged=hdmi_connected()
                requested=not deck and mobile.detect(plugged,clock,AUDIO_ONLY.exists() or
                                         (bridge.CONFIG/"pocket-off").exists())
                if (requested and not inserted) or REOPEN.exists():
                    HIDDEN.unlink(missing_ok=True)
                inserted=requested
                closing=mobile.active and not requested and not plugged and not mobile.forced
                if mobile.active and (not requested or HIDDEN.exists()):
                    mobile.close()
                if not mobile.active and requested and not HIDDEN.exists():
                    mobile.open()
                now=pcm=None
                if clock>=retry_bus:
                    try:
                        if bus is None or bus.is_closed():
                            bus=blue.system_bus()
                            watch=Watch(bus,buffered)
                        now,pcm=watch.snapshot(bus,clock)
                    except ERRORS as exc:
                        if not mobile.active and not deck:
                            raise
                        retry_bus=clock+3
                        print("Portable · Bluetooth unavailable",type(exc).__name__,flush=True)
                if now and not (bridge.CONFIG/"raw-tags").exists():
                    now=tags.correct(now)
                phone=now
                def pause_phone():
                    if phone and phone.get("control") and bus:
                        try:
                            blue.command(bus,phone["control"],"Pause")
                        except ERRORS as exc:
                            print("Portable · pause",type(exc).__name__,flush=True)
                if closing and phone and phone.get("playing") and mobile.jack.value is False:
                    pause_phone()
                if mobile.active:
                    now=mobile.update(phone,audio.sink,pause_phone)
                    if now.get("local_file"):
                        pcm=None
                if deck:
                    def phone_control(action):
                        if phone and phone.get("control") and bus:
                            try:
                                blue.command(bus,phone["control"],action)
                            except ERRORS:
                                deck.message="Bluetooth control unavailable"
                    now=deck.update(phone,phone_control,audio.sink,select_scene,clock)
                    if now and now.get("studio_track"):
                        pcm=None
                if not now:
                    if deck_panel:
                        deck_panel.stop()
                        deck.publish("",False)
                    background.sync(False)
                    if live:
                        movie.stop()
                        guard.reset()
                        gesture.update(None,clock)
                        player.stop()
                        screen.stop()
                        audio.release()
                        STATE.unlink(missing_ok=True)
                        HIDDEN.unlink(missing_ok=True)
                        old = last_check = None
                        live = False
                        next_display = next_audio = 0
                    time.sleep(.55)
                    continue
                live = True
                mode = read(MODE, "auto")
                force = REOPEN.exists()
                if force:
                    REOPEN.unlink(missing_ok=True)
                want_audio=deck.route(plugged,clock) if deck else None
                check = (mode, plugged, now["device"], now["active"], now["playing"],mobile.active,
                         want_audio,deck.mode if deck else None,deck.jack_value if deck else None)
                changed = check != last_check
                display_change = not last_check or check[:2] != last_check[:2] or check[5]!=last_check[5]
                if display_change or force or clock >= next_display:
                    # No Wayland probe on a stock framebuffer while HDMI is absent.
                    from studio_frontend import lock_active
                    if deck and not plugged and lock_active(BASE):
                        options=[]
                        next_display=clock+15
                    else:
                        options = displays()
                        next_display = clock + (2 if display_change or not options else 20)
                tv = (plugged and any(v and n.upper().startswith("HDMI")
                      for _,ports in options for n,v in ports.items())) if deck else (
                     False if mobile.active else television(mode,plugged,options))
                route_tv=want_audio if deck else tv
                if old and old["tv"] != tv:
                    changed = True
                if changed or clock >= next_audio:
                    try:
                        if deck and not route_tv:
                            try:
                                deck.jack_port()
                            except ERRORS as exc:
                                print("Analog port:",exc,flush=True)
                        try:
                            output=audio.apply(route_tv,now["device"].split("dev_")[-1])
                        except ERRORS:
                            if not deck or not route_tv:
                                raise
                            output=audio.apply(False,now["device"].split("dev_")[-1])
                        waiting = not output or (route_tv and output != "HDMI")
                        next_audio = clock + (2 if waiting or changed else 30)
                    except ERRORS as exc:
                        if last_error != str(exc):
                            print("PipeWire:", exc, flush=True)
                            last_error = str(exc)
                        next_audio = clock + 3
                ready = player.sync(bus, pcm, audio.sink) if buffered else False
                now.update(output=audio.output, tv=tv, buffered=ready,
                           codec=pcm["codec"] if pcm else "", rate=pcm["rate"] if pcm else 0)
                if buffered and not ready and not now.get("local_file") and not now.get("studio_track") and now["playing"] and last_error != "no PCM":
                    print("Waiting for BlueALSA music stream. Check zero-music doctor.", flush=True)
                    last_error = "no PCM"
                if ready and last_error == "no PCM":
                    last_error = None
                stamp(now, old, clock)
                scene=selected_scene()
                env=pick_display(options,tv)
                visible=tv and plugged and env and not AUDIO_ONLY.exists() and not HIDDEN.exists()
                if gesture.update(now if visible and GESTURES.exists() else None,clock):
                    scene=cinema.MODES[(cinema.MODES.index(scene)+1)%3]
                    select_scene(scene)
                    print("Scene",scene,flush=True)
                # Honor repeat-one and explicit seeks back to the beginning.
                if (old and cinema.track(old)==cinema.track(now) and now["playing"]
                        and cinema.position(now)<4 and cinema.position(old)>15):
                    guard.reset()
                    movie.stop()
                now["scene"]=scene if deck or tv else "cover"
                if guard.blocked and guard.key==cinema.track(now):
                    now["scene"]="cover"
                if movie.key and (scene!="video" or not visible or movie.key!=cinema.track(now)):
                    movie.stop()
                now["movie"]=movie.status if tv and scene=="video" else ""
                if now != old or not STATE.exists():
                    write(STATE, json.dumps(now, ensure_ascii=False))
                old = now
                last_check = check
                if deck:
                    if tv:
                        screen.sync(env,tv,force)
                    else:
                        screen.stop()
                    deck.publish(audio.output,tv)
                    deck_panel.sync(options,tv,not HIDDEN.exists() and not AUDIO_ONLY.exists(),force)
                else:
                    screen.sync(env,tv,force)
                if visible and scene=="video" and screen.proc and not HIDDEN.exists():
                    try:
                        decision=guard.check(now,clock,bridge.meter() if buffered and not now.get("studio_track") else None,movie.proc is not None)
                        if decision=="play":
                            movie.sync(now,env)
                        if decision=="stop" or (movie.key and movie.proc is None):
                            print("Video → cover",decision,movie.status,flush=True)
                            if decision=="stop":
                                cinema.note(STATE,"Показ остановлен для восстановления звука")
                            elif not cinema.last_note(STATE,now) and movie.status:
                                cinema.note(STATE,movie.status)
                            guard.fallback(now,audio=decision=="stop")
                            movie.stop()
                    except Exception as exc:
                        print("Video → cover",type(exc).__name__,flush=True)
                        guard.fallback(now)
                        movie.stop()
                else:
                    guard.reset()
                    if movie.key:
                        movie.stop()
                background.sync(tv and plugged and now["playing"] and now["active"]
                                and audio.output=="HDMI" and screen.proc is not None)
                if mobile.active:
                    import select
                    select.select([mobile.keys],[],[],.115)
                else:
                    time.sleep(.30)
            except ERRORS as exc:
                background.sync(False)
                if last_error != str(exc):
                    print("Receiver:", exc, flush=True)
                    last_error = str(exc)
                time.sleep(2)
    finally:
        mobile.close()
        if deck_panel:
            deck_panel.stop()
        if deck:
            deck.close()
        movie.stop()
        background.sync(False)
        player.stop()
        screen.stop()
        audio.release()
        STATE.unlink(missing_ok=True)


def status():
    """Short read-only report. Never unmute, re-route or play a test tone."""
    try:
        now=json.loads(read(STATE,"{}"))
    except ValueError:
        now={}
    mode=selected_scene()
    scene=now.get("scene",mode)
    if not now:
        detail="жду телефон"
    elif now.get("pocket"):
        detail="портативный · "+{"sources":"источник","list":"файлы","now":"локальная музыка",
                "bt":"Bluetooth"}.get(now["pocket"].get("page"),"меню")
    elif not now.get("playing"):
        detail="пауза"
    elif not now.get("tv"):
        detail="встроенный экран"
    elif scene=="cover" and mode=="video":
        detail=cinema.last_note(STATE,now) or "обложка до следующей песни"
    elif scene=="video":
        detail=now.get("movie") or "подготовка"
        if not now.get("artist") or not now.get("title"):
            detail="нет названия или исполнителя"
        elif read(BASE/"mpv-active") and read(BASE/"video-stage")=="presented":
            detail="отдельный mpv"
    else:
        detail=scene
    print("Режим","LCD" if now.get("pocket") else mode,"·",detail)
    if now.get("repaired"):
        print("Теги исправлены по названию")
    ready=read(BASE/"display-ready").split()
    if now and len(ready)==2 and ready[0].isdigit() and Path("/proc",ready[0]).exists():
        line="Экран "+ready[1]
        fps=BASE/"display-fps"
        try:
            if now.get("playing") and scene=="video" and time.time()-fps.stat().st_mtime<5:
                line+=f" · Wayland {float(read(fps)):.1f} кадр/с"
        except (OSError,ValueError):
            pass
        print(line)
    meter=bridge.meter()
    if meter:
        print("PCM",meter["queue"],"мс · опустошений",meter["empty"])
    try:
        default=run("pactl","get-default-sink")
        sinks=listing("sinks")
        inputs=listing("sink-inputs")
        stream=next((i for i in inputs if
            (i.get("properties") or {}).get("application.name")=="ZERO Music"),None)
        sink=next((s for s in sinks if (str(s["index"])==str(stream["sink"])
                   if stream else s.get("name")==default)),None)
        if sink:
            muted=sink.get("mute") or (stream and stream.get("mute"))
            print("Звук",sink["name"],sink.get("state",""),"· выключен" if muted else "")
    except ERRORS as exc:
        print("PipeWire",exc)


def doctor():
    status()
    if read(BASE/"video-stats"):
        print(read(BASE/"video-stats"))
    print("TV focus", "on" if focus.FLAG.exists() else "off",read(focus.STATE))
    studio_mode=(bridge.CONFIG/"studio-enabled").exists()
    print("Маршрут", studio.read(bridge.CONFIG/"studio-route","auto") if studio_mode else read(MODE,"auto"), "· HDMI", "подключён" if hdmi_connected() else "отключён")
    if studio_mode:
        print("Studio audio ELD",studio.hdmi_audio())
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
    bus = blue.system_bus()
    tree = blue.objects(bus)
    streams = {}
    print("Приём", "BlueALSA + PCM" if bridge.ENABLED.exists() else "PipeWire")
    if bridge.ENABLED.exists():
        streams = bridge.sources(bridge.pcm_objects(bus))
        for pcm in streams.values():
            print("A2DP",pcm["codec"],pcm["rate"],"Hz",pcm["channels"],"ch",hex(pcm["fmt"]),
                  "running",pcm["running"])
        stats = bridge.meter()
        if stats:
            print("Буфер",stats["queue"],"мс · цель",stats["target"],"мс · опустошений",
                  stats["empty"],"· потеряно при переполнении",stats["overflow"],"· срезано",stats["trimmed"])
        else:
            print("Нет данных от zero-pcm")
    for item in tree.values():
        if blue.ADAPTER in item:
            a = item[blue.ADAPTER]
            print(blue.clean(a.get("Alias")), "Power", a.get("Powered"), "A2DP Sink", blue.has_uuid(a, blue.SINK))
    info = bridge.merge(tree, streams)
    print("BlueZ transport", info["active"] if info else "нет", "playing", info["playing"] if info else "нет")
    if STATE.exists():
        print("Выход", json.loads(read(STATE))["output"] or "не найден")


def main():
    parser = argparse.ArgumentParser(prog="zero-music")
    parser.add_argument("action", nargs="?", default="doctor", choices=[
        "video","cover","nature","gestures-on","gestures-off","focus-on","focus-off","serve", "pair", "doctor", "auto", "local", "hdmi", "show", "hide", "audio-only", "lite", "full",
        "play", "pause", "previous", "next", "check-sink", "covers-on", "covers-off",
        "smooth", "standard", "buffered", "pipewire", "restore", "quiet", "visual",
        "status","watch","classic","modern","rollback","pocket","pocket-off","pocket-auto",
        "jack","tags-raw","tags-auto","quality","balanced","fps","memory"])
    action = parser.parse_args().action
    BASE.mkdir(mode=0o700, exist_ok=True)
    if action == "serve":
        serve()
    elif action == "status":
        status()
    elif action=="jack":
        detector=pocket.Jack()
        value=detector.poll(time.monotonic())
        print(detector.method,"·",{None:"неизвестно",True:"подключены",False:"отключены"}[value],
              "· HDMI", "подключён" if hdmi_connected() else "отключён")
    elif action in ("pocket","pocket-off","pocket-auto"):
        flag=bridge.CONFIG/"pocket-off"
        flag.parent.mkdir(parents=True,exist_ok=True)
        manual=BASE/"pocket.manual"
        manual.unlink(missing_ok=True)
        if action=="pocket-off":
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
            if action=="pocket":
                if hdmi_connected():
                    raise RuntimeError("Сначала отключи HDMI.")
                if pocket.Jack().poll(time.monotonic()) is False:
                    raise RuntimeError("Подключи наушники.")
                manual.touch()
                AUDIO_ONLY.unlink(missing_ok=True)
                REOPEN.touch()
        print(action)
    elif action in ("tags-raw","tags-auto"):
        flag=bridge.CONFIG/"raw-tags"
        flag.parent.mkdir(parents=True,exist_ok=True)
        if action=="tags-raw":
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
        print(action)
    elif action=="memory":
        import playcheck
        playcheck.resources(BASE)
    elif action in ("quality","balanced","fps"):
        bridge.CONFIG.mkdir(parents=True,exist_ok=True)
        write(bridge.CONFIG/"quality",action)
        (BASE/"video-economy").unlink(missing_ok=True)
        print("Следующий клип ·",action)
    elif action == "rollback":
        return subprocess.call([sys.executable,"-B",str(HERE/"upgrade.py"),"--rollback"])
    elif action=="watch":
        from playcheck import watch
        return watch(BASE)
    elif action in cinema.MODES or action in ("classic","modern"):
        mode=action if action in cinema.MODES else "video"
        if action in ("classic","modern"):
            bridge.CONFIG.mkdir(parents=True,exist_ok=True)
            flag=bridge.CONFIG/"classic"
            if action=="classic":
                import shutil
                if not shutil.which("mpv"):
                    raise RuntimeError("Не найден mpv. Установи пакет mpv.")
                flag.touch()
            else:
                flag.unlink(missing_ok=True)
        if mode=="video" and selected_scene()=="video":
            try:
                current=json.loads(read(STATE,"{}"))
            except ValueError:
                current={}
            # A failed clip is latched until the song or mode changes. Give
            # even an already-running supervisor one full tick to clear it.
            if action!="video" or current.get("scene")=="cover":
                select_scene("cover")
                time.sleep(1)
        select_scene(mode)
        print("TV",mode,("· mpv" if cinema.classic_mode() else "· авто") if mode=="video" else "")
    elif action in ("gestures-on","gestures-off"):
        GESTURES.parent.mkdir(parents=True,exist_ok=True)
        if action=="gestures-on":
            GESTURES.touch()
        else:
            GESTURES.unlink(missing_ok=True)
        print(action)
    elif action in ("focus-on","focus-off"):
        if action=="focus-on":
            focus.FLAG.parent.mkdir(parents=True,exist_ok=True)
            focus.FLAG.touch()
        else:
            focus.FLAG.unlink(missing_ok=True)
        print("ZERO Music",action)
    elif action in ("buffered", "pipewire", "restore"):
        return subprocess.call(["/bin/bash",str(HERE/"engine.sh"),action])
    elif action in ("smooth","standard"):
        bridge.CONFIG.mkdir(parents=True,exist_ok=True)
        write(bridge.CONFIG/"buffer-ms",("800" if (bridge.CONFIG/"studio-enabled").exists() else "340") if action=="smooth" else "240")
        print("При следующем подключении",bridge.buffer_ms(),"мс")
    elif action in ("quiet","visual","covers-on","covers-off"):
        bridge.CONFIG.mkdir(parents=True, exist_ok=True)
        flag = bridge.CONFIG/("quiet" if action in ("quiet","visual") else "online-covers")
        if action in ("quiet","covers-on"):
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
        print("ZERO Music",action)
    elif action == "pair":
        blue.pair(blue.system_bus())
    elif action == "check-sink":
        tree = blue.objects(blue.system_bus())
        return int(not any(blue.has_uuid(v.get(blue.ADAPTER, {}), blue.SINK) for v in tree.values()))
    elif action == "doctor":
        doctor()
    elif action in ("auto", "local", "hdmi"):
        if (bridge.CONFIG/"studio-enabled").exists():
            try:
                studio.send(BASE,"route",mode=action)
            except OSError:
                studio.atomic(bridge.CONFIG/"studio-route",action)
            print("Аудиовыход",action)
        else:
            write(MODE, action)
            print("Режим", action)
    elif action == "audio-only":
        bridge.CONFIG.mkdir(parents=True,exist_ok=True)
        AUDIO_ONLY.touch()
        REOPEN.unlink(missing_ok=True)
        print("Только звук. Вернуть экран — zero-music show")
    elif action in ("lite","full"):
        bridge.CONFIG.mkdir(parents=True,exist_ok=True)
        if action=="lite":
            LITE.touch()
        else:
            LITE.unlink(missing_ok=True)
        AUDIO_ONLY.unlink(missing_ok=True)
        REOPEN.touch()
        print("ZERO Music",action)
    elif action == "hide":
        REOPEN.unlink(missing_ok=True)
        HIDDEN.touch()
    elif action == "show":
        AUDIO_ONLY.unlink(missing_ok=True)
        if (bridge.CONFIG/"studio-enabled").exists():
            (BASE/"studio-open").touch()
            (BASE/"studio-panel-hidden").unlink(missing_ok=True)
        REOPEN.touch()
    elif action in ("play","pause","previous","next") and (bridge.CONFIG/"studio-enabled").exists():
        studio.send(BASE,action)
    else:
        bus = blue.system_bus()
        now = bridge.merge(blue.objects(bus), bridge.sources(bridge.pcm_objects(bus)) if bridge.ENABLED.exists() else {})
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
