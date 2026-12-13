"""Portable mode with a fake jack, a private runtime and silent mpv output."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

import cairo
import cinema
import covers
import film
import playcheck
import pocket
import receiver
import tags
import view

ES="alsa_output.platform-sound.stereo-fallback"


class PersonalMusic(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.state=self.root/"now.json"
        self.mobile=pocket.Pocket(self.root)
        self.addCleanup(self.mobile.close)

    def test_jack_and_hdmi(self):
        ctl=self.root/"sys/event3/device"
        ctl.mkdir(parents=True)
        (ctl/"name").write_text("ES8389-Audio Headphones")
        (self.root/"event3").touch()
        self.mobile.jack=pocket.Jack(self.root/"sys",self.root)
        def detect(fd,op,bits):
            self.assertEqual(op,0x8004451b)
            bits[0]=4
        with patch("pocket.fcntl.ioctl",side_effect=detect) as check:
            self.assertFalse(self.mobile.detect(True,1))
            self.assertFalse(self.mobile.detect(False,1,True))
            check.assert_not_called()
            self.assertTrue(self.mobile.detect(False,2))
            self.assertTrue(self.mobile.detect(False,2.01))
            check.assert_called_once()
            self.assertEqual(self.mobile.jack.method,"ES8389 event3")
        with patch("pocket.fcntl.ioctl"):
            self.assertFalse(self.mobile.detect(False,2.2))

    def test_manual_only_for_unknown_switch(self):
        manual=self.root/"pocket.manual"
        manual.touch()
        with patch.object(self.mobile.jack,"poll",return_value=None):
            self.assertTrue(self.mobile.detect(False,1))
            self.assertFalse(self.mobile.detect(True,2))
            self.assertFalse(self.mobile.detect(False,3))
        manual.touch()
        with patch.object(self.mobile.jack,"poll",return_value=False):
            self.assertFalse(self.mobile.detect(False,4))
        self.assertFalse(manual.exists())

    def test_works_without_bluetooth_or_hdmi(self):
        env={"WAYLAND_DISPLAY":"wayland-0"}
        seen=[]
        def stop(*args):
            seen.append(json.loads(self.state.read_text()))
            raise KeyboardInterrupt
        with patch.multiple(receiver,STATE=self.state,HIDDEN=self.root/"hide",REOPEN=self.root/"show",
                     AUDIO_ONLY=self.root/"audio",MODE=self.root/"mode"), \
                patch.object(receiver,"Display") as screen,patch.object(receiver,"Audio") as audio, \
                patch.object(receiver.bridge,"CONFIG",self.root),patch.object(receiver.signal,"signal"), \
                patch.object(receiver.blue,"system_bus",side_effect=RuntimeError("offline")), \
                patch.object(receiver,"hdmi_connected",return_value=False), \
                patch.object(receiver,"displays",return_value=[(env,{"SPI-1":True})]), \
                patch.object(pocket.Jack,"poll",return_value=True), \
                patch.object(receiver.focus,"Focus"),patch("select.select",side_effect=stop):
            audio.return_value.sink=ES
            audio.return_value.output="Cardputer"
            with self.assertRaises(KeyboardInterrupt):
                receiver.serve()
            audio.return_value.apply.assert_called_once_with(False,"")
            screen.return_value.sync.assert_called_once_with(env,False,False)
        self.assertFalse(seen[0]["tv"])
        self.assertEqual(seen[0]["pocket"]["page"],"sources")
        self.assertEqual(seen[0]["movie"],"")
        self.assertFalse(self.mobile.fifo.exists())

    def test_list_excludes_hidden_symlinks_playlists_and_limits(self):
        for name in ("02 Track.MP3","01 Песня.flac","link.m3u","other.jpg",".no.ogg"):
            (self.root/name).touch()
        (self.root/"bad.wav").symlink_to(self.root/"02 Track.MP3")
        (self.root/"cycle").symlink_to(self.root)
        self.assertEqual([p.name for p in pocket.library([self.root])],["01 Песня.flac","02 Track.MP3"])
        self.assertEqual(len(pocket.library([self.root],1)),1)

    def test_navigation_and_source_interlock(self):
        self.mobile.open()
        self.assertEqual(self.mobile.fifo.stat().st_mode&0o777,0o600)
        pause=Mock()
        phone=dict(pocket.empty(),playing=True)
        first=self.root/"01 Song.mp3"
        second=self.root/"02 Song two.flac"
        def send(key):
            self.assertTrue(view.pocket_key({"pocket":{"page":self.mobile.page}},key,self.state))
        with patch.object(pocket,"library",return_value=[first,second]),patch.object(self.mobile.files,"start") as play:
            send(3)
            send(1)
            self.mobile.update(phone,ES,pause)
            if self.mobile.scan:
                self.mobile.scan[0].join(1)
            send(5)
            data=self.mobile.update(phone,ES,pause)
            self.assertEqual(data["pocket"]["index"],1)
            self.assertEqual(data["pocket"]["rows"],["Song","Song two"])
            send(1)
            self.mobile.update(phone,ES,pause)
            pause.assert_called_once()
            play.assert_not_called()
            self.mobile.update(dict(phone,playing=False),ES,pause)
            play.assert_called_once_with(second,ES)
            send(6)
            self.assertEqual(self.mobile.update(None,ES,pause)["pocket"]["page"],"sources")
            send(10)
            self.assertEqual(self.mobile.update(None,ES,pause)["pocket"]["page"],"bt")
            send(9)
            self.assertEqual(self.mobile.update(None,ES,pause)["pocket"]["page"],"list")
            if self.mobile.scan:
                self.mobile.scan[0].join(1)

    def test_no_local_audio_on_tv_or_usb(self):
        path=self.root/"test.mp3"
        path.touch()
        with patch("pocket.subprocess.Popen") as proc:
            for sink in ("","alsa_output.usb-1","alsa_output.zero_music.vc4hdmi","@DEFAULT_SINK@"):
                self.mobile.files.start(path,sink)
                self.assertIn("ES8389",self.mobile.files.error)
            proc.assert_not_called()

    def test_local_cover_never_needs_network(self):
        audio=self.root/"Песня.flac"
        audio.touch()
        art=self.root/"cover.jpg"
        art.touch()
        self.assertEqual(covers.source({"local_file":str(audio)})[0],art)
        art.unlink()
        self.assertEqual(covers.source({"local_file":str(audio)})[0],audio)
        audio.unlink()
        self.assertEqual(covers.source({"local_file":str(audio) }),(None,None))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("mpv"),"mpv and ffmpeg required")
    def test_real_audio_metadata_pause_resume_and_unplug(self):
        audio=self.root/"01 Test File.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=44100:cl=stereo",
                        "-i",Path(view.__file__).with_name("pocket-now.png"),"-map","0:a","-map","1:v",
                        "-t","5","-c:a","libmp3lame","-c:v","png","-disposition:v","attached_pic",
                        "-metadata","title=Night Drive","-metadata","artist=Paper Sun",audio],
                        check=True,timeout=12)
        self.state.write_text(json.dumps({"local_file":str(audio)}))
        subprocess.run([sys.executable,"-B",covers.__file__,self.state],check=True,
                       env=dict(os.environ,HOME=str(self.root)),timeout=12)
        self.assertTrue(list((self.root/".cache/zero-music/art").glob("*.png")))
        self.mobile.open()
        f=self.mobile.files
        f.start(audio,"",output="null")
        def wait(predicate):
            end=time.monotonic()+3
            while time.monotonic()<end:
                f.poll()
                if predicate():
                    return
                time.sleep(.02)
            self.fail((f.info,f.error))
        wait(lambda:f.ready and f.info["position"]>50)
        self.assertEqual(f.info["title"],"Night Drive")
        self.assertEqual(f.info["artist"],"Paper Sun")
        f.pause()
        wait(lambda:not f.info["playing"])
        pos=f.info["position"]
        time.sleep(.12)
        f.poll()
        self.assertLessEqual(f.info["position"],pos+60)
        f.pause()
        wait(lambda:f.info["position"]>pos+100)
        proc=f.proc
        self.mobile.close()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(self.mobile.fifo.exists())

    def test_all_lcd_views(self):
        self.mobile.open()
        for key in ("sources","list","now","bt"):
            self.mobile.page=key
            d=self.mobile.update(None,ES,Mock())
            surface=cairo.ImageSurface(cairo.FORMAT_RGB24,320,170)
            scene=view.Scene(d,320,170)
            scene.paint(cairo.Context(surface),d,1)
            self.assertEqual(scene.menu,key in ("sources","list"))

    def test_sd_only_when_driver_identifies_it(self):
        device=self.root/"mmcblk0/device"
        device.mkdir(parents=True)
        for label in ("SD","MMC"):
            (device/"type").write_text(label)
            self.assertEqual(playcheck.medium("/dev/mmcblk0p2",self.root),label+" · /dev/mmcblk0p2")
        self.assertEqual(playcheck.medium("/dev/mapper/root",self.root),"/dev/mapper/root")

    def test_audio_as_the_title(self):
        hit=dict(id="abcdefghijk",title="LSD - Audio (Official Video)",duration=210)
        self.assertEqual(cinema.choose([hit],dict(title="Audio",artist="LSD",duration=210000)),hit["id"])
        self.assertTrue(cinema.audio_upload(dict(hit,title="LSD - Song (Official Audio)")))

    def test_only_read_existing_swap_devices(self):
        (self.root/"meminfo").write_text("MemTotal: 360448 kB\nMemAvailable: 81920 kB")
        (self.root/"swaps").write_text("Filename Type Size Used Priority\n/var/swap.raspyjack file 4194304 0 -2\n/dev/zram0 partition 360448 195840 100\n")
        out=io.StringIO()
        with patch.object(playcheck,"output",side_effect=["/dev/mmcblk0p2","CPUWeight=400\nIOWeight=200"]) as cmd,contextlib.redirect_stdout(out):
            playcheck.resources(self.root,self.root)
        cmd.assert_any_call("findmnt","-no","SOURCE","-T","/var/swap.raspyjack")
        self.assertIn("mmcblk0p2",out.getvalue())
        self.assertIn("4096",out.getvalue())
        self.assertIn("80 из 352",out.getvalue())
        self.assertIn("CPUWeight=400",out.getvalue())

    def test_repost_corrected_for_screen_and_search(self):
        d=tags.correct(dict(artist="repost_834",title="akiaura — If You Care (Official Audio)",album="SoundCloud",duration=176000))
        self.assertEqual([d["artist"],d["title"],d["album"]],["akiaura","If You Care",""])
        hit=dict(id="51AF8S3lVis",title="akiaura, LONOWN, Sace - If You Care (Official Visualizer)",duration=172)
        self.assertEqual(cinema.choose([hit],d),hit["id"])
        self.assertEqual(tags.repair("Song - Band","Band",""),("Song","Band",""))
        self.assertEqual(tags.repair("Band | Song","Band","Album"),("Song","Band","Album"))

    def test_do_not_split_legitimate_titles(self):
        for title,album in [("Только ты - Я","Альбом"),("Track - 2025 Remaster",""),("Song - Live",""),
                            ("Re-entry",""),("Track - Radio Edit",""),("Глава - Часть 2","")]:
            d=dict(title=title,artist="Band",album=album)
            self.assertIs(tags.correct(d),d)

    def test_hit_with_intro_and_unspaced_credits(self):
        d=dict(artist="The Weeknd",title="Don’t You feat. Someone",duration=188000)
        hit=dict(id="abcdefghijk",title="TheWeeknd - Dont You",view_count=5000000,duration=234)
        self.assertEqual(cinema.choose([hit],d),hit["id"])
        self.assertFalse(cinema.choose([dict(hit,title="TheWeeknd - Dont Youth")],d))
        self.assertFalse(cinema.choose([dict(hit,title="TheWeeknd - Dont You (Lyrics)")],d))

    def test_third_result_after_repeated_stills(self):
        d=dict(artist="Band",title="Moon",duration=150000)
        hits=[dict(title="Band - Moon",duration=152,id=str(i).zfill(11),view_count=100-i) for i in range(3)]
        ydl=Mock()
        ydl.extract_info.return_value={"entries":hits}
        with patch("cinema.moving_preview",side_effect=[False,False,True]) as probe:
            self.assertEqual(cinema.lookup(ydl,d,self.root),hits[-1]["id"])
            self.assertEqual(probe.call_count,3)

    def test_rendition_bound_to_current_track_and_quality(self):
        d=dict(artist="Band",title="Test")
        q=self.root/".config/zero-music/quality"
        q.parent.mkdir(parents=True)
        with patch.object(Path,"home",return_value=self.root):
            q.write_text("quality")
            self.assertIn("[height<=480]",cinema.video_format(self.state).split("/")[0])
            cached=cinema.stream_file(self.state,d)
            cached.write_text(json.dumps(["url","","abcdefghijk",None,360]))
            cinema.frame_size(self.state,d)
            self.assertEqual(film.output_path(self.state,d),film.pool_path(self.state,d))
            cached.write_text(json.dumps(["url","","abcdefghijk",None,480]))
            cinema.frame_size(self.state,d)
            self.assertTrue(film.output_path(self.state,d).name.endswith("-480"))
            other=dict(d,title="Next")
            self.assertEqual(film.output_path(self.state,other),film.pool_path(self.state,other))
            q.write_text("fps")
            self.assertNotEqual(cached,cinema.stream_file(self.state,d))
            self.assertIn("[fps<=60]",cinema.video_format(self.state).split("/")[0])
            (self.root/"video-economy").touch()
            self.assertIn("[height<=240]",cinema.video_format(self.state).split("/")[0])
