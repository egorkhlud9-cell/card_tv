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
        with tempfile.TemporaryDirectory() as d,patch("cinema.os.nice"),patch("cinema.os.execvp") as execute,patch("cinema.subprocess.check_output",side_effect=[json.dumps({"entries":[H]}),"https://r1.googlevideo.com/video"]) as out:
            f=Path(d)/"now.json"
            f.write_text(json.dumps(D))
            cinema.resolve(f)
            self.assertIn("--no-audio",execute.call_args.args[1])
            self.assertIn("height<=360",str(out.call_args))

    def test_extra_cover(self):
        opener=Mock()
        opener.open.return_value.__enter__=Mock(return_value=opener)
        opener.open.return_value.__exit__=Mock(return_value=False)
        doc={"data":[dict(title="Moon",artist={"name":"Band"},album={"cover_big":"https://e.dzcdn.net/a.jpg"})]}
        opener.read.side_effect=[b'{}',json.dumps(doc).encode(),b'jpg']
        with patch("urllib.request.build_opener",return_value=opener):
            self.assertEqual(covers.download("Band, Alex","Album","Moon"),b"jpg")
