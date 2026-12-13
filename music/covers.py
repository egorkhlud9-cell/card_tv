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
    return (artist,album), CACHE/(hashlib.sha256(("v3:"+stem.casefold()).encode()).hexdigest()+".png")


def download(artist,album):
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
        with opener.open(req,timeout=4) as resp:
            body=resp.read(limit+1)
        if len(body)>limit:
            raise ValueError("Image too large")
        return body
    def quote(s):
        return s.replace("\\","\\\\").replace('"','\\"')
    def archive():
        q=f'releasegroup:"{quote(album)}" AND artist:"{quote(artist)}"'
        params=urlencode({"query":q,"fmt":"json","limit":"4"})
        doc=json.loads(fetch("https://musicbrainz.org/ws/2/release-group/?"+params,200000))
        for group in doc.get("release-groups",[]):
            gid=group["id"]
            if group["title"].casefold()!=album.casefold() or not re.fullmatch(r"[a-f0-9-]{36}",gid):
                continue
            if not any((c.get("name") or c.get("artist",{}).get("name","")).casefold()==artist.casefold()
                       for c in group.get("artist-credit",[])):
                continue
            return fetch("https://coverartarchive.org/release-group/"+gid+"/front-500",1600000)
        raise ValueError("No matching album")

    try:
        return archive()
    except (OSError,ValueError,KeyError):
        pass
    # Some phones send the track title without an album.
    params=urlencode({"term":artist+" "+album,"entity":"song","limit":8})
    doc=json.loads(fetch("https://itunes.apple.com/search?"+params,160000))
    for hit in doc.get("results",[]):
        if artist.casefold()!=hit.get("artistName","").casefold():
            continue
        if album.casefold() not in [hit.get(k,"").casefold() for k in ("collectionName","trackName")]:
            continue
        url=hit.get("artworkUrl100","")
        u=urlsplit(url)
        if u.scheme=="https" and (u.hostname or "").endswith(".mzstatic.com"):
            return fetch(url.replace("100x100bb","480x480bb"),900000)
    raise ValueError("No matching artwork")


def build(state):
    from PIL import Image,ImageOps
    from io import BytesIO
    import fcntl
    import signal
    signal.alarm(16)
    os.nice(7)
    src,path=source(json.loads(Path(state).read_text()))
    if not path or path.exists():
        return
    CACHE.mkdir(parents=True,exist_ok=True)
    miss=path.with_suffix(".miss")
    try:
        if isinstance(src,tuple):
            with (CACHE/"lookup.lock").open("a+") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                dt=time.time()-os.fstat(lock.fileno()).st_mtime
                if dt<1.1:
                    time.sleep(min(1.1,1.1-dt))
                if not ONLINE.is_file():
                    return
                os.utime(lock.fileno())
                data=download(*src)
        else:
            with src.open("rb") as f:
                data=f.read(4_000_001)
            if len(data)>4_000_000:
                raise ValueError("Oversized cover")
        with Image.open(BytesIO(data),formats=("JPEG","PNG")) as im:
            if im.width*im.height>6_000_000:
                raise ValueError("Oversized cover")
            im.draft("RGB",(512,512))
            art=ImageOps.fit(im.convert("RGB"),(480,480),method=Image.Resampling.BILINEAR)
            tmp=path.with_suffix(f".{os.getpid()}.part")
            art.save(tmp,format="PNG",compress_level=2)
            tmp.replace(path)
        for old in sorted(CACHE.glob("*.png"),key=lambda p:p.stat().st_mtime,reverse=True)[64:]:
            old.unlink(missing_ok=True)
    except Exception as exc:
        miss.touch()
        print("Cover unavailable:",type(exc).__name__,flush=True)


class Loader:
    def __init__(self,state):
        self.state=state
        self.proc=None
        self.key=None
        self.next=0
        self.picture=None

    def poll(self,data,now):
        if now<self.next:
            return self.picture
        self.next=now+1
        if self.proc and self.proc.poll() is not None:
            self.proc=None
        try:
            src,path=source(data)
            if path!=self.key:
                self.key=path
                self.picture=None
                self.start=now+2.5
            if path and path.is_file():
                self.picture=str(path)
            elif path and not self.proc and now>=self.start:
                miss=path.with_suffix(".miss")
                if not miss.exists() or time.time()-miss.stat().st_mtime>21600:
                    self.proc=subprocess.Popen([sys.executable,"-B",__file__,str(self.state)])
                    self.start=now+120
        except OSError:
            self.picture=None
        return self.picture


if __name__=="__main__":
    build(sys.argv[1])
