import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import cinema
import receiver

SONG=dict(title="Lost",artist="Band",playing=True,duration=210000,anchor=0,since=0)
PCM=dict(queue=220,empty=0)


class Autoplay(unittest.TestCase):
    def test_missing_clip_does_not_disable_next_track(self):
        guard=receiver.VideoGuard()
        guard.fallback(SONG)
        self.assertEqual(guard.check(SONG,140,PCM,False),"hold")
        next_song=dict(SONG,title="Second")
        self.assertEqual(guard.check(next_song,142,PCM,False),"wait")
        self.assertEqual(guard.check(next_song,144,PCM,False),"play")

    def test_one_audio_recovery_per_track(self):
        guard=receiver.VideoGuard()
        guard.fallback(SONG,audio=True)
        for t in (10,12,16):
            self.assertEqual(guard.check(SONG,t,PCM,False),"wait")
        self.assertEqual(guard.check(SONG,17,PCM,False),"play")
        guard.fallback(SONG,audio=True)
        self.assertEqual(guard.check(SONG,60,PCM,False),"hold")

    def test_reboot_and_manual_cover(self):
        with tempfile.TemporaryDirectory() as root,patch.object(receiver,"SCENE",Path(root)/"mode"),patch.object(receiver,"DEFAULT_SCENE",Path(root)/"saved"),patch.object(receiver.bridge,"CONFIG",Path(root)):
            for mode in ("video","nature","cover"):
                receiver.select_scene(mode)
                receiver.SCENE.unlink()
                self.assertEqual(receiver.selected_scene(),mode)

    def test_light_wayland(self):
        with patch.dict("os.environ",{"WAYLAND_DISPLAY":"wayland-1"}):
            argv=cinema.player_args(Path("now"),SONG,"movie.mp4","")
            self.assertIn("--vo=wlshm",argv)
            self.assertIn("--profile=sw-fast",argv)
            self.assertIn("--no-audio",argv)

    def test_sustained_drops_and_seek(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/"now"
            stats=cinema.PlaybackStats(state)
            def tick(t,pts,loss):
                stats.sample(dict(zip(stats.fields,["gpu","no",360,30,loss,0,pts])),t)
            tick(0,0,0)
            tick(3,3,18)
            tick(6,70,21)
            tick(9,73,42)
            self.assertTrue(cinema.video_format(state).startswith("bv*[height<=360]"))
            tick(12,76,63)
            self.assertIn("~23.0/30.0 FPS",stats.path.read_text())
            self.assertTrue(cinema.video_format(state).startswith("bv*[height<=240]"))

    def test_second_query_after_stills(self):
        song=dict(SONG,artist="Band, C и D")
        ydl=Mock()
        entries=[dict(id=str(n).zfill(11),title="Band - Lost",duration=210) for n in range(4)]
        video=dict(id="a1b2c3d4e5f",title="Band - Lost (Official Visualizer)",duration=210)
        ydl.extract_info.side_effect=[dict(entries=entries),dict(entries=[video])]
        with tempfile.TemporaryDirectory() as root,patch("cinema.moving_preview",side_effect=[False,False,True]):
            self.assertEqual(cinema.lookup(ydl,song,Path(root)),video["id"])
            self.assertIn("band lost official video",ydl.extract_info.call_args_list[0].args[0])

    def test_promote_playable_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/"now"
            cache=cinema.match_file(SONG,state.parent/"ranked-ids")
            cache.parent.mkdir()
            cache.write_text("abcdefghijk 12345678901")
            cinema.stream_file(state,SONG).write_text(json.dumps(["url","","12345678901"]))
            cinema.remember_match(state,SONG,True)
            self.assertEqual(cache.read_text(),"12345678901 abcdefghijk")
            cinema.remember_match(state,SONG,False)
            self.assertFalse(cache.exists())

    def test_slow_player_releases_before_outer_timeout(self):
        import sys
        with tempfile.TemporaryDirectory() as root:
            state=Path(root)/"now.json"
            state.write_text('{"movie":"Запуск видео"}')
            result=cinema.run_mpv([sys.executable,"-c","import time; time.sleep(20)"],state)
            self.assertEqual(result.returncode,124)
            self.assertEqual(cinema.failure_reason(result.stdout.decode()),"first frame timeout")

    def test_native_video_preserves_sync_and_mute(self):
        with patch("cinema.native_film",return_value=True),patch.dict("os.environ",{"WAYLAND_DISPLAY":"wayland-1"}):
            argv=cinema.player_args(Path("session/now.json"),SONG,"movie.mp4","")
            self.assertTrue(argv[2].endswith("/film.py"))
            self.assertIn("--input-ipc-server=session/movie.sock",argv)
            self.assertIn("--no-audio",argv)
            self.assertEqual(argv[-1],"movie.mp4")
