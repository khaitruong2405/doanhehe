"""Worker chạy YOLO trên luồng nền (tự chọn GPU CUDA nếu có, không chặn LKA/GUI)."""
import threading
import time
from pathlib import Path
from collections import deque


class YoloWorker:
    def __init__(self, model_path: str | Path, conf: float = 0.30, *, imgsz=None, half=False):
        self.model_path = str(model_path)
        self.conf = float(conf)
        self.imgsz=imgsz
        self.half=bool(half)
        self._completed=deque(maxlen=512)
        self._lock = threading.Condition()
        self._pending = None
        self._result = None
        self._stopping = False
        self._detections = []
        self._ms = 0.0
        self._device = "unknown"
        self._error = ""
        self._thread = threading.Thread(target=self._run, name="adas-yolo", daemon=True)
        self._thread.start()

    def submit(self, rgb, *, source=None):
        if rgb is None:
            return
        with self._lock:
            if not self._stopping:
                self._pending = (source, rgb.copy())
                self._lock.notify()

    def discard_pending(self):
        with self._lock:
            self._pending = None

    def latest(self):
        with self._lock:
            return list(self._detections), self._ms, self._device, self._error

    def snapshot(self):
        """Return a completed result paired with its exact input frame."""
        with self._lock:
            return self._result, self._error

    def throughput(self):
        now=time.monotonic()
        with self._lock:
            times=[t for t in self._completed if now-t<=2.0]
        return (len(times)-1)/(times[-1]-times[0]) if len(times)>1 else 0.0

    def stop(self):
        with self._lock:
            self._stopping = True
            self._pending = None
            self._lock.notify_all()

    def _run(self):
        try:
            import torch
            from ultralytics import YOLO
            device = 0 if torch.cuda.is_available() else "cpu"
            self._device = f"GPU ({torch.cuda.get_device_name(0)})" if device == 0 else "CPU"
            model = YOLO(self.model_path)
        except Exception as exc:
            with self._lock:
                self._error = f"Chưa sẵn sàng YOLO: {exc}"
                self._stopping = True
                self._pending = None
            return

        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._stopping or self._pending is not None)
                if self._stopping:
                    return
                source, frame = self._pending
                self._pending = None
            t0 = time.monotonic()
            try:
                options=dict(conf=self.conf,device=device,verbose=False)
                if self.imgsz is not None: options['imgsz']=self.imgsz
                if self.half and device==0: options['half']=True
                res = model.predict(frame[:, :, ::-1].copy(), **options)
                dets = []
                if res:
                    r0 = res[0]
                    names = r0.names or {}
                    for b in r0.boxes:
                        cls_id = int(b.cls[0])
                        dets.append({
                            "label": names.get(cls_id, str(cls_id)),
                            "conf": float(b.conf[0]),
                            "xyxy": [int(v) for v in b.xyxy[0].tolist()],
                        })
                with self._lock:
                    self._completed.append(time.monotonic())
                    self._detections = dets
                    self._ms = (time.monotonic() - t0) * 1000.0
                    self._result = (source, frame, dets, self._ms, self._device)
                    self._error = ""
            except Exception as exc:
                with self._lock:
                    self._result = None
                    self._error = str(exc)
