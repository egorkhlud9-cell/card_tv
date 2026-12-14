import tempfile
from pathlib import Path
import unittest
from gi.repository import Gtk
import studio_window

class WindowTest(unittest.TestCase):
    def test_render_all_screens(self):
        with tempfile.TemporaryDirectory() as tmp:
            w=studio_window.Window(Path(tmp))
            try:
                for page in ("now","menu","sources","search","scenes","output","queue","track"):
                    w.app.change_page(page); w.app.paint()
                    while Gtk.events_pending(): Gtk.main_iteration_do(False)
                self.assertEqual(w.surface.get_width(),320)
                self.assertEqual(w.surface.get_height(),170)
            finally: w.stop(); w.window.destroy()
