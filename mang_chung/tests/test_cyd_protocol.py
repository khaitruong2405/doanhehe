"""HTTP protocol integration tests against a mock ESP32-CYD server."""
import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
from http.server import BaseHTTPRequestHandler, HTTPServer
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT.parent / "mang_chung"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ung_dung.LKA.main import LKAWindow

VALID_KEY = "test-adas-key-2026"


class MockCYDHandler(BaseHTTPRequestHandler):
    last_ldw_seq = 0
    last_fcw_state = None
    last_assist = None

    def log_message(self, format, *args):
        pass

    def _check_auth(self):
        return self.headers.get("X-ADAS-Key") == VALID_KEY

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        if not self._check_auth():
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"Pairing required")
            return

        body = json.loads(raw.decode("utf-8"))

        if self.path == "/api/voice":
            cid = body.get("client_id", "")
            seq = body.get("sequence", 0)
            age = body.get("observed_age_ms", -1)
            st = body.get("state", "")
            ok = (
                body.get("protocol") == 1
                and body.get("action") == "ldw"
                and st in ("LEFT", "RIGHT", "OK", "LOST")
                and isinstance(age, int)
                and 0 <= age <= 320
                and isinstance(seq, int)
                and seq > MockCYDHandler.last_ldw_seq
                and len(cid) == 32
                and all(c in "0123456789abcdef" for c in cid)
            )
            if not ok:
                self.send_response(400)
                self.end_headers()
                return
            MockCYDHandler.last_ldw_seq = seq
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return

        if self.path == "/api/adas/fcw":
            if "state" not in body or not isinstance(body.get("active"), bool):
                self.send_response(400)
                self.end_headers()
                return
            MockCYDHandler.last_fcw_state = (body["state"], body["active"])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return

        if self.path == "/api/car/assist_trim":
            enabled = body.get("enabled")
            valid = body.get("valid")
            trim = body.get("trim")
            if not isinstance(enabled, bool) or not isinstance(valid, bool) or not isinstance(trim, int):
                self.send_response(400)
                self.end_headers()
                return
            if enabled and not isinstance(body.get("generation"), int):
                self.send_response(400)
                self.end_headers()
                return
            MockCYDHandler.last_assist = body
            self.send_response(200)
            self.end_headers()
            reply = {
                "ok": True,
                "enabled": enabled,
                "valid": valid,
                "trim": trim,
                "blocked": False,
                "active": enabled and valid,
                "cyd_cmd_left": 0,
                "cyd_cmd_right": 0,
            }
            self.wfile.write(json.dumps(reply).encode("utf-8"))
            return

        self.send_response(404)
        self.end_headers()


class TestCYDProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), MockCYDHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_auth_rejected_without_key(self):
        cn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.0)
        cn.request("POST", "/api/adas/fcw", '{"state":"WARNING","active":true}', {"Content-Type": "application/json"})
        resp = cn.getresponse()
        resp.read()
        cn.close()
        self.assertEqual(resp.status, 403)

    def test_ldw_voice_protocol(self):
        cn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.0)
        payload = json.dumps({
            "protocol": 1,
            "action": "ldw",
            "state": "LEFT",
            "observed_age_ms": 25,
            "sequence": 1,
            "client_id": uuid.uuid4().hex,
        })
        cn.request("POST", "/api/voice", payload, {"Content-Type": "application/json", "X-ADAS-Key": VALID_KEY})
        resp = cn.getresponse()
        resp.read()
        cn.close()
        self.assertEqual(resp.status, 200)

    def test_fcw_protocol(self):
        cn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.0)
        payload = json.dumps({"state": "DANGER", "active": True})
        cn.request("POST", "/api/adas/fcw", payload, {"Content-Type": "application/json", "X-ADAS-Key": VALID_KEY})
        resp = cn.getresponse()
        resp.read()
        cn.close()
        self.assertEqual(resp.status, 200)
        self.assertEqual(MockCYDHandler.last_fcw_state, ("DANGER", True))

    def test_lka_assist_trim_with_key_and_generation(self):
        reply = LKAWindow._post_assist(
            f"127.0.0.1:{self.port}", enabled=True, valid=True, trim=4, adas_key=VALID_KEY, generation=7
        )
        self.assertTrue(reply["ok"])
        self.assertEqual(MockCYDHandler.last_assist["generation"], 7)

        reply_off = LKAWindow._post_assist(
            f"127.0.0.1:{self.port}", enabled=False, valid=False, trim=0, adas_key=VALID_KEY, generation=0
        )
        self.assertTrue(reply_off["ok"])
        self.assertFalse(reply_off["enabled"])


if __name__ == "__main__":
    unittest.main()


class TestLKASessionDiagnostics(unittest.TestCase):
    def setUp(self):
        self.status = {
            "ok": True, "ecu_online": True, "requested_mode": "MANUAL",
            "adas": {"ready": True, "pending": False, "lka": True,
                     "protocol": 2, "aeb_confirmed": True, "lka_generation": 7},
        }

    def test_valid_session(self):
        from unittest.mock import patch
        from adas_core.tool_protocol import lka_session
        with patch("adas_core.tool_protocol.exchange", return_value=self.status):
            self.assertEqual(lka_session("mock"), 7)

    def test_each_gate_rejects(self):
        from unittest.mock import patch
        from adas_core.tool_protocol import lka_session
        from copy import deepcopy
        cases = [
            (None, "ecu_online", False, "ECU_OFFLINE"),
            (None, "requested_mode", "AUTO", "NOT_MANUAL"),
            ("adas", "ready", False, "ADAS_NOT_READY"),
            ("adas", "pending", True, "FEATURE_SYNC_PENDING_OR_UNKNOWN"),
            ("adas", "lka", False, "CYD_LKA_OFF_OR_UNKNOWN"),
            ("adas", "protocol", 1, "PROTOCOL_MISMATCH"),
            ("adas", "aeb_confirmed", False, "FEATURE_STATE_UNCONFIRMED"),
            ("adas", "lka_generation", -1, "GENERATION_INVALID"),
            ("adas", "lka_generation", True, "GENERATION_INVALID"),
            ("adas", "lka_generation", 2**32, "GENERATION_INVALID"),
        ]
        for group, key, value, reason in cases:
            with self.subTest(reason=reason, value=value):
                status = deepcopy(self.status)
                (status[group] if group else status)[key] = value
                with patch("adas_core.tool_protocol.exchange", return_value=status):
                    with self.assertRaisesRegex(OSError, reason):
                        lka_session("mock")

    def test_multiple_reasons_and_malformed_adas(self):
        from adas_core.tool_protocol import lka_session_reasons
        self.status["ecu_online"] = False
        self.status["adas"] = []
        reasons = lka_session_reasons(self.status)
        self.assertIn("ECU_OFFLINE", reasons)
        self.assertIn("CYD_LKA_OFF_OR_UNKNOWN", reasons)
        self.assertIn("GENERATION_INVALID", reasons)
