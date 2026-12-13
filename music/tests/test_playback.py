"""Regression cases for clip selection, private diagnostics and classic playback."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

import cairo
import cinema
import film
import playcheck
import view

SCREEN=Path(os.environ.get("ZERO_SCREEN","screen.so")).resolve()
BIN=SCREEN.with_name("zero-film")
URL="https://r1.googlevideo.com/test"
DATA=dict(title="Rain",artist="Band",scene="video",phone="Secret device",duration=180000,
          movie="Запуск видео",tv=True,position=10,anchor=0,playing=True)


class Playback(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.state=self.root/"now.json"
        self.data=dict(DATA,since=time.monotonic())
        self.state.write_text(json.dumps(self.data))
        (self.root/"scene").write_text("video")

    def test_owner_when_thumbnails_unavailable(self):
        service=Mock()
        hit=dict(title="Band - Rain",channel="BandVEVO",duration=181,id="0123456789A")
        service.extract_info.return_value={"entries":[hit]}
        with patch.object(cinema,"moving_preview",return_value=None):
            self.assertEqual(cinema.candidates(service,DATA,self.root/"ids"),[hit["id"]])
        with patch.object(cinema,"moving_preview",return_value=False):
            self.assertEqual(cinema.candidates(service,DATA,self.root/"other"),[])

    def test_render_failure_retries_same_movie_and_preserves_sound(self):
        codes=[subprocess.CompletedProcess([],2,b"Video renderer fullscreen surface unavailable"),
               subprocess.CompletedProcess([],0,b"ok")]
        with patch.object(cinema,"native_film",return_value=True),patch.object(cinema,"classic_mode",return_value=False), \
             patch.dict(os.environ,WAYLAND_DISPLAY="wayland-1",ZERO_PANEL="1"), \
             patch.object(cinema,"run_mpv",side_effect=codes) as run:
            self.assertEqual(cinema.play(self.state,[list(cinema.track(DATA)),URL,"",None]),0)
        first,second=[x.args[0] for x in run.call_args_list]
        self.assertIn("film.py",first[2])
        self.assertEqual(second[0],"mpv")
        self.assertEqual(first[-1],second[-1])
        for arg in ("--no-audio","--fs","--fs-screen-name=HDMI-A-1","--video-unscaled=no"):
            self.assertIn(arg,second)
        self.assertFalse(any(arg.startswith("--zm-") for arg in second))

    def test_clip_result_is_scoped_to_song(self):
        cinema.note(self.state,"Нет совпадения")
        self.assertFalse("Band" in (self.root/"clip-result").read_text())
        self.assertEqual(cinema.last_note(self.state,DATA),"Нет совпадения")
        self.assertFalse(cinema.last_note(self.state,dict(DATA,title="Other")))
        self.assertEqual(cinema.track_token(DATA),film.pool_path(self.state,DATA).name[7:])

    def test_report_and_events_omit_urls_and_metadata(self):
        (self.root/"video-stage").write_text("presented")
        (self.root/"display-fps").write_text("29.7")
        (self.root/"level").write_text(f"{int(time.monotonic()*1000)} 221 44100 4 0 0 "+"7f"*48)
        label,stats,ready=playcheck.details(self.root)
        self.assertTrue(ready)
        self.assertIn("29.7",label)
        self.assertNotIn("Secret",label)
        self.assertIn("221",stats)
        self.assertEqual(view.peaks(self.root/"level",time.monotonic()),b"\x7f"*48)
        self.assertIsNone(view.peaks(self.root/"level",time.monotonic()+3))
        with patch.object(playcheck.subprocess,"run",return_value=Mock(stdout="Video mpv exit 2 "+URL+"\nVideo stream failed SECRET")):
            self.assertEqual(playcheck.events(),["Video mpv exit 2"])

    def test_discard_stale_marker(self):
        (self.root/"mpv-active").write_text("12345 abc")
        with patch("film.os.execv") as launch:
            film.handoff(self.state,DATA,None)
            launch.assert_not_called()

    def test_compacted_background_matches_full_frame(self):
        for mode in ("video","cover","nature"):
            d=dict(self.data,scene=mode,since=0)
            for w,h in ((800,450),(1280,720)):
                scene=view.Scene(d,w,h)
                before=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
                after=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
                scene.paint(cairo.Context(before),d,1)
                scene.paint(cairo.Context(after),d,12)
                scene.compact()
                self.assertIsNone(scene.bg)
                self.assertLess(sum(img.get_width()*img.get_height() for x,y,img in scene.patches),w*h/3)
                ctx=cairo.Context(before)
                for box in scene.dirty:
                    ctx.rectangle(*box)
                ctx.clip()
                scene.paint(ctx,d,12)
                self.assertEqual(before.get_data(),after.get_data())

    def test_nature_partial_redraw(self):
        d=dict(self.data,scene="nature",since=0)
        for w,h in ((800,450),(1280,720)):
            scene=view.Scene(d,w,h)
            before=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
            after=before.create_similar_image(cairo.FORMAT_RGB24,w,h)
            scene.paint(cairo.Context(before),d,.1)
            c=cairo.Context(before)
            for box in scene.dirty:
                c.rectangle(*box)
            c.clip()
            scene.paint(c,d,19)
            scene.paint(cairo.Context(after),d,19)
            self.assertEqual(before.get_data(),after.get_data())

    @unittest.skipUnless(BIN.is_file(),"build native player")
    def test_release_window_then_restore_on_player_exit(self):
        with subprocess.Popen([sys.executable,"-c","import time; time.sleep(.25)"]) as player:
            start=time.monotonic()
            result=subprocess.run([BIN,"--wait-mpv",str(player.pid),self.root/"marker",
                                      sys.executable,"-c","print('restored')"],capture_output=True,timeout=4)
            self.assertGreater(time.monotonic()-start,.15)
            self.assertEqual(result.stdout.strip(),b"restored")

    @unittest.skipUnless(BIN.is_file(),"build native player")
    def test_native_waiter_preserves_exit_status(self):
        code="""import os,subprocess,sys
p=subprocess.Popen([sys.executable,"-c","print('done');exit(7)"],stdout=subprocess.PIPE)
fd=p.stdout.fileno()
os.set_inheritable(fd,True)
os.execv(sys.argv[1],[sys.argv[1],"--watch-child",str(p.pid),str(fd)])"""
        self.assertEqual(subprocess.run([sys.executable,"-c",code,BIN],timeout=4).returncode,7)

    @unittest.skipUnless(shutil.which("mpv") and shutil.which("ffmpeg"),"mpv and ffmpeg required")
    def test_real_mpv_private_playlist(self):
        clip=self.root/"test clip.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=160x90:r=25",
                        "-t","1","-c:v","libx264","-preset","ultrafast",clip],check=True,timeout=15)
        with patch.object(cinema,"native_film",return_value=True),patch.dict(os.environ,WAYLAND_DISPLAY="test"):
            cmd=cinema.classic_args(cinema.player_args(self.state,self.data,str(clip),""))
        cmd.insert(-2,"--vo=null")
        result=cinema.run_mpv(cmd,self.state)
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertNotIn(str(clip),result.args)
        self.assertIn(b"ZERO_PLAYING",result.stdout)
        self.assertEqual((self.root/"video-stage").read_text(),"presented")
        self.assertFalse((self.root/"mpv-active").exists())
