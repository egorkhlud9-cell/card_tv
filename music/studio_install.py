#!/usr/bin/python3
"""Transactional upgrade of an installed ZERO Music 2, without changing its audio engine."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

SRC=Path(__file__).resolve().parent
HOME=Path.home()
APP=HOME/".local/share/zero-music"
CFG=HOME/".config/zero-music"
BIN=HOME/".local/bin"
STATE=HOME/".local/state/zero-music-studio"
RUN=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"zero-music"
SERVICE="zero-music.service"
APPFILES=tuple(("blue bridge cinema covers film focus playcheck pocket tags receiver route "
                "video-link view weather upgrade studio studio_panel studio_install studio_frontend studio_fb studio_window").split())
APPFILES=tuple(n+".py" for n in APPFILES)+("screen.so","zero-pcm","zero-film","coast.png","dusk.png","engine.sh")
SYSTEM=Path("/usr/share/APPLaunch/applications")
WRAPPER="#!/bin/sh\n# ZERO Music Studio managed launcher\nexport ZERO_STUDIO_APPLAUNCH=1\nexec \"$HOME/.local/bin/zero-music-studio\" \"$@\"\n"


def cmd(*args,timeout=60,**kwargs):
    return subprocess.run([str(x) for x in args],check=True,timeout=timeout,**kwargs)


def service(action):
    cmd("systemctl","--user",action,SERVICE,timeout=35)


def active():
    return subprocess.run(["systemctl","--user","is-active","--quiet",SERVICE],timeout=5).returncode==0


def desktop(executable):
    return ("[Desktop Entry]\nType=Application\nName=ZERO Music Studio\n"
            "Comment=Music player and HDMI control deck\nExec="+executable+
            "\nIcon=zero-music-studio\nTerminal=false\nCategories=AudioVideo;Audio;Player;\n"
            "X-Zero-Music-Studio=true\n")


def targets(system):
    files={n:(APP/n,False,0o755 if n in ("receiver.py","engine.sh","zero-pcm","zero-film") else 0o644)
           for n in APPFILES}
    files.update({
        "enabled":(CFG/"studio-enabled",False,0o600),
        "launcher":(BIN/"zero-music-studio",False,0o755),
        "desktop":(HOME/".local/share/applications/zero-music-studio.desktop",False,0o644),
        "icon":(HOME/".local/share/icons/hicolor/scalable/apps/zero-music-studio.svg",False,0o644)})
    if system:
        files.update({
            "system-launcher":(Path("/usr/local/bin/zero-music-studio"),True,0o755),
            "system-desktop":(SYSTEM/"zero-music-studio.desktop",True,0o644),
            "system-icon":(Path("/usr/share/icons/hicolor/scalable/apps/zero-music-studio.svg"),True,0o644)})
    return files


def owned(name,path):
    if not path.exists():
        return True
    if name in APPFILES or name=="enabled":
        return True
    try:
        data=path.read_text()
        if name.endswith("desktop"):
            return "X-Zero-Music-Studio=true" in data
        if name.endswith("launcher"):
            return "ZERO Music Studio" in data
        if name.endswith("icon"):
            return '<title>ZERO Music Studio</title>' in data
    except (OSError,UnicodeError):
        return False
    return False


def replace(src,target,system,mode):
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise RuntimeError(f"Refusing non-regular file: {target}")
    if system:
        if src.is_file():
            cmd("sudo","install","-D","-m",oct(mode)[2:],src,target)
        elif target.exists():
            cmd("sudo","rm","--",target)
        return
    if not src.is_file():
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
        temp=Path(f.name)
    try:
        shutil.copyfile(src,temp)
        temp.chmod(mode)
        os.replace(temp,target)
    finally:
        temp.unlink(missing_ok=True)


def snapshot(system):
    folder=Path(tempfile.mkdtemp(dir=STATE,prefix="backup-"))
    for name,(path,_,_) in targets(system).items():
        if path.is_symlink() or (path.exists() and not path.is_file()) or not owned(name,path):
            raise RuntimeError(f"Existing unmanaged file: {path}")
        if path.is_file():
            shutil.copy2(path,folder/name)
    (folder/"manifest.json").write_text(json.dumps({"system":system,"active":active()}))
    return folder


def restore(folder):
    meta=json.loads((folder/"manifest.json").read_text())
    if meta["system"]:
        cmd("sudo","-v")
    service("stop")
    for name,(path,system,mode) in targets(meta["system"]).items():
        if not owned(name,path):
            raise RuntimeError(f"Unmanaged file changed: {path}")
        src=folder/name
        replace(src,path,system,src.stat().st_mode & 0o777 if src.is_file() else mode)
    if meta["active"]:
        service("start")


def prepare(stage,system):
    cmd("bash",SRC/"build.sh",stage,timeout=600)
    for name in APPFILES:
        if name not in ("screen.so","zero-pcm","zero-film"):
            shutil.copyfile(SRC/name,stage/name)
    for name in ("receiver.py","engine.sh","zero-pcm","zero-film"):
        (stage/name).chmod(0o755)
    cmd(stage/"zero-film","--check",timeout=10)
    cmd("/usr/bin/python3","-B","-c",
        "import receiver,studio,studio_panel,studio_window; import ctypes; ctypes.CDLL('./screen.so')",
        cwd=stage,timeout=30)
    for pattern in ("test_studio.py","test_studio_launch.py"):
        cmd("/usr/bin/python3","-B","-m","unittest","discover","-s",SRC/"tests","-p",pattern,
            env=dict(os.environ,PYTHONPATH=str(stage)),timeout=70)
    (stage/"enabled").touch()
    shutil.copyfile(SRC/"studio-launch.sh",stage/"launcher")
    # Quote the absolute executable as required by the desktop entry specification.
    exe='"'+str(BIN/"zero-music-studio").replace("\\","\\\\").replace('"','\\"')+'"'
    (stage/"desktop").write_text(desktop(exe))
    shutil.copyfile(SRC/"studio-icon.svg",stage/"icon")
    if system:
        (stage/"system-launcher").write_text(WRAPPER)
        (stage/"system-desktop").write_text(desktop("/usr/local/bin/zero-music-studio"))
        shutil.copyfile(stage/"icon",stage/"system-icon")


def verify():
    until=time.monotonic()+12
    while time.monotonic()<until:
        if not active():
            raise RuntimeError("Receiver service stopped; see journalctl --user -u zero-music")
        if (RUN/"studio.sock").is_socket():
            time.sleep(.8)
            if active():
                return
        time.sleep(.3)
    raise RuntimeError("Studio IPC did not start")


def install():
    if not (APP/"receiver.py").is_file() or not (BIN/"zero-music").is_file():
        raise RuntimeError("Install ZERO Music 2 first: bash music/install.sh --no-pair")
    system=SYSTEM.is_dir()
    if system:
        cmd("sudo","-v")
    # Resolve package dependencies before interrupting playback. The build
    # and real MPV smoke test then run without our receiver competing for RAM.
    import upgrade
    upgrade.dependencies()
    with tempfile.TemporaryDirectory(dir=STATE,prefix="stage-") as work:
        stage=Path(work)
        backup=snapshot(system)
        was_active=json.loads((backup/"manifest.json").read_text())["active"]
        changed=False
        try:
            print("Stopping ZERO Music for isolated build and playback tests",flush=True)
            service("stop")
            prepare(stage,system)
            changed=True
            for name,(path,root,mode) in targets(system).items():
                replace(stage/name,path,root,mode)
            service("start")
            verify()
            tmp=STATE/"latest.tmp"
            tmp.write_text(backup.name)
            tmp.replace(STATE/"latest")
        except BaseException:
            if changed:
                restore(backup)
            elif was_active:
                service("start")
            raise
    print("ZERO Music Studio installed. Open it from the applications menu.")
    print("Rollback backup:",backup)


def rollback():
    name=(STATE/"latest").read_text().strip()
    if not name.startswith("backup-") or "/" in name:
        raise RuntimeError("Invalid backup")
    folder=STATE/name
    if folder.is_symlink() or not (folder/"manifest.json").is_file():
        raise RuntimeError("Missing complete backup")
    restore(folder)
    (STATE/"latest").unlink()
    print("Previous ZERO Music restored")


def main():
    if os.getuid()==0:
        raise RuntimeError("Run as the desktop user, without sudo")
    if sys.argv[1:] not in ([],["--rollback"]):
        raise RuntimeError("Usage: studio-install.sh [--rollback]")
    os.umask(0o077)
    os.environ.setdefault("XDG_RUNTIME_DIR",str(RUN.parent))
    os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS","unix:path="+str(RUN.parent/"bus"))
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (STATE/"install.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1:]:
            rollback()
        else:
            install()


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyboardInterrupt) as exc:
        sys.exit("ZERO Music Studio: "+str(exc))
