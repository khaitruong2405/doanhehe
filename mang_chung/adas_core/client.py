"""Local IPC for all ADAS windows. Only the Core connects to the devices."""
from .paths import LOGS
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from io import BytesIO

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
PORT = 38473
IPC_ERRORS = (OSError, ValueError, http.client.HTTPException)
_start_lock = threading.Lock()
_last_launch = 0.


def request(path, body=None, timeout=.45):
    conn = http.client.HTTPConnection('127.0.0.1', PORT, timeout=timeout)
    try:
        conn.request('GET' if body is None else 'POST', path, body,
                     {'X-ADAS-Local': 'core-v1', 'Connection': 'close'})
        response = conn.getresponse()
        data = response.read(9 * 1024 * 1024)
        if response.status != 200:
            raise OSError(data.decode('utf-8', errors='replace'))
        return data
    finally:
        conn.close()


def state():
    current = json.loads(request('/state'))
    if current.get('project') != str(ROOT):
        raise ValueError('Cổng ADAS Core đang do bản dự án khác sử dụng.')
    return current


def ensure():
    global _last_launch
    with _start_lock:
        try:
            state()
        except (OSError, http.client.HTTPException):
            if time.monotonic()-_last_launch < 2.:
                return
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8:backslashreplace'
            env['PYTHONIOENCODING'] = 'utf-8:backslashreplace'
            env['PYTHONPATH'] = os.pathsep.join(map(str, (
                ROOT / '1_bat_tool', ROOT / 'mang_chung', ROOT)))
            run_dir = LOGS
            run_dir.mkdir(parents=True,exist_ok=True)
            with (run_dir / 'adas_core.log').open('ab') as log:
                subprocess.Popen([sys.executable, '-m', 'adas_core.service'],
                                 cwd=run_dir, env=env, stdout=log, stderr=log,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                 start_new_session=os.name != 'nt')
            _last_launch = time.monotonic()


def command(path, **data):
    state()
    return json.loads(request(path, json.dumps(data).encode()))


def picture(kind, stamp=0.):
    payload = request(f'/image/{kind}?since={stamp}')
    header, data = payload.split(b'\n', 1)
    return json.loads(header), Image.open(BytesIO(data)).convert('RGB')


def subscribe(stop, frames, messages, _direct=None):
    from hieu_chinh_va_day_lai.hinh_anh.camera_chung import latest
    try:
        ensure()
    except IPC_ERRORS as error:
        messages.put(('loi', str(error)))
        return
    stamp = 0.
    emitted = {}
    last_error = ''
    failures = 0
    while not stop.wait(.10):
        try:
            meta, image = picture('raw', stamp)
            stamp = meta['stamp']
            latest(frames, (image, meta['fps'], stamp))
            for key in ('ip', 'cyd_ip'):
                if key not in emitted or emitted[key] != meta.get(key):
                    emitted[key] = meta.get(key)
                    messages.put((key, emitted[key]))
            last_error = ''
            failures = 0
        except IPC_ERRORS:
            if failures % 15 == 0:
                try:
                    s = state()
                    error = s.get('camera_error', '')
                except IPC_ERRORS as exc:
                    error = 'Chờ ADAS Core'
                    if failures and failures % 90 == 0:
                        try:
                            ensure()
                        except IPC_ERRORS:
                            pass
                if error and error != last_error:
                    messages.put(('loi', error))
                    last_error = error
            failures += 1


def watch_state(stop, callback):
    try:
        ensure()
    except IPC_ERRORS:
        callback({})
    while not stop.wait(.2):
        try:
            snapshot = state()
        except IPC_ERRORS:
            snapshot = {}
        callback(snapshot)

# ADAS_CORE_WEB_RELIABILITY_V2
