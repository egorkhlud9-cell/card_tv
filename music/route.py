"""Route incoming Bluetooth playback using PipeWire's PulseAudio compatibility API."""

import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))


def run(*args, env=None, timeout=3):
    cp = subprocess.run(args, text=True, errors="replace", timeout=timeout, capture_output=True,
                        env=dict(env or os.environ, LC_ALL="C"))
    if cp.returncode:
        raise RuntimeError(f"{args[0]} {args[1]}: {cp.stderr.strip() or cp.returncode}")
    return cp.stdout.strip()


def pulse(*args):
    return run("pactl", *args)


def listing(category):
    rows = json.loads(pulse("-f", "json", "list", category) or "[]") or []
    if isinstance(rows, dict):
        return rows.get(category.replace("-", "_"), rows.get(category, []))
    return rows


def hdmi_connected(root=Path("/sys/class/drm")):
    for status in root.glob("card*-HDMI-*/status"):
        try:
            if status.read_text().strip() == "connected":
                return True
        except OSError:
            pass
    return False


def description(row):
    props = row.get("properties") or {}
    fields = ("name", "description", "active_port", "active_profile")
    keys = ("alsa.card_name", "alsa.long_card_name", "alsa.id", "alsa.name",
            "device.description", "device.name", "device.bus_path", "node.name")
    return " ".join([str(row.get(k, "")) for k in fields] +
                    [str(props.get(k, "")) for k in keys]).lower()


def hdmi(row):
    return "hdmi" in description(row)


def available(row):
    active = row.get("active_port")
    if isinstance(active,dict):
        active=active.get("name")
    ports=row.get("ports") or []
    if isinstance(ports,dict):
        ports=[dict(v,name=k) for k,v in ports.items() if isinstance(v,dict)]
    for port in ports:
        if isinstance(port,dict) and port.get("name")==active:
            return port.get("availability") not in ("no","not available",False)
    return True


def choose_sink(sinks, television):
    candidates = [s for s in sinks if s.get("name", "").startswith("alsa_output.")
                  and available(s) and hdmi(s) == television]
    def rank(row):
        desc = description(row)
        if television:
            return ("hdmi-stereo" in desc, "vc4" in desc, row.get("priority", 0))
        return ("es8389" in desc or "cardputer" in desc, "usb" not in desc,
                "platform" in desc or "built-in" in desc, row.get("priority", 0))
    return max(candidates, key=rank, default=None)


def hdmi_profile(card):
    if not hdmi(card) or card.get("active_profile") not in ("off", "", None, "pro-audio"):
        return None
    profiles = card.get("profiles") or {}
    if isinstance(profiles, list):
        profiles = {p["name"]: p for p in profiles if "name" in p}
    valid = [name for name, info in profiles.items()
             if name != "off" and info.get("available") not in (False, "no", "not available")
             and ("hdmi" in name.lower() or name.lower() in ("hifi", "output:stereo-fallback")
                  or (name.startswith("output:") and "stereo" in name.lower()))]
    if card.get("active_profile")=="pro-audio":
        return "output:hdmi-stereo" if "output:hdmi-stereo" in valid else None
    if not valid and "pro-audio" in profiles and profiles["pro-audio"].get("available") not in (
            False, "no", "not available"):
        return "pro-audio"
    return max(valid, key=lambda p: (p == "output:hdmi-stereo", "stereo" in p, "extra" not in p),
               default=None)


def phone_stream(stream, address):
    props = stream.get("properties") or {}
    if (props.get("application.name") == "ZERO Music" and
            props.get("media.name") == "Bluetooth Music"):
        return True
    node = str(props.get("node.name", ""))
    profile = str(props.get("api.bluez5.profile", ""))
    is_bt = node.startswith(("bluez_input.", "bluez_stream.")) or (
        props.get("device.api") == "bluez5" and profile == "a2dp-source")
    if not is_bt or (profile and not profile.startswith("a2dp")):
        return False
    mac = re.search(r"(?:[a-fA-F0-9]{2}[:_]){5}[a-fA-F0-9]{2}", node)
    return not mac or mac[0].replace(":", "_").upper() == address.upper()


VC4_NAME = "alsa_output.zero_music.vc4hdmi"


def vc4_sink():
    with (RUNTIME / "zero-music-vc4.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _publish_vc4()


def _publish_vc4():
    """Publish the ALSA HDMI PCM independently of the card's ACP profiles."""
    if not Path("/proc/asound/vc4hdmi").exists() or not hdmi_connected():
        return None
    existing = choose_sink(listing("sinks"), True)
    if existing:
        return existing
    run("pw-cli", "create-node", "adapter", """{
        factory.name = api.alsa.pcm.sink
        node.name = alsa_output.zero_music.vc4hdmi
        node.description = "ZERO Music HDMI"
        media.class = Audio/Sink
        api.alsa.path = "hdmi:CARD=vc4hdmi,DEV=0"
        api.alsa.disable-mmap = true
        api.alsa.headroom = 1024
        audio.format = S16LE
        audio.rate = 48000
        audio.channels = 2
        audio.position = [ FL FR ]
        priority.session = 100
        object.linger = true
    }""")
    for _ in range(10):
        time.sleep(.2)
        sink = choose_sink(listing("sinks"), True)
        if sink:
            return sink
    raise RuntimeError("vc4hdmi PCM did not appear in PipeWire")


class Audio:
    def __init__(self):
        self.previous = self.last = self.output = ""
        self.announced = None
        self.sink = ""
        self.next_profile = 0.0
        self.activated = None

    def apply(self, want_tv, address):
        sinks = listing("sinks")
        speaker = choose_sink(sinks, False)
        target = choose_sink(sinks, True) if want_tv else speaker
        idle_fallback=(target and target.get("name")==VC4_NAME
                       and target.get("state") in ("IDLE","SUSPENDED"))
        if want_tv and (not target or idle_fallback) and time.monotonic() >= self.next_profile:
            self.next_profile = time.monotonic() + 10
            cards = listing("cards")
            for card in cards:
                profile = hdmi_profile(card)
                if idle_fallback and profile!="output:hdmi-stereo":
                    continue
                if profile:
                    pulse("set-card-profile", card["name"], profile)
                    self.activated = card["name"], profile, card.get("active_profile") or "off"
                    print("HDMI profile →", card["name"], profile, flush=True)
                    for _ in range(5):
                        time.sleep(.15)
                        target = choose_sink(listing("sinks"), True)
                        if target and target.get("name")!=VC4_NAME:
                            break
                    break
            if not target and any("3f902000.hdmi" in c.get("name", "") for c in cards):
                try:
                    target = vc4_sink()
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                    print("HDMI PCM:", exc, flush=True)
        if not target:
            target = speaker
        if not target:
            self.sink = self.output = ""
            return self.output
        name = target["name"]
        self.sink = name
        default = pulse("get-default-sink")
        if default != name:
            if not self.last:
                self.previous = default
            pulse("set-default-sink", name)
            self.last = name
        if name != self.announced:
            print("Audio →", name, flush=True)
            self.announced = name
        self.output = "HDMI" if hdmi(target) else "Cardputer"
        for stream in listing("sink-inputs"):
            if str(stream.get("sink")) != str(target["index"]) and phone_stream(stream, address):
                pulse("move-sink-input", str(stream["index"]), name)
        return self.output

    def release(self):
        try:
            if self.last and self.previous and pulse("get-default-sink") == self.last:
                if any(s["name"] == self.previous and available(s) for s in listing("sinks")):
                    pulse("set-default-sink", self.previous)
            if self.activated:
                name, profile, previous = self.activated
                unused = all(s.get("state") != "RUNNING" for s in listing("sinks") if hdmi(s))
                if unused and any(c["name"] == name and c.get("active_profile") == profile
                                  for c in listing("cards")):
                    pulse("set-card-profile", name, previous)
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
            print("Audio restore:", exc, flush=True)
        finally:
            self.__init__()


def outputs(text):
    """Parse wlr-randr 0.4 as shipped on Debian 13, without changing output settings."""
    names = {}
    name = None
    for line in text.splitlines():
        if line.strip() and not line[0].isspace():
            name = line.split()[0]
            names[name] = True
        elif name and line.strip().lower().startswith("enabled:"):
            names[name] = line.split(":", 1)[1].strip().lower() in ("yes", "true", "1")
    return names


def displays():
    options = []
    for path in sorted(RUNTIME.glob("wayland-*")):
        if not path.is_socket() or path.stat().st_uid != os.getuid():
            continue
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(.35)
                s.connect(str(path))
        except OSError:
            continue
        env = dict(os.environ, WAYLAND_DISPLAY=path.name, GDK_BACKEND="wayland")
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_SOCKET", None)
        try:
            ports = outputs(run("wlr-randr", env=env, timeout=1.5))
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            ports = {}
        options.append((env, ports))
    return options


def pick_display(options, television):
    def score(pair):
        env, ports = pair
        names = [name.upper() for name, active in ports.items() if active]
        preferred = ("HDMI",) if television else ("SPI", "DSI", "DPI")
        return (any(n.startswith(preferred) for n in names),
                any(not n.startswith(("NOOP", "HEADLESS")) for n in names), not ports,
                env["WAYLAND_DISPLAY"] == os.environ.get("WAYLAND_DISPLAY"))
    return max(options, key=score, default=(None, {}))[0]
