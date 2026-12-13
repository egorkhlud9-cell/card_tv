"""Exercise the actual Wayland client on a socketpair with a two-output test peer."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

import film

HERE = Path(__file__).resolve().parents[1]
SCREEN = Path(os.environ.get("ZERO_SCREEN",HERE/"screen.so")).resolve()


def words(*items):
    return struct.pack(f"={len(items)}I", *items)


def string(name):
    value=name.encode()+b"\x00"
    return words(len(value))+value+b"\x00"*(-len(value)%4)


class Display:
    """Only implement requests used by screen.c. Send release after the next commit."""
    outputs={6:("SPI-1",320,170),7:("HDMI-A-1",1920,1080)}

    def __init__(self,line):
        self.line=line
        self.pending=b""
        self.ids={1:"wl_display"}
        self.buffers={}
        self.sent=[]
        self.fullscreen=None
        self.attached=self.previous=None
        self.destination=None
        self.windows=0

    def send(self,obj,opcode,payload):
        self.line.sendall(words(obj, ((8+len(payload))<<16)|opcode)+payload)

    def dispatch(self):
        try:
            chunk=self.line.recv(65536)
        except socket.timeout:
            return
        if not chunk:
            raise ConnectionError("Wayland client disconnected")
        self.pending+=chunk
        while len(self.pending)>=8:
            obj,header=struct.unpack_from("=II",self.pending)
            length=header>>16
            if len(self.pending)<length:
                break
            payload=self.pending[8:length]
            self.pending=self.pending[length:]
            self.request(obj,header&65535,payload)

    def request(self,obj,code,payload):
        msg=self.ids[obj],code
        arg=struct.unpack(f"={len(payload)//4}I",payload)
        if msg==("wl_display",1):
            self.ids[arg[0]]="wl_registry"
            globals=[("wl_compositor",4),("wl_shm",1),("xdg_wm_base",1),
                     ("wp_viewporter",1),("wl_output",4),("wl_output",4)]
            for i,(name,version) in enumerate(globals,2):
                self.send(arg[0],0,words(i)+string(name)+words(version))
        elif msg==("wl_display",0):
            self.send(arg[0],0,words(1))
            self.send(1,1,words(arg[0]))
        elif msg==("wl_registry",0):
            name=payload[8:8+arg[1]-1].decode()
            self.ids[arg[-1]]=name
            if name=="wl_output":
                label,w,h=self.outputs[arg[0]]
                self.ids[arg[-1]]=label
                self.send(arg[-1],1,words(1,w,h,60000))
                self.send(arg[-1],4,string(label))
                self.send(arg[-1],2,b"")
        elif msg==("wl_compositor",0):
            self.windows+=1
            self.ids[arg[0]]="wl_surface"
        elif msg==("wl_compositor",1):
            self.ids[arg[0]]="wl_region"
        elif msg==("xdg_wm_base",2):
            self.ids[arg[0]]="xdg_surface"
            self.xdg=arg[0]
        elif msg==("xdg_surface",1):
            self.ids[arg[0]]="xdg_toplevel"
            self.top=arg[0]
        elif msg==("xdg_toplevel",11):
            self.fullscreen=self.ids[arg[0]]
        elif msg==("wp_viewporter",1):
            self.ids[arg[0]]="wp_viewport"
        elif msg==("wp_viewport",2):
            self.destination=arg
        elif msg==("wl_shm",0):
            self.ids[arg[0]]="wl_shm_pool"
        elif msg==("wl_shm_pool",0):
            self.ids[arg[0]]="wl_buffer"
            self.buffers[arg[0]]=arg[2:4]
        elif msg==("wl_buffer",0) and self.previous==obj:
            self.previous=None
        elif msg==("wl_surface",1):
            self.attached=arg[0]
        elif msg==("wl_surface",6):
            if self.attached is None:
                self.send(self.top,0,words(1920,1080,4,2))
                self.send(self.xdg,0,words(13))
                return
            self.sent.append((self.buffers[self.attached],self.destination))
            if self.previous:
                self.send(self.previous,0,b"")
            self.previous=self.attached

    def until(self,condition):
        end=time.monotonic()+6
        while not condition():
            if time.monotonic()>end:
                raise TimeoutError((self.fullscreen,self.destination,self.sent[-3:]))
            self.dispatch()


@unittest.skipUnless(SCREEN.exists() and shutil.which("ffmpeg"),"native build and ffmpeg required")
class SingleSurface(unittest.TestCase):
    def test_cover_video_nature(self):
        try:
            ctypes.CDLL("libmpv.so.2")
        except OSError:
            self.skipTest("libmpv2 required")
        with tempfile.TemporaryDirectory() as tmp:
            self.play(Path(tmp))

    def play(self,root):
        for path in HERE.glob("*.py"):
            shutil.copyfile(path,root/path.name)
        shutil.copyfile(SCREEN,root/"screen.so")
        helper=SCREEN.with_name("zero-film")
        if helper.exists():
            shutil.copy2(helper,root/helper.name)
        for name in ("dusk.png","coast.png"):
            shutil.copyfile(HERE/name,root/name)
        flag=root/".config/zero-music/native-film"
        flag.parent.mkdir(parents=True)
        flag.touch()
        state=root/"now.json"
        data=dict(title="Фильм",artist="Band",scene="video",album="",movie="Поиск клипа",
                  playing=True,phone="Phone",output="HDMI",anchor=0,duration=120000,
                  since=time.monotonic(),tv=True,control=None,buffered=False)
        state.write_text(json.dumps(data))
        pool=film.pool_path(state,data)
        clip=root/".local/share/zero-music/videos/Band - Фильм.mp4"
        clip.parent.mkdir(parents=True)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=320x180:r=25",
                       "-t","10","-c:v","libx264","-preset","ultrafast",clip],check=True,timeout=12)
        server,client=socket.socketpair()
        with server,client:
            server.settimeout(.08)
            peer=Display(server)
            env=dict(os.environ,HOME=str(root),WAYLAND_SOCKET=str(client.fileno()),ZERO_LITE="1")
            with subprocess.Popen([sys.executable,"-B",root/"view.py",state,"tv"],
                                  pass_fds=(client.fileno(),),env=env) as ui:
                client.close()
                try:
                    peer.until(lambda:bool(peer.sent) and pool.is_file())
                    self.assertEqual(peer.fullscreen,"HDMI-A-1")
                    self.assertEqual(peer.sent[0],((800,450),(1920,1080)))
                    cmd=[sys.executable,"-B",root/"cinema.py",state]
                    worker=dict(os.environ,HOME=str(root),WAYLAND_DISPLAY="test-display",ZERO_PANEL="1")
                    with subprocess.Popen(cmd,stdout=subprocess.PIPE,env=worker) as video:
                        try:
                            movie=((640,360),(1920,1080))
                            peer.until(lambda:(root/"display-fps").is_file() or video.poll() is not None)
                            self.assertIsNone(video.poll())
                            self.assertGreater(peer.sent.count(movie),12)
                            self.assertEqual((root/"video-stage").read_text(),"presented")
                            self.assertGreater(float((root/"display-fps").read_text()),0)
                            self.assertEqual((root/"display-ready").read_text(),f"{ui.pid} 1920x1080")
                            temp=state.with_suffix(".tmp")
                            temp.write_text(json.dumps(dict(data,scene="nature",movie="")))
                            temp.replace(state)
                            peer.until(lambda:peer.sent[-1]==peer.sent[0] and not pool.exists())
                            self.assertEqual(peer.windows,1)
                            self.assertEqual(video.wait(timeout=3),0)
                            self.assertIn(b"ZERO_FRAME",video.stdout.read())
                        finally:
                            if video.poll() is None:
                                video.kill()
                finally:
                    ui.terminate()
