"""Small, read-only SSH report. No audio APIs, URLs or track metadata."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

APP=Path(__file__).resolve().parent
BASE=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music"
STAGES={"search":"поиск","cached":"готова ссылка","stream":"получение потока",
        "fallback":"другой клип","native":"декодер","alternate":"резервный запуск",
        "mpv":"mpv","standard":"повторный поиск","presented":"кадр передан"}
LABELS={"cover":"обложка","video":"видео","nature":"природа"}


def read(path):
    try:
        return path.read_text().strip()
    except (OSError,ValueError):
        return ""


def memory(base,processes=Path("/proc")):
    labels={os.fsencode(APP/name):label for name,label in (
        ("view.py","экран"),("zero-film","видео"),("receiver.py","приёмник"),
        ("zero-pcm","PCM"),("cinema.py","поиск"),("covers.py","арт"),("weather.py","погода"))}
    labels[b"--input-ipc-server="+os.fsencode(base/"movie.sock")]="видео"
    values={}
    for folder in processes.glob("[0-9]*"):
        try:
            if folder.stat().st_uid!=os.getuid() or int(folder.name)==os.getpid():
                continue
            args=(folder/"cmdline").read_bytes().split(b"\0")
            kind=next((labels[a] for a in args if a in labels),None)
            if not kind or (kind=="приёмник" and b"serve" not in args):
                continue
            with (folder/"smaps_rollup").open() as rollup:
                for line in rollup:
                    if line.startswith("Pss:"):
                        values[kind]=values.get(kind,0)+int(line.split()[1])
                        break
        except (OSError,ValueError,IndexError):
            continue
    return " · ".join(f"{k} {v/1024:.1f}" for k,v in sorted(values.items()))


def details(base):
    from cinema import last_note,track_token
    state=base/"now.json"
    try:
        d=json.loads(read(state))
        if not isinstance(d,dict):
            raise ValueError
    except ValueError:
        return "жду телефон","",False
    mode=read(base/"scene") or read(Path.home()/".config/zero-music/scene") or "cover"
    stage=read(base/"video-stage")
    actual=d.get("scene")
    marker=read(base/"mpv-active").split()
    if not d.get("playing"):
        label="пауза"
    elif not d.get("tv"):
        label="встроенный экран"
    elif (base/"hidden").exists() or (Path.home()/".config/zero-music/audio-only").exists():
        label="экран скрыт"
    elif mode!="video":
        label=LABELS.get(mode,"обложка")
    elif not d.get("title") or not d.get("artist"):
        label="телефон не передал название или исполнителя"
    elif actual=="cover":
        label=last_note(state,d) or "обложка до смены трека"
    elif stage=="presented" and len(marker)==2 and marker[1]==track_token(d):
        label="отдельный mpv запущен"
    elif stage in STAGES:
        label=STAGES[stage]
    else:
        label="поиск" if d.get("movie") else "ожидание аудиобуфера"
    fps=base/"display-fps"
    steady=False
    try:
        if stage=="presented" and d.get("playing") and 0<=time.time()-fps.stat().st_mtime<5:
            value=float(read(fps))
            if 0<value<=250:
                label+=f" · {value:.1f} кадр/с"
                steady=True
    except (OSError,ValueError):
        pass
    stats=""
    try:
        stamp,queue,rate,empty=map(int,read(base/"level").split()[:4])
        if 0<=time.monotonic()*1000-stamp<1350:
            stats=f"PCM {queue} мс · опустошений {empty}"
    except ValueError:
        pass
    if not stats and d.get("buffered") and d.get("playing"):
        stats="нет свежего PCM"
    return label,stats,steady


def events():
    # Keep only known event types. Even extractor messages can contain signed URLs.
    try:
        out=subprocess.run(["journalctl","--user","-u","zero-music.service","-n","45",
                            "-b","--no-pager","-o","cat"],capture_output=True,timeout=4,text=True)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return []
    found=[]
    messages=(r"Video candidates \d+ eligible \d+",r"Video (?:exit|mpv exit) -?\d+",
              r"Video timeout (?:search|native|alternate|stream|standard|mpv|fallback)",
              r"Video → cover (?:stop|play)",r"Video no moving match",r"Video classic (?:fallback|playing)",
              r"Video fullscreen first frame",r"Video ready [0-9.]+ s",r"PCM empty #\d+, input gap \d+ ms")
    for line in out.stdout.splitlines():
        if line.startswith("ZERO Music 2"):
            found.clear()
        for pattern in messages:
            match=re.match(pattern,line)
            if match:
                found.append(match[0])
                break
    return found[-6:]


def watch(base=BASE):
    print("Наблюдаю до 45 с. Ctrl+C завершит только отчёт.",flush=True)
    start=time.monotonic()
    last=ready=None
    last_line=-10
    try:
        while time.monotonic()-start<45:
            elapsed=time.monotonic()-start
            label,stats,steady=details(base)
            if label!=last or elapsed-last_line>=5:
                print(f"{elapsed:4.1f} с · "+label+(" · "+stats if stats else ""),flush=True)
                last,last_line=label,elapsed
            if steady or label=="отдельный mpv запущен":
                if ready is None:
                    ready=elapsed
                if elapsed-ready>=4:
                    break
            else:
                ready=None
            time.sleep(.65)
    except KeyboardInterrupt:
        pass
    summary=memory(base)
    if summary:
        print("PSS, МиБ · "+summary)
    lines=events()
    if lines:
        print("Последние события службы")
        print("\n".join(lines))
    return 0
