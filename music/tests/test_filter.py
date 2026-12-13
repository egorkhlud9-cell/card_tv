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

    def test_official_visualizer(self):
        song=dict(D,artist="akiaura, LONOWN, Sace",duration=176000)
        vid=dict(id="51AF8S3lVis",title="akiaura, LONOWN, Sace - If You Care (Official Visualizer)",duration=172)
        cover=dict(B,title="If You Care",channel="akiaura")
        self.assertEqual(cinema.ranked([cover,vid],song),[vid["id"],cover["id"]])
        self.assertFalse(cinema.audio_upload(vid))
        self.assertGreater(cinema.clip_label("Official music video"),cinema.clip_label(vid["title"]))

    def test_preference_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(cinema,"PREF",Path(tmp)),patch.object(cinema,"SKIP",Path(tmp)):
            d=dict(D,artist="akiaura, LONOWN & Sace")
            path=cinema.preference_file("akiaura","If You Care")
            path.write_text("51AF8S3lVis")
            ydl=Mock()
            self.assertEqual(cinema.candidates(ydl,d,Path(tmp)),["51AF8S3lVis"])
            ydl.extract_info.assert_not_called()
            self.assertIsNone(cinema.preferred(D))
            self.assertIsNone(cinema.preferred(dict(d,title="Other song")))
            (Path(tmp)/"51AF8S3lVis").touch()
            self.assertIsNone(cinema.preferred(d))

class Artwork(unittest.TestCase):
    def test_topic_art_after_a_lookup_miss(self):
        import covers
        with tempfile.TemporaryDirectory() as tmp,patch.object(covers,"CACHE",Path(tmp)), \
                patch.object(covers,"ONLINE",Path(tmp)/"online"),patch("signal.alarm"),patch("os.nice"):
            track=dict(D,album="Record")
            item=dict(B,title=D["title"],channel="Singer - Topic")
            covers.ONLINE.touch()
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(track))
            _,path=covers.source(track)
            hint=path.with_suffix(".topic")
            covers.topic_hint([dict(item,channel="Other - Topic"),dict(item,duration=700),
                               dict(item,id="bad/../../x"),dict(item,title="Cover")],track)
            self.assertFalse(hint.exists())
            covers.topic_hint([item],track)
            self.assertEqual(hint.read_text(),B["id"])
            path.with_suffix(".miss").touch()
            data=BytesIO()
            src=Image.new("RGB",(480,360),"black")
            src.paste("red",(105,45,375,315))
            src.save(data,"PNG")
            with patch.object(covers,"download",return_value=data.getvalue()) as request:
                covers.build(state)
                self.assertEqual(request.call_args[0][-1],B["id"])
            with Image.open(path) as out:
                self.assertEqual(out.size,(400,400))
                self.assertEqual(out.getpixel((1,1)),(255,0,0))
            self.assertFalse(hint.exists())
            self.assertFalse(path.with_suffix(".miss").exists())
