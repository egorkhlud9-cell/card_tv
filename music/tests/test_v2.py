import ctypes
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import time

import cairo
from gi.repository import Gio, GLib
import blue
import bridge
import covers
import receiver
import route
import view

DEV="/org/bluez/hci0/dev_00_11_22_33_44_55"
STREAM="/org/bluealsa/hci0/dev_00_11_22_33_44_55/a2dpsnk/source"
INFO=dict(Transport="A2DP-sink",Mode="source",Running=True,Codec="SBC",
          Sampling=44100,Channels=2,Format=0x8210,Device=DEV)
LIB=Path(os.environ.get("ZERO_SCREEN",Path(__file__).resolve().parents[1]/"screen.so")).resolve()


def data():
    return dict(title="Далёкий свет",artist="Эхо",album="Север",playing=True,control="on",
                duration=233000,position=8000,anchor=8000,since=0,phone="iPhone",output="HDMI",
                codec="SBC",rate=44100)


class BlueAlsaTests(unittest.TestCase):
    def test_one_way_music_only(self):
        for bad in (dict(Mode="sink"),dict(Transport="HFP-HF"),dict(Transport="A2DP-source")):
            self.assertFalse(bridge.sources({STREAM:{bridge.PCM:dict(INFO,**bad)}}))
        streams=bridge.sources({STREAM:{bridge.PCM:INFO}})
        now=bridge.merge({DEV:{blue.DEVICE:dict(Connected=True,Alias="Phone")}},streams)
        self.assertTrue(now["playing"])
        self.assertEqual(streams[DEV]["rate"],44100)
        newer=dict(INFO,Rate=48000)
        del newer["Sampling"]
        self.assertEqual(bridge.sources({STREAM:{bridge.PCM:newer}})[DEV]["rate"],48000)

    def test_real_fd_transfer(self):
        bus=Mock()
        fds=Gio.UnixFDList.new()
        a,b=os.pipe()
        try:
            r,w=fds.append(a),fds.append(b)
        finally:
            os.close(a)
            os.close(b)
        bus.call_with_unix_fd_list_sync.return_value=(GLib.Variant("(hh)",(r,w)),fds)
        r,w=bridge.open_pcm(bus,STREAM)
        try:
            os.write(w,b"PCM")
            self.assertEqual(os.read(r,3),b"PCM")
        finally:
            os.close(r)
            os.close(w)
        self.assertEqual(bus.call_with_unix_fd_list_sync.call_args.args[1:4],(STREAM,bridge.PCM,"Open"))

    def test_no_reopen_on_sink_move(self):
        p=bridge.Player()
        source=bridge.sources({STREAM:{bridge.PCM:INFO}})[DEV]
        child=Mock()
        child.poll.return_value=None
        with patch.object(bridge,"open_pcm",return_value=os.pipe()), \
             patch.object(bridge.subprocess,"Popen",return_value=child) as spawn, \
             patch.object(bridge,"METER",Mock()):
            self.assertTrue(p.sync(Mock(),source,"speaker"))
            self.assertTrue(p.sync(Mock(),source,"hdmi"))
            spawn.assert_called_once()
            self.assertFalse(p.sync(Mock(),None,None))
            child.terminate.assert_called_once()
        self.assertTrue(route.phone_stream({"properties":{"application.name":"ZERO Music",
                                                       "media.name":"Bluetooth Music"}},"00"))

    def test_dbus_snapshot_and_updates(self):
        bus=Mock()
        stream={STREAM:{bridge.PCM:INFO}}
        tree={DEV:{blue.DEVICE:dict(Connected=True)}, DEV+"/player0":{blue.PLAYER:dict(Device=DEV,Position=50)}}
        with patch.object(blue,"objects",return_value=tree) as read, \
             patch.object(bridge,"pcm_objects",return_value=stream):
            watch=receiver.Watch(bus,True)
            now,source=watch.snapshot(bus,1)
            self.assertEqual(source["path"],STREAM)
            self.assertEqual(now["position"],50)
            params=GLib.Variant("(sa{sv}as)",(blue.PLAYER,{"Position":GLib.Variant("u",11300)},[]))
            watch.changed(bus,None,DEV+"/player0",blue.PROPS,"PropertiesChanged",params,None)
            self.assertEqual(watch.snapshot(bus,2)[0]["position"],11300)
            self.assertEqual(read.call_count,1)
            self.assertEqual(watch.snapshot(bus,17)[0]["position"],50)
            self.assertEqual(read.call_count,2)

    def test_check_sink_and_visibility_cli(self):
        with tempfile.TemporaryDirectory() as d,patch.object(receiver,"BASE",Path(d)), \
                patch.object(receiver,"HIDDEN",Path(d)/"hide"),patch.object(receiver,"REOPEN",Path(d)/"show"), \
                patch.object(receiver,"MODE",Path(d)/"mode"),patch.object(blue,"system_bus"), \
                patch.object(blue,"objects",return_value={"adapter":{blue.ADAPTER:{"UUIDs":[blue.SINK]}}}):
            for name in ("check-sink","hide","hdmi","local","auto"):
                with patch("sys.argv",["zero-music",name]):
                    self.assertEqual(receiver.main(),0)
            self.assertTrue(receiver.HIDDEN.exists())
            self.assertFalse(receiver.REOPEN.exists())
            with patch("sys.argv",["zero-music","show"]):
                self.assertEqual(receiver.main(),0)
            self.assertTrue(receiver.REOPEN.exists())

    def test_meter_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"level"
            p.write_text("invalid")
            self.assertIsNone(bridge.meter(p))
            p.write_text(f"{int(time.monotonic()*1000)} 183 44100 0 0 0 "+"f0"*48+"\n")
            self.assertEqual(bridge.meter(p)["levels"],bytes([240])*48)
            p.write_text("0 112 48000 0 0 0 "+"ff"*48+"\n")
            self.assertIsNone(bridge.meter(p))


class DisplayTests(unittest.TestCase):
    @unittest.skipUnless(LIB.exists(),"build screen.so first")
    def test_geometry(self):
        lib=ctypes.CDLL(str(LIB))
        for w,h,expected in [(1920,1080,[1280,720]),(320,170,[320,170]),(3840,2160,[1280,720])]:
            size=(ctypes.c_int*2)()
            self.assertEqual(lib.zm_size(w,h,1,size),0)
            self.assertEqual(list(size),expected)
        self.assertLess(lib.zm_size(0,0,1,size),0)

    def test_partial_frames_match_full_redraw(self):
        for w,h in ((320,170),(800,450),(1280,720)):
            d=data()
            scene=view.Scene(d,w,h)
            buf=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
            full=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
            scene.paint(cairo.Context(buf),d,1,bytes([234])*48)
            c=cairo.Context(buf)
            for box in scene.dirty:
                c.rectangle(*box)
            c.clip()
            scene.paint(c,d,75,bytes([90])*48)
            scene.paint(cairo.Context(full),d,75,bytes([90])*48)
            self.assertTrue(buf.get_data()==full.get_data())

    def test_tint_and_lite_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            path=folder+"/test.png"
            img=cairo.ImageSurface(cairo.FORMAT_RGB24,48,48)
            ctx=cairo.Context(img)
            ctx.set_source_rgb(1,.2,.1)
            ctx.paint()
            img.write_to_png(path)
            d=dict(data(),cover=path)
            scene=view.Scene(d,800,450)
            self.assertTrue(scene.accent.startswith("FF"))
            def frame(now):
                b=cairo.ImageSurface(cairo.FORMAT_RGB24,800,450)
                scene.paint(cairo.Context(b),d,now,quiet=True)
                return bytes(b.get_data())
            self.assertNotEqual(frame(1),frame(5))
            d["playing"]=False
            self.assertEqual(frame(1),frame(5))

    def test_song_fallback(self):
        opener=Mock()
        opener.open.return_value.__enter__=Mock(return_value=opener)
        opener.open.return_value.__exit__=Mock(return_value=False)
        opener.read.side_effect=[b'{"results":[{"artistName":"A","trackName":"B","artworkUrl100":"https://is1-ssl.mzstatic.com/100x100bb.jpg"}]}',b'image']
        with patch("urllib.request.build_opener",return_value=opener):
            self.assertEqual(covers.download("A","B"),b"image")

    def test_cover_privacy_and_local_priority(self):
        with tempfile.TemporaryDirectory() as d,patch.object(covers,"LOCAL",Path(d)), \
                patch.object(covers,"ONLINE",Path(d)/"on"):
            self.assertEqual(covers.source(data()),(None,None))
            covers.ONLINE.touch()
            self.assertEqual(covers.source(data())[0],("Эхо","Север"))
            art=Path(d)/"Эхо - Север.jpg"
            art.touch()
            self.assertEqual(covers.source(data())[0],art)
            self.assertTrue(covers.source(dict(data(),artist="../../test"))[1].parent==covers.CACHE)


if __name__=="__main__":
    unittest.main()
