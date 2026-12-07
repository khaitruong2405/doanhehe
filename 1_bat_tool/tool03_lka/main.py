"""Tool 3 - LKA (Lane Keeping Assist): steering-only assist; Web CYD retains motion authority."""
import http.client
from adas_core.tool_protocol import pairing_key, lka_session
import json
import os
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import cv2
import numpy as np
from PIL import Image, ImageTk
from tkinter import messagebox
from hieu_chinh_va_day_lai.hinh_anh.giao_dien_metric import BangHieuChinh
from hieu_chinh_va_day_lai.hinh_anh.bev_theo_cm import doc, _ban_do_chieu

from queue import Queue, Empty
from collections import deque
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh

DEFAULTS = {
    "top_w": 55, "top_y": 58, "bot_w": 92, "bot_y": 96,
    "white_thr": 160, "avg_frames": 10, "cyd_host": "192.168.1.196",
}


def _fit_photo(img_bgr, pw, ph):
    pw, ph = max(32, pw), max(24, ph)
    ih, iw = img_bgr.shape[:2]
    scale = min(pw / max(1, iw), ph / max(1, ih))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    rgb = cv2.cvtColor(cv2.resize(img_bgr, (nw, nh)), cv2.COLOR_BGR2RGB)
    return ImageTk.PhotoImage(Image.fromarray(rgb))


def process_lka_lane(frame_bgr, cfg, history):
    t0 = time.perf_counter_ns()
    h, w = frame_bgr.shape[:2]

    tw = cfg["top_w"] / 100.0 * w * 0.5
    bw = cfg["bot_w"] / 100.0 * w * 0.5
    ty = cfg["top_y"] / 100.0 * h
    by = cfg["bot_y"] / 100.0 * h
    cx = w * 0.5

    pts_src = np.float32([
        [cx - tw, ty], [cx + tw, ty],
        [cx - bw, by], [cx + bw, by],
    ])
    pts_dst = np.float32([[0, 0], [w, 0], [0, h], [w, h]])

    orig_vis = frame_bgr.copy()
    cv2.polylines(orig_vis, [np.int32([pts_src[0], pts_src[1], pts_src[3], pts_src[2]])], True, (0, 255, 0), 2)

    mat = cv2.getPerspectiveTransform(pts_src, pts_dst)
    warp = cv2.warpPerspective(frame_bgr, mat, (w, h))

    # Reference-style baseline: HSV threshold before perspective warp.
    # The existing White slider now controls HSV V, not HLS L.
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, int(cfg["white_thr"])), (179, 100, 255))
    roi_ok = 0 <= ty < by <= h and (by - ty) >= 4
    mask = cv2.warpPerspective(white, mat, (w, h), flags=cv2.INTER_NEAREST)

    def _hist_center(img_bin, min_per):
        col_sum = np.count_nonzero(img_bin, axis=0)
        max_v = int(np.max(col_sum))
        # Reject empty or very weak evidence, rather than fabricate a point.
        if max_v < 4:
            return None
        idx = np.flatnonzero(col_sum >= min_per * max_v)
        return float(np.mean(idx)) if idx.size else None

    mid_pt = _hist_center(mask[int(0.75 * h):, :], 0.5) if roi_ok else None
    base_pt = _hist_center(mask, 0.9) if roi_ok else None
    valid = mid_pt is not None and base_pt is not None
    raw_curve = (base_pt - mid_pt) if valid else None
    n = max(1, min(20, int(cfg.get("avg_frames", 10))))
    if valid:
        history.append(raw_curve)
        while len(history) > n:
            history.popleft()
        curve = float(np.mean(history))
    else:
        history.clear()
        curve = 0.0  # invalid; never sent as a valid trim

    res_vis = warp.copy()
    if valid:
        cv2.circle(res_vis, (int(mid_pt), int(0.87 * h)), 6, (0, 255, 255), -1)
        cv2.circle(res_vis, (int(base_pt), int(0.50 * h)), 6, (0, 255, 0), -1)
        cv2.line(res_vis, (int(mid_pt), int(0.87 * h)), (int(base_pt), int(0.50 * h)), (0, 255, 255), 2)
    cv2.putText(res_vis, f"Curve: {curve:+.1f}" if valid else "NO_LANE", (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255) if valid else (0, 100, 255), 2)

    dt_ms = (time.perf_counter_ns() - t0) / 1e6
    mask_bgr = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
    return orig_vis, mask_bgr, res_vis, {"valid": valid, "curve": curve, "raw_curve": raw_curve, "samples": len(history), "window": n, "ms": dt_ms}


class LKAWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Tool 3 – LKA")
        self.geometry("1280x620")
        self.configure(bg="#181a1f")
        self.cfg_path = Path(__file__).resolve().parents[2] / "data_chay" / "murtaza_cfg.json"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._frames = Queue(1)
        self._msgs = Queue()
        self._latest = None
        self._metric_raw = None
        self._metric_path = Path(__file__).resolve().parents[1] / 'cau_hinh' / 'cau_hinh_bev_cm.json'
        self._metric_window = None
        self._curve_history = deque(maxlen=20)
        self._history_cfg = None
        self.frame_id = 0
        self._assist_requested = False
        self._assist_reply = None
        self._assist_error = "Waiting for CYD"
        self._assist_reply_at = 0.0
        self._assist_wake = threading.Event()
        self._last_stamp = None

        init_cfg = dict(DEFAULTS)
        if self.cfg_path.is_file():
            try:
                init_cfg.update(json.loads(self.cfg_path.read_text(encoding="utf-8")))
            except Exception:
                pass
        self._cfg_snap = dict(init_cfg)
        self._cyd_host = str(init_cfg.get("cyd_host", DEFAULTS["cyd_host"])).strip()

        ctrl = tk.Frame(self, bg="#24272d", pady=4)
        ctrl.pack(fill="x")
        self.vars = {
            "top_w": tk.IntVar(value=init_cfg["top_w"]),
            "top_y": tk.IntVar(value=init_cfg["top_y"]),
            "bot_w": tk.IntVar(value=init_cfg["bot_w"]),
            "bot_y": tk.IntVar(value=init_cfg["bot_y"]),
            "white_thr": tk.IntVar(value=init_cfg["white_thr"]),
            "avg_frames": tk.IntVar(value=init_cfg["avg_frames"]),
        }
        for key, lbl, lo, hi, res in [
            ("top_w", "TopW%", 20, 95, 1), ("top_y", "TopY%", 20, 85, 1),
            ("bot_w", "BotW%", 40, 100, 1), ("bot_y", "BotY%", 70, 100, 1),
            ("white_thr", "White", 80, 240, 1), ("avg_frames", "Avg N", 1, 20, 1),
        ]:
            tk.Label(ctrl, text=lbl, bg="#24272d", fg="white").pack(side="left", padx=2)
            tk.Scale(ctrl, from_=lo, to=hi, resolution=res, orient="horizontal",
                     variable=self.vars[key], bg="#24272d", fg="white", length=70).pack(side="left")

        self.assist_var = tk.BooleanVar(value=False)
        tk.Checkbutton(ctrl, text="LKA Assist", variable=self.assist_var,
                       command=self._toggle_assist,
                       bg="#24272d", fg="#fbbf24", selectcolor="#14161a").pack(side="left", padx=4)
        tk.Button(ctrl, text="Mặc định", command=self.reset_cfg, bg="#475569", fg="white").pack(side="left", padx=4)
        tk.Button(ctrl, text="Lưu", command=self.save_cfg, bg="#2563eb", fg="white").pack(side="left", padx=4)
        tk.Button(ctrl, text='Hiệu chỉnh BEV cm', command=self._open_metric_calibration).pack(side='left', padx=4)
        tk.Button(ctrl, text='BEV cm', command=self._open_metric_preview).pack(side='left', padx=4)
        self.lbl_status = tk.Label(ctrl, text="Chờ camera trực tiếp...", bg="#24272d", fg="#8be3aa")
        self.lbl_status.pack(side="right", padx=8)

        grid = tk.Frame(self, bg="#14161a")
        grid.pack(fill="both", expand=True, padx=6, pady=6)
        grid.rowconfigure(0, weight=1)
        for c in range(3):
            grid.columnconfigure(c, weight=1)

        self.panels = []
        for c, title in enumerate(["1. Camera + Warp ROI", "2. BEV White Mask", "3. Histogram Curve"]):
            cell = tk.Frame(grid, bg="#1e2128", bd=1, relief="solid")
            cell.grid(row=0, column=c, sticky="nsew", padx=4, pady=4)
            cell.rowconfigure(1, weight=1)
            cell.columnconfigure(0, weight=1)
            tk.Label(cell, text=title, bg="#24272d", fg="white", anchor="w", padx=6, pady=2).grid(row=0, column=0, sticky="ew")
            lbl = tk.Label(cell, bg="#14161a")
            lbl.grid(row=1, column=0, sticky="nsew")
            self.panels.append(lbl)

        footer = tk.Frame(self, bg="#24272d")
        footer.pack(fill="x", padx=6, pady=(0, 6))
        tk.Label(footer, text="CYD IP:", bg="#24272d", fg="white").pack(side="left", padx=4)
        self.host_var = tk.StringVar(value=self._cyd_host)
        self.host_entry = tk.Entry(footer, textvariable=self.host_var, width=17)
        self.host_entry.pack(side="left")
        self.lbl_assist = tk.Label(footer, text="Assist OFF | PWM Applied: UNKNOWN",
                                   bg="#24272d", fg="#fbbf24", anchor="w")
        self.lbl_assist.pack(side="left", fill="x", expand=True, padx=8)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=thu_nhan_hinh_anh, args=(self._stop, self._frames, self._msgs), daemon=True).start()
        threading.Thread(target=self._worker, daemon=True).start()
        self._assist_thread = threading.Thread(target=self._assist_worker, daemon=True)
        self._assist_thread.start()
        self.after(30, self._ui_tick)

    def _metric_snapshot(self):
        # Calibration and preview are observation only; disarm local assist first.
        self.assist_var.set(False)
        self._toggle_assist()
        with self._lock:
            sample = self._metric_raw
        if sample is None or time.monotonic()-sample[1] > .5:
            messagebox.showwarning("BEV cm", "Chưa có ảnh camera mới.", parent=self)
            return None
        return sample[0].copy()

    def _open_metric_calibration(self):
        raw = self._metric_snapshot()
        if raw is None: return
        if self._metric_window is not None and self._metric_window.winfo_exists():
            self._metric_window.lift()
            return
        win = self._metric_window = tk.Toplevel(self)
        win.title("Tool 3 - Hiệu chỉnh BEV centimet")
        win.geometry("900x650")
        holder = tk.Frame(win)
        holder.pack(fill="both", expand=True)
        class Adapter:
            _root = win
            man_hinh = holder
            _cv_key = None
            _metric_enabled = False
            class Memory:
                def reset(self): pass
            _metric_memory = Memory()
            def _metric_close(self): win.destroy()
            def _dong_bo_doc(self): pass
            def ve_anh(self): pass
        BangHieuChinh(Adapter(), raw, self._metric_path)

    def _open_metric_preview(self):
        raw = self._metric_snapshot()
        if raw is None: return
        try:
            cfg = doc(self._metric_path)
            if list(raw.size) != cfg["size"]:
                raise ValueError("Độ phân giải không khớp hiệu chỉnh")
            _, mx, my, valid = _ban_do_chieu(json.dumps(cfg, sort_keys=True))
            frame = cv2.remap(np.asarray(raw), mx, my, cv2.INTER_LINEAR)
            frame[~valid] = 0
        except Exception as exc:
            messagebox.showwarning("BEV cm", str(exc), parent=self)
            return
        win = tk.Toplevel(self)
        win.title("Tool 3 - BEV centimet (ảnh quan sát)")
        photo = ImageTk.PhotoImage(Image.fromarray(frame).resize((640,480)), master=win)
        label = tk.Label(win, image=photo)
        label.image = photo
        label.pack()
        tk.Label(win, text="Ảnh tĩnh đã hiệu chỉnh, 3 px/cm trước khi phóng to; không điều khiển xe.").pack()

    def reset_cfg(self):
        for k, v in DEFAULTS.items():
            if k in self.vars:
                self.vars[k].set(v)

    def save_cfg(self):
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v.get() for k, v in self.vars.items()}
        data["cyd_host"] = self.host_var.get().strip()
        self.cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.lbl_status.configure(text=f"Đã lưu -> {self.cfg_path.name}")

    def _toggle_assist(self):
        requested = bool(self.assist_var.get())
        if requested:
            host = self.host_var.get().strip()
            if not host or any(ch in host for ch in "/: "):
                self.assist_var.set(False)
                self.lbl_assist.configure(text="Invalid CYD IP/hostname")
                return
            self.host_entry.configure(state="disabled")
        else:
            self.host_entry.configure(state="normal")
        with self._lock:
            if requested:
                self._cyd_host = host
            self._assist_requested = requested
            self._assist_reply = None
            self._assist_error = "Waiting for CYD ACK"
        self._assist_wake.set()

    def _on_close(self):
        with self._lock:
            self._assist_requested = False
        self._stop.set()
        self._assist_wake.set()
        self._assist_thread.join(timeout=0.7)
        self.destroy()

    @staticmethod
    def _post_assist(host, enabled, valid, trim, adas_key=None, generation=None):
        key = adas_key or pairing_key()
        cn = http.client.HTTPConnection(host, timeout=0.25)
        try:
            payload = {"enabled": enabled, "valid": valid, "trim": trim}
            if enabled:
                if type(generation) is not int or not 0 <= generation <= 0xffffffff:
                    raise ValueError("LKA generation required")
                payload["generation"] = generation
            body = json.dumps(payload)
            cn.request("POST", "/api/car/assist_trim", body,
                       {"Content-Type": "application/json", "Connection": "close", "X-ADAS-Key": key})
            response = cn.getresponse()
            data = response.read(1024)
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")
            reply = json.loads(data)
            if (reply.get("ok") is not True or reply.get("enabled") is not enabled or
                    reply.get("valid") is not valid or reply.get("trim") != trim):
                raise RuntimeError("Unexpected ACK / firmware mismatch")
            return reply
        finally:
            cn.close()

    def _assist_worker(self):
        # One network worker only; no concurrent POSTs or motor commands.
        last_off_host = None
        while True:
            closing = self._stop.is_set()
            with self._lock:
                enabled = self._assist_requested and not closing
                host = self._cyd_host
                latest = self._latest
            if enabled or last_off_host != host:
                valid = False
                trim = 0
                if enabled and latest is not None:
                    info = latest[5]
                    age = time.monotonic() - latest[6]
                    valid = bool(info["valid"] and 0 <= age <= 0.30 and
                                 np.isfinite(info["curve"]))
                    if valid:
                        curve = info["curve"]
                        trim = 0 if abs(curve) <= 5.0 else int(max(-15, min(15, round(curve * 0.35))))
                try:
                    generation = lka_session(host) if enabled else 0
                    reply = self._post_assist(host, enabled, valid, trim, generation=generation)
                    last_off_host = None if enabled else host
                    with self._lock:
                        if self._assist_requested == enabled and self._cyd_host == host:
                            self._assist_reply = reply
                            self._assist_error = ""
                            self._assist_reply_at = time.monotonic()
                except Exception as exc:
                    last_off_host = None
                    with self._lock:
                        if self._assist_requested == enabled and self._cyd_host == host:
                            self._assist_reply = None
                            self._assist_error = str(exc)
            if closing:
                break
            self._assist_wake.wait(0.15 if enabled else (0.5 if last_off_host != host else 0.25))
            self._assist_wake.clear()

    def _worker(self):
        while not self._stop.is_set():
            try:
                image, fps, stamp = self._frames.get(timeout=0.1)
                if stamp == self._last_stamp:
                    continue
                previous_stamp = self._last_stamp
                self._last_stamp = stamp
                with self._lock:
                    cfg = dict(self._cfg_snap)
                bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
                cfg_key = tuple(sorted(cfg.items()))
                if (cfg_key != self._history_cfg or previous_stamp is None
                        or not 0 < stamp - previous_stamp <= 0.30):
                    self._curve_history.clear()
                    self._history_cfg = cfg_key
                o, m, r, info = process_lka_lane(bgr, cfg, self._curve_history)
                with self._lock:
                    self._metric_raw = (image, stamp)
                    self.frame_id += 1
                    self._latest = (self.frame_id, fps, o, m, r, info, stamp)
            except Empty:
                continue
            except Exception:
                time.sleep(0.05)

    def _ui_tick(self):
        snap = {k: v.get() for k, v in self.vars.items()}
        with self._lock:
            self._cfg_snap = snap
            latest = self._latest
        with self._lock:
            reply = self._assist_reply
            error = self._assist_error
            reply_age = time.monotonic() - self._assist_reply_at
            enabled = self._assist_requested
        if reply is None or reply_age > 0.55:
            if not enabled and reply is not None and reply.get("enabled") is False:
                status = "Assist OFF | CYD OFF acknowledged"
            else:
                status = ("Assist ON" if enabled else "Assist OFF") + " | " + (error or "ACK STALE")
        else:
            if reply.get("blocked"):
                state = "STOP - release TIEN, then press again"
            elif not enabled:
                state = "OFF"
            elif not reply.get("valid"):
                state = "NO_LANE / STALE FRAME"
            else:
                state = "ACTIVE" if reply.get("active") else "READY - hold TIEN"
            status = (f"Assist {state} | CYD ACK | Trim={reply['trim']:+d} | "
                      f"CYD cmd L/R={reply['cyd_cmd_left']},{reply['cyd_cmd_right']}")
        self.lbl_assist.configure(text=status + " | PWM Applied: UNKNOWN")
        if latest is not None:
            fid, fps, o, m, r, info, stamp = latest
            age = time.monotonic() - stamp
            if info["valid"] and 0 <= age <= 0.30:
                curve_text = (f"Raw={info['raw_curve']:+.1f} | Avg={info['curve']:+.1f} "
                              f"({info['samples']}/{info['window']})")
            else:
                curve_text = "NO_LANE" if not info["valid"] else "STALE FRAME"
            self.lbl_status.configure(text=f"ID={fid} | FPS={fps:.1f} | {info['ms']:.1f}ms | "
                                           f"{curve_text} | Age={age*1000:.0f}ms")
            for lbl, im in zip(self.panels, (o, m, r)):
                pw, ph = lbl.winfo_width(), lbl.winfo_height()
                if pw > 20 and ph > 20:
                    photo = _fit_photo(im, pw, ph)
                    lbl.configure(image=photo)
                    lbl.image = photo
        self.after(30, self._ui_tick)


def main():
    LKAWindow().mainloop()

if __name__ == "__main__":
    main()
