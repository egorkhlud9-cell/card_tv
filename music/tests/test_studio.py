import tempfile
import shutil
import time
import wave
from pathlib import Path
import unittest
from unittest.mock import patch
import studio

class Routing(unittest.TestCase):
    def test_jack_always_wins(self):
        for mode in studio.ROUTES:
            self.assertFalse(studio.wants_hdmi(mode,True,True,True))
    def test_display_not_audio(self):
        for mode in ("auto","hdmi"):
            self.assertFalse(studio.wants_hdmi(mode,True,False,False))
            self.assertFalse(studio.wants_hdmi(mode,False,True,False))
            self.assertTrue(studio.wants_hdmi(mode,True,True,False))
        self.assertFalse(studio.wants_hdmi("local",True,True,False))
    def test_eld(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); card=root/"card0"; card.mkdir()
            eld=card/"eld#0.0"
            eld.write_text("monitor_present 1\neld_valid 1\nsad_count 0\n")
            self.assertFalse(studio.hdmi_audio(root,root/"drm"))
            eld.write_text("monitor_present 1\neld_valid 1\nsad_count 2\n")
            self.assertTrue(studio.hdmi_audio(root,root/"drm"))
            eld.write_text("monitor_present 0\neld_valid 1\nsad_count 2\n")
            self.assertFalse(studio.hdmi_audio(root,root/"drm"))
    def test_edid_audio(self):
        def checksum(block):
            block[127]=(-sum(block[:127]))%256
            return block
        base=bytearray(128); base[:8]=b"\x00\xff\xff\xff\xff\xff\xff\x00"; base[126]=1
        ext=bytearray(128); ext[0]=2; ext[1]=3; ext[2]=4
        self.assertFalse(studio.edid_audio(checksum(base)+checksum(ext)))
        ext[3]=0x40
        self.assertTrue(studio.edid_audio(checksum(base)+checksum(ext)))
        ext[3]=0; ext[2]=8; ext[4]=0x23; ext[5:8]=bytes([9,7,7])
        raw=checksum(base)+checksum(ext)
        self.assertTrue(studio.edid_audio(raw))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); connector=root/"card0-HDMI-A-1"; connector.mkdir()
            (connector/"status").write_text("connected")
            (connector/"edid").write_bytes(raw)
            self.assertTrue(studio.hdmi_audio(root,root))
            (connector/"status").write_text("disconnected")
            self.assertFalse(studio.hdmi_audio(root,root))
        raw[140]^=1
        self.assertFalse(studio.edid_audio(raw))

    def test_pulse_jack(self):
        row={"name":"alsa_output.platform-sound","ports":{"analog-output-headphones":{"availability":"yes"}}}
        self.assertTrue(studio.pulse_jack([row]))
        row["ports"]["analog-output-headphones"]["availability"]="no"
        self.assertFalse(studio.pulse_jack([row]))
        row["ports"]["analog-output-headphones"]["availability"]="unknown"
        self.assertIsNone(studio.pulse_jack([row]))
    def test_provider_urls(self):
        self.assertTrue(studio.public_url("https://www.youtube.com/watch?v=abc","youtube"))
        for url in ("file:///etc/passwd","https://youtube.com.evil.example/a",
                    "https://youtube.com@evil.example/a","http://youtube.com/a"):
            self.assertFalse(studio.public_url(url,"youtube"))
    def test_search_deduplicates_and_repairs(self):
        item=dict(url="https://soundcloud.com/a/b",title="Artist - Song",uploader="repost")
        with patch.object(studio,"extract",return_value={"entries":[item,item,None,{"url":"file:///x"}]}):
            rows=studio.search("soundcloud","song",[])
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["artist"],rows[0]["title"]),("Artist","Song"))
    @unittest.skipUnless(shutil.which("mpv"),"mpv required")
    def test_real_mpv_private_ipc(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.wav"
            with wave.open(str(path),"wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                w.writeframes(b"\x00\x00"*(16000*40))
            player=studio.Player()
            self.addCleanup(player.stop)
            track=dict(source="files",url=str(path),title="Silence",artist="",album="",duration=40000)
            log=Path(tmp)/"mpv.log"
            player.start_track(track,str(path),{},"",output="null",diagnostic=log)
            try:
                until=time.monotonic()+35
                while player.proc and not player.ready and time.monotonic()<until:
                    player.poll(); time.sleep(.05)
                self.assertTrue(player.ready,player.error or "MPV file-loaded deadline exceeded")
                self.assertTrue(player.info["playing"],"MPV did not start playing")
                player.send("set_property","pause",True)
                until=time.monotonic()+10
                while player.proc and player.info["playing"] and time.monotonic()<until:
                    player.poll(); time.sleep(.05)
                self.assertIsNotNone(player.proc,player.error)
                self.assertTrue(player.ready,player.error)
                self.assertFalse(player.info["playing"],"MPV pause not acknowledged")
                self.assertEqual(player.info["device"],"studio")
            except AssertionError as exc:
                detail=log.read_text(errors="replace")[-2000:] if log.exists() else ""
                self.fail(f"{exc}\nMPV diagnostic:\n{detail or '(empty)'}")
            finally:
                player.stop()

    def test_atomic_and_datagram(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            s=studio.Studio(root,root/"config")
            self.addCleanup(s.close)
            studio.send(root,"route",mode="local")
            s.receive(None,lambda _:None,"",lambda _:None)
            self.assertEqual(s.mode,"local")
            self.assertEqual((root/"config/studio-route").read_text(),"local")
            s.publish("Cardputer",True)
            self.assertTrue((root/"studio.json").is_file())

if __name__=="__main__":
    unittest.main()
