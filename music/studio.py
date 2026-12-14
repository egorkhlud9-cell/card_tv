"""Independent display/audio policy and keyboard player for ZERO Music Studio."""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import pocket
import route
from tags import repair

HERE = Path(__file__).resolve().parent
CFG = Path.home()/".config/zero-music"
SOURCES = ("youtube", "soundcloud", "files", "saved")
ROUTES = ("auto", "local", "hdmi")
SCENES = ("cover", "video", "nature")


def read(path, default=""):
    try:
        return path.read_text().strip()
    except OSError:
        return default


def atomic(path, value):
    import tempfile
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        name = f.name
        try:
            f.write(value)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def edid_audio(data):
    """Check CTA-861 basic audio or audio data block in a checksum-valid EDID."""
    if len(data)<128 or data[:8]!=b"\x00\xff\xff\xff\xff\xff\xff\x00" or sum(data[:128])%256:
        return False
    for i in range(1,min(data[126]+1,len(data)//128)):
        block=data[128*i:128*(i+1)]
        if block[0]!=2 or sum(block)%256:
            continue
        if block[3]&0x40:
            return True
        end=block[2]
        if not 4<=end<=127:
            continue
        pos=4
        while pos<end:
            tag=block[pos]>>5
            size=block[pos]&31
            pos+=1
            if pos+size>end:
                break
            if tag==1 and size>=3 and size%3==0 and any(
                    (block[j]>>3)&15 for j in range(pos,pos+size,3)):
                return True
            pos+=size
    return False


def hdmi_audio(root=Path("/proc/asound"),drm=Path("/sys/class/drm")):
    """A connected display is not necessarily an audio sink. Require ELD or EDID evidence."""
    for path in root.glob("card*/eld*"):
        try:
            fields = dict(line.split(None, 1) for line in path.read_text().splitlines()
                          if len(line.split(None, 1)) == 2)
            if (int(fields.get("monitor_present", "0")) == 1
                    and int(fields.get("eld_valid", "0")) == 1
                    and int(fields.get("sad_count", "0")) > 0):
                return True
        except (OSError, ValueError):
            continue
    for status in drm.glob("card*-HDMI-*/status"):
        try:
            if status.read_text().strip()=="connected" and edid_audio((status.parent/"edid").read_bytes()):
                return True
        except OSError:
            continue
    return False


def pulse_jack(sinks):
    """Use a positive Pulse port indication when EVIOCGSW is unavailable."""
    seen=False
    for row in sinks:
        if route.hdmi(row) or "usb" in route.description(row) or not str(row.get("name","")).startswith("alsa_output."):
            continue
        ports=row.get("ports") or []
        if isinstance(ports,dict):
            ports=[dict(v,name=k) for k,v in ports.items() if isinstance(v,dict)]
        for port in ports:
            if not isinstance(port,dict) or not re.search("headphone|headset",str(port.get("name","")),re.I):
                continue
            status=port.get("availability")
            if status in ("yes","available",True):
                return True
            if status in ("no","not available",False):
                seen=True
    return False if seen else None


def wants_hdmi(mode, plugged, supported, jack):
    return mode in ("auto", "hdmi") and plugged and supported and jack is not True


def clean(value, limit=180):
    return " ".join(str(value or "").split())[:limit]


def public_url(value, source):
    try:
        u = urlsplit(value)
        host = (u.hostname or "").lower()
        domains = ("youtube.com", "youtu.be") if source == "youtube" else ("soundcloud.com",)
        return (u.scheme == "https" and not u.username and not u.password and not u.port
                and any(host == d or host.endswith("." + d) for d in domains))
    except (TypeError, ValueError, AttributeError):
        return False


def normalize(row, source):
    url = row.get("webpage_url") or row.get("url") or ""
    if not isinstance(url,str):
        return None
    if source == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        url = "https://www.youtube.com/watch?v=" + url
    if not public_url(url, source):
        return None
    title, artist, album = repair(clean(row.get("track") or row.get("title")),
                                  clean(row.get("artist") or row.get("uploader") or row.get("channel")),
                                  clean(row.get("album")))
    duration = row.get("duration")
    return dict(title=title or "Unknown track", artist=artist, album=album, url=url,
                source=source, duration=int(duration*1000) if isinstance(duration, (int,float))
                and 0 <= duration < 86400 else 0)


def ytdlp():
    venv = Path.home()/".local/share/zero-music-video/bin"
    binary = venv/"yt-dlp"
    executable = str(binary) if binary.is_file() else shutil.which("yt-dlp")
    if not executable:
        raise RuntimeError("yt-dlp not installed; run music/video-install.sh")
    args = [executable, "--ignore-config", "--no-playlist", "--socket-timeout", "8",
            "--retries", "1", "--extractor-retries", "1", "--no-warnings"]
    if (venv/"deno").is_file():
        args += ["--js-runtimes", "deno:"+str(venv/"deno")]
    return args


def extract(args, timeout=40):
    cp = subprocess.run(ytdlp()+args, capture_output=True, timeout=timeout)
    if cp.returncode:
        # Do not publish signed stream URLs, cookies or HTTP headers in UI/logs.
        raise RuntimeError("Provider unavailable or track restricted")
    if len(cp.stdout) > 8*1024*1024:
        raise RuntimeError("Provider response too large")
    result = json.loads(cp.stdout)
    if not isinstance(result, dict):
        raise RuntimeError("Invalid provider response")
    return result


def search(source, query, saved):
    query = clean(query, 120)
    if source == "saved":
        return [r for r in saved if query.casefold() in
                (r["title"]+" "+r["artist"]).casefold()][:100]
    if source == "files":
        rows = []
        for path in pocket.library():
            title, artist, album = repair(path.stem, "", "")
            if query.casefold() not in (title+" "+artist+" "+str(path)).casefold():
                continue
            rows.append(dict(title=title, artist=artist, album=album, source="files",
                             url=str(path), duration=0))
            if len(rows) >= 100:
                break
        return rows
    if source not in ("youtube", "soundcloud") or not query:
        raise RuntimeError("Enter a track or artist")
    prefix = "ytsearch15:" if source == "youtube" else "scsearch15:"
    data = extract(["--flat-playlist", "--dump-single-json", "--", prefix+query])
    found, seen = [], set()
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        row = normalize(entry, source)
        if row and row["url"] not in seen:
            found.append(row)
            seen.add(row["url"])
    return found[:15]


def resolve(track):
    if track["source"] == "files":
        path = Path(track["url"])
        if (not path.is_file() or path.is_symlink() or path.suffix.lower() not in pocket.FORMATS
                or not any(path.resolve().is_relative_to(root.resolve()) for root in pocket.roots()
                           if root.is_dir() and not root.is_symlink())):
            raise RuntimeError("Local file is missing or outside Music")
        return str(path), {}
    if not public_url(track["url"], track["source"]):
        raise RuntimeError("Unsupported URL")
    data = extract(["--format", "bestaudio/best", "--dump-single-json", "--", track["url"]])
    url = data.get("url") or ""
    if urlsplit(url).scheme != "https" or "\n" in url or "\r" in url:
        raise RuntimeError("No compatible public audio stream")
    headers = data.get("http_headers") or {}
    return url, {k: v for k, v in headers.items()
                 if k in ("User-Agent", "Referer") and isinstance(v,str)
                 and "\n" not in v and "\r" not in v and len(v) < 2048}


class Player(pocket.Files):
    """Reuse the proven private mpv IPC and event handling, with online sources."""
    def start_track(self, track, media, headers, sink, output="pulse", diagnostic=None):
        self.stop()
        if not sink and output=="pulse":
            self.error = "No audio output"
            return
        local = track["source"] == "files"
        try:
            self.sock, child = socket.socketpair()
            self.sock.setblocking(False)
            with child:
                cmd = ["mpv", "--no-config", "--no-load-scripts", "--no-ytdl",
                       "--no-video", "--no-sub", "--no-terminal", "--idle=yes",
                       "--no-input-default-bindings", "--no-audio-file-auto",
                       "--sub-auto=no", "--audio-display=no", "--ao="+output,
                       "--volume=100", "--audio-buffer=.15",
                       "--input-ipc-client=fd://"+str(child.fileno())]
                if output=="pulse":
                    cmd += ["--audio-device=pulse/"+sink]
                if local:
                    cmd += ["--cache=no", "--demuxer-lavf-o=protocol_whitelist=file"]
                else:
                    cmd += ["--cache=yes", "--cache-secs=15", "--cache-pause=yes", "--cache-pause-initial=yes",
                            "--cache-pause-wait=3", "--demuxer-max-bytes=12MiB",
                            "--demuxer-max-back-bytes=1MiB", "--network-timeout=12"]
                    if headers.get("User-Agent"):
                        cmd += ["--user-agent="+headers["User-Agent"]]
                    if headers.get("Referer"):
                        cmd += ["--referrer="+headers["Referer"]]
                # Only a synthetic local file can enable verbose diagnostics;
                # never log signed remote URLs or authentication headers.
                if diagnostic is not None and local and output=="null":
                    cmd += ["--log-file="+str(diagnostic),"--msg-level=all=v"]
                self.proc = subprocess.Popen(cmd, pass_fds=(child.fileno(),),
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
            self.path = Path(media) if local else None
            self.started = time.monotonic()
            self.startup_timeout = 35 if output=="null" else 20 if local else 30
            self.info.update(device="studio", phone={"files":"Files","youtube":"YouTube",
                             "soundcloud":"SoundCloud"}[track["source"]],
                             title=track["title"], artist=track["artist"], album=track["album"],
                             duration=track["duration"], studio_track=True)
            if local:
                self.info["local_file"] = str(self.path)
            self.sink = sink
            for i, prop in enumerate(("duration","time-pos","pause","metadata"), 1):
                self.send("observe_property", i, prop)
            self.send("loadfile", media, "replace")
        except (OSError, ValueError):
            self.fail("Cannot start mpv")

    def packet(self, obj):
        if (self.info.get("device") == "studio" and not self.info.get("local_file")
                and obj.get("event") == "property-change" and obj.get("name") == "metadata"):
            return
        super().packet(obj)

    def reroute(self, sink):
        if self.proc and sink and getattr(self,"sink",None) != sink:
            self.send("set_property", "audio-device", "pulse/"+sink)
            self.sink = sink


def send(base, action, **data):
    payload = json.dumps(dict(action=action, **data), ensure_ascii=False).encode()
    if len(payload) > 2048:
        raise ValueError("Command too large")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(.2)
        sock.sendto(payload, str(base/"studio.sock"))


class Studio:
    def __init__(self, base, cfg=CFG):
        self.base, self.cfg = base, cfg
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        endpoint = base/"studio.sock"
        endpoint.unlink(missing_ok=True)
        self.sock.bind(str(endpoint))
        endpoint.chmod(0o600)
        self.player = Player()
        self.jack = pocket.Jack()
        self.mode = read(cfg/"studio-route", "auto")
        if self.mode not in ROUTES:
            self.mode = "auto"
        self.results = []
        self.saved = self.load_saved()
        self.source = "youtube"
        self.query = ""
        self.generation = 0
        self.playlist = []
        self.index = -1
        self.track = None
        self.message = ""
        self.pending = None
        self.pending_deadline = 0
        self.job = None
        self.outbox = queue.Queue(maxsize=1)
        self.last = None
        self.next_route = 0
        self.supported = False
        self.plugged = False
        self.jack_value = None
        self.pulse_jack_value = None
        self.next_jack = 0
        self.next_volume = 0
        self.volume = 70
        self.pause_until = 0
        self.cancel_resolve = False

    def load_saved(self):
        try:
            rows = json.loads((self.cfg/"studio-favorites.json").read_text())
            if not isinstance(rows, list):
                return []
            result = []
            for row in rows[:300]:
                if not isinstance(row, dict):
                    continue
                if (row.get("source") in SOURCES[:3] and all(isinstance(row.get(k),str)
                    for k in ("title","artist","album","url")) and
                    isinstance(row.get("duration"),int)):
                    result.append(row)
            return result
        except (OSError, ValueError):
            return []

    def opened(self):
        return (self.base/"studio-open").exists()

    def route(self, plugged, clock):
        if self.plugged != plugged or clock >= self.next_route:
            self.plugged = plugged
            self.supported = hdmi_audio() if plugged else False
            self.next_route = clock+1
        detected=self.jack.poll(clock)
        if detected is None and clock>=self.next_jack:
            self.next_jack=clock+5
            try:
                self.pulse_jack_value=pulse_jack(route.listing("sinks"))
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                self.pulse_jack_value=None
        self.jack_value=detected if detected is not None else self.pulse_jack_value
        return wants_hdmi(self.mode, plugged, self.supported, self.jack_value)

    def jack_port(self):
        if self.jack_value is None:
            return
        rows=[r for r in route.listing("sinks") if str(r.get("name","")).startswith("alsa_output.")
              and not route.hdmi(r) and "usb" not in route.description(r)]
        row=max(rows,key=lambda r:("es8389" in route.description(r) or "cardputer" in route.description(r),
                                    "platform" in route.description(r),r.get("priority",0)),default=None)
        if not row:
            return
        active=row.get("active_port")
        if isinstance(active,dict):
            active=active.get("name")
        ports=row.get("ports") or []
        if isinstance(ports,dict):
            ports=[dict(v,name=k) for k,v in ports.items() if isinstance(v,dict)]
        pattern="headphone|headset" if self.jack_value else "speaker|lineout|line-out"
        if not self.jack_value and not re.search("headphone|headset",str(active),re.I):
            return
        candidates=[p for p in ports if isinstance(p,dict) and p.get("name")
                    and re.search(pattern,str(p["name"]),re.I)
                    and p.get("availability") not in ("no","not available",False)]
        if candidates and active!=candidates[0]["name"]:
            route.pulse("set-sink-port",row["name"],candidates[0]["name"])

    def task(self, kind, fn):
        if self.job:
            self.message = "Please wait for the current request"
            return False
        self.job = kind
        self.message = "Searching..." if kind == "search" else "Opening audio..."
        def worker():
            try:
                self.outbox.put((kind, fn(), None))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                self.outbox.put((kind, None, "Network timeout" if isinstance(exc,subprocess.TimeoutExpired)
                                 else clean(str(exc),90) if isinstance(exc,RuntimeError) else "Request failed"))
            except Exception:
                self.outbox.put((kind, None, "Unexpected provider response"))
        threading.Thread(target=worker, daemon=True, name="studio-"+kind).start()
        return True

    def request_track(self, index):
        if not 0 <= index < len(self.playlist) or self.job:
            return
        row = self.playlist[index]
        if self.task("resolve", lambda: (row, resolve(row))):
            self.index = index
            self.pending = None

    def receive(self, phone, control, sink, scene):
        for _ in range(16):
            try:
                obj = json.loads(self.sock.recv(2048))
            except BlockingIOError:
                break
            except (ValueError, UnicodeError):
                continue
            if not isinstance(obj,dict):
                continue
            a = obj.get("action")
            try:
                if a == "close":
                    (self.base/"studio-panel-hidden").touch()
                    (self.base/"studio-open").unlink(missing_ok=True)
                elif a == "search" and obj.get("source") in SOURCES and isinstance(obj.get("query"),str):
                    source, query = obj["source"], clean(obj["query"],120)
                    if self.task("search", lambda source=source,query=query,saved=list(self.saved): search(source,query,saved)):
                        self.source, self.query = source, query
                elif a == "select" and obj.get("generation") == self.generation:
                    i = obj.get("index")
                    if type(i) is int and 0 <= i < len(self.results) and not self.job:
                        self.playlist = list(self.results)
                        self.request_track(i)
                elif a == "queue-select":
                    i=obj.get("index")
                    if type(i) is int and 0<=i<len(self.playlist) and not self.job:
                        self.request_track(i)
                elif a == "bluetooth":
                    self.pending = None
                    if self.job == "resolve":
                        self.cancel_resolve = True
                    self.player.stop()
                    self.track = None
                    self.message = "Bluetooth source"
                elif a == "route" and obj.get("mode") in ROUTES:
                    self.mode = obj["mode"]
                    atomic(self.cfg/"studio-route", self.mode)
                elif a == "scene" and obj.get("mode") in SCENES:
                    scene(obj["mode"])
                elif a == "volume" and type(obj.get("value")) is int and sink:
                    self.volume = max(0,min(100,obj["value"]))
                    route.pulse("set-sink-volume", sink, str(self.volume)+"%")
                elif a == "favorite" and self.track:
                    row = self.track
                    key = (row["source"],row["url"])
                    was = any((r["source"],r["url"])==key for r in self.saved)
                    self.saved = [r for r in self.saved if (r["source"],r["url"])!=key]
                    if not was:
                        self.saved.insert(0,row)
                    self.saved = self.saved[:300]
                    atomic(self.cfg/"studio-favorites.json",json.dumps(self.saved,ensure_ascii=False))
                    self.message = "Removed from saved" if was else "Saved to library"
                elif a in ("toggle","play","pause","next","previous","seek"):
                    if self.player.proc:
                        if a == "toggle":
                            self.player.pause()
                        elif a in ("play","pause"):
                            self.player.send("set_property","pause",a=="pause")
                        elif a == "seek" and obj.get("seconds") in (-10,10):
                            self.player.send("seek",obj["seconds"],"relative")
                        elif a in ("next","previous"):
                            self.request_track(self.index+(1 if a=="next" else -1))
                    elif phone and phone.get("control") and a != "seek":
                        control("Pause" if a=="toggle" and phone.get("playing") else
                                "Play" if a=="toggle" else a.capitalize())
                    elif a == "seek":
                        self.message = "Seek is available for app tracks"
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                self.message = clean(str(exc),80) or "Control unavailable"

    def update(self, phone, control, sink, scene, clock):
        self.receive(phone,control,sink,scene)
        try:
            kind, result, error = self.outbox.get_nowait()
        except queue.Empty:
            kind = None
        if kind:
            self.job = None
            if error:
                self.message = error
            elif kind == "search":
                self.results = result
                self.generation += 1
                self.message = str(len(result))+" tracks"
            elif not getattr(self,"cancel_resolve",False):
                self.pending = result
                self.pending_deadline = clock+12
                self.pause_until = 0
            self.cancel_resolve = False
        if self.pending and not sink and clock>=self.pending_deadline:
            self.pending=None
            self.message="No audio output available"
        if self.pending and sink:
            if phone and phone.get("playing"):
                if not self.pause_until:
                    control("Pause")
                    self.pause_until = clock+6
                    self.message = "Waiting for phone to pause"
                elif clock >= self.pause_until:
                    self.pending = None
                    self.message = "Pause Bluetooth on your phone first"
            else:
                row, (media, headers) = self.pending
                self.pending = None
                self.track = row
                self.player.start_track(row,media,headers,sink)
                self.message = self.player.error
        elif self.player.proc and phone and phone.get("playing"):
            self.player.stop()
            self.track = None
            self.message = "Bluetooth resumed"
        self.player.poll()
        if self.player.error:
            self.message = self.player.error
            self.player.stop()
            self.track = None
        if self.player.ended:
            self.player.stop()
            self.track = None
            self.request_track(self.index+1)
        if self.player.proc:
            try:
                self.player.reroute(sink)
            except OSError:
                self.player.fail("Audio output disconnected")
                self.message=self.player.error
                self.player.stop()
                self.track=None
        if sink and self.opened() and clock >= self.next_volume:
            self.next_volume = clock+8
            try:
                row = next((s for s in route.listing("sinks") if s["name"]==sink),None)
                if row:
                    values = [int(v["value_percent"].rstrip("%")) for v in
                              (row.get("volume") or {}).values() if isinstance(v,dict)]
                    if values:
                        self.volume = max(0,min(100,round(sum(values)/len(values))))
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
                pass
        now = self.player.info.copy() if self.player.proc else phone
        if now is None and (self.opened() or self.job or self.pending):
            now = pocket.empty()
            now.update(title="ZERO Music",artist="Choose a source",phone="Studio")
        return now

    def publish(self, output, tv):
        state = dict(mode=self.mode, jack=self.jack_value, supported=self.supported,
                     hdmi=self.plugged, output=output, tv=tv, source=self.source,
                     results=self.results, generation=self.generation, busy=bool(self.job or self.pending),
                     message=self.message, volume=self.volume, index=self.index,
                     count=len(self.playlist), queue=self.playlist, favorite=bool(self.track and any(
                         (r["source"],r["url"])==(self.track["source"],self.track["url"]) for r in self.saved)))
        if state != self.last:
            atomic(self.base/"studio.json",json.dumps(state,ensure_ascii=False))
            self.last = state

    def close(self):
        self.player.stop()
        self.sock.close()
        (self.base/"studio.sock").unlink(missing_ok=True)
        (self.base/"studio.json").unlink(missing_ok=True)


class Panel:
    def __init__(self,base):
        self.base = base
        self.proc = None
        self.key = None
        self.retry = 0

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(.8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = self.key = None
        (self.base/"studio-panel-ready").unlink(missing_ok=True)

    def sync(self, options, tv, visible, force=False):
        from studio_frontend import lock_active
        if lock_active(self.base):
            self.stop()
            return
        if force:
            (self.base/"studio-panel-hidden").unlink(missing_ok=True)
            self.retry = 0
        if self.proc and self.proc.poll() is not None:
            self.proc = self.key = None
            (self.base/"studio-panel-ready").unlink(missing_ok=True)
            self.retry = time.monotonic()+2
        if not visible or (self.base/"studio-panel-hidden").exists():
            self.stop()
            return
        env = route.pick_display(options,False)
        if tv:
            # Never cover the TV if the internal output is disabled.
            internal = [(e,p) for e,p in options if any(v and n.upper().startswith(
                        ("SPI","DSI","DPI")) for n,v in p.items())]
            env = route.pick_display(internal,False)
        if not env:
            self.stop()
            return
        key = (env["WAYLAND_DISPLAY"],tv)
        if self.proc and self.key == key:
            return
        if time.monotonic() < self.retry:
            return
        self.stop()
        self.key = key
        self.proc = subprocess.Popen(["nice","-n","5",sys.executable,"-B",str(HERE/"studio_window.py"),
                                      str(self.base),"deck" if tv else "portable"],env=env)
