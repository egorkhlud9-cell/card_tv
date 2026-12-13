"""Run real libmpv against a generated H.264 file and the production frame queue."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cinema
import film

HERE = Path(__file__).resolve().parent
SCREEN = Path(os.environ.get("ZERO_SCREEN",HERE.parent/"screen.so")).resolve()
D = dict(title="Current", artist="Singer", scene="video", movie="Запуск видео",
         playing=True, anchor=0, since=0, duration=4000)


class NativeFrames(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.state=self.root/"now.json"
        flag=self.root/"native-film"
        flag.touch()
        enabled=patch.object(film,"LIVE",flag)
        enabled.start()
        self.addCleanup(enabled.stop)

    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        reader=Path(tmp.name)/"reader.so"
        subprocess.run(["cc","-Wall","-Wextra","-Werror","-fPIC","-shared",str(HERE/"frame_reader.c"),"-o",str(reader)],check=True)
        cls.lib=ctypes.CDLL(str(reader))

    def test_queue_lifetime(self):
        with tempfile.TemporaryFile() as output:
            self.assertEqual(self.lib.lifecycle(output.fileno()),0)

    def test_pool_per_track(self):
        panel=film.Panel(self.lib,self.state)
        panel.sync(D)
        first=panel.path
        self.assertEqual(first.stat().st_mode & 0o777,0o600)
        self.assertFalse(panel.pump(0))
        panel.sync(dict(D,title="Next"))
        self.assertFalse(first.exists())
        self.assertNotEqual(first,panel.path)
        panel.sync(dict(D,scene="nature"))
        self.assertIsNone(panel.path)

    def test_ready_waits_for_presented_frame(self):
        from unittest.mock import Mock
        movie=cinema.Movie(self.state)
        movie.proc=Mock()
        movie.proc.poll.return_value=None
        movie.key=cinema.track(D)
        movie.phase="native"
        movie.status="Запуск видео"
        movie.shared=True
        movie.start=movie.phase_at=time.monotonic()
        movie.stage.write_text("native")
        movie.sync(D,{})
        self.assertNotEqual(movie.status,"Клип")
        movie.stage.write_text("presented")
        movie.sync(D,{})
        self.assertEqual(movie.status,"Клип")

    @unittest.skipUnless(SCREEN.exists() and shutil.which("ffmpeg"),"native build and ffmpeg required")
    def test_real_decode_and_ack(self):
        try:
            ctypes.CDLL("libmpv.so.2")
        except OSError:
            self.skipTest("libmpv2 required")
        clip=self.root/"fixture.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                        "testsrc2=s=320x180:r=30,drawbox=x=0:y=0:w=iw:h=ih:c=red:t=12",
                        "-t","2","-c:v","libx264","-preset","ultrafast",str(clip)],check=True,timeout=12)
        shutil.copyfile(film.__file__,self.root/"film.py")
        shutil.copyfile(SCREEN,self.root/"screen.so")
        panel=film.Panel(self.lib,self.state)
        panel.sync(D)
        self.addCleanup(panel.sync,{})
        with patch("cinema.native_film",return_value=True):
            cmd=cinema.player_args(self.state,dict(D,since=time.monotonic()),str(clip),"")
        cmd[2]=str(self.root/"film.py")
        # No IPC socket is needed for the offscreen decoder test.
        cmd=[arg for arg in cmd if not arg.startswith("--input-ipc")]
        start=time.monotonic()
        with ThreadPoolExecutor(max_workers=1) as pool:
            result=pool.submit(cinema.run_mpv,cmd,self.state)
            while not result.done() and time.monotonic()-start<7:
                panel.pump(time.monotonic())
                time.sleep(.005)
            proc=result.result(timeout=8)
        self.assertEqual(proc.returncode,0,proc.stdout)
        self.assertEqual(proc.args[-1],"-")
        self.assertIn(b"ZERO_FRAME 640 360",proc.stdout)
        self.assertGreater(self.lib.zm_changes(),15)
        # A small centered 320x180 clip in a 640x360 buffer would leave this black.
        self.assertGreater(self.lib.zm_edge(),15)
        self.assertTrue(panel.live)
