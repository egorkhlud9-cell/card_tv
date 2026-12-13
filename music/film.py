"""Decode muted video into the existing fullscreen surface's shared frame pool.

The UI owns the buffers, their Wayland lifetime and the display connection.
The decoder runs outside both the UI and the Bluetooth supervisor.
"""
import ctypes as C
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile

P = C.c_void_p
I = C.c_int
S = C.c_char_p
LIVE = Path.home()/".config/zero-music/native-film"


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = result
    return fn


def pool_path(state, data):
    key = [data.get(k) for k in ("device", "artist", "title", "duration")]
    token = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]
    return state.parent/("frames-"+token)


def output_path(state,data):
    name=pool_path(state,data)
    try:
        token,height=(state.parent/"film-size").read_text().split()
        if token==name.name[7:] and height in ("240","480"):
            return name.with_name(name.name+"-"+height)
    except (OSError,ValueError):
        pass
    return name


class Panel:
    """UI side. Do not replace the artwork before a decoded frame is ready."""
    def __init__(self, screen, state):
        self.limit=bind(screen,"zm_video_limit",None,I) if hasattr(screen,"zm_video_limit") else None
        self.signal=bind(screen,"zm_video_signal",None,I) if hasattr(screen,"zm_video_signal") else None
        self.wake=self.fd=None
        self.open = bind(screen, "zm_video_open", I, I)
        self.close = bind(screen, "zm_video_close", None)
        self.show = bind(screen, "zm_video_show", I)
        self.state = state
        self.path = None
        self.live = False
        self.failed = None
        self.last = self.since = 0
        self.count = 0
        for stale in state.parent.glob("frames-*"):
            if re.fullmatch(r"frames-[a-f0-9]{24}(?:-240|-480)?(?:\.wake)?",stale.name):
                stale.unlink(missing_ok=True)
        (state.parent/"display-fps").unlink(missing_ok=True)

    def disconnect(self):
        if self.fd is not None:
            self.signal(-1)
            os.close(self.fd)
            self.fd=None
        if self.wake:
            self.wake.unlink(missing_ok=True)
            self.wake=None

    def sync(self, data):
        key = None
        if data.get("scene") == "video" and data.get("movie") and LIVE.exists():
            key=output_path(self.state,data)
        if key != self.failed:
            self.failed = None
        if self.path == key:
            return
        if self.path:
            self.close()
            self.disconnect()
            self.path.unlink(missing_ok=True)
            self.path = None
            self.live = False
            (self.state.parent/"display-fps").unlink(missing_ok=True)
        if not key or self.failed == key:
            return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=key.parent, delete=False) as file:
                tmp = Path(file.name)
                if self.limit:
                    self.limit(int(key.name.rsplit("-",1)[1]) if key.name.count("-")==2 else 360)
                if self.open(file.fileno()) < 0:
                    raise RuntimeError("video pool")
                if self.signal:
                    wake=key.with_suffix(".wake")
                    try:
                        os.mkfifo(wake,0o600)
                        self.wake=wake
                        self.fd=os.open(wake,os.O_RDWR|os.O_NONBLOCK|os.O_NOFOLLOW)
                        self.signal(self.fd)
                    except OSError:
                        self.disconnect()
                tmp.replace(key)
            self.path = key
            self.count = 0
        except (OSError, RuntimeError) as exc:
            self.close()
            self.disconnect()
            self.failed = key
            if tmp:
                tmp.unlink(missing_ok=True)
            print("Video shared buffers unavailable", type(exc).__name__, flush=True)

    def pump(self, now):
        if not self.path:
            return False
        if self.show():
            if not self.live:
                self.live = True
                self.since = now
                self.count = 0
                # The UI is the only process that knows a frame was submitted.
                try:
                    (self.state.parent/"video-stage").write_text("presented")
                except OSError:
                    pass
                print("Video fullscreen first frame · Wayland", flush=True)
            elif now-self.last > 1:
                self.since = now
                self.count = 0
            else:
                self.count += 1
            self.last = now
            if now-self.since >= 3:
                try:
                    value = self.count/(now-self.since)
                    (self.state.parent/"display-fps").write_text(f"{value:.1f}")
                except OSError:
                    pass
                self.count = 0
                self.since = now
        return self.live


def handoff(state,data,panel):
    """Leave the full screen to standalone mpv only when it reports playback."""
    if data.get("scene")!="video":
        return
    marker=state.parent/"mpv-active"
    if not marker.is_file():
        return
    try:
        pid,token=marker.read_text().split()
        if not pid.isdecimal() or int(pid)<=1 or token!=pool_path(state,data).name[7:]:
            return
        proc=Path("/proc")/pid
        if proc.stat().st_uid!=os.getuid() or (proc/"comm").read_text().strip()!="mpv":
            return
        binary=Path(__file__).with_name("zero-film")
        if not os.access(binary,os.X_OK):
            return
        if panel:
            panel.sync({})
        os.execv(binary,[str(binary),"--wait-mpv",pid,str(marker),sys.executable,"-B",*sys.argv])
    except (OSError,ValueError):
        return


def main(args):
    """Support launchers that invoke film.py and standalone screen.so builds."""
    binary=Path(__file__).with_name("zero-film")
    if os.access(binary,os.X_OK):
        os.execv(binary,[str(binary),*args])
    ui=C.CDLL(str(binary.with_name("screen.so")))
    decode=bind(ui,"zm_decode",I,I,C.POINTER(S))
    return decode(len(args),(S*len(args))(*(os.fsencode(arg) for arg in args)))


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError, AttributeError) as exc:
        print("Video renderer",type(exc).__name__,flush=True)
        sys.exit(2)
