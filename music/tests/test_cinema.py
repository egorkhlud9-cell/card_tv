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
    def setUp(self):
        self.preview=patch("cinema.moving_preview",return_value=True)
        self.frame=self.preview.start()
        self.addCleanup(self.preview.stop)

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
        with tempfile.TemporaryDirectory() as d,patch("cinema.os.nice"),patch("cinema.os.execv") as execute,patch.dict("sys.modules",{"yt_dlp":module}):
            f=Path(d)/"now.json"
            f.write_text(json.dumps(D))
            cinema.resolve(f)
            self.assertIn("--play",execute.call_args.args[1])
            args=cinema.player_args(f,D,"https://r1.googlevideo.com/video","")
            self.assertIn("--no-audio",args)
            self.assertIn("--end=210.000",args)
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
        ydl.extract_info.side_effect=[{"entries":[H,dict(H,id="12345abcdef")]},ValueError(),{"url":"https://r1.googlevideo.com/test"}]
        with tempfile.TemporaryDirectory() as folder,patch.dict("sys.modules",{"yt_dlp":module}):
            stages=[]
            cinema.fetch(Path(folder)/"now",D,stages.append)
            self.assertEqual(stages,["stream","fallback"])

    def test_views_within_duration_window(self):
        pop=dict(H,id="12345abcdef",duration=222,view_count=2000000)
        self.assertEqual(cinema.choose([dict(H,view_count=777),pop],D),pop["id"])
        for duration in (170,270):
            self.assertEqual(cinema.choose([dict(pop,duration=duration),H],D),H["id"])

    def test_seek_after_loading(self):
        from io import BytesIO
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as folder,patch("cinema.socket.socket") as make:
            player=cinema.Movie(Path(folder)/"now")
            player.key=cinema.track(D)
            player.proc=Mock()
            player.proc.poll.return_value=None
            player.sock.touch()
            player.last=player.playing=None
            player.check_at=player.seek_at=0
            player.status="Клип"
            sock=Mock()
            make.return_value=nullcontext(sock)
            sock.makefile.return_value=BytesIO(b'{"request_id":2,"data":47.3}\n')
            player.sync(dict(D,anchor=52000,since=cinema.time.monotonic()),{})
            cmd=json.loads(sock.sendall.call_args.args[0])["command"]
            self.assertEqual(cmd[0],"seek")
            self.assertAlmostEqual(cmd[1],52,delta=.1)
            self.assertEqual(cmd[2],"absolute+exact")

    def test_slow_light_client_fallback(self):
        from contextlib import nullcontext
        module=Mock()
        ydl=Mock()
        module.YoutubeDL.side_effect=[nullcontext(ydl),nullcontext(ydl)]
        ydl.extract_info.side_effect=[{"entries":[H]},cinema.SlowRequest(),{"url":"https://r1.googlevideo.com/video"}]
        with tempfile.TemporaryDirectory() as folder,patch.dict("sys.modules",{"yt_dlp":module}):
            stages=[]
            cinema.fetch(Path(folder)/"now",D,stages.append)
            self.assertEqual(stages,["stream","standard"])
            self.assertEqual(module.YoutubeDL.call_args_list[0].args[0]["js_runtimes"],{})
            self.assertNotIn("js_runtimes",module.YoutubeDL.call_args_list[1].args[0])

    def test_audio_guard(self):
        from receiver import VideoGuard
        g=VideoGuard()
        ok=dict(queue=240,empty=0)
        self.assertEqual(g.check(D,0,ok,False),"wait")
        self.assertEqual(g.check(D,2,ok,False),"play")
        self.assertEqual(g.check(D,3,dict(ok,empty=1),True),"stop")
        self.assertEqual(g.check(dict(D,title="New"),4,ok,False),"wait")
        self.assertEqual(g.check(D,6,dict(ok,queue=0),True),"stop")
        self.assertEqual(g.check(dict(D,playing=False),7,None,True),"play")

class PlaybackTests(unittest.TestCase):
    def test_retry(self):
        import subprocess
        import io
        url="https://r1.googlevideo.com/test"
        alt="https://manifest.googlevideo.com/secret"
        hls=dict(url=alt,height=360,protocol="m3u8_native",vcodec="avc1.42")
        info=dict(url=url,protocol="https",formats=[dict(hls,height=720),dict(hls,url="https://example.org"),hls])
        backup=cinema.backup_format(info)
        self.assertEqual(backup,[alt,"","HLS",360])
        d=dict(D,playing=False,anchor=20000)
        with tempfile.TemporaryDirectory() as tmp,patch("cinema.run_mpv") as run,patch("sys.stdout",new_callable=io.StringIO) as log:
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(d))
            cache=cinema.stream_file(state,d)
            cache.write_text(json.dumps([url,"",H["id"],backup]))
            def launch(args,**kw):
                self.assertIn("--no-audio",args)
                if args[-1]==url:
                    state.write_text(json.dumps(dict(d,anchor=26000)))
                    return subprocess.CompletedProcess(args,2,b"HTTP error 403 secret")
                self.assertEqual(args[-1],alt)
                self.assertIn("--start=26.00",args)
                return subprocess.CompletedProcess(args,0,b"")
            run.side_effect=launch
            self.assertEqual(cinema.play(state,[list(cinema.track(d)),url,"",backup]),0)
            self.assertEqual(run.call_count,2)
            self.assertIn("HTTP 403",log.getvalue())
            self.assertNotIn("secret",log.getvalue())
            self.assertEqual(cinema.hot(state,d),(alt,""))

    def test_skip_changed_track(self):
        with tempfile.TemporaryDirectory() as tmp,patch("cinema.run_mpv") as run:
            state=Path(tmp)/"now.json"
            state.write_text(json.dumps(dict(D,title="Next")))
            self.assertEqual(cinema.play(state,[list(cinema.track(D)),"","",None]),0)
            run.assert_not_called()

    def test_old_cache_open_error_refreshes_once(self):
        import subprocess,sys,os
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            state=root/"now.json"
            d=dict(D,playing=False,anchor=27800)
            state.write_text(json.dumps(d))
            cache=cinema.stream_file(state,d)
            old="https://r1.googlevideo.com/old"
            (root/"yt_dlp.py").write_text("""
class YoutubeDL:
    def __init__(self,opts):
        assert 'm3u8' in opts['format'].split('/')[0]
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def extract_info(self,url,download):
        assert url.endswith('watch?v=51AF8S3lVis')
        return dict(url='https://manifest.googlevideo.com/new',protocol='m3u8_native',height=360)
""")
            mpv=root/"mpv"
            mpv.write_text("""#!/bin/sh
for last do :; done
case "$last" in
  */old) echo 'Failed to open secret' >&2; exit 2 ;;
  */new) exit "$NEW_RESULT" ;;
  *) exit 3 ;;
esac
""")
            mpv.chmod(0o755)
            for code in (0,2):
                cache.write_text(json.dumps([old,"","51AF8S3lVis"]))
                env=dict(os.environ,PATH=tmp+":"+os.environ["PATH"],HOME=tmp,PYTHONPATH=tmp,NEW_RESULT=str(code))
                result=subprocess.run([sys.executable,"-B",cinema.__file__,str(state)],env=env,
                    capture_output=True,text=True,timeout=8)
                self.assertEqual(result.returncode,code,result.stdout+result.stderr)
                self.assertEqual(result.stdout.count("Video mpv attempt"),2,result.stdout)
                self.assertIn("Video retry fresh link 51AF8S3lVis",result.stdout)
                self.assertIn("attempt 2 at 27.8 s",result.stdout)
                self.assertNotIn("secret",result.stdout)
                self.assertEqual(cache.exists(),code==0)
