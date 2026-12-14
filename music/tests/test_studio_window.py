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
            finally: w.terminate(); w.window.destroy()
    def test_hotplug_termination_does_not_hide_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/"studio-open").touch()
            w=studio_window.Window(base)
            try:
                w.terminate()
                self.assertFalse((base/"studio-panel-hidden").exists())
                self.assertTrue((base/"studio-open").exists())
                w.stop()
                self.assertTrue((base/"studio-panel-hidden").exists())
                self.assertFalse((base/"studio-open").exists())
            finally: w.terminate(); w.window.destroy()
