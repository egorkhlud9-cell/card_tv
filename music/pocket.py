"""ES8389 jack switch, offline file player and portable UI state machine."""
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import time

from tags import repair

FORMATS={".mp3",".flac",".wav",".ogg",".opus",".m4a",".aac",".alac",".aiff",".oga",".wma"}
PLUG=(1<<2)|(1<<6)|(1<<7)


def read_switch(path):
    # EVIOCGSW(4) on Linux arm64 and x86_64. Read the headphone switch
    # state, never consume events from the keyboard or grab the device.
    with path.open("rb",buffering=0) as fd:
        word=bytearray(4)
        fcntl.ioctl(fd,0x8004451b,word)
        return bool(int.from_bytes(word,"little") & PLUG)


class Jack:
    def __init__(self,root=Path("/sys/class/input"),devices=Path("/dev/input")):
        self.root,self.devices=root,devices
        self.path=None
        self.next=0
        self.value=None
        self.method="нет датчика"

    def poll(self,clock):
        if clock<self.next:
            return self.value
        if not self.path:
            for node in self.root.glob("event[0-9]*"):
                try:
                    name=(node/"device/name").read_text().lower()
                    if ("es8389" in name or "cardputer" in name) and re.search("head(phone|set)|jack",name):
                        self.path=self.devices/node.name
                        break
                except OSError:
                    continue
        if self.path:
            try:
                self.value=read_switch(self.path)
                self.next=clock+.09
                self.method="ES8389 "+self.path.name
                return self.value
            except OSError:
                self.path=None
        self.next=clock+2
        self.value=None
        self.method="нет датчика"
        # Some kernels expose a read-only ALSA jack control instead of evdev.
        try:
            if "ES8389" in Path("/proc/asound/cards").read_text():
                cp=subprocess.run(["amixer","-c","ES8389Audio","cget","iface=CARD,name=Headphone Jack"],
                                  capture_output=True,text=True,timeout=.45)
                match=re.search(r": values=(on|off)\b",cp.stdout)
                if cp.returncode==0 and match:
                    self.value=match[1]=="on"
                    self.method="ALSA ES8389"
                    self.next=clock+.4
        except (OSError,ValueError,subprocess.TimeoutExpired):
            pass
        return self.value


def roots():
    return (Path.home()/"Music",Path.home()/"Музыка")


def library(folders=None,limit=2500):
    """Fixed roots, no user-supplied commands, remote playlists or symlink traversal."""
    paths=[]
    for base in folders or roots():
        if base.is_symlink() or not base.is_dir():
            continue
        for parent,dirs,names in os.walk(base):
            dirs[:]=sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names,key=str.casefold):
                if name.startswith(".") or Path(name).suffix.lower() not in FORMATS:
                    continue
                path=Path(parent)/name
                if path.is_file() and not path.is_symlink() and os.fsdecode(os.fsencode(name)).isprintable():
                    paths.append(path)
                    if len(paths)>=limit:
                        return paths
    return paths


def empty():
    return dict(device="",phone="Bluetooth",control="",playing=False,active=False,
                title="",artist="",album="",duration=0,position=0)


class Files:
    """One audio-only mpv with a private socket pair. No network or video output."""
    def __init__(self):
        self.proc=self.sock=None
        self.pending=b""
        self.info=empty()
        self.path=None
        self.error=""
        self.ended=False
        self.ready=False

    def stop(self):
        if self.sock:
            self.sock.close()
        if self.proc:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(.45)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        self.__init__()

    def fail(self,message):
        self.stop()
        self.error=message

    def send(self,*action):
        self.sock.sendall(json.dumps({"command":list(action)}).encode()+b"\n")

    def start(self,path,sink,output="pulse"):
        self.stop()
        if (not path.is_file() or path.is_symlink() or path.suffix.lower() not in FORMATS):
            self.error="Файл недоступен"
            return
        if output=="pulse" and (not sink or not sink.startswith("alsa_output.") or "hdmi" in sink or "usb" in sink):
            self.error="Нет выхода ES8389"
            return
        try:
            self.sock,child=socket.socketpair()
            self.sock.setblocking(False)
            with child:
                cmd=["mpv","--no-config","--no-load-scripts","--no-ytdl","--no-video",
                     "--title=ZERO-Pocket","--no-sub","--no-terminal","--no-input-default-bindings","--idle=yes",
                     "--no-audio-file-auto","--sub-auto=no","--audio-display=no",
                     "--volume=30","--audio-buffer=.15","--cache=no","--demuxer-max-bytes=512KiB",
                     "--demuxer-max-back-bytes=64KiB","--demuxer-lavf-o=protocol_whitelist=file",
                     "--input-ipc-client=fd://"+str(child.fileno())]
                if output=="pulse":
                    cmd+=["--ao=pulse","--audio-device=pulse/"+sink]
                else:
                    cmd+=["--ao=null"]
                self.proc=subprocess.Popen(cmd,pass_fds=(child.fileno(),),stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.path=path
            self.started=time.monotonic()
            title,artist,album=repair(path.stem,"","")
            self.info.update(title=title,artist=artist or "Локальный файл",phone="Файлы",
                             device="local",local_file=str(path),album=album)
            for i,prop in enumerate(("duration","time-pos","pause","metadata"),1):
                self.send("observe_property",i,prop)
            self.send("loadfile",str(path),"replace")
        except (OSError,ValueError):
            self.fail("Ошибка запуска mpv")

    def pause(self):
        if self.sock:
            try:
                self.send("cycle","pause")
            except OSError:
                self.fail("Плеер недоступен")

    def packet(self,obj):
        event=obj.get("event")
        if event=="file-loaded":
            self.ready=True
            self.info.update(active=True,playing=True)
        elif event=="end-file":
            if obj.get("reason")=="eof":
                self.ended=True
            elif obj.get("reason")=="error":
                self.error="Не удалось открыть"
        elif event=="property-change":
            k,v=obj.get("name"),obj.get("data")
            if k in ("duration","time-pos") and isinstance(v,(float,int)) and 0<=v<=1e7:
                self.info["duration" if k=="duration" else "position"]=int(v*1000)
            elif k=="pause" and self.ready:
                self.info.update(playing=not v)
            elif k=="metadata" and isinstance(v,dict):
                tags={n.lower():" ".join(s.split())[:150] for n,s in v.items()
                      if isinstance(s,str) and n.lower() in ("title","artist","album")}
                if tags.get("title") or tags.get("artist"):
                    title,artist,album=repair(tags.get("title") or self.info["title"],
                            tags.get("artist",""),tags.get("album",""))
                    self.info.update(title=title,artist=artist or self.info["artist"],album=album)

    def poll(self):
        if not self.proc:
            return
        if self.proc.poll() is not None:
            self.fail("mpv завершён")
            return
        try:
            for _ in range(8):
                chunk=self.sock.recv(16384)
                if not chunk:
                    self.fail("Нет ответа mpv")
                    break
                self.pending+=chunk
                if len(self.pending)>256000:
                    self.fail("Слишком много тегов")
                    break
                while b"\n" in self.pending:
                    line,self.pending=self.pending.split(b"\n",1)
                    self.packet(json.loads(line))
                    if self.error:
                        self.fail(self.error)
                        return
        except BlockingIOError:
            pass
        except (OSError,ValueError,TypeError):
            self.fail("Ошибка чтения")
        # A slow scheduler may deliver file-loaded after the nominal deadline.
        # Drain pending IPC first, then decide whether startup actually failed.
        if self.proc and not self.ready and time.monotonic()-self.started>getattr(self,"startup_timeout",7):
            self.fail("Таймаут файла")


def dispatch(base,event):
    try:
        fd=os.open(base/"pocket.keys",os.O_NONBLOCK|os.O_WRONLY|os.O_NOFOLLOW)
        try:
            if stat.S_ISFIFO(os.fstat(fd).st_mode):
                os.write(fd,bytes([event]))
        finally:
            os.close(fd)
    except OSError:
        pass


class Pocket:
    def __init__(self,base):
        self.base=base
        self.fifo=base/"pocket.keys"
        self.keys=None
        self.jack=Jack()
        self.files=Files()
        self.active=False
        self.forced=False
        self.page="sources"
        self.choice=self.index=0
        self.current=-1
        self.paths=[]
        self.scan=None
        self.pausing=False

    def close(self):
        self.files.stop()
        if self.keys is not None:
            os.close(self.keys)
            self.keys=None
            self.fifo.unlink(missing_ok=True)
        self.paths=[]
        self.scan=None
        self.current=-1
        self.active=False
        self.pausing=False

    def detect(self,connected,clock,disabled=False):
        manual=self.base/"pocket.manual"
        if connected or disabled:
            self.forced=False
            if manual.exists():
                manual.unlink(missing_ok=True)
            return False
        value=self.jack.poll(clock)
        self.forced=value is None and (self.base/"pocket.manual").is_file()
        if value is not None and manual.exists():
            manual.unlink(missing_ok=True)
        return value is True or self.forced

    def open(self):
        self.close()
        self.base.mkdir(mode=0o700,parents=True,exist_ok=True)
        try:
            os.mkfifo(self.fifo,0o600)
        except FileExistsError:
            info=self.fifo.lstat()
            if not stat.S_ISFIFO(info.st_mode) or info.st_uid!=os.getuid():
                raise RuntimeError("Неверный файл команд")
        self.keys=os.open(self.fifo,os.O_NONBLOCK|os.O_RDWR|os.O_NOFOLLOW)
        self.active=True
        self.page="sources"
        self.choice=self.index=0

    def scan_files(self):
        # Never stall jack detection or A2DP while walking a big SD folder.
        if self.scan is not None:
            return
        from threading import Thread
        result=[]
        def collect():
            try:
                result.extend(library())
            except OSError:
                pass
        worker=Thread(target=collect,daemon=True,name="music-index")
        self.paths=[]
        self.index=0
        worker.start()
        self.scan=(worker,result)

    def scanned(self):
        if self.scan is None or self.scan[0].is_alive():
            return
        self.paths=self.scan[1]
        self.scan=None
        self.index=self.paths.index(self.files.path) if self.files.path in self.paths else 0
        if self.files.path:
            self.current=self.index

    def start(self,sink):
        if not self.paths:
            return
        self.current=self.index
        self.files.start(self.paths[self.index],sink)
        self.page="now" if self.files.path else "list"

    def event(self,key,sink,phone,pause_phone):
        if key!=1:
            self.pausing=False
        if key==6:
            self.page="sources"
            return
        if key in (9,10) or (self.page=="sources" and key==1):
            self.choice=1 if key==9 else 0 if key==10 else self.choice
            if not self.choice:
                self.files.stop()
                self.pausing=False
                self.page="bt"
                return
            self.scan_files()
            self.page="list"
            return
        if self.page=="sources":
            if key in (2,3,4,5):
                self.choice^=1
        elif self.page=="list":
            if self.paths and key in (2,3,4,5):
                self.index=(self.index+(-1 if key in (2,4) else 1))%len(self.paths)
            elif key==1:
                if not self.paths:
                    self.scan_files()
                elif phone and phone.get("playing"):
                    if not self.pausing:
                        pause_phone()
                        self.pausing=time.monotonic()+8
                else:
                    self.start(sink)
        elif self.page=="now":
            if key==1:
                self.files.pause()
            elif key in (2,3) and self.paths:
                self.index=(self.current+(-1 if key==2 else 1))%len(self.paths)
                self.start(sink)
            elif key in (4,5):
                self.index=max(0,self.current)
                self.page="list"

    def update(self,phone,sink,pause_phone):
        self.scanned()
        if self.files.proc and phone and phone.get("playing"):
            self.files.stop()
            self.page="bt"
        if self.pausing:
            if time.monotonic()>self.pausing or self.page!="list":
                self.pausing=False
            elif not phone or not phone.get("playing"):
                self.pausing=False
                self.start(sink)
        self.files.poll()
        if self.files.ended:
            self.files.stop()
            if self.current+1<len(self.paths) and self.page=="now":
                self.index=self.current+1
                self.start(sink)
            elif self.page=="now":
                self.page="list"
        if self.files.error and self.page=="now":
            self.page="list"
        try:
            for key in os.read(self.keys,64):
                self.event(key,sink,phone,pause_phone)
        except BlockingIOError:
            pass
        d=self.files.info.copy() if self.files.proc else (phone or empty()).copy()
        self.scanned()
        count=len(self.paths)
        start=max(0,min(self.index-1,count-3))
        rows=[re.sub(r"^\d{1,3}(?:[. _-]+)(?=\S)","",path.stem) or path.stem
              for path in self.paths[start:start+3]] if self.page=="list" else []
        d["pocket"]=dict(page=self.page,scanning=self.scan is not None,selected=self.choice,rows=rows,index=self.index,
                         count=count,offset=start,manual=self.forced,connected=bool(phone),
                         notice="Пауза на телефоне" if self.pausing else self.files.error)
        return d
