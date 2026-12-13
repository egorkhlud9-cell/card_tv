from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
from io import BytesIO
from PIL import Image
import cinema
import json

D=dict(title="If You Care",artist="Singer",duration=180000)
H=dict(title="Singer - If You Care (Official Music Video)",id="XYZ12345678",duration=205,view_count=10000)
B=dict(title="Singer - If You Care",id="8wictaTUFm0",duration=180,view_count=5000000)


def jpeg(color):
    data=BytesIO()
    Image.new("RGB",(120,90),color).save(data,"JPEG")
    return cinema.frame_pixels(data.getvalue())


class Filter(unittest.TestCase):
    def test_motion(self):
        self.assertFalse(cinema.movement([jpeg("#536271"),jpeg("#556172"),jpeg("#526270")]))
        self.assertTrue(cinema.movement([jpeg("red"),jpeg("green"),jpeg("blue")]))
        self.assertIsNone(cinema.movement([None,None,None]))

    def test_prefer_clip(self):
        self.assertEqual(cinema.ranked([B,H],D),[H["id"],B["id"]])
        for item in (dict(B,channel="Singer - Topic"),dict(B,description="Provided to YouTube by Label"),
                     dict(B,title="Singer - If You Care (Official Lyric Video)"),dict(B,title="Singer - If You Care (Audio)")):
            self.assertEqual(cinema.ranked([item],D),[])

    def test_reject_still(self):
        ydl=Mock()
        ydl.extract_info.return_value={"entries":[H,B]}
        with tempfile.TemporaryDirectory() as root,patch("cinema.moving_preview",side_effect=[False,True]) as probe:
            self.assertEqual(cinema.lookup(ydl,D,Path(root)),B["id"])
            self.assertEqual(cinema.lookup(ydl,D,Path(root)),B["id"])
            self.assertEqual(probe.call_count,2)

    def test_blacklist_bypasses_cached_stream(self):
        with tempfile.TemporaryDirectory() as root,patch.object(cinema,"SKIP",Path(root)):
            state=Path(root)/"now"
            path=cinema.stream_file(state,D)
            path.write_text(json.dumps(["https://r1.googlevideo.com/stream","agent",B["id"]]))
            self.assertTrue(cinema.hot(state,D))
            (Path(root)/B["id"]).touch()
            self.assertIsNone(cinema.hot(state,D))
            self.assertFalse(cinema.ranked([B],D))

    def test_all_still(self):
        ydl=Mock()
        ydl.extract_info.return_value={"entries":[H,B]}
        with tempfile.TemporaryDirectory() as root,patch("cinema.moving_preview",return_value=False):
            self.assertEqual(cinema.candidates(ydl,D,Path(root)),[])
