"""Tool 2 - FCW (Forward Collision Warning): standalone foreground tool with YOLO."""
import gc
import http.client
import json
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog
from pathlib import Path

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2
from PIL import Image, ImageTk

from adas_core.perf_logger import PerfCsvLogger
from tool_camera import Camera
from adas_core.tool_protocol import pairing_key, exchange


MODEL_PATH = Path(__file__).resolve().parent / "model" / "autonomous_vehicle.pt"
DEFAULTS = {
    "cyd_host": "192.168.1.196",
    "conf_thr": 0.45,
    "risk_x_min": 0.25,
    "risk_x_max": 0.75,
    "risk_y_min": 0.45,
    "stale_ms": 600,
}


def select_device() -> str:
    """Auto-select CUDA if available and compatible, else CPU."""
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0"
    except Exception:
        pass
    return "cpu"


def evaluate_fcw_risk(boxes, frame_w: int, frame_h: int, stm32_dist_cm: float | None = None) -> tuple[str, int]:
    """Distinguish object detection from collision risk in forward zone."""
    in_zone = 0
    for x1, y1, x2, y2 in boxes:
        cx = 0.5 * (x1 + x2) / max(1, frame_w)
        by = y2 / max(1, frame_h)
        if DEFAULTS["risk_x_min"] <= cx <= DEFAULTS["risk_x_max"] and by >= DEFAULTS["risk_y_min"]:
            in_zone += 1

    if in_zone == 0:
        return "SAFE", 0
    if stm32_dist_cm is not None and 0 < stm32_dist_cm <= 45.0:
        return "DANGER", in_zone
    return "WARNING", in_zone


class FCWWindow(tk.Tk):
    """Tkinter UI for Tool 2 - FCW."""

    def __init__(self):
        super().__init__()
        self.title("Tool 2 - FCW (Forward Collision Warning)")
        self.geometry("960x640")
        self._stop = False
        self._mode = tk.StringVar(value="real")
        self._video_path = ""
        self._cap = None
        self._cam = None
        self._device = select_device()
        self._use_cuda = self._device.startswith("cuda")
        self._model = None
        self._logger = PerfCsvLogger("FCW")
        self._last_warn_sent = ""
        self._adas_key = None
        self._network_error = ''
        self._last_real = False

        top = tk.Frame(self)
        top.pack(fill="x", padx=8, pady=6)
        tk.Label(top, text="Che do:").pack(side="left")
        for val, lbl in [
            ("video", "1. Test Video"),
            ("screen_cam", "2. Test Camera"),
            ("real", "3. Thuc te"),
        ]:
            tk.Radiobutton(
                top, text=lbl, variable=self._mode, value=val, command=self._on_mode_change
            ).pack(side="left", padx=4)
        tk.Button(top, text="Chon Video", command=self._pick_video).pack(side="left", padx=6)

        self._status = tk.Label(self, text=f"Khoi tao YOLO ({self._device})...", anchor="w")
        self._status.pack(fill="x", padx=8)
        self._canvas = tk.Label(self, bg="#111")
        self._canvas.pack(fill="both", expand=True, padx=8, pady=8)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._load_model()
        self._on_mode_change()
        self.after(30, self._tick)

    def _load_model(self):
        from ultralytics import YOLO
        self._model = YOLO(str(MODEL_PATH))

    def _pick_video(self):
        p = filedialog.askopenfilename(
            title="Chon video test FCW",
            filetypes=[("Video files", "*.mp4 *.avi *.mov *.mkv"), ("All", "*.*")],
        )
        if p:
            self._video_path = p
            self._mode.set("video")
            self._on_mode_change()

    def _release_sources(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        if self._cam is not None:
            self._cam.close()
            self._cam = None

    def _on_mode_change(self):
        if self._last_real:
            self._send_cyd_warning('CLEAR')
        self._release_sources()
        m = self._mode.get()
        self._last_real = m == 'real'
        if m == "video":
            if self._video_path:
                self._cap = cv2.VideoCapture(self._video_path)
        else:
            self._cam = Camera()
            self._cam.start()

    def _fetch_stm32_dist_cm(self) -> float | None:
        try:
            data = exchange(DEFAULTS["cyd_host"], "/api/car/status")
            distance = data.get("distance_cm")
            if data.get("ecu_online") is True and data.get("radar_clear") is False and type(distance) in (int,float) and 2 <= distance <= 400:
                return float(distance)
        except Exception:
            pass
        return None

    def _send_cyd_warning(self, state: str):
        now = time.monotonic()
        if state == self._last_warn_sent and now - getattr(self, "_last_warn_at", 0) < .2:
            return 0.0
        t0 = time.perf_counter_ns()
        try:
            self._adas_key = self._adas_key or pairing_key()
            exchange(DEFAULTS["cyd_host"], "/api/adas/fcw",
                     {"state": state, "active": state in ("WARNING", "DANGER")}, self._adas_key)
            self._last_warn_sent = state
            self._last_warn_at = now
            self._network_error = ""
        except Exception as exc:
            self._network_error = str(exc)
        return (time.perf_counter_ns() - t0) / 1e6

    def _tick(self):
        if self._stop:
            return
        frame = None
        age_ms = 0.0
        m = self._mode.get()
        if m == "video" and self._cap is not None:
            ok, f = self._cap.read()
            if not ok:
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, f = self._cap.read()
            if ok:
                frame = f
        elif self._cam is not None:
            sample = self._cam.latest()
            if sample is not None:
                image, camera_fps, ts = sample
                f = cv2.cvtColor(__import__('numpy').asarray(image), cv2.COLOR_RGB2BGR)
                age_ms = (time.monotonic() - ts) * 1000.0
                if age_ms <= DEFAULTS["stale_ms"]:
                    frame = f

        if frame is not None and self._model is not None:
            t0 = time.perf_counter_ns()
            results = self._model.predict(
                frame, conf=DEFAULTS["conf_thr"], device=self._device, verbose=False
            )
            infer_ms = (time.perf_counter_ns() - t0) / 1e6
            vis = frame.copy()
            h, w = vis.shape[:2]
            boxes_xyxy = []
            for r in results:
                for b in r.boxes:
                    x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
                    conf = float(b.conf[0])
                    cls_id = int(b.cls[0])
                    label = self._model.names.get(cls_id, str(cls_id))
                    boxes_xyxy.append((x1, y1, x2, y2))
                    cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 200, 255), 2)
                    cv2.putText(
                        vis,
                        f"{label} {conf:.2f}",
                        (x1, max(18, y1 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 200, 255),
                        2,
                    )

            stm32_dist = self._fetch_stm32_dist_cm() if m == "real" else None
            state, in_zone = evaluate_fcw_risk(boxes_xyxy, w, h, stm32_dist_cm=stm32_dist)
            proc_fps = 1000.0 / max(1.0, infer_ms)
            lat_ms = self._send_cyd_warning(state if age_ms + infer_ms <= 600 else "CLEAR") if m == "real" else 0.0
            self._logger.log(
                mode=m,
                proc_fps=proc_fps,
                infer_ms=infer_ms,
                frame_age_ms=age_ms,
                http_latency_ms=lat_ms,
                conn_state=(self._network_error or "ACK") if m == "real" else "LOCAL_TEST",
                warn_state=state,
                use_cuda=self._use_cuda,
            )
            self._status.config(
                text=f"Mode: {m} | Dev: {self._device} | FCW: {state} (zone={in_zone}) | FPS: {proc_fps:.1f} | {infer_ms:.1f} ms"
            )
            rgb = cv2.cvtColor(cv2.resize(vis, (880, 500)), cv2.COLOR_BGR2RGB)
            img = ImageTk.PhotoImage(Image.fromarray(rgb))
            self._canvas.configure(image=img)
            self._canvas.image = img
        else:
            if m == "real": self._send_cyd_warning("CLEAR")
            self._status.config(text=f"Mode: {m} | Cho du lieu camera/video...")

        self.after(20, self._tick)

    def _on_close(self):
        self._stop = True
        if self._last_real: self._send_cyd_warning("CLEAR")
        self._release_sources()
        self._model = None
        gc.collect()
        if self._use_cuda:
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass
        self.destroy()


def main():
    app = FCWWindow()
    app.mainloop()


if __name__ == "__main__":
    main()
