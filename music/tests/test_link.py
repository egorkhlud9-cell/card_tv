import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
import cinema
import time

spec=importlib.util.spec_from_file_location("link",Path(cinema.__file__).with_name("video-link.py"))
link=importlib.util.module_from_spec(spec)
spec.loader.exec_module(link)
D=dict(title="Track",artist="Band",scene="video",duration=180000,anchor=15000,since=0,playing=True)
URL="https://r1.googlevideo.com/video"

class Link(unittest.TestCase):
    def test_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(D))
            for bad in ["file:///tmp/test","https://googlevideo.com.evil.test/x","https://localhost/a"]:
                self.assertFalse(link.store_link(state,D,{"url":bad}))
            self.assertFalse(link.store_link(state,D,{"url":URL,"agent":"bad\nheader"}))
            self.assertTrue(link.store_link(state,D,{"url":URL,"agent":"ok"}))
            self.assertEqual(cinema.hot(state,D),(URL,"ok"))
            state.write_text(json.dumps(dict(D,title="Next")))
            self.assertFalse(link.store_link(state,D,{"url":URL}))

    def test_local(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(Path,"home",return_value=Path(tmp)),patch('os.execvp') as play,patch('os.nice'),patch('cinema.fetch') as network:
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(dict(D,since=time.monotonic())))
            clip=Path(tmp)/".local/share/zero-music/videos/Band - Track.mp4"
            clip.parent.mkdir(parents=True)
            clip.touch()
            cinema.resolve(state)
            network.assert_not_called()
            self.assertEqual(play.call_args.args[1][-1],str(clip))
            self.assertIn("--no-audio",play.call_args.args[1])

    def test_pending_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(D))
            (state.parent/"pc-video").touch()
            with patch('cinema.time.sleep',side_effect=lambda _:link.store_link(state,D,{"url":URL})):
                self.assertEqual(cinema.fetch(state,D,Mock()),(URL,""))
