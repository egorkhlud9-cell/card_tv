import fcntl
import os
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest
import cairo
import studio_fb as fb
import studio_frontend as front

class FakeDisplay:
    def __init__(self):
        self.surface=cairo.ImageSurface(cairo.FORMAT_RGB16_565,320,170)
        self.frames=0
    def present(self): self.frames+=1

class Launch(unittest.TestCase):
    def test_explicit_and_detected_fb(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fb"; p.write_text("0 vc4drmfb\n1 panel-mipi-dbidrmfb\n")
            self.assertEqual(front.fb_device({},p,Path("/dev")),Path("/dev/fb1"))
            self.assertEqual(front.fb_device({"APPLAUNCH_LINUX_FBDEV_DEVICE":"/dev/fb2"},p),Path("/dev/fb2"))
    def test_backend_prefers_explicit_lcd_over_wayland(self):
        with patch.dict(os.environ,{"APPLAUNCH_LINUX_FBDEV_DEVICE":"/dev/fb1","WAYLAND_DISPLAY":"wayland-0","ZERO_STUDIO_BACKEND":"auto"},clear=True):
            self.assertEqual(front.backend(),("fbdev",Path("/dev/fb1")))
    def test_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.assertFalse(front.lock_active(base))
            with (base/front.LOCK).open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                self.assertTrue(front.lock_active(base))
            self.assertFalse(front.lock_active(base))
    def test_stride_and_offset(self):
        dst=bytearray(24)
        fb.blit(dst,b"abcdXXefghXX",2,2,2,6,8,1,1)
        self.assertEqual(dst[10:14],b"abcd")
        self.assertEqual(dst[18:22],b"efgh")
        with self.assertRaises(ValueError): fb.blit(dst,b"a",2,2,2,6,8)
    def test_all_pages_without_audio_or_display_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=FakeDisplay(); app=fb.App(Path(tmp),d)
            for p in ("now","menu","sources","search","scenes","output","queue","track"):
                app.change_page(p); app.paint()
            self.assertEqual(d.frames,8)
            app.change_page("now"); app.key("ESC")
            self.assertFalse(app.running)
    def test_render_key_only_changes_on_whole_seconds(self):
        d=dict(playing=True,position=1000,anchor=1000,since=10,duration=5000)
        other=dict(d,position=1200,anchor=1200,since=10.2)
        self.assertEqual(fb.render_key(0,{},d,10.4),fb.render_key(0,{},other,10.4))
        self.assertNotEqual(fb.render_key(0,{},d,10.4),fb.render_key(0,{},d,11.1))
        self.assertEqual(fb.render_key(2,{},d,10.4),fb.render_key(2,{},d,11.1))
    def test_cardputer_navigation_and_typing(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=fb.App(Path(tmp),FakeDisplay())
            calls=[]
            app.send=lambda a,**kw:calls.append((a,kw))
            app.key("z"); app.key("c"); app.key("f"); app.key("s")
            self.assertEqual([x[0] for x in calls],["previous","next","volume","volume"])
            app.key("ENTER"); self.assertEqual(app.page,"menu")
            app.key("ENTER"); self.assertEqual(app.page,"search")
            for k in ("z","x","c","f","s","d","SPACE","a","BACK","b"): app.key(k)
            self.assertEqual(app.query,"zxcfsd b")
            app.key("ENTER")
            self.assertEqual(calls[-1],("search",dict(source="youtube",query="zxcfsd b")))
            app.search_focus="results"; app.state["results"]=[{"title":"1"},{"title":"2"}]
            app.key("x"); self.assertEqual(app.result_index,1)
            app.key("ENTER"); self.assertEqual(calls[-1][0],"select")
            self.assertEqual(app.page,"now")
    def test_portable_landscape(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=FakeDisplay(); app=fb.App(Path(tmp),d)
            app.now={"scene":"nature","title":"Test","artist":"Artist"}
            app.paint()
            self.assertEqual(d.frames,1)
    def test_palette_from_art(self):
        art=cairo.ImageSurface(cairo.FORMAT_RGB24,16,16)
        c=cairo.Context(art); c.set_source_rgb(1,0,0); c.paint()
        red=fb.theme(art)
        c.set_source_rgb(0,0,1); c.paint()
        self.assertNotEqual(red,fb.theme(art))

if __name__=="__main__": unittest.main()
