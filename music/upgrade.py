"""Switch the display live, or activate the complete player with --player."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

SRC = Path(__file__).resolve().parent
HOME = Path.home()
APP = HOME/".local/share/zero-music"
CFG = HOME/".config/zero-music"
BIN = HOME/".local/bin"
RUN = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))/"zero-music"
VIDEO = APP.parent/"zero-music-video/bin/python"
MODULES = "blue bridge cinema covers film focus playcheck pocket tags receiver route video-link view weather studio studio_panel studio_frontend studio_fb studio_window".split()
FLAGS = "lite native-film online-covers gestures weather".split()
FILES = {
    "app": (APP, [name+".py" for name in MODULES]+["screen.so","zero-pcm","zero-film","upgrade.py","coast.png","dusk.png"]),
    "bin": (BIN, ["zero-next-clip"]),
    "config": (CFG, FLAGS+["audio-only","scene"]),
    "runtime": (RUN, ["scene","hidden","show"])
}
LAST = APP/"last-display-backup"
READY = RUN/"display-ready"


UNIT=HOME/".config/systemd/user/zero-music.service.d"
PRIORITY="80-zero-music-player.conf"


def full_install():
    # Keep display-only upgrades independent of active receiver settings.
    FILES["unit"]=(UNIT,[PRIORITY])
    FILES["config"]=(CFG,FLAGS+["audio-only","scene","classic","focus","quality","pocket-off","raw-tags"])
    FILES["runtime"]=(RUN,["scene","hidden","show","output"])


def activate():
    if "unit" in FILES:
        subprocess.run(["systemctl","--user","daemon-reload"],check=True,timeout=15)
        subprocess.run(["systemctl","--user","restart","zero-music.service"],check=True,timeout=35)
        time.sleep(.8)
    active()


def active():
    subprocess.run(["systemctl","--user","is-active","--quiet","zero-music.service"],
                   check=True,timeout=6)


def preflight():
    if os.getuid()==0 or not (APP/"receiver.py").is_file() or not (BIN/"zero-music").is_file():
        raise RuntimeError("Запусти под пользователем с установленным ZERO Music 2 без sudo.")
    active()
    code=(APP/"receiver.py").read_text()
    if "class VideoGuard" not in code or "def selected_scene" not in code:
        raise RuntimeError("Нужна версия с автопоиском. Сначала выполни bash music/install.sh --no-pair.")


def dependencies():
    # Release the library mappings before compiling on a 352 MiB machine.
    if subprocess.run([sys.executable,"-I","-c",
            "import ctypes; ctypes.CDLL('libmpv.so.2').mpv_render_context_render"],
            stderr=subprocess.DEVNULL,timeout=20).returncode:
        subprocess.run(["sudo","apt-get","install","-y","--no-install-recommends",
                        "--no-upgrade","--no-remove","libmpv2"],check=True)
    missing=[name for name in (("mpv","ffmpeg") if "unit" in FILES else ("mpv",)) if not shutil.which(name)]
    if missing:
        subprocess.run(["sudo","apt-get","install","-y","--no-install-recommends",
                        "--no-upgrade","--no-remove",*missing],check=True)
    if not VIDEO.is_file() or subprocess.run([VIDEO,"-B","-c","import yt_dlp"],
            stderr=subprocess.DEVNULL,timeout=30).returncode:
        subprocess.run(["bash",SRC/"video-install.sh"],check=True)


def prepare(stage):
    dependencies()
    for folder in FILES:
        (stage/folder).mkdir()
    print("Собираю экран ZERO Music",flush=True)
    folder=stage/"app"
    subprocess.run(["bash",SRC/"build.sh",folder],check=True)
    for name in FILES["app"][1]:
        if name.endswith((".py",".png")):
            shutil.copyfile(SRC/name,folder/name)
            (folder/name).chmod(0o755 if name=="receiver.py" else 0o644)
    shutil.copyfile(SRC/"next-clip.sh",stage/"bin/zero-next-clip")
    (stage/"bin/zero-next-clip").chmod(0o755)
    subprocess.run([folder/"zero-film","--check"],timeout=10,check=True)
    for flag in FLAGS:
        (stage/"config"/flag).touch()
    for key in ("config","runtime"):
        (stage/key/"scene").write_text("video")
    (stage/"runtime/show").touch()
    if "unit" in FILES:
        (stage/"config/focus").touch()
        (stage/"config/quality").write_text("quality")
        (stage/"runtime/output").write_text("auto")
        (stage/"unit"/PRIORITY).write_text("[Service]\nCPUWeight=400\nIOWeight=200\n")
        if not (HOME/"Music").exists():
            (HOME/"Music").mkdir(mode=0o700,exist_ok=True)
    subprocess.run([sys.executable,"-B","-c",
        "import ctypes,receiver,view,film,weather,covers,cinema,playcheck;"
        "s=ctypes.CDLL('./screen.so'); s.zm_video_signal; s.zm_video_limit; s.zm_decode; s.zm_feed_events; s.zm_video_show; s.zm_video_open;"
        "ctypes.CDLL('libmpv.so.2').mpv_render_context_render;"
        "assert view.picture('coast.png') and view.picture('dusk.png')"],cwd=folder,check=True,timeout=25)
    subprocess.run([VIDEO,"-B","-c","import cinema,film"],cwd=folder,check=True,timeout=20)


def same(stage):
    for group,(directory,names) in FILES.items():
        for name in names:
            if group=="runtime" and name=="show":
                continue
            new,old=stage/group/name,directory/name
            if new.exists()!=old.exists():
                return False
            if new.exists() and (new.read_bytes()!=old.read_bytes() or
                    (new.stat().st_mode^old.stat().st_mode)&0o111):
                return False
    return True


def snapshot():
    root=Path(tempfile.mkdtemp(dir=APP,prefix="previous-display."))
    for group,(directory,names) in FILES.items():
        (root/group).mkdir()
        for name in names:
            src=directory/name
            if src.is_symlink() or (src.exists() and not src.is_file()):
                raise RuntimeError(f"Необычный тип файла {src}")
            if src.is_file():
                shutil.copy2(src,root/group/name)
    (root/"complete").touch()
    return root


def replace(src,target):
    # Never truncate a shared object while it is mapped by a running process.
    if not src.is_file():
        target.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as out:
        tmp=Path(out.name)
    try:
        shutil.copy2(src,tmp)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def views():
    name=os.fsencode(APP/"view.py")
    for item in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if item.stat().st_uid==os.getuid() and name in item.read_bytes().split(b"\0"):
                yield int(item.parent.name)
        except OSError:
            pass


def hide():
    (RUN/"show").unlink(missing_ok=True)
    (RUN/"hidden").touch()
    end=time.monotonic()+6
    while list(views()):
        if time.monotonic()>=end:
            raise RuntimeError("Экран занят, аудиослужба продолжает работать.")
        time.sleep(.15)
    READY.unlink(missing_ok=True)
    (RUN/"display-fps").unlink(missing_ok=True)


def apply(tree):
    for group,(directory,names) in FILES.items():
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        for name in names:
            replace(tree/group/name,directory/name)
    if not (RUN/"hidden").exists() and not (CFG/"audio-only").exists():
        (RUN/"show").touch()


def verify():
    end=time.monotonic()+10
    while time.monotonic()<end:
        try:
            now=json.loads((RUN/"now.json").read_text())
            if not now.get("tv") or not now.get("playing"):
                return
            pid,dims=READY.read_text().split()
            if int(pid) in views():
                print("Полноэкранное окно готово ·",dims,flush=True)
                return
        except (OSError,ValueError):
            if not (RUN/"now.json").exists():
                return
        time.sleep(.25)
    raise RuntimeError("Нет подтверждения от окна Wayland.")


def switch(tree,rollback=False):
    saved=snapshot()
    try:
        hide()
        apply(tree)
        activate()
        if not rollback:
            verify()
            tmp=LAST.with_suffix(".tmp")
            tmp.write_text(saved.name)
            tmp.replace(LAST)
    except BaseException:
        try:
            hide()
        finally:
            apply(saved)
            if "unit" in FILES:
                activate()
        print("Возвращена копия",saved,file=sys.stderr)
        raise
    print("Вернул прежнюю версию." if rollback else "Обновление готово. Копия — "+str(saved))


def main():
    os.umask(0o077)
    os.nice(5)
    if sys.argv[1:] not in ([],["--rollback"],["--retry"],["--player"]):
        raise RuntimeError("Допустимы --player, --rollback или --retry")
    preflight()
    RUN.mkdir(mode=0o700,parents=True,exist_ok=True)
    CFG.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (RUN/"upgrade.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if "--rollback" in sys.argv:
            name=LAST.read_text().strip() if LAST.exists() else ""
            backup=APP/name
            if (not name.startswith("previous-display.") or "/" in name or backup.is_symlink()
                    or not (backup/"complete").is_file()):
                raise RuntimeError("Не нашёл целую копию экрана для возврата.")
            if (backup/"unit").is_dir():
                full_install()
            switch(backup,True)
            LAST.unlink(missing_ok=True)
            return
        if "--player" in sys.argv:
            full_install()
        with tempfile.TemporaryDirectory(dir=APP,prefix=".stage-") as temp:
            tree=Path(temp)
            prepare(tree)
            if "--retry" not in sys.argv and same(tree):
                print("Эта версия уже установлена.")
            else:
                switch(tree)
        subprocess.run([BIN/"zero-music","status"],timeout=20)


if __name__=="__main__":
    def interrupted(*args):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,interrupted)
    try:
        main()
    except (OSError,RuntimeError,subprocess.SubprocessError,KeyboardInterrupt) as exc:
        sys.exit(f"ZERO Music · обновление остановлено. {exc}")
