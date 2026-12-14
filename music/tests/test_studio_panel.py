"""GTK preferred-size smoke check. Run under Xvfb or a desktop session."""
import os
from pathlib import Path
import tempfile
import unittest

@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"),"desktop display required")
class Panel(unittest.TestCase):
    def test_lcd_layout(self):
        import studio_panel
        from gi.repository import Gtk
        with tempfile.TemporaryDirectory() as tmp:
            app=studio_panel.App(Path(tmp),True)
            try:
                for page in ("now","search","mix"):
                    app.page(page)
                    while Gtk.events_pending():
                        Gtk.main_iteration_do(False)
                    minimum,_=app.window.get_preferred_size()
                    self.assertLessEqual(minimum.width,320,page)
                    self.assertLessEqual(minimum.height,170,page)
            finally:
                app.window.destroy()

if __name__=="__main__":
    unittest.main()
