import importlib.util
import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from http.server import ThreadingHTTPServer

SPEC = importlib.util.spec_from_file_location(
    "zero_tv_remote", Path(__file__).with_name("server.py"))
remote = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(remote)


class RemoteApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        remote.STATE = root
        remote.TOKEN_FILE = root / "remote-token"
        remote.PAIR_FILE = root / "pairing-code"
        remote.PAIR_CODE = "123456"
        remote.ACTIONS.clear()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), remote.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.conn = HTTPConnection("127.0.0.1", self.server.server_port)

    def tearDown(self):
        self.conn.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, method, path, body=None, token=None, origin=None):
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        if origin:
            headers["Origin"] = origin
        self.conn.request(method, path,
                          body=json.dumps(body).encode() if body is not None else None,
                          headers=headers)
        response = self.conn.getresponse()
        payload = response.read()
        return response.status, json.loads(payload) if payload else {}

    def test_status_reports_unpaired(self):
        status, body = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(body["paired"])

    def test_pairing_code_is_one_time_and_returns_token(self):
        status, body = self.request("POST", "/api/pair", {"code": "123456"})
        self.assertEqual(status, 200)
        self.assertTrue(body["paired"])
        self.assertTrue(remote.TOKEN_FILE.exists())
        status, _ = self.request("POST", "/api/pair", {"code": "123456"})
        self.assertEqual(status, 403)

    def test_one_tap_pairing_uses_pending_local_code(self):
        status, body = self.request("POST", "/api/pair", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["paired"])
        self.assertTrue(remote.TOKEN_FILE.exists())

    def test_ui_heartbeat_requires_pairing_token(self):
        status, _ = self.request("POST", "/api/ui/heartbeat", {})
        self.assertEqual(status, 401)
        remote.private_write(remote.TOKEN_FILE, "test-token")
        status, body = self.request("POST", "/api/ui/heartbeat", {}, token="test-token")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertLess(time.monotonic() - remote.UI_LAST_SEEN, 1)

    def test_action_requires_token_and_allowlist(self):
        remote.private_write(remote.TOKEN_FILE, "test-token")
        status, _ = self.request("POST", "/api/actions", {"action": "home"})
        self.assertEqual(status, 401)
        status, body = self.request("POST", "/api/actions",
                                    {"action": "home"}, token="test-token")
        self.assertEqual(status, 202)
        self.assertEqual(body["accepted"], True)
        status, _ = self.request("POST", "/api/actions",
                                 {"action": "run_shell"}, token="test-token")
        self.assertEqual(status, 400)

    def test_cross_origin_post_is_rejected(self):
        status, _ = self.request("POST", "/api/pair", {"code": "123456"},
                                 origin="http://attacker.invalid")
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
