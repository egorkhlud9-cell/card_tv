import os
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import route,weather,view,cinema


class Widgets(unittest.TestCase):
    def test_ip_minimized(self):
        with patch.object(weather,"get",side_effect=[
            dict(success=True,city="Karlovy Vary",latitude=50.231,longitude=12.871),
            dict(current=dict(temperature_2m=-1.9,weather_code=71,is_day=0))]) as req:
            self.assertEqual(weather.forecast(),["Karlovy Vary",-2,71,0])
            self.assertIn("latitude=50.2&longitude=12.9",req.call_args.args[0])

    def test_offline(self):
        with tempfile.TemporaryDirectory() as root,patch.object(weather,"FLAG",Path(root)/"on"),patch.object(weather.subprocess,"Popen") as start:
            w=weather.Widgets(Path(root)/"now.json")
            d={}
            w.update(d,1)
            self.assertRegex(d["clock"],r"^\d\d:\d\d$")
            start.assert_not_called()
            weather.FLAG.touch()
            w.cache.write_text(json.dumps(["Cheb",7,1,1]))
            w.update(d,2)
            self.assertEqual(d["weather"][0],"Cheb")
            start.assert_not_called()
            old=time.time()-5500
            os.utime(w.cache,(old,old))
            w.update(d,4)
            self.assertIsNone(d["weather"])
            start.assert_called_once()

    def test_working_hdmi_first(self):
        sink=dict(name="alsa_output.platform-3f902000.hdmi.hdmi-stereo")
        self.assertIs(route.choose_sink([dict(name=route.VC4_NAME),sink],True),sink)

    def test_modes(self):
        self.assertEqual(cinema.MODES,("cover","video","nature"))
        self.assertNotEqual(view.state_key(dict(clock="10:15")),view.state_key(dict(clock="10:16")))
