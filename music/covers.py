"""Opt-in cover lookup. All HTTP and decoding take place outside the audio and UI loops."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import time

ONLINE = Path.home()/".config/zero-music/online-covers"
CACHE = Path.home()/".cache/zero-music/art"
LOCAL = Path.home()/".local/share/zero-music/covers"


def source(data):
    if data.get("local_file"):
        audio=Path(data["local_file"])
        if not audio.is_absolute() or audio.is_symlink() or not audio.is_file():
            return None,None
        for path in (audio.with_suffix(".jpg"),audio.with_suffix(".png"),audio.parent/"cover.jpg",
                     audio.parent/"cover.png",audio.parent/"folder.jpg",audio.parent/"Folder.jpg",audio):
            if path.is_file() and not path.is_symlink():
                tag="file:"+str(path)+":"+str(path.stat().st_mtime_ns)
                return path,CACHE/(hashlib.sha256(os.fsencode(tag)).hexdigest()+".png")
        return None,None
    artist = data.get("artist","").strip()
    album = (data.get("album","") or data.get("title","")).strip()
    if not artist or not album:
        return None, None
    stem = (artist+" - "+album).replace("/", "_")
    if len(stem.encode())<240:
        for ext in (".png",".jpg",".jpeg"):
            path = LOCAL/(stem+ext)
            if path.is_file():
                stamp = str(path.stat().st_mtime_ns)
                return path, CACHE/(hashlib.sha256((stem+stamp).encode()).hexdigest()+".png")
    if not ONLINE.is_file():
        return None, None
    old=CACHE/(hashlib.sha256(("v3:"+stem.casefold()).encode()).hexdigest()+".png")
    if old.is_file():
        return (artist,album),old
    key="v4:"+stem.casefold()+"|"+(data.get("title") or "").casefold()
    previous=CACHE/(hashlib.sha256(key.encode()).hexdigest()+".png")
    if previous.is_file():
        return (artist,album),previous
    return (artist,album), CACHE/(hashlib.sha256(("new:"+key).encode()).hexdigest()+".png")


def cached_picture(data,loader=None):
    """Never start a cover subprocess while the audio-first LCD is playing."""
    if loader and loader.proc:
        if loader.proc.poll() is None:
            loader.proc.terminate()
        else:
            loader.proc=None
    _,path=source(data)
    return str(path) if path and path.is_file() else None


def normalized(value):
    import unicodedata
    value=unicodedata.normalize("NFKC",value.casefold())
    value=re.sub(r"\s*[-–—]?\s*(?:topic|[\[(](?:official|lyrics?|audio|visualizer|feat\.?|ft\.?)[^\])]*[\])])\s*$","",value)
    return " ".join(re.findall(r"\w+",value))


def topic_hint(entries,track):
    """Use only matching music releases already returned by video search."""
    if not ONLINE.is_file():
        return
    try:
        src,path=source(track)
        if not isinstance(src,tuple) or path.exists():
            return
        artists={normalized(name) for name in re.split(
            r"[,;&/]|\s+(?:feat\.?|ft\.?|и|x)\s+",src[0],flags=re.I)}
        title=normalized(track.get("title",""))
        for item in entries:
            if not isinstance(item,dict):
                continue
            channel=item.get("channel") or item.get("uploader") or ""
            vid=item.get("id") or ""
            if not (re.fullmatch("[a-zA-Z0-9_-]{11}",vid) and title
                    and re.search(r"[-–—]\s*Topic$",channel,re.I)
                    and normalized(channel) in artists
                    and normalized(item.get("title") or "")==title):
                continue
            if item.get("duration") and track.get("duration"):
                if abs(item["duration"]-track["duration"]/1000)>5:
                    continue
            CACHE.mkdir(parents=True,exist_ok=True)
            path.with_suffix(".topic").write_text(vid)
            for old in sorted(CACHE.glob("*.topic"),key=lambda p:p.stat().st_mtime,reverse=True)[64:]:
                old.unlink(missing_ok=True)
            return
    except (OSError,ValueError,TypeError):
        return


def download(artist,album,title="",topic=None):
    from urllib.request import build_opener, HTTPRedirectHandler, Request
    from urllib.parse import urlencode, urlsplit
    class Redirect(HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,url):
            u=urlsplit(url)
            host=u.hostname or ""
            if host not in ("archive.org","coverartarchive.org") and not host.endswith(".archive.org"):
                raise ValueError("Unexpected image redirect")
            return super().redirect_request(req,fp,code,msg,headers,u._replace(scheme="https").geturl())
    opener=build_opener(Redirect())
    def fetch(url,limit):
        req=Request(url,headers={"User-Agent":"ZeroMusic/2.0 (https://github.com/egorkhlud9-cell/card_tv)"})
        with opener.open(req,timeout=2.8) as resp:
            body=resp.read(limit+1)
        if len(body)>limit:
            raise ValueError("Image too large")
        return body
    if topic and re.fullmatch("[a-zA-Z0-9_-]{11}",topic):
        return fetch(f"https://i.ytimg.com/vi/{topic}/hqdefault.jpg",350000)
    def quote(s):
        return s.replace("\\","\\\\").replace('"','\\"')
    def archive():
        q=f'releasegroup:"{quote(album)}" AND artist:"{quote(artist)}"'
        params=urlencode({"query":q,"fmt":"json","limit":"4"})
        doc=json.loads(fetch("https://musicbrainz.org/ws/2/release-group/?"+params,200000))
        for group in doc.get("release-groups",[]):
            gid=group["id"]
            if normalized(group["title"])!=normalized(album) or not re.fullmatch(r"[a-f0-9-]{36}",gid):
                continue
            if not any(normalized(c.get("name") or c.get("artist",{}).get("name",""))==normalized(artist)
                       for c in group.get("artist-credit",[])):
                continue
            return fetch("https://coverartarchive.org/release-group/"+gid+"/front-500",1600000)
        raise ValueError("No matching album")

    primary=normalized(re.split(r"\s*[,;&]\s*|\s+(?:feat\.?|ft\.?|и|x)\s+",artist,flags=re.I)[0])
    def extra():
        query=urlencode({"q":primary+" "+normalized(title or album),"limit":8})
        doc=json.loads(fetch("https://api.deezer.com/search?"+query,160000))
        for hit in doc.get("data",[]):
            if not primary or normalized(hit["artist"]["name"])!=primary:
                continue
            if normalized(hit["title"])!=normalized(title or album):
                continue
            url=hit["album"]["cover_big"]
            u=urlsplit(url)
            if u.scheme=="https" and (u.hostname or "").endswith(".dzcdn.net"):
                return fetch(url,900000)
        raise ValueError("No matching track")

    def song():
        track=normalized(title or album)
        who=primary or normalized(artist)
        if not track or not who:
            raise ValueError("Missing metadata")
        params=urlencode({"term":who+" "+track,"entity":"song","limit":10})
        doc=json.loads(fetch("https://itunes.apple.com/search?"+params,200000))
        best=None
        for hit in doc.get("results",[]):
            artist_name=hit.get("artistName","")
            parts=re.split(r"\s*[,&;]\s*|\s+(?:feat\.?|ft\.?|x)\s+",artist_name,flags=re.I)
            if who!=normalized(artist_name) and who not in map(normalized,parts):
                continue
            same_track=track==normalized(hit.get("trackName",""))
            same_album=normalized(album)==normalized(hit.get("collectionName",""))
            if not (same_track or same_album):
                continue
            url=hit.get("artworkUrl100","")
            u=urlsplit(url)
            if u.scheme=="https" and (u.hostname or "").endswith(".mzstatic.com"):
                candidate=(2*same_track+same_album,url)
                if not best or candidate[0]>best[0]:
                    best=candidate
        if not best:
            raise ValueError("No matching song")
        return fetch(best[1].replace("100x100bb","400x400bb"),700000)
    try:
        return song()
    except (OSError,ValueError,KeyError):
        try:
            return extra()
        except (OSError,ValueError,KeyError,TypeError):
            return archive()


def build(state):
    from io import BytesIO
    import fcntl
    import signal
    signal.alarm(16)
    os.nice(7)
    track=json.loads(Path(state).read_text())
    src,path=source(track)
    if not path or path.exists():
        return
    CACHE.mkdir(parents=True,exist_ok=True)
    miss=path.with_suffix(".miss")
    hint=path.with_suffix(".topic")
    topic=None
    try:
        if isinstance(src,tuple):
            with (CACHE/"lookup.lock").open("a+") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                dt=time.time()-os.fstat(lock.fileno()).st_mtime if lock.tell() else 2
                if dt<1.1:
                    time.sleep(min(1.1,1.1-dt))
                if not ONLINE.is_file():
                    return
                lock.seek(0)
                lock.truncate()
                lock.write("1")
                lock.flush()
                if hint.is_file() and miss.is_file():
                    topic=hint.read_text().strip()
                    hint.unlink(missing_ok=True)
                data=download(*src,track.get("title",""),topic)
        elif track.get("local_file")==str(src):
            # Decode only a single embedded cover, never the audio stream.
            fd=subprocess.run(["ffmpeg","-v","error","-nostdin","-protocol_whitelist","file",
                    "-threads","1","-max_pixels","16777216","-i",str(src),"-map","0:v:0",
                    "-frames:v","1","-vf","scale=400:400:force_original_aspect_ratio=decrease",
                    "-threads","1","-c:v","png","-f","image2pipe","pipe:1"],
                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
            if fd.returncode or not fd.stdout:
                miss.touch()
                return
            data=fd.stdout
        else:
            with src.open("rb") as f:
                data=f.read(8_000_001)
            if len(data)>8_000_000:
                raise ValueError("Oversized cover")
        from PIL import Image,ImageOps
        with Image.open(BytesIO(data),formats=("JPEG","PNG")) as im:
            if im.width*im.height>16_777_216:
                raise ValueError("Oversized cover")
            if topic and im.width==480 and im.height==360:
                # hqdefault adds horizontal bars around the 16:9 art track.
                im=im.crop((105,45,375,315))
            im.draft("RGB",(400,400))
            im.thumbnail((800,800),Image.Resampling.BILINEAR,reducing_gap=1.5)
            art=ImageOps.fit(im.convert("RGB"),(400,400),method=Image.Resampling.BILINEAR)
            tmp=path.with_suffix(f".{os.getpid()}.part")
            art.save(tmp,format="PNG",compress_level=2)
            tmp.replace(path)
            hint.unlink(missing_ok=True)
            miss.unlink(missing_ok=True)
        for old in sorted(CACHE.glob("*.png"),key=lambda p:p.stat().st_mtime,reverse=True)[64:]:
            old.unlink(missing_ok=True)
    except Exception as exc:
        miss.touch()
        for old in sorted(CACHE.glob("*.miss"),key=lambda p:p.stat().st_mtime,reverse=True)[96:]:
            old.unlink(missing_ok=True)
        print("Cover unavailable:",type(exc).__name__,str(exc)[:65] if isinstance(exc,ValueError) else "",flush=True)


class Loader:
    def __init__(self,state):
        self.state=state
        self.proc=None
        self.key=None
        self.next=0
        self.track=None
        self.start=0
        self.picture=None

    def poll(self,data,now):
        track=(data.get("artist"),data.get("album"),data.get("title"),data.get("local_file"))
        if self.track==track and now<self.next:
            return self.picture
        self.track=track
        self.next=now+(.15 if self.proc else 1)
        if self.proc and self.proc.poll() is not None:
            self.proc=None
        try:
            src,path=source(data)
            if path!=self.key:
                self.key=path
                self.picture=None
                self.start=now
                if self.proc:
                    self.proc.terminate()
            if path and path.is_file():
                self.picture=str(path)
            elif path and not self.proc:
                miss=path.with_suffix(".miss")
                retry=miss.exists() and path.with_suffix(".topic").is_file()
                if retry or (now>=self.start and (not miss.exists() or time.time()-miss.stat().st_mtime>1200)):
                    self.proc=subprocess.Popen(["nice","-n","8",sys.executable,"-B",__file__,str(self.state)])
                    self.start=now+120
                    self.next=now+.15
        except OSError:
            self.picture=None
        return self.picture


if __name__=="__main__":
    build(sys.argv[1])
