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

def lka_session(host):
    status = exchange(host, "/api/car/status")
    settings = status.get("adas") or {}
    if (status.get("ecu_online") is not True or status.get("requested_mode") != "MANUAL"
        or settings.get("ready") is not True or settings.get("pending") is not False
        or settings.get("lka") is not True or settings.get("protocol") != 2
        or settings.get("aeb_confirmed") is not True
        or type(settings.get("lka_generation")) is not int):
        raise OSError("LKA session unavailable")
    return settings["lka_generation"]
