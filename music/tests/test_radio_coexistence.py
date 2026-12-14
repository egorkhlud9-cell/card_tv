import importlib.util
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("radio",Path(__file__).resolve().parents[1]/"radio-coexistence.py")
radio=importlib.util.module_from_spec(spec); spec.loader.exec_module(radio)

class Radio(unittest.TestCase):
    def test_packets_match_confirmed_issue(self):
        for name,value,index in (("btc_params",30000,1),("btc_params",20000,8),("btc_mode",1,None)):
            body=name.encode()+b"\0"+(struct.pack("<I",index) if index is not None else b"")+struct.pack("<I",value)
            self.assertEqual(radio.packet(name,value,index),struct.pack("<IiIII",263,len(body),20,1,0)+body)
    def test_ignores_unrelated_dispatch(self):
        with patch.object(radio,"compatible") as check:
            self.assertEqual(radio.main(["eth0","up"]),0)
            self.assertEqual(radio.main(["wlan0","down"]),0)
            check.assert_not_called()
    def test_non_target_untouched(self):
        with patch.object(radio.os,"getuid",return_value=0),patch.object(radio,"compatible",return_value=False),patch.object(radio.subprocess,"run") as run:
            self.assertEqual(radio.main(["wlan0","up"]),0)
            with self.assertRaises(RuntimeError): radio.main(["--apply"])
            run.assert_not_called()
