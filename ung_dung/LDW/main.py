"""Tool 1 - LDW (Lane Departure Warning): standalone foreground tool."""
import http.client
import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog
from pathlib import Path
import uuid

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
for _base in ("mang_chung", "1_bat_tool"):
    _path = str(Path(__file__).resolve().parents[2] / _base)
    if _path not in sys.path: sys.path.insert(0, _path)

if not __package__: __package__ = "ung_dung.LDW"

import cv2
import numpy as np
from PIL import Image, ImageTk

from adas_core.perf_logger import PerfCsvLogger
from tool_camera import Camera
from adas_core.tool_protocol import pairing_key, exchange


DEFAULTS = {
    "cyd_host": "192.168.1.196",
    "canny_low": 60,
    "canny_high": 160,
    "roi_top_pct": 55,
    "depart_thresh_pct": 18,
    "stale_ms": 600,
}


def detect_lanes_ldw(frame_bgr: np.ndarray, cfg: dict) -> tuple[np.ndarray, dict]:
    """Detect left/right lane boundaries and lane departure using OpenCV."""
    t0 = time.perf_counter_ns()
    h, w = frame_bgr.shape[:2]
    vis = frame_bgr.copy()

    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, int(cfg["canny_low"]), int(cfg["canny_high"]))

    roi_y = int(h * max(20, min(85, int(cfg["roi_top_pct"]))) / 100.0)
    mask = np.zeros_like(edges)
    poly = np.array([[(0, h), (0, roi_y), (w, roi_y), (w, h)]], dtype=np.int32)
    cv2.fillPoly(mask, poly, 255)
    masked = cv2.bitwise_and(edges, mask)

    lines = cv2.HoughLinesP(
        masked, rho=1, theta=np.pi / 180, threshold=35, minLineLength=30, maxLineGap=25
    )

    left_x, right_x = [], []
    if lines is not None:
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            if abs(x2 - x1) < 2:
                continue
            slope = (y2 - y1) / (x2 - x1)
            if abs(slope) < 0.35:
                continue
            xm = 0.5 * (x1 + x2)
            if slope < 0 and xm < w * 0.55:
                left_x.append(xm)
                cv2.line(vis, (x1, y1), (x2, y2), (255, 180, 0), 2)
            elif slope > 0 and xm > w * 0.45:
                right_x.append(xm)
                cv2.line(vis, (x1, y1), (x2, y2), (0, 220, 255), 2)

    has_left = len(left_x) > 0
    has_right = len(right_x) > 0
    state = "NO_LANE"
    offset_pct = 0.0

    if has_left and has_right:
        lx = float(np.mean(left_x))
        rx = float(np.mean(right_x))
        lane_center = 0.5 * (lx + rx)
        lane_w = max(20.0, rx - lx)
        car_center = 0.5 * w
        offset_pct = ((car_center - lane_center) / (0.5 * lane_w)) * 100.0
        thr = float(cfg["depart_thresh_pct"])
        if offset_pct < -thr:
            state = "DEPART_LEFT"
        elif offset_pct > thr:
            state = "DEPART_RIGHT"
        else:
            state = "CENTER"
        cv2.line(vis, (int(lane_center), h), (int(lane_center), roi_y), (0, 255, 0), 2)
        cv2.line(vis, (int(car_center), h), (int(car_center), h - 40), (0, 0, 255), 2)

    color = (0, 255, 0) if state == "CENTER" else (0, 0, 255)
    cv2.putText(
        vis,
        f"LDW: {state} ({offset_pct:+.1f}%)",
        (10, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        color,
        2,
    )
    dt_ms = (time.perf_counter_ns() - t0) / 1e6
    return vis, {"state": state, "offset_pct": offset_pct, "ms": dt_ms}


class LDWWindow(tk.Tk):
    """Tkinter UI for Tool 1 - LDW."""

    def __init__(self):
        super().__init__()
        self.title("Tool 1 - LDW (Lane Departure Warning)")
        self.geometry("960x640")
        self._stop = False
        self._mode = tk.StringVar(value="real")
        self._video_path = ""
        self._cap = None
        self._cam = None
        self._logger = PerfCsvLogger("LDW")
        self._last_warn_sent = ""
        self._client_id = uuid.uuid4().hex
        self._seq = 0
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

        self._status = tk.Label(self, text="Khoi tao...", anchor="w")
        self._status.pack(fill="x", padx=8)
        self._canvas = tk.Label(self, bg="#111")
        self._canvas.pack(fill="both", expand=True, padx=8, pady=8)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._on_mode_change()
        self.after(30, self._tick)

    def _pick_video(self):
        p = filedialog.askopenfilename(
            title="Chon video test LDW",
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

    def _send_cyd_warning(self, state: str, age_ms: float = 0.0):
        state_map = {
            "DEPART_LEFT": "LEFT",
            "DEPART_RIGHT": "RIGHT",
            "CENTER": "OK",
            "NO_LANE": "LOST",
            "CLEAR": "LOST",
        }
        voice_state = state_map.get(state, "LOST")
        if age_ms > 320:
            voice_state = "LOST"
            age_ms = 0
        if voice_state == self._last_warn_sent and voice_state in ("OK", "LOST"):
            return 0.0
        t0 = time.perf_counter_ns()
        self._seq += 1
        clamped_age = max(0, min(320, int(round(age_ms))))
        try:
            self._adas_key = self._adas_key or pairing_key()
            exchange(DEFAULTS["cyd_host"], "/api/voice", {
                "protocol": 1, "action": "ldw", "state": voice_state,
                "observed_age_ms": clamped_age, "sequence": self._seq,
                "client_id": self._client_id,
            }, self._adas_key)
            self._last_warn_sent = voice_state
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

        if frame is not None:
            vis, info = detect_lanes_ldw(frame, DEFAULTS)
            proc_fps = 1000.0 / max(1.0, info["ms"])
            lat_ms = self._send_cyd_warning(info["state"], age_ms + info["ms"]) if m == "real" else 0.0
            self._logger.log(
                mode=m,
                proc_fps=proc_fps,
                infer_ms=info["ms"],
                frame_age_ms=age_ms,
                http_latency_ms=lat_ms,
                conn_state=(self._network_error or "ACK") if m == "real" else "LOCAL_TEST",
                warn_state=info["state"],
            )
            self._status.config(
                text=f"Mode: {m} | State: {info['state']} | FPS: {proc_fps:.1f} | {info['ms']:.1f} ms"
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
        self.destroy()


def main():
    import os
    os.environ["ADAS_CAMERA_PROFILE"] = "LDW"
    from hieu_chinh_va_day_lai.giao_dien_roi_dong import main as original_ui
    original_ui()


if __name__ == "__main__":
    main()
