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
            for _ in range(3):
                app.paint(); app.key("TAB")
            self.assertEqual(d.frames,3)
            app.key("ESC")
            self.assertFalse(app.running)
    def test_render_key_only_changes_on_whole_seconds(self):
        d=dict(playing=True,position=1000,anchor=1000,since=10,duration=5000)
        other=dict(d,position=1200,anchor=1200,since=10.2)
        self.assertEqual(fb.render_key(0,{},d,10.4),fb.render_key(0,{},other,10.4))
        self.assertNotEqual(fb.render_key(0,{},d,10.4),fb.render_key(0,{},d,11.1))
        self.assertEqual(fb.render_key(2,{},d,10.4),fb.render_key(2,{},d,11.1))
    def test_search_keyboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=fb.App(Path(tmp),FakeDisplay())
            app.key("TAB")
            for k in ("a","SPACE","b","BACK","c"): app.key(k)
            self.assertEqual(app.query,"a c")
            app.key("RIGHT")
            self.assertEqual(app.source,1)

if __name__=="__main__": unittest.main()
