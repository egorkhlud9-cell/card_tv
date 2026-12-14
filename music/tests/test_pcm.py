"""Clocked smoke tests for the actual native reader and playout loop, no radio needed."""
import array
import fcntl
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest

EXE = Path(os.environ.get("ZERO_PCM", Path(__file__).resolve().parents[1] / "zero-pcm")).resolve()


def simulate(rate, gap, ms=240, late_output=False):
    # Hold a run of 10 ms packets, then deliver that run together in order.
    size = rate // 100
    packets = 185
    sample = array.array('h', (int(18000*math.sin(2*math.pi*400*i/rate)) for i in range(size)))
    stereo = array.array("h", (v for v in sample for _ in range(2))).tobytes()
    with tempfile.TemporaryDirectory() as d:
        meter = Path(d)/"meter"
        with subprocess.Popen([str(EXE), str(rate), "2", "0x8210", str(ms), "--probe", str(meter)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            capture = bytearray()
            if late_output:
                fcntl.fcntl(p.stdout,fcntl.F_SETPIPE_SZ,4096)
            def reader():
                if late_output:
                    import select
                    select.select([p.stdout],[],[],2)
                    time.sleep(.075)
                capture.extend(p.stdout.read())
            t = threading.Thread(target=reader)
            t.start()
            base = time.monotonic()
            for i in range(packets):
                deadline = base + (i + (gap/10 if i in (57, 123) else 0)) * .01
                time.sleep(max(0, deadline - time.monotonic()))
                p.stdin.write(stereo)
                p.stdin.flush()
            p.stdin.close()
            p.wait(timeout=6)
            t.join(timeout=3)
            stats = p.stderr.read().decode()
            assert p.returncode == 0, stats
            assert len(meter.read_text().splitlines()[0].split()[6]) == 96
        return stats, capture, stereo*packets


@unittest.skipUnless(EXE.is_file(), "build zero-pcm or point ZERO_PCM at a test build")
class PCMTests(unittest.TestCase):
    def test_jitter(self):
        for rate in (44100,48000):
            stats, got, sent = simulate(rate,140)
            self.assertIn("refills=0 overflow=0 trimmed=0", stats)
            self.assertEqual(len(got),len(sent))
            margin=rate//100*4
            self.assertEqual(got[margin:-margin],sent[margin:-margin])

    def test_studio_large_buffer(self):
        stats,got,sent=simulate(44100,600,ms=800)
        self.assertIn("refills=0 overflow=0 trimmed=0",stats)
        self.assertAlmostEqual(len(got)/len(sent),1,delta=.01)

    def test_recovery(self):
        stats, got, sent = simulate(44100,300)
        self.assertIn("refills=1 overflow=0 trimmed=0", stats)
        self.assertAlmostEqual(len(got)/len(sent),1,delta=.01)
        self.assertTrue(any(got[-16000:]))

    def test_slow_first_output_is_not_drift(self):
        stats,got,sent=simulate(44100,140,late_output=True)
        self.assertIn("refills=0 overflow=0 trimmed=0",stats)
        margin=441*4
        self.assertEqual(len(got),len(sent))
        self.assertEqual(got[margin:-margin],sent[margin:-margin])

    def test_invalid_rate(self):
        p = subprocess.run([str(EXE),"0","2","0x8210","240","--probe","/dev/null"], capture_output=True)
        self.assertEqual(p.returncode,2)

    def test_mono_and_24bit(self):
        with tempfile.TemporaryDirectory() as d:
            for fmt, pcm in (("0x8210",b"\x34\x12"), ("0x8318",b"\0\x34\x12"),
                             ("0x8418",b"\0\x34\x12\0"), ("0x8420",b"\0\0\x34\x12")):
                p=subprocess.run([str(EXE),"48000","1",fmt,"240","--probe",d+"/stat"],
                                 input=pcm*4800, capture_output=True, timeout=3)
                self.assertEqual(p.returncode,0)
                self.assertEqual(p.stdout[4000:4004],b"\x34\x12\x34\x12")

if __name__ == "__main__":
    unittest.main()
