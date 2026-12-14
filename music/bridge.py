"""Read the phone's decoded music stream from BlueALSA, never a microphone."""

import os
from pathlib import Path
import subprocess
import sys
import time
from gi.repository import Gio, GLib

import blue
from route import RUNTIME

SERVICE = "org.bluealsa"
ROOT = "/org/bluealsa"
MANAGER = SERVICE + ".Manager1"
PCM = SERVICE + ".PCM1"
HERE = Path(__file__).resolve().parent
CONFIG = Path.home()/".config/zero-music"
ENABLED = CONFIG/"buffered"
METER = RUNTIME/"zero-music"/"level"
FORMATS = {0x8210,0x8318,0x8418,0x8420}
RATES = {32000,44100,48000,88200,96000}


def supported(bus):
    m = blue.call(bus,ROOT,blue.PROPS,"GetAll",blue.V("(s)",(MANAGER,)),SERVICE)[0]
    profiles = list(m.get("Profiles",[])) + list(m.get("Codecs",[]))
    if not any(s.lower().startswith("a2dp-sink") for s in profiles):
        raise RuntimeError("BlueALSA has no A2DP sink. Profiles: " + ", ".join(profiles))
    pcm_objects(bus)
    return m.get("Version","?")


def pcm_objects(bus):
    return blue.call(bus,ROOT,"org.freedesktop.DBus.ObjectManager","GetManagedObjects",
                     target=SERVICE)[0]


def sources(objects):
    chosen = {}
    for path, obj in objects.items():
        p = obj.get(PCM, {})
        if p.get("Transport","").lower() != "a2dp-sink" or p.get("Mode")!="source":
            continue
        dev = p.get("Device","")
        if not dev.startswith("/org/bluez/") or "/dev_" not in dev:
            continue
        key = (bool(p.get("Running")), p.get("Sequence",0))
        if dev not in chosen or key > chosen[dev]["key"]:
            chosen[dev] = dict(path=path, key=key, running=key[0],
                               rate=p.get("Rate") or p.get("Sampling",0),
                               channels=p.get("Channels",0), fmt=p.get("Format",0),
                               codec=blue.clean(p.get("Codec",""),20))
    return chosen


def merge(tree, streams):
    # Some releases of bluetoothd expose the transport only to the acquiring
    # endpoint. The BlueALSA PCM is authoritative for that endpoint's device.
    for dev, pcm in streams.items():
        if dev in tree:
            tree[dev+"/fdZeroMusic"] = {blue.TRANSPORT: {
                "Device":dev, "UUID":blue.SINK, "State":"active" if pcm["running"] else "idle"}}
    return blue.current(tree)


def open_pcm(bus, path):
    reply, fds = bus.call_with_unix_fd_list_sync(
        SERVICE, path, PCM, "Open", None, GLib.VariantType.new("(hh)"),
        Gio.DBusCallFlags.NONE, 3000, None, None)
    a, b = reply.unpack()
    data = fds.get(a)
    try:
        return data, fds.get(b)
    except BaseException:
        os.close(data)
        raise


def meter(path=METER):
    try:
        line = path.read_bytes()[:512].split(b"\n",1)[0].split()
        if len(line) not in (7,8) or len(line[6])!=96:
            return None
        clock, queued, rate, empty, lost, trimmed = map(int,line[:6])
        if not 0 <= time.monotonic()*1000-clock < 1350:
            return None
        return dict(queue=queued, rate=rate, empty=empty, overflow=lost, trimmed=trimmed,
                    target=int(line[7]) if len(line)==8 else buffer_ms(),
                    levels=bytes.fromhex(line[6].decode("ascii")))
    except (OSError,ValueError):
        return None


def buffer_ms():
    try:
        ms = int((CONFIG/"buffer-ms").read_text())
        if 120 <= ms <= 900:
            return ms
    except (OSError, ValueError):
        pass
    return 800 if (CONFIG/"studio-enabled").exists() else 240


class Player:
    def __init__(self):
        self.proc = self.key = None
        self.retry = self.started = 0
        self.errors = 0

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = self.key = None
        METER.unlink(missing_ok=True)

    def sync(self, bus, source, sink):
        if not source or not sink:
            if self.proc:
                self.stop()
            return False
        rate, channels, fmt = (source[k] for k in ("rate","channels","fmt"))
        key = (source["path"], rate, channels, fmt, source["codec"])
        if self.proc:
            if self.proc.poll() is not None:
                print("Playout stopped", self.proc.returncode, flush=True)
                self.stop()
                self.retry = time.monotonic()+1
            elif self.key==key:
                # The helper publishes a heartbeat even when the phone pauses.
                # Recover if a disappearing audio device left a blocked write.
                if time.monotonic()-self.started < 6 or meter() is not None:
                    self.errors = 0
                    return True
                self.errors+=1
                if self.errors<4:
                    return True
                print("Stalled PCM writer, reopening", flush=True)
                self.stop()
            else:
                self.stop()
        if time.monotonic() < self.retry:
            return False
        try:
            if fmt not in FORMATS or rate not in RATES or channels not in (1,2):
                raise ValueError(f"PCM not ready: format {fmt:#x}, {rate} Hz, {channels} channels")
            data, control = open_pcm(bus, source["path"])
            try:
                # The controller FD must stay open for the entire PCM lifetime.
                args = [str(HERE/"zero-pcm"),str(rate),str(channels),str(fmt),
                        str(buffer_ms()),"@DEFAULT_SINK@",str(METER)]
                self.proc = subprocess.Popen(args,stdin=data,pass_fds=(control,))
            finally:
                os.close(data)
                os.close(control)
            self.key = key
            self.started = time.monotonic()
            self.errors = 0
            print(f"PCM → {sink} · {source['codec']} · {rate} Hz · {args[4]} ms",flush=True)
            return True
        except (GLib.Error,OSError,ValueError) as exc:
            self.errors += 1
            self.retry = time.monotonic()+min(8,self.errors)
            print("BlueALSA:",exc,flush=True)
            return False


if __name__=="__main__":
    try:
        print("BlueALSA", supported(blue.system_bus()), "· A2DP sink")
    except (GLib.Error,RuntimeError) as exc:
        print(exc,file=sys.stderr)
        sys.exit(1)
