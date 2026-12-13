"""Opt-in, muted HDMI companion. Search and decode outside the audio process."""
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit
from covers import normalized

BIN=Path.home()/".local/share/zero-music-video/bin"
MODES=("cover","video","nature")


def track(d):
    return tuple(d.get(k) for k in ("device","artist","title","duration"))


def position(d):
    return max(0,d["anchor"]/1000+(time.monotonic()-d["since"] if d["playing"] else 0))


class Gesture:
    def __init__(self):
        self.key=self.previous=None
        self.steps=[]

    def update(self,d,now):
        if not d or self.key!=track(d):
            self.key=track(d) if d else None
            self.previous=d and d["playing"]
            self.steps=[]
            return False
        playing=d["playing"]
        if playing==self.previous:
            return False
        self.previous=playing
        if self.steps and now-self.steps[-1]>2:
            self.steps=[]
        if self.steps or not playing:
            self.steps.append(now)
        if len(self.steps)==4:
            ok=now-self.steps[0]<=5
            self.steps=[]
            return ok
        return False


def choose(entries,d):
    song=normalized(d["title"])
    artist=normalized(re.split(r"[,;&]| feat\.? ",d["artist"],flags=re.I)[0])
    if not song or not artist:
        return None
    best=None
    for hit in entries:
        if not hit or not re.fullmatch(r"[a-zA-Z0-9_-]{11}",hit.get("id") or ""):
            continue
        name=hit.get("title") or ""
        words=" "+normalized(name)+" "
        channel=normalized(hit.get("channel") or hit.get("uploader") or "")
        if " "+song+" " not in words or not (artist in words or artist in channel):
            continue
        if re.search(r"lyrics?|visualizer|official audio|karaoke|текст песни|#shorts",name,re.I):
            continue
        if any(tag in words and tag not in song for tag in ("remix","cover","live","slowed","sped up")):
            continue
        length=hit.get("duration") or 0
        delta=abs(length-d["duration"]/1000) if length and d.get("duration") else 10
        if delta>28 or length>1200:
            continue
        score=30*bool(re.search("video|клип|mv",name,re.I))+10*(artist in channel)-delta
        if best is None or score>best[0]:
            best=(score,hit["id"])
    return best and best[1]


def resolve(state):
    os.nice(8)
    d=json.loads(state.read_text())
    def extract(*args):
        return subprocess.check_output([str(BIN/"yt-dlp"),"--ignore-config","--no-warnings",
            "--socket-timeout","6","--retries","1",*args],text=True,stderr=subprocess.DEVNULL)
    query=" ".join((d["artist"],d["title"],"official music video"))
    hits=json.loads(extract("--flat-playlist","-J","ytsearch5:"+query))
    vid=choose(hits.get("entries",[]),d)
    if not vid:
        raise ValueError("no matching video")
    url=extract("--no-playlist","-g","-f",
        "bv[height<=360][vcodec^=avc1]/b[height<=360][ext=mp4]",
        "https://www.youtube.com/watch?v="+vid).strip()
    u=urlsplit(url)
    if u.scheme!="https" or not (u.hostname or "").endswith(".googlevideo.com") or "\n" in url:
        raise ValueError("no compatible stream")
    d=json.loads(state.read_text())
    args=["mpv","--no-config","--fs-screen-name=HDMI-A-1","--no-ytdl","--no-audio","--fs","--no-osc","--osd-level=0",
          "--no-input-default-bindings","--cache=yes","--demuxer-max-bytes=2MiB",
          "--demuxer-max-back-bytes=256KiB","--vd-lavc-threads=2","--really-quiet",
          "--start=%.2f"%position(d),"--input-ipc-server="+str(state.parent/"movie.sock")]
    if not d["playing"]:
        args.append("--pause")
    os.execvp("mpv",args+["--",url])


class Movie:
    def __init__(self,state):
        self.state=state
        self.sock=state.parent/"movie.sock"
        self.key=self.proc=None
        self.status=""

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait()
        self.sock.unlink(missing_ok=True)
        self.key=self.proc=None
        self.status=""

    def sync(self,d,env):
        if self.key!=track(d):
            self.stop()
            if not d["playing"] or not d["title"] or not d["artist"]:
                return
            self.key=track(d)
            self.status="Поиск клипа"
            self.start=time.monotonic()
            self.last=None
            self.playing=None
            self.proc=subprocess.Popen([sys.executable,"-B",__file__,str(self.state)],
                start_new_session=True,env=dict(env,PATH=str(BIN)+":"+os.environ["PATH"]))
        if not self.proc:
            return
        if self.proc.poll() is not None:
            self.status="Клип недоступен" if self.proc.returncode else "Клип завершён"
            self.proc=None
            return
        if not self.sock.exists():
            if time.monotonic()-self.start>50:
                self.stop()
                self.key=track(d)
                self.status="Поиск завершён по таймауту"
            return
        pos=position(d)
        now=time.monotonic()
        commands=[]
        if self.playing!=d["playing"]:
            commands.append(["set_property","pause",not d["playing"]])
        if self.last is None or abs(pos-self.last-(now-self.at if self.playing else 0))>3:
            commands.append(["seek",pos,"absolute+keyframes"])
        if commands:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(.03)
                    s.connect(str(self.sock))
                    s.sendall(b"".join((json.dumps({"command":c})+"\n").encode() for c in commands))
            except OSError:
                return
        self.last,self.at,self.playing=pos,now,d["playing"]
        self.status="Клип"


if __name__=="__main__":
    try:
        resolve(Path(sys.argv[1]))
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        print("Video unavailable",type(e).__name__,flush=True)
        sys.exit(1)
