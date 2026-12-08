"""Poll IPC in a worker so Tk never waits for the camera or CYD."""
import threading
import time

from .client import IPC_ERRORS, ensure, picture, state


class Feed:
    def __init__(self, kinds):
        self.kinds = tuple(kinds)
        self.stop = threading.Event()
        self.data = {}
        self.images = {}
        self.error = ''
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        retry = 0.
        while not self.stop.wait(.04):
            try:
                data = state()
                self.data = data
                self.error = ''
            except IPC_ERRORS as error:
                self.data = {}
                self.images = {}
                self.error = str(error)
                now = time.monotonic()
                if now >= retry:
                    retry = now + 3.
                    try:
                        ensure()
                    except IPC_ERRORS:
                        pass
                continue
            current = data.get('images', {})
            for kind in self.kinds:
                next_meta = current.get(kind)
                if next_meta is None:
                    self.images.pop(kind, None)
                    continue
                previous = self.images.get(kind)
                stamp = previous[0]['stamp'] if previous else 0.
                if stamp < next_meta['stamp']:
                    try:
                        self.images[kind] = picture(kind, stamp)
                    except IPC_ERRORS:
                        pass

    def image(self, kind, ttl=.8):
        pair = self.images.get(kind)
        if not pair or not 0 <= time.monotonic()-pair[0]['stamp'] <= ttl:
            return None
        if pair[0]['test'] != self.data.get('screen'):
            return None
        return pair

    def close(self):
        self.stop.set()
