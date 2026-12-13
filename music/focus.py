"""Optional per-user TV playback mode. Never signal a whole process group."""
import os
from pathlib import Path
import signal
import time

FLAG = Path.home()/".config/zero-music/focus"
STATE = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))/"zero-music"/"held"


def eligible(exe, units):
    if exe == "/usr/bin/wf-panel-pi":
        return "panel"
    if "zeroclaw.service" in units and Path(exe).name == "zeroclaw":
        return "zeroclaw"
    if "zero-tv-remote.service" in units and Path(exe).name.startswith("python3"):
        return "zero-tv-remote"
    return None


def inspect(proc):
    if proc.stat().st_uid != os.getuid():
        return None
    exe = os.readlink(proc/"exe")
    if not Path(exe).name.startswith(("wf-panel-pi","zeroclaw","python3")):
        return None
    label = eligible(exe, (proc/"cgroup").read_text().strip().split("/"))
    fields = (proc/"stat").read_text().rsplit(")",1)[1].split()
    if label and fields[0] not in ("Z","X","t"):
        return label, fields[19], fields[0]


def change(proc, resume=None):
    # Hold a kernel reference while validating the executable and birth time.
    fd = os.pidfd_open(int(proc.name))
    try:
        info = inspect(proc)
        if not info:
            return
        label,born,status = info
        token = f"{proc.name} {born} {label}"
        if resume is not None:
            if token==resume and status=="T":
                signal.pidfd_send_signal(fd,signal.SIGCONT)
                print("Resumed",label,flush=True)
        elif status!="T":
            with STATE.open("a") as out:
                print(token,file=out)
            signal.pidfd_send_signal(fd,signal.SIGSTOP)
            print("TV pause",label,flush=True)
    finally:
        os.close(fd)


def restore():
    if not STATE.exists():
        return
    pending=[]
    for token in STATE.read_text().splitlines():
        try:
            pid=token.split()[0]
            if pid.isdigit():
                change(Path("/proc")/pid,token)
        except (FileNotFoundError,ProcessLookupError,ValueError,IndexError):
            continue
        except OSError as exc:
            print("TV resume:",exc,flush=True)
            pending.append(token)
    if pending:
        STATE.write_text("\n".join(pending)+"\n")
    else:
        STATE.unlink(missing_ok=True)


class Focus:
    def __init__(self):
        self.active=False
        self.since=None

    def sync(self, playing):
        try:
            if not playing or not FLAG.exists():
                self.since=None
                self.active=False
                restore()
                return
            if self.active:
                return
            if self.since is None:
                self.since=time.monotonic()
            if time.monotonic()-self.since<2:
                return
            restore()
            if STATE.exists():
                return
            self.active=True
            STATE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            for proc in Path("/proc").glob("[0-9]*"):
                try:
                    if proc.stat().st_uid==os.getuid():
                        change(proc)
                except (OSError,ValueError,IndexError):
                    continue
        except (OSError,AttributeError) as exc:
            print("TV focus unavailable:",exc,flush=True)


if __name__=="__main__":
    restore()
