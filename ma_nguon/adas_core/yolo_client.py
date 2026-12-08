"""Research-window client for the single inference worker."""
import threading
import uuid

from .client import IPC_ERRORS, ensure, request, state
from .service_images import encode
import json


class RemoteWorker:
    def __init__(self, _model_path):
        self.lock = threading.Condition()
        self.pending = None
        self.result = None
        self.error = ''
        self.closed = False
        threading.Thread(target=self.run, daemon=True).start()

    def submit(self, rgb, *, source=None):
        with self.lock:
            self.pending = source, rgb.copy()
            self.result = None
            self.error = ''
            self.lock.notify()

    def stop(self):
        with self.lock:
            self.closed = True
            self.lock.notify_all()

    def snapshot(self):
        with self.lock:
            return self.result, self.error

    def run(self):
        try:
            ensure()
        except IPC_ERRORS as error:
            with self.lock:
                self.error = str(error)
            return
        while True:
            with self.lock:
                self.lock.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                source, rgb = self.pending
                self.pending = None
            key = '/offline/' + uuid.uuid4().hex
            try:
                for attempt in range(20):
                    try:
                        state()
                    except IPC_ERRORS:
                        with self.lock:
                            if self.lock.wait_for(lambda: self.closed or self.pending is not None, timeout=.15):
                                break
                        if attempt == 19:
                            raise OSError('ADAS Core chưa khởi động.')
                    else:
                        break
                with self.lock:
                    if self.closed or self.pending is not None:
                        continue
                request(key, encode(rgb), timeout=2.)
                while True:
                    with self.lock:
                        changed = self.lock.wait_for(lambda: self.closed or self.pending is not None, timeout=.075)
                    if changed:
                        request(key, b'cancel')
                        break
                    data = json.loads(request(key, b'get'))
                    if data['status'] in ('ready', 'error'):
                        with self.lock:
                            self.error = data.get('error', '')
                            if not self.error:
                                self.result = source, rgb, data['detections'], data['ms'], data['device']
                        break
            except IPC_ERRORS as error:
                with self.lock:
                    self.error = str(error)
