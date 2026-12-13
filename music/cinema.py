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


def ranked(entries,d):
    song=clean(d["title"])
    names=artists(d["artist"])
    if not song or not names:
        return []
    matches={}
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
        known=bool(length and d.get("duration"))
        gap=length-d["duration"]/1000 if known else 0
        clip=bool(re.search(r"video|клип|\bmv\b",name,re.I))
        if gap < -12 or gap>(100 if clip else 28) or length>1200:
            continue
        # A comparable running time comes first. Within a band prefer views.
        band=2 if known and -5<=gap<=15 else 1 if not known or abs(gap)<=35 else 0
        views=int(hit.get("view_count") or 0)
        matches[hit["id"]]=(band,views,clip,owner,-abs(gap))
    return sorted(matches,key=matches.get,reverse=True)


def choose(entries,d):
    ids=ranked(entries,d)
    return ids[0] if ids else None


def candidates(ydl,d,cache):
    key=hashlib.sha256(json.dumps(track(d)[1:]).encode()).hexdigest()
    saved=cache/key
    if saved.is_file() and time.time()-saved.stat().st_mtime<86400:
        ids=[v for v in saved.read_text().split() if re.fullmatch("[a-zA-Z0-9_-]{11}",v)]
        if ids:
            return ids
    artist=artists(d["artist"])
    if not artist:
        return []
    song=clean(d["title"])
    suffix="клип" if re.search("[а-я]",song) else "official video"
    queries=[artist[0]+" "+song+" "+suffix, song+" "+artist[-1]]
    for query in queries:
        hits=ydl.extract_info("ytsearch12:"+query,download=False)
        ids=ranked(hits.get("entries",[]),d)
        if ids:
            cache.mkdir(exist_ok=True,parents=True,mode=0o700)
            saved.write_text(" ".join(ids[:3]))
            for stale in sorted(cache.iterdir(),key=lambda f:f.stat().st_mtime,reverse=True)[80:]:
                stale.unlink(missing_ok=True)
            return ids[:3]
    return []


def lookup(ydl,d,cache):
    ids=candidates(ydl,d,cache)
    return ids[0] if ids else None


def valid(url):
    u=urlsplit(url)
    return u.scheme=="https" and (u.hostname or "").endswith(".googlevideo.com") and url.isprintable()


def stream_file(state,d):
    tag=hashlib.sha256(json.dumps(track(d)[1:]).encode()).hexdigest()
    return state.parent/("stream2-"+tag)


class VideoLog:
    """Expose the current extractor operation without logging URLs or headers."""
    def __init__(self):
        self.start=time.monotonic()
        self.prev=None

    def debug(self,msg):
        msg=msg.lower()
        for word in ("player api json","webpage","m3u8","challenge","player js","player config","search page","javascript"):
            if word in msg:
                if self.prev!=word:
                    print("Video step",word,round(time.monotonic()-self.start,1),"s",flush=True)
                    self.prev=word
                return

    def warning(self,msg):
        msg=msg.lower()
        for word in ("timed out","no formats","not available","javascript","unsupported","signature","http error","network","failed"):
            if word in msg:
                print("Video warning",word,flush=True)
                break

    error=warning


def stream(ydl,vid,cached):
    try:
        info=ydl.extract_info("https://www.youtube.com/watch?v="+vid,download=False)
        url=info.get("url") or ""
        agent=(info.get("http_headers") or {}).get("User-Agent","")
        if not valid(url):
            print("Video no usable media URL",flush=True)
            return None
        print("Video format",info.get("format_id"),info.get("height"),info.get("protocol"),flush=True)
        try:
            cached.write_text(json.dumps([url,agent]))
            for stale in sorted(cached.parent.glob("stream2-*"),key=lambda f:f.stat().st_mtime,reverse=True)[8:]:
                stale.unlink(missing_ok=True)
        except OSError:
            pass
        return url,agent
    except Exception as exc:
        reason=re.sub(r"https?://\S+","[url]",str(exc))[:220]
        print("Video stream failed",type(exc).__name__,reason,flush=True)
        return None


class SlowRequest(BaseException):
    """Stop only a slow light extraction in the dedicated video worker."""


def limited_stream(ydl,vid,cached):
    def expired(*_):
        raise SlowRequest()
    previous=signal.signal(signal.SIGALRM,expired)
    try:
        signal.setitimer(signal.ITIMER_REAL,10)
        return stream(ydl,vid,cached)
    except SlowRequest:
        print("Video light request exceeded 10s",flush=True)
        return None
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,previous)


def hot(state,d):
    cached=stream_file(state,d)
    try:
        if 0<=time.time()-cached.stat().st_mtime<600:
            url,agent=json.loads(cached.read_text())
            if valid(url) and isinstance(agent,str) and (not agent or agent.isprintable()):
                return url,agent
    except (ValueError,OSError,TypeError,AttributeError):
        pass
    return None


def local_clip(d):
    # Only use a regular clip under the user's own media directory.
    root=Path.home()/".local/share/zero-music/videos"
    stem=(d["artist"]+" - "+d["title"]).replace("/","_")
    if len(stem.encode())<240:
        for ext in (".mp4",".webm",".mkv"):
            path=root/(stem+ext)
            if path.is_file() and not path.is_symlink():
                return str(path)


def fetch(state,d,mark):
    cached=stream_file(state,d)
    result=hot(state,d)
    if result:
        mark("cached")
        return result
    remote=state.parent/"pc-video"
    try:
        use_pc=time.time()-remote.stat().st_mtime<8
    except FileNotFoundError:
        use_pc=False
    if use_pc:
        mark("stream")
        until=time.monotonic()+14
        while remote.exists() and time.monotonic()<until:
            result=hot(state,d)
            if result:
                return result
            time.sleep(.15)
        sys.exit(11)
    from yt_dlp import YoutubeDL
    opts=dict(extract_flat="in_playlist",quiet=True,logger=VideoLog(),socket_timeout=5,
              retries=0,extractor_retries=0,noplaylist=True,
              format="bv*[height<=360][vcodec^=avc1][protocol=https]/bv*[height<=360][protocol^=m3u8]/bv*[height<=360][protocol=https]/bv*[height<=480][vcodec^=avc1][protocol^=http]")
    # Stay on the lightweight client for the first pass, without starting Deno.
    light=dict(opts,js_runtimes={},extractor_args={"youtube":{
        "player_client":["visionos"],"player_skip":["js","initial_data","webpage"],
        "skip":["dash","translated_subs"]}})
    # The desktop helper can afford the full extractor on the first attempt.
    desktop=os.environ.get("ZERO_MUSIC_DESKTOP")=="1"
    if desktop:
        light=opts
    else:
        # Keep the lightweight attempt on a single IP family. Avoid dual-stack
        # delays on the onboard Wi-Fi. Leave the normal retry unrestricted.
        light.update(source_address="0.0.0.0",socket_timeout=4)
        light["extractor_args"]["youtube"]["player_skip"]=["js","initial_data"]

    with YoutubeDL(light) as ydl:
        try:
            ids=candidates(ydl,d,state.parent/"ranked-ids")
        except Exception as exc:
            if desktop:
                raise
            print("Video search retry",type(exc).__name__,flush=True)
            with YoutubeDL(opts) as retry:
                ids=candidates(retry,d,state.parent/"ranked-ids")
        if not ids:
            sys.exit(10)
        for attempt,vid in enumerate(ids[:2]):
            print("Video selected",vid,flush=True)
            mark("fallback" if attempt else "stream")
            result=(stream if desktop else limited_stream)(ydl,vid,cached)
            if result:
                return result
    if desktop:
        sys.exit(11)
    mark("standard")
    with YoutubeDL(opts) as ydl:
        result=stream(ydl,ids[0],cached)
        if result:
            return result
    sys.exit(11)


def resolve(state):
    os.nice(5)
    begin=time.monotonic()
    def mark(name):
        print("Video",name,round(time.monotonic()-begin,2),"s",flush=True)
        (state.parent/"video-stage").write_text(name)
    d=json.loads(state.read_text())
    local=local_clip(d)
    if local:
        print("Video local",flush=True)
        url,agent=local,""
    else:
        url,agent=fetch(state,d,mark)
    mark("mpv")
    d=json.loads(state.read_text())
    if not local and time.monotonic()-begin>1:
        print("Video resolved",round(time.monotonic()-begin,2),"s",flush=True)
    args=["mpv","--no-config","--fs-screen-name=HDMI-A-1","--no-ytdl","--no-audio","--fs","--no-osc","--osd-level=0",
          "--no-input-default-bindings","--cache=yes","--cache-pause=no","--network-timeout=6","--demuxer-max-bytes=2MiB",
          "--demuxer-max-back-bytes=256KiB","--vd-lavc-threads=2","--really-quiet","--framedrop=vo",
          "--start=%.2f"%position(d),"--input-ipc-server="+str(state.parent/"movie.sock")]
    if os.environ.get("WAYLAND_DISPLAY"):
        args.extend(["--vo=wlshm,gpu"])
    if d.get("duration"):
        args.append("--end=%.3f"%(d["duration"]/1000))
    if agent and agent.isprintable():
        args.append("--user-agent="+agent)
    if not d["playing"]:
        args.append("--pause")
    os.execvp("mpv",args+["--",url])



class Movie:
    def __init__(self,state):
        self.state=state
        self.stage=state.parent/"video-stage"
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
        self.stage.unlink(missing_ok=True)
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
            self.phase="search"
            self.phase_at=self.start
            self.check_at=self.seek_at=0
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
            if code and self.phase=="mpv":
                stream_file(self.state,d).unlink(missing_ok=True)
            print("Video exit",code,self.status,flush=True)
            self.proc=None
            return
        if self.status!="Клип":
            phases={"search":("Поиск клипа",15),"stream":("Загрузка видео",17),
                    "standard":("Обычный режим",36),"fallback":("Другой клип",14),"mpv":("Запуск видео",10)}
            phase=self.stage.read_text().strip() if self.stage.exists() else ""
            clock=time.monotonic()
            if phase in phases and phase!=self.phase:
                self.phase,self.phase_at=phase,clock
                self.status=phases[phase][0]
            if clock-self.phase_at>phases[self.phase][1] or clock-self.start>60:
                print("Video timeout",self.phase,round(clock-self.start,1),"s",flush=True)
                self.stop()
                if self.phase=="mpv":
                    stream_file(self.state,d).unlink(missing_ok=True)
                self.key=track(d)
                self.status=phases[self.phase][0]+" · таймаут"
                return
        if not self.sock.exists():
            return
        pos=position(d)
        now=time.monotonic()
        commands=[]
        if self.playing!=d["playing"]:
            commands.append(["set_property","pause",not d["playing"]])
        jumped=self.last is not None and abs(pos-self.last-(now-self.at if self.playing else 0))>1.5
        check=self.status!="Клип" or jumped or now>=self.check_at
        if check:
            commands.append(["get_property","time-pos"])
        if commands:
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(.04)
                    s.connect(str(self.sock))
                    s.sendall(b"".join((json.dumps({"command":c,"request_id":i})+"\n").encode() for i,c in enumerate(commands,1)))
                    if check:
                        with s.makefile("rb") as stream:
                            for _ in range(10):
                                line=stream.readline(16384)
                                if not line:
                                    return
                                reply=json.loads(line)
                                if reply.get("request_id")!=len(commands):
                                    continue
                                actual=reply.get("data")
                                if not isinstance(actual,(int,float)):
                                    return
                                self.check_at=now+3
                                if (jumped or now>=self.seek_at) and abs(actual-pos)>.85:
                                    target=min(pos,max(0,d["duration"]/1000-.1)) if d.get("duration") else pos
                                    cmd={"command":["seek",target,"absolute+exact"]}
                                    s.sendall((json.dumps(cmd)+"\n").encode())
                                    self.seek_at=now+6
                                    print("Video sync",round(actual,1),"->",round(target,1),flush=True)
                                break
                            else:
                                return
            except (OSError,ValueError):
                return
        self.last,self.at,self.playing=pos,now,d["playing"]
        if self.status!="Клип":
            print("Video ready",round(time.monotonic()-self.start,2),"s",flush=True)
        self.status="Клип"


if __name__=="__main__":
    try:
        resolve(Path(sys.argv[1]))
    except ImportError:
        sys.exit(13)
    except Exception as e:
        print("Video unavailable",type(e).__name__,flush=True)
        sys.exit(12)
