"""Decode muted video into the existing fullscreen surface's shared frame pool.

The UI owns the buffers, their Wayland lifetime and the display connection.
The decoder runs outside both the UI and the Bluetooth supervisor.
"""
import ctypes as C
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

P = C.c_void_p
I = C.c_int
S = C.c_char_p
SLOTS = 3
LIVE = Path.home()/".config/zero-music/native-film"


class Param(C.Structure):
    _fields_ = [("type", I), ("data", P)]


class Event(C.Structure):
    _fields_ = [("id", I), ("error", I), ("tag", C.c_uint64), ("data", P)]


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = result
    return fn


def pool_path(state, data):
    key = [data.get(k) for k in ("device", "artist", "title", "duration")]
    token = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]
    return state.parent/("frames-"+token)


class Panel:
    """UI side. Do not replace the artwork before a decoded frame is ready."""
    def __init__(self, screen, state):
        self.open = bind(screen, "zm_video_open", I, I)
        self.close = bind(screen, "zm_video_close", None)
        self.show = bind(screen, "zm_video_show", I)
        self.state = state
        self.path = None
        self.live = False
        self.failed = None
        self.last = self.since = 0
        self.count = 0
        for stale in state.parent.glob("frames-"+"?"*24):
            if all(c in "0123456789abcdef" for c in stale.name[7:]):
                stale.unlink(missing_ok=True)
        (state.parent/"display-fps").unlink(missing_ok=True)

    def sync(self, data):
        key = None
        if data.get("scene") == "video" and data.get("movie") and LIVE.exists():
            key = pool_path(self.state, data)
        if key != self.failed:
            self.failed = None
        if self.path == key:
            return
        if self.path:
            self.close()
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
                if self.open(file.fileno()) < 0:
                    raise RuntimeError("video pool")
                tmp.replace(key)
            self.path = key
            self.count = 0
        except (OSError, RuntimeError) as exc:
            self.close()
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


def connect(path):
    # The supervisor may launch a cached clip before the next UI tick.
    until = time.monotonic()+2
    while True:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            if time.monotonic() >= until:
                raise RuntimeError("fullscreen surface unavailable")
            time.sleep(.04)
            continue
        file = os.fdopen(fd, "r+b")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except OSError:
            file.close()
            raise


def main(args):
    opts = dict(config="no", vo="libmpv", audio="no", sub="no", osc="no",
                hwdec="no", profile="sw-fast", terminal="no", ytdl="no",
                **{"load-scripts":"no", "audio-file-auto":"no", "sub-auto":"no"})
    path = None
    for arg in args[:-2]:
        key, _, value = arg[2:].partition("=")
        if key == "zm-frames":
            path = Path(value)
        if key in ("start", "end", "input-ipc-server", "user-agent", "network-timeout",
                   "demuxer-max-bytes", "demuxer-max-back-bytes", "vd-lavc-threads",
                   "hr-seek", "cache", "cache-pause", "framedrop", "pause"):
            opts[key] = value or "yes"
    if not path:
        raise RuntimeError("no frame pool")
    url = sys.stdin.buffer.readline(65537).rstrip(b"\n") if args[-1]=="-" else os.fsencode(args[-1])
    if not url or len(url)>65535 or b"\0" in url:
        raise RuntimeError("invalid input")
    with connect(path) as file:
        return decode(file.fileno(), opts, url)


def decode(fd, opts, url):
    ui = C.CDLL(str(Path(__file__).with_name("screen.so")))
    dims = (I*2)()
    if ui.zm_feed_open(fd,dims) or ui.zm_feed_events():
        raise RuntimeError("invalid frame pool")
    w,h = dims
    pixels = bind(ui,"zm_feed_pixels",P,I)
    publish = bind(ui,"zm_feed_publish",None,I)
    sleep = bind(ui,"zm_feed_wait",None,I)
    lib = C.CDLL("libmpv.so.2")
    create = bind(lib,"mpv_create",P)
    option = bind(lib,"mpv_set_option_string",I,P,S,S)
    init = bind(lib,"mpv_initialize",I,P)
    command = bind(lib,"mpv_command",I,P,C.POINTER(S))
    wait = bind(lib,"mpv_wait_event",C.POINTER(Event),P,C.c_double)
    make = bind(lib,"mpv_render_context_create",I,C.POINTER(P),P,C.POINTER(Param))
    notify = bind(lib,"mpv_render_context_set_update_callback",None,P,P,P)
    update = bind(lib,"mpv_render_context_update",C.c_uint64,P)
    render = bind(lib,"mpv_render_context_render",I,P,C.POINTER(Param))
    free = bind(lib,"mpv_render_context_free",None,P)
    destroy = bind(lib,"mpv_terminate_destroy",None,P)
    err = bind(lib,"mpv_error_string",S,I)

    def check(code):
        if code<0:
            raise RuntimeError(err(code).decode())

    player = create()
    if not player:
        return 2
    ctx = P()
    try:
        for key,value in opts.items():
            check(option(player,key.encode(),value.encode()))
        check(init(player))
        params = (Param*2)(Param(1,C.cast(S(b"sw"),P)),Param())
        check(make(C.byref(ctx),player,params))
        notify(ctx,ui.zm_feed_wake,None)
        stride = C.c_size_t(w*4)
        targets = [(Param*5)(Param(17,C.addressof(dims)),Param(18,C.cast(S(b"bgr0"),P)),
                             Param(19,C.addressof(stride)),Param(20,pixels(i)),Param()) for i in range(SLOTS)]
        check(command(player,(S*3)(b"loadfile",url,None)))
        loaded = pending = started = False
        stamp = time.monotonic()
        first = ui.zm_feed_count()
        while ui.zm_feed_online():
            sleep(4 if pending else 50)
            while True:
                ev = wait(player,0).contents
                if ev.id == 0:
                    break
                if ev.id == 1:
                    return 0
                if ev.id == 7:
                    reason = C.cast(ev.data,C.POINTER(I))[0]
                    if reason == 4:
                        print("Failed to open",err(C.cast(ev.data,C.POINTER(I))[1]).decode(),flush=True)
                    return 2 if reason==4 or ui.zm_feed_count()==first else 0
                if ev.id == 8:
                    loaded = True
            if update(ctx)&1:
                pending = True
            if pending and loaded:
                index = ui.zm_feed_free()
                if index>=0:
                    check(render(ctx,targets[index]))
                    publish(index)
                    pending = False
            if not started and ui.zm_feed_count()!=first:
                started = True
                if os.environ.get("ZERO_PANEL") and "input-ipc-server" in opts:
                    stage=Path(opts["input-ipc-server"]).with_name("video-stage")
                    stage.write_text("presented")
                print("ZERO_FRAME",w,h,round(time.monotonic()-stamp,2),flush=True)
        return 0
    finally:
        if ctx:
            notify(ctx,None,None)
            free(ctx)
        destroy(player)


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError, AttributeError) as exc:
        print("Video renderer",str(exc)[:100],flush=True)
        sys.exit(2)
