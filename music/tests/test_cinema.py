import unittest
from unittest.mock import patch,Mock
import tempfile
from pathlib import Path
import json
import cinema
import covers

D=dict(title="Moon",artist="Band",playing=True,duration=210000,anchor=0,since=0)
H=dict(id="abcdef12345",title="Band - Moon (Official Music Video)",duration=215)

class MovieTests(unittest.TestCase):
    def test_select(self):
        for bad in (dict(H,duration=400),dict(H,title="Band - Moon Lyrics"),dict(H,id="../bad"),dict(H,title="Other Moon")):
            self.assertIsNone(cinema.choose([bad],D))
        self.assertEqual(cinema.choose([H],D),H["id"])

    def test_gesture(self):
        g=cinema.Gesture()
        def series():
            return [g.update(dict(D,playing=bool(x)),t) for t,x in enumerate([1,0,1,0,1])]
        self.assertEqual(series(),[False]*4+[True])
        self.assertFalse(g.update(dict(D,playing=False),7))
        self.assertFalse(g.update(dict(D,title="Other"),8))
        self.assertFalse(g.update(dict(D,title="Other",playing=False),9))
        self.assertFalse(g.update(dict(D,title="Other"),10))

    def test_resolve(self):
        module=Mock()
        from contextlib import nullcontext
        ydl=Mock()
        module.YoutubeDL.return_value=nullcontext(ydl)
        ydl.extract_info.side_effect=[{"entries":[H]},{"url":"https://r1.googlevideo.com/video"}]
        with tempfile.TemporaryDirectory() as d,patch("cinema.os.nice"),patch("cinema.os.execvp") as execute,patch.dict("sys.modules",{"yt_dlp":module}):
            f=Path(d)/"now.json"
            f.write_text(json.dumps(D))
            cinema.resolve(f)
            self.assertIn("--no-audio",execute.call_args.args[1])
            self.assertIn("height<=360",module.YoutubeDL.call_args.args[0]["format"])

    def test_dynasty(self):
        song=dict(D,title="Династия (feat. Гость)",artist="Группа, Исполнитель")
        hit=dict(H,title="Исполнитель — Династия (Премьера клипа)",duration=270)
        ydl=Mock()
        ydl.extract_info.side_effect=[{"entries":[]},{"entries":[hit]}]
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                self.assertEqual(cinema.lookup(ydl,song,Path(d)),H["id"])
            self.assertEqual(ydl.extract_info.call_count,2)

    def test_no_result(self):
        ydl=Mock()
        ydl.extract_info.return_value={"entries":[]}
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(cinema.lookup(ydl,D,Path(d)))
            self.assertEqual(ydl.extract_info.call_count,2)

    def test_extra_cover(self):
        opener=Mock()
        opener.open.return_value.__enter__=Mock(return_value=opener)
        opener.open.return_value.__exit__=Mock(return_value=False)
        doc={"data":[dict(title="Moon",artist={"name":"Band"},album={"cover_big":"https://e.dzcdn.net/a.jpg"})]}
        opener.read.side_effect=[b'{}',json.dumps(doc).encode(),b'jpg']
        with patch("urllib.request.build_opener",return_value=opener):
            self.assertEqual(covers.download("Band, Alex","Album","Moon"),b"jpg")

    def test_hot_stream(self):
        with tempfile.TemporaryDirectory() as folder:
            state=Path(folder)/"now.json"
            saved=cinema.stream_file(state,D)
            url="https://manifest.googlevideo.com/test"
            saved.write_text(json.dumps([url,"agent"]))
            mark=Mock()
            with patch.dict("sys.modules",{"yt_dlp":None}):
                self.assertEqual(cinema.fetch(state,D,mark),(url,"agent"))
                mark.assert_called_once_with("cached")
            self.assertNotEqual(saved,cinema.stream_file(state,dict(D,title="Other")))

    def test_stream_retry(self):
        from contextlib import nullcontext
        module=Mock()
        ydl=Mock()
        module.YoutubeDL.return_value=nullcontext(ydl)
        ydl.extract_info.side_effect=[{"entries":[H]},ValueError(),{"url":"https://r1.googlevideo.com/test"}]
        with tempfile.TemporaryDirectory() as folder,patch.dict("sys.modules",{"yt_dlp":module}):
            stages=[]
            cinema.fetch(Path(folder)/"now",D,stages.append)
            self.assertEqual(stages,["stream","fallback"])
