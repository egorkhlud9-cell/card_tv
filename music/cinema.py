"""Opt-in, muted HDMI companion. Search and decode outside the audio process."""
import hashlib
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


def clean(value):
    value=re.sub(r"\s*[\[(](?:премьера|официальн|official|feat\.?|ft\.?|music video|видеоклип|клип)[^\])]*[\])]","",value,flags=re.I)
    return normalized(value).replace("ё","е")


def artists(value):
    parts=re.split(r"[,;&/]|\s+(?:feat\.?|ft\.?|и|x)\s+",value,flags=re.I)
    return [a for a in map(clean,[value]+parts) if a]


def choose(entries,d):
    song=clean(d["title"])
    names=artists(d["artist"])
    if not song or not names:
        return None
    best=None
    for hit in entries:
        if not hit or not re.fullmatch(r"[a-zA-Z0-9_-]{11}",hit.get("id") or ""):
            continue
        name=hit.get("title") or ""
        words=" "+clean(name)+" "
        channel=clean(hit.get("channel") or hit.get("uploader") or "")
        if " "+song+" " not in words:
            continue
        owner=any(a.replace(" ","")==channel.replace(" ","").removesuffix("vevo") for a in names)
        if not owner and not any(" "+a+" " in words or " "+a+" " in " "+channel+" " for a in names):
            continue
        if re.search(r"lyrics?|visualizer|official audio|karaoke|текст песни|#shorts|реакция|караоке|аудио",name,re.I):
            continue
        if any(" "+tag+" " in words and tag not in song for tag in ("remix","cover","live","slowed","sped up","кавер","ремикс")):
            continue
        length=hit.get("duration") or 0
        delta=abs(length-d["duration"]/1000) if length and d.get("duration") else 10
        clip=bool(re.search(r"video|клип|\bmv\b",name,re.I))
        if delta>(100 if clip else 28) or length>1200:
            continue
        score=55*clip+15*owner-min(40,delta)
        if best is None or score>best[0]:
            best=(score,hit["id"])
    return best and best[1]


def lookup(ydl,d,cache):
    key=hashlib.sha256((d["artist"]+"\n"+d["title"]).encode()).hexdigest()
    saved=cache/key
    if saved.is_file() and time.time()-saved.stat().st_mtime<86400:
        vid=saved.read_text().strip()
        if re.fullmatch("[a-zA-Z0-9_-]{11}",vid):
            return vid
    artist=artists(d["artist"])
    if not artist:
        return None
    song=clean(d["title"])
    suffix="клип" if re.search("[а-я]",song) else "official video"
    queries=[artist[0]+" "+song+" "+suffix, song+" "+artist[-1]]
    for query in queries:
        hits=ydl.extract_info("ytsearch12:"+query,download=False)
        vid=choose(hits.get("entries",[]),d)
        if vid:
            cache.mkdir(exist_ok=True,parents=True,mode=0o700)
            saved.write_text(vid)
            for stale in sorted(cache.iterdir(),key=lambda f:f.stat().st_mtime,reverse=True)[80:]:
                stale.unlink(missing_ok=True)
            return vid
    return None


def resolve(state):
    os.nice(7)
    from yt_dlp import YoutubeDL
    d=json.loads(state.read_text())
    opts=dict(extract_flat="in_playlist",quiet=True,no_warnings=True,socket_timeout=5,
              retries=1,extractor_retries=1,noplaylist=True,
              format="bv[height<=360][vcodec^=avc1][protocol=https]/b[height<=360][ext=mp4][protocol=https]/bv[height<=360][protocol=https]")
    with YoutubeDL(opts) as ydl:
        vid=lookup(ydl,d,state.parent/"video-ids")
        if not vid:
            sys.exit(10)
        print("Video selected",vid,flush=True)
        try:
            info=ydl.extract_info("https://www.youtube.com/watch?v="+vid,download=False)
        except Exception as exc:
            print("Video stream failed",type(exc).__name__,flush=True)
            sys.exit(11)
        url=info.get("url") or ""
        agent=(info.get("http_headers") or {}).get("User-Agent","")
    u=urlsplit(url)
    if u.scheme!="https" or not (u.hostname or "").endswith(".googlevideo.com") or "\n" in url:
        sys.exit(11)
    d=json.loads(state.read_text())
    args=["mpv","--no-config","--fs-screen-name=HDMI-A-1","--no-ytdl","--no-audio","--fs","--no-osc","--osd-level=0",
          "--no-input-default-bindings","--cache=yes","--demuxer-max-bytes=2MiB",
          "--demuxer-max-back-bytes=256KiB","--vd-lavc-threads=2","--really-quiet",
          "--start=%.2f"%position(d),"--input-ipc-server="+str(state.parent/"movie.sock")]
    if agent and agent.isprintable():
        args.append("--user-agent="+agent)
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
            if not (BIN/"python").is_file():
                self.status="Установи видеомодуль"
                return
            self.proc=subprocess.Popen([str(BIN/"python"),"-B",__file__,str(self.state)],
                start_new_session=True,env=dict(env,PATH=str(BIN)+":"+os.environ["PATH"]))
        if not self.proc:
            return
        if self.proc.poll() is not None:
            code=self.proc.returncode
            self.status={0:"Клип завершён",10:"Нет совпадения",11:"Нет видеопотока",12:"Ошибка поиска",13:"Нет yt-dlp"}.get(code,"Ошибка плеера")
            print("Video exit",code,self.status,flush=True)
            self.proc=None
            return
        if self.status!="Клип" and time.monotonic()-self.start>42:
            self.stop()
            self.key=track(d)
            self.status="Таймаут видео"
            return
        if not self.sock.exists():
            return
        pos=position(d)
        now=time.monotonic()
        commands=[]
        if self.playing!=d["playing"]:
            commands.append(["set_property","pause",not d["playing"]])
        if self.last is not None and abs(pos-self.last-(now-self.at if self.playing else 0))>3:
            commands.append(["seek",pos,"absolute+keyframes"])
        if self.status!="Клип":
            commands.append(["get_property","video-out-params"])
        if commands:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(.03)
                    s.connect(str(self.sock))
                    s.sendall(b"".join((json.dumps({"command":c})+"\n").encode() for c in commands))
                    if self.status!="Клип":
                        with s.makefile("rb") as stream:
                            for _ in range(10):
                                line=stream.readline(16384)
                                if not line:
                                    return
                                params=json.loads(line).get("data")
                                if isinstance(params,dict) and params.get("w"):
                                    break
                            else:
                                return
            except (OSError,ValueError):
                return
        self.last,self.at,self.playing=pos,now,d["playing"]
        self.status="Клип"


if __name__=="__main__":
    try:
        resolve(Path(sys.argv[1]))
    except ImportError:
        sys.exit(13)
    except Exception as e:
        print("Video unavailable",type(e).__name__,flush=True)
        sys.exit(12)
