"""Standalone A/B/C comparison window: Pipeline A (LKA V6) vs Pipeline B (detect_road_turn) vs Pipeline C."""
import csv
import threading
import time
import tkinter as tk
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageTk

from .camera_chung import CACHE, unpack_frame
from .nhan_dien_lan_opencv import detect_road_turn
from .lan_cong_v6 import analyze as phan_tich_lka6, BoundaryTracker
from .bev_theo_cm import doc as doc_bev
from .pipeline_c_lane import PipelineCLane


def _load_v6_config():
    cfg_path = Path(__file__).resolve().parents[3] / "data_chay" / "cau_hinh" / "tool" / "cau_hinh_bev_cm.json"
    cfg = doc_bev(cfg_path)
    roi = cfg.get("roi") if isinstance(cfg, dict) and isinstance(cfg.get("roi"), dict) else None
    if not roi or "tong" not in roi:
        roi = {"tong": [[0.20, 0.60], [0.80, 0.60], [0.95, 0.98], [0.05, 0.98]]}
    return roi, cfg


def run_abc_trio(frame_bgr, roi_a, cfg_a, tracker_a, pipe_c, stamp, age_s, roi_top_pct=55, white_thresh=160):
    """Run Pipeline A (LKA V6), Pipeline B (detect_road_turn), and Pipeline C on the exact same BGR frame."""
    h, _ = frame_bgr.shape[:2]

    t0 = time.perf_counter_ns()
    res_a = phan_tich_lka6(frame_bgr, roi_a, cfg_a, None, age_s, 140, tracker=tracker_a, stamp=stamp)
    dt_a = (time.perf_counter_ns() - t0) / 1e6
    vis_a = res_a[0] if isinstance(res_a, tuple) and len(res_a) > 0 else frame_bgr.copy()
    info_a = res_a[1] if isinstance(res_a, tuple) and len(res_a) > 1 and isinstance(res_a[1], dict) else {}
    state_a = str(info_a.get("state", info_a.get("status", "UNKNOWN")))
    valid_a = bool(info_a.get("valid", state_a in ("OK", "READY", "ACTIVE")))

    y0 = int(h * max(10, min(90, roi_top_pct)) / 100.0)
    roi_b = frame_bgr[y0:, :]
    t1 = time.perf_counter_ns()
    out_b, _canny_b, turn_deg, detected = detect_road_turn(roi_b)
    dt_b = (time.perf_counter_ns() - t1) / 1e6
    vis_b = frame_bgr.copy()
    vis_b[y0:, :] = out_b
    cv2.putText(vis_b, f"Turn: {turn_deg:+.1f} deg", (8, max(24, y0 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 220, 255), 2, cv2.LINE_AA)

    vis_c, info_c = pipe_c.process(frame_bgr, roi_top_pct=roi_top_pct, white_thresh=white_thresh)

    return {
        "orig": frame_bgr,
        "a_ms": dt_a, "a_valid": valid_a, "a_state": state_a, "vis_a": vis_a,
        "b_ms": dt_b, "b_valid": bool(detected), "b_turn": float(turn_deg), "vis_b": vis_b,
        "c_ms": info_c["ms"], "c_valid": info_c["valid"], "c_conf": info_c["confidence"],
        "c_reason": info_c["reason"], "c_offset": info_c["center_offset_px"],
        "c_turn": info_c["turn_deg"], "vis_c": vis_c,
    }


def _fit_photo(img_bgr, pw, ph):
    pw, ph = max(32, pw), max(24, ph)
    ih, iw = img_bgr.shape[:2]
    scale = min(pw / max(1, iw), ph / max(1, ih))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    rgb = cv2.cvtColor(cv2.resize(img_bgr, (nw, nh)), cv2.COLOR_BGR2RGB)
    return ImageTk.PhotoImage(Image.fromarray(rgb))


class ABCompareWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("A/B/C Compare: LKA V6 vs detect_road_turn vs Pipeline C")
        self.geometry("1280x800")
        self.configure(bg="#181a1f")
        self.snapshot = CACHE / "latest.bin"
        self.roi_a, self.cfg_a = _load_v6_config()
        self.tracker_a = BoundaryTracker()
        self.pipe_c = PipelineCLane()

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest = None
        self._last_error = ""
        self.frame_id = 0
        self.collecting = False
        self.all_ok = False
        self.rows = []

        ctrl = tk.Frame(self, bg="#24272d", pady=6)
        ctrl.pack(fill="x")
        self.btn_collect = tk.Button(ctrl, text="Bắt đầu thu 1000 frame", command=self.toggle_collect, bg="#2563eb", fg="white")
        self.btn_collect.pack(side="left", padx=8)
        self.roi_var = tk.IntVar(value=55)
        self.thr_var = tk.IntVar(value=160)
        tk.Label(ctrl, text="ROI Top % (B/C):", bg="#24272d", fg="white").pack(side="left", padx=(10, 2))
        tk.Scale(ctrl, from_=20, to=80, orient="horizontal", variable=self.roi_var, bg="#24272d", fg="white", length=120).pack(side="left")
        tk.Label(ctrl, text="Ngưỡng trắng (B/C):", bg="#24272d", fg="white").pack(side="left", padx=(10, 2))
        tk.Scale(ctrl, from_=80, to=240, orient="horizontal", variable=self.thr_var, bg="#24272d", fg="white", length=120).pack(side="left")
        self.lbl_global = tk.Label(ctrl, text="Chờ camera_shared/latest.bin...", bg="#24272d", fg="#8be3aa")
        self.lbl_global.pack(side="right", padx=10)

        grid_frame = tk.Frame(self, bg="#14161a")
        grid_frame.pack(fill="both", expand=True, padx=6, pady=6)
        for r in range(2):
            grid_frame.rowconfigure(r, weight=1)
        for c in range(2):
            grid_frame.columnconfigure(c, weight=1)

        titles = ["Camera goc", "Pipeline A (LKA V6)", "Pipeline B (detect_road_turn)", "Pipeline C (Polyfit + EMA)"]
        self.panels = []
        for idx, title in enumerate(titles):
            cell = tk.Frame(grid_frame, bg="#1e2128", bd=1, relief="solid")
            cell.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=4, pady=4)
            cell.rowconfigure(1, weight=1)
            cell.columnconfigure(0, weight=1)
            tk.Label(cell, text=title, bg="#24272d", fg="white", anchor="w", padx=6, pady=2).grid(row=0, column=0, sticky="ew")
            img_lbl = tk.Label(cell, bg="#14161a")
            img_lbl.grid(row=1, column=0, sticky="nsew")
            info_lbl = tk.Label(cell, text="--", bg="#24272d", fg="#cbd5e1", anchor="w", padx=6, pady=2)
            info_lbl.grid(row=2, column=0, sticky="ew")
            self.panels.append((img_lbl, info_lbl))

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self._worker_loop, daemon=True).start()
        self.after(30, self._ui_tick)

    def _on_close(self):
        self._stop.set()
        self.destroy()

    def toggle_collect(self):
        if self.collecting:
            self.finish_collect()
        elif self.all_ok:
            self.rows.clear()
            self.collecting = True
            self.btn_collect.configure(text="Dừng thu (0/1000)", bg="#dc2626")

    def finish_collect(self):
        self.collecting = False
        self.btn_collect.configure(text="Bắt đầu thu 1000 frame", bg="#2563eb")
        out_csv = Path(__file__).resolve().parents[3] / "data_chay" / "ket_qua" / "abc_live_1000.csv"
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        with out_csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["frame_id", "stamp", "age_ms", "cam_fps", "a_ms", "a_valid", "a_state",
                        "b_ms", "b_valid", "b_turn", "c_ms", "c_valid", "c_conf", "c_reason", "c_offset_px", "c_turn"])
            w.writerows(self.rows)
        self.lbl_global.configure(text=f"Đã lưu {len(self.rows)} frame -> {out_csv.name}")

    def _worker_loop(self):
        last_stamp = None
        while not self._stop.is_set():
            try:
                image, fps, stamp, _ = unpack_frame(self.snapshot.read_bytes())
                age_s = max(0.0, time.monotonic() - stamp)
                if stamp == last_stamp or age_s > 0.5:
                    time.sleep(0.01)
                    continue
                last_stamp = stamp
                bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
                out = run_abc_trio(bgr, self.roi_a, self.cfg_a, self.tracker_a, self.pipe_c,
                                   stamp, age_s, self.roi_var.get(), self.thr_var.get())
                with self._lock:
                    self.frame_id += 1
                    fid = self.frame_id
                    self._latest = (fid, fps, stamp, out)
                    self._last_error = ""
                    self.all_ok = True
                    if self.collecting:
                        self.rows.append([
                            fid, f"{stamp:.4f}", f"{age_s*1000:.1f}", f"{fps:.2f}",
                            f"{out['a_ms']:.2f}", int(out["a_valid"]), out["a_state"],
                            f"{out['b_ms']:.2f}", int(out["b_valid"]), f"{out['b_turn']:.2f}",
                            f"{out['c_ms']:.2f}", int(out["c_valid"]), f"{out['c_conf']:.3f}",
                            out["c_reason"], f"{out['c_offset']:.1f}", f"{out['c_turn']:.2f}",
                        ])
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                    self.all_ok = False
                time.sleep(0.05)

    def _ui_tick(self):
        with self._lock:
            latest = self._latest
            err = self._last_error
            count = len(self.rows)
        if err:
            self.lbl_global.configure(text=f"STALE | {err[:60]}", fg="#f87171")
        elif latest is not None:
            fid, fps, stamp, out = latest
            age_ms = max(0.0, (time.monotonic() - stamp) * 1000.0)
            live = age_ms <= 500.0
            self.lbl_global.configure(
                text=f"{'LIVE' if live else 'STALE'} | ID={fid} | CamFPS={fps:.1f} | Age={age_ms:.0f}ms",
                fg="#8be3aa" if live else "#fbbf24",
            )
            if self.collecting:
                self.btn_collect.configure(text=f"Dừng thu ({count}/1000)")
                if count >= 1000:
                    self.finish_collect()
            imgs = [out["orig"], out["vis_a"], out["vis_b"], out["vis_c"]]
            infos = [
                f"320x240 | CamFPS={fps:.1f}",
                f"{out['a_ms']:.1f} ms | valid={out['a_valid']} | state={out['a_state']}",
                f"{out['b_ms']:.1f} ms | valid={out['b_valid']} | turn={out['b_turn']:+.1f}°",
                f"{out['c_ms']:.1f} ms | valid={out['c_valid']} | conf={out['c_conf']:.2f} | {out['c_reason']}",
            ]
            for (img_lbl, info_lbl), im, txt in zip(self.panels, imgs, infos):
                pw, ph = img_lbl.winfo_width(), img_lbl.winfo_height()
                if pw > 20 and ph > 20:
                    photo = _fit_photo(im, pw, ph)
                    img_lbl.configure(image=photo)
                    img_lbl.image = photo
                info_lbl.configure(text=txt)
        self.after(30, self._ui_tick)


if __name__ == "__main__":
    ABCompareWindow().mainloop()
