"""Optional PC-side YouTube resolver. One SSH connection, no listening service."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import cinema


def store_link(state,d,message):
    url,agent=message.get("url",""),message.get("agent","")
    if not isinstance(url,str) or not isinstance(agent,str) or len(url)>32768 or len(agent)>500:
        return False
    if not cinema.valid(url) or agent and not agent.isprintable():
        return False
    current=json.loads(state.read_text())
    if cinema.track(current)!=cinema.track(d) or current.get("scene")!="video":
        return False
    file=cinema.stream_file(state,d)
    tmp=file.with_suffix(".tmp")
    vid=message.get("vid","")
    if vid and (not re.fullmatch("[a-zA-Z0-9_-]{11}",vid) or (cinema.SKIP/vid).exists()):
        return False
    height=message.get("height")
    if not isinstance(height,int) or not 1<=height<=2160:
        height=None
    tmp.write_text(json.dumps([url,agent,vid,None,height] if vid else [url,agent]))
    tmp.replace(file)
    for old in sorted(file.parent.glob("stream3-*"),key=lambda x:x.stat().st_mtime,reverse=True)[8:]:
        old.unlink(missing_ok=True)
    return True


def device():
    import fcntl
    import select
    os.umask(0o077)
    base=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music"
    state=base/"now.json"
    flag=base/"pc-video"
    lock=(base/"pc-video.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    last=None
    seq=0
    data=None
    try:
        flag.touch()
        subprocess.run([str(Path.home()/".local/bin/zero-music"),"video"],stdout=sys.stderr,check=True)
        while True:
            flag.touch()
            try:
                d=json.loads(state.read_text())
            except (OSError,ValueError):
                d={}
            if d.get("playing") and d.get("scene")=="video" and d.get("title") and d.get("artist"):
                key=cinema.track(d)
                if key!=last and not cinema.local_clip(d) and not cinema.hot(state,d):
                    seq+=1
                    data=d
                    ignored=[p.name for p in cinema.SKIP.glob("*") if re.fullmatch("[a-zA-Z0-9_-]{11}",p.name)]
                    print(json.dumps(dict(seq=seq,preset=cinema.profile(state),title=d["title"],artist=d["artist"],duration=d["duration"],ignored=ignored,preferred=cinema.preferred(d) or "")),flush=True)
                    last=key
            elif d.get("scene")!="video":
                last=None
            if select.select([sys.stdin],[],[],.35)[0]:
                line=sys.stdin.readline(40000)
                if not line:
                    break
                msg=json.loads(line)
                if data and seq==msg.get("seq") and store_link(state,data,msg):
                    print("PC → HDMI",file=sys.stderr,flush=True)
    finally:
        flag.unlink(missing_ok=True)
        lock.close()


def desktop(host):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@:-]*",host):
        raise SystemExit("Expected user@host")
    os.environ["ZERO_MUSIC_DESKTOP"]="1"
    os.environ["PATH"]=str(Path(sys.executable).parent)+os.pathsep+os.environ.get("PATH","")
    root=Path.home()/".cache/zero-music-pc"
    root.mkdir(exist_ok=True,parents=True,mode=0o700)
    print("SSH →",host,"· Ctrl+C to exit",flush=True)
    p=subprocess.Popen(["ssh","-T",host,"/usr/bin/python3 -u -B ~/.local/share/zero-music/video-link.py --device"],
                       stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
    try:
        for line in p.stdout:
            d=json.loads(line)
            print(d["artist"],"—",d["title"],flush=True)
            try:
                url,agent=cinema.fetch(root/"pc",d,lambda stage:print(stage,flush=True))
            except (Exception,SystemExit) as exc:
                print("Search failed",type(exc).__name__,flush=True)
                continue
            record=json.loads(cinema.stream_file(root/"pc",d).read_text())
            p.stdin.write(json.dumps(dict(seq=d["seq"],height=record[4] if len(record)>4 else None,url=url,agent=agent,vid=record[2] if len(record)>2 else ""))+"\n")
            p.stdin.flush()
    finally:
        p.terminate()
        p.wait()


if __name__=="__main__":
    if len(sys.argv)!=2:
        sys.exit("python video-link.py user@host")
    try:
        if sys.argv[1]=="--device":
            device()
        else:
            desktop(sys.argv[1])
    except KeyboardInterrupt:
        pass
