#!/usr/bin/python3
"""The launcher child owns the LCD; the receiver only owns playback."""
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys

BASE=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music"
CFG=Path.home()/".config/zero-music"
LOCK="studio-foreground.lock"


def lock_active(base):
    with (base/LOCK).open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def fb_device(env=None,proc=Path("/proc/fb"),dev=Path("/dev")):
    env=os.environ if env is None else env
    for name in ("ZERO_STUDIO_FBDEV","APPLAUNCH_LINUX_FBDEV_DEVICE","LV_LINUX_FBDEV_DEVICE"):
        if env.get(name):
            return Path(env[name])
    try:
        for line in proc.read_text().splitlines():
            index,desc=line.split(maxsplit=1)
            if index.isdecimal() and any(k in desc.lower() for k in ("st7789","mipi-dbi","panel-mipi","cardputer")):
                return dev/("fb"+index)
    except (OSError,ValueError):
        pass
    return None


def keyboard(env=None,dev=Path("/dev/input"),root=Path("/sys/class/input")):
    env=os.environ if env is None else env
    for name in ("ZERO_STUDIO_KEYDEV","APPLAUNCH_LINUX_KEYBOARD_DEVICE","LV_LINUX_KEYBOARD_DEVICE"):
        if env.get(name):
            return Path(env[name])
    for path in (dev/"cardputer-zero-internal",dev/"by-path/platform-3f804000.i2c-event"):
        if path.exists():
            return path
    for entry in sorted(root.glob("event*")):
        try:
            name=(entry/"device/name").read_text().lower()
            if "tca8418" in name or ("cardputer" in name and "keyboard" in name):
                return dev/entry.name
        except OSError:
            pass
    return None


def backend():
    forced=os.environ.get("ZERO_STUDIO_BACKEND","auto")
    fb=fb_device()
    explicit=any(os.environ.get(k) for k in ("ZERO_STUDIO_FBDEV","APPLAUNCH_LINUX_FBDEV_DEVICE","LV_LINUX_FBDEV_DEVICE"))
    if forced=="fbdev" or forced=="auto" and explicit:
        if not fb: raise RuntimeError("LCD framebuffer not found")
        return "fbdev",fb
    if forced=="wayland": return "wayland",None
    if forced not in ("auto","fbdev","wayland"):
        raise RuntimeError("Unknown ZERO_STUDIO_BACKEND")
    if os.environ.get("ZERO_STUDIO_APPLAUNCH")=="1" and fb:
        # Stock APPLaunch draws directly to the LCD. An inherited Wayland
        # variable may refer to a headless or HDMI-only compositor.
        if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("WAYLAND_SOCKET"):
            import route
            try:
                ports=route.outputs(route.run("wlr-randr",timeout=1.5))
                if any(v and n.upper().startswith(("SPI","DSI","DPI")) for n,v in ports.items()):
                    return "wayland",None
            except (OSError,RuntimeError,subprocess.SubprocessError):
                pass
        elif os.environ.get("WAYLAND_SOCKET"):
            return "wayland",None
        return "fbdev",fb
    if any(os.environ.get(k) for k in ("WAYLAND_DISPLAY","WAYLAND_SOCKET","DISPLAY")):
        return "wayland",None
    if fb: return "fbdev",fb
    import route
    opts=[(e,p) for e,p in route.displays() if any(v and n.upper().startswith(("SPI","DSI","DPI")) for n,v in p.items())]
    if opts:
        os.environ.update(route.pick_display(opts,False))
        return "wayland",None
    raise RuntimeError("No visible LCD backend")


def start_service():
    (BASE/"studio-panel-hidden").unlink(missing_ok=True)
    (BASE/"studio-open").touch()
    (BASE/"show").touch()
    (CFG/"audio-only").unlink(missing_ok=True)
    return subprocess.Popen(["systemctl","--user","start","zero-music.service"],stdin=subprocess.DEVNULL)


def main():
    os.umask(0o077)
    os.nice(5)  # Audio service runs independently at normal priority.
    BASE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (BASE/LOCK).open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        service=None
        try:
            mode,fb=backend()
            print("Studio foreground:",mode,fb or os.environ.get("WAYLAND_DISPLAY"),flush=True)
            if mode=="fbdev":
                import studio_fb
                key=keyboard()
                if not key: raise RuntimeError("Cardputer keyboard not found")
                print("LCD",fb,"keyboard",key,flush=True)
                with studio_fb.Framebuffer(fb) as display, studio_fb.Keyboard(key) as keys:
                    app=studio_fb.App(BASE,display)
                    app.paint()
                    service=start_service()
                    app.run(keys)
            else:
                import studio_panel
                from gi.repository import Gtk,GLib
                if not Gtk.init_check()[0]:
                    raise RuntimeError("Cannot open inherited graphics session")
                app=studio_panel.App(BASE,False,foreground=True)
                while Gtk.events_pending():
                    Gtk.main_iteration_do(False)
                service=start_service()
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,app.terminate)
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGINT,app.terminate)
                Gtk.main()
        finally:
            (BASE/"studio-open").unlink(missing_ok=True)
            (BASE/"studio-panel-ready").unlink(missing_ok=True)
            (BASE/"studio-panel-hidden").touch()
            if service:
                try: service.wait(timeout=.2)
                except subprocess.TimeoutExpired: service.terminate()
    return 0


if __name__=="__main__":
    try: sys.exit(main())
    except KeyboardInterrupt: sys.exit(0)
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
        sys.exit("Studio foreground: "+str(exc))
