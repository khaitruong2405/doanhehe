"""Local CYD pairing configuration. No default secret."""
import json
import os
from pathlib import Path
import http.client

def pairing_key():
    key = os.environ.get("ADAS_KEY")
    if not key:
        path = Path(__file__).resolve().parents[2] / "mang_chung/config/gateway.local.json"
        key = json.loads(path.read_text(encoding="utf-8-sig"))["token"]
    if not isinstance(key, str) or not 1 <= len(key) <= 64 or any(c in key for c in "\r\n"):
        raise ValueError("Invalid CYD pairing key")
    return key

def exchange(host, path, payload=None, key=None):
    conn = http.client.HTTPConnection(host, timeout=.35)
    try:
        headers = {"Content-Type": "application/json", "Connection": "close"}
        if key: headers["X-ADAS-Key"] = key
        conn.request("GET" if payload is None else "POST", path,
                     None if payload is None else json.dumps(payload), headers)
        response = conn.getresponse()
        raw = response.read(8193)
        if response.status != 200 or len(raw) > 8192:
            raise OSError(f"CYD HTTP {response.status}")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise OSError("CYD ACK invalid")
        return data
    finally:
        conn.close()

def lka_session_reasons(status):
    """Read-only diagnostics; every original session gate remains mandatory."""
    settings = status.get("adas")
    if not isinstance(settings, dict):
        settings = {}
    reasons = []
    if status.get("ecu_online") is not True:
        reasons.append("ECU_OFFLINE")
    if status.get("requested_mode") != "MANUAL":
        reasons.append("NOT_MANUAL")
    if settings.get("ready") is not True:
        reasons.append("ADAS_NOT_READY")
    if settings.get("pending") is not False:
        reasons.append("FEATURE_SYNC_PENDING_OR_UNKNOWN")
    if settings.get("lka") is not True:
        reasons.append("CYD_LKA_OFF_OR_UNKNOWN")
    if settings.get("protocol") != 2:
        reasons.append("PROTOCOL_MISMATCH")
    if settings.get("aeb_confirmed") is not True:
        reasons.append("FEATURE_STATE_UNCONFIRMED")
    generation = settings.get("lka_generation")
    if type(generation) is not int or not 0 <= generation <= 0xffffffff:
        reasons.append("GENERATION_INVALID")
    return reasons


def lka_session(host):
    status = exchange(host, "/api/car/status")
    reasons = lka_session_reasons(status)
    if reasons:
        raise OSError("LKA session: " + " | ".join(reasons))
    return status["adas"]["lka_generation"]
