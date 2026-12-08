"""Foreground camera/video input, no automatic core process."""
import threading,time
from queue import Queue,Empty,Full
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh

class Camera:
    def __init__(self):
        self.stop=threading.Event()
        self.frames=Queue(1)
        self.events=Queue()
        self.thread=None
    def start(self):
        if self.thread and self.thread.is_alive(): return
        self.stop.clear()
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()
    def _run(self):
        while not self.stop.is_set():
            thu_nhan_hinh_anh(self.stop,self.frames,self.events)
            self.stop.wait(1)
    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=.4)
    def latest(self):
        try:return self.frames.get_nowait()
        except Empty:return None
