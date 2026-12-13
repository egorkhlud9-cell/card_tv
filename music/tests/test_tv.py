import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image
import covers
import focus


class TVTests(unittest.TestCase):
    def test_allowed_processes(self):
        for exe in ("labwc","pipewire","wireplumber","ssh","bluealsa","pcmanfm","python3","zeroclaw"):
            self.assertIsNone(focus.eligible("/usr/bin/"+exe,[]))
        self.assertEqual(focus.eligible("/usr/bin/wf-panel-pi",[]),"panel")
        self.assertEqual(focus.eligible("/usr/bin/python3.13",["zero-tv-remote.service"]),"zero-tv-remote")

    def test_restore_only_owned_stop(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(focus,"STATE",Path(folder)/"held"), \
             patch.object(focus,"eligible",return_value="test"), \
             subprocess.Popen([sys.executable,"-c","import time; time.sleep(10)"]) as child:
            proc=Path("/proc")/str(child.pid)
            def wait(stopped):
                for _ in range(100):
                    if (focus.inspect(proc)[2]=="T")==stopped:
                        return
                    time.sleep(.005)
                self.fail("unexpected process state")
            try:
                focus.change(proc)
                wait(True)
                token=focus.STATE.read_text().strip()
                focus.change(proc,token+"-other")
                wait(True)
                focus.restore()
                wait(False)
                os.kill(child.pid,signal.SIGSTOP)
                wait(True)
                focus.change(proc)
                self.assertFalse(focus.STATE.exists())
            finally:
                child.kill()

    def test_track_changes_and_cached_art(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(covers,"CACHE",Path(folder)), \
             patch.object(covers,"ONLINE",Path(folder)/"on"),patch.object(covers.subprocess,"Popen") as run:
            covers.ONLINE.touch()
            loader=covers.Loader("state")
            song={"title":"First","artist":"ABC"}
            self.assertIsNone(loader.poll(song,1))
            run.assert_called_once()
            run.return_value.poll.return_value=None
            second=dict(song,title="Second")
            path=covers.source(second)[1]
            path.touch()
            self.assertEqual(loader.poll(second,1.01),str(path))
            run.return_value.terminate.assert_called_once()

    def test_titles(self):
        self.assertEqual(covers.normalized("Artist - Topic"),"artist")
        self.assertEqual(covers.normalized("Песня (Official Video)"),"песня")
        self.assertNotEqual(covers.normalized("Песня (Remix)"),"песня")

    def test_4k_jpeg(self):
        import json
        with tempfile.TemporaryDirectory() as folder,patch.object(covers,"LOCAL",Path(folder)), \
             patch.object(covers,"CACHE",Path(folder)/"out"), patch("signal.alarm"),patch("os.nice"):
            Image.new("RGB",(3840,2160),"blue").save(Path(folder)/"A - B.jpg")
            d={"artist":"A","album":"B"}
            state=Path(folder)/"state"
            state.write_text(json.dumps(d))
            covers.build(state)
            with Image.open(covers.source(d)[1]) as img:
                self.assertEqual(img.size,(400,400))
