"""Standalone Debug C Live window: 8 panels + live-tunable parameters + config save/reset."""
import json
import threading
import time
import traceback
import tkinter as tk
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageTk

from .camera_chung import CACHE, unpack_frame
from .pipeline_c_lane import PipelineCLane, PipelineCV3, PipelineScanline

DEFAULTS = {
    "roi_top_pct": 35, "white_thresh": 180, "filter_mode": "ADAPTIVE",
    "use_clahe": False, "use_morph": False, "morph_k": 5,
    "n_windows": 9, "win_margin": 30, "min_pts": 3, "ema_alpha": 0.30,
}


def _fit_photo(img_bgr, pw, ph):
    pw, ph = max(32, pw), max(24, ph)
    ih, iw = img_bgr.shape[:2]
    scale = min(pw / max(1, iw), ph / max(1, ih))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    rgb = cv2.cvtColor(cv2.resize(img_bgr, (nw, nh)), cv2.COLOR_BGR2RGB)
    return ImageTk.PhotoImage(Image.fromarray(rgb))


class DebugCWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Debug Pipeline C Live (8 Panels + Live Tuning)")
        self.geometry("1360x820")
        self.configure(bg="#181a1f")
        self.snapshot = CACHE / "latest.bin"
        self.cfg_path = Path(__file__).resolve().parents[3] / "data_chay" / "cau_hinh" / "pipeline_c_test_cfg.json"
        self.pipe_v2 = PipelineCLane()
        self.pipe_v3 = PipelineCV3()
        self.pipe_scan = PipelineScanline()
        self.ver_var = tk.StringVar(value="SCANLINE")
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest = None
        self._last_error = ""
        self.frame_id = 0
        self.frozen = False
        self._frozen_frame = None
        self._frozen_cfg = None
        self._cfg_snap = dict(DEFAULTS, ver="V3")
        if self.cfg_path.is_file():
            try:
                loaded = json.loads(self.cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._cfg_snap.update(loaded)
            except Exception as exc:
                self._last_error = f"Load cfg: {exc}"

        ctrl = tk.Frame(self, bg="#24272d", pady=4)
        ctrl.pack(fill="x")
        self.roi_var = tk.IntVar(value=self._cfg_snap["roi_top_pct"])
        self.thr_var = tk.IntVar(value=self._cfg_snap["white_thresh"])
        self.mode_var = tk.StringVar(value=self._cfg_snap["filter_mode"])
        self.clahe_var = tk.BooleanVar(value=self._cfg_snap["use_clahe"])
        self.morph_var = tk.BooleanVar(value=self._cfg_snap["use_morph"])
        self.mk_var = tk.IntVar(value=self._cfg_snap["morph_k"])
        self.nw_var = tk.IntVar(value=self._cfg_snap["n_windows"])
        self.wm_var = tk.IntVar(value=self._cfg_snap["win_margin"])
        self.mp_var = tk.IntVar(value=self._cfg_snap["min_pts"])
        self.ema_var = tk.DoubleVar(value=self._cfg_snap["ema_alpha"])

        tk.Label(ctrl, text="ROI%:", bg="#24272d", fg="white").pack(side="left", padx=2)
        tk.Scale(ctrl, from_=20, to=80, orient="horizontal", variable=self.roi_var, bg="#24272d", fg="white", length=70).pack(side="left")
        tk.Label(ctrl, text="White:", bg="#24272d", fg="white").pack(side="left", padx=2)
        tk.Scale(ctrl, from_=60, to=220, orient="horizontal", variable=self.thr_var, bg="#24272d", fg="white", length=70).pack(side="left")
        tk.OptionMenu(ctrl, self.ver_var, "V2", "V3", "SCANLINE").pack(side="left", padx=4)
        tk.OptionMenu(ctrl, self.mode_var, "ALL", "GRAY", "HLS", "LAB", "ADAPTIVE").pack(side="left", padx=4)
        tk.Checkbutton(ctrl, text="CLAHE", variable=self.clahe_var, bg="#24272d", fg="white", selectcolor="#14161a").pack(side="left")
        tk.Checkbutton(ctrl, text="Morph", variable=self.morph_var, bg="#24272d", fg="white", selectcolor="#14161a").pack(side="left")
        tk.Label(ctrl, text="Win:", bg="#24272d", fg="white").pack(side="left", padx=2)
        tk.Scale(ctrl, from_=4, to=12, orient="horizontal", variable=self.nw_var, bg="#24272d", fg="white", length=60).pack(side="left")
        tk.Label(ctrl, text="Margin:", bg="#24272d", fg="white").pack(side="left", padx=2)
        tk.Scale(ctrl, from_=12, to=60, orient="horizontal", variable=self.wm_var, bg="#24272d", fg="white", length=60).pack(side="left")
        self.btn_freeze = tk.Button(ctrl, text="Freeze", command=self.toggle_freeze, bg="#0f766e", fg="white")
        self.btn_freeze.pack(side="left", padx=4)
        tk.Button(ctrl, text="Mặc định", command=self.reset_defaults, bg="#475569", fg="white").pack(side="left", padx=4)
        tk.Button(ctrl, text="Lưu cấu hình", command=self.save_cfg, bg="#2563eb", fg="white").pack(side="left", padx=4)
        self.lbl_status = tk.Label(ctrl, text="Chờ camera_shared/latest.bin...", bg="#24272d", fg="#8be3aa")
        self.lbl_status.pack(side="right", padx=8)

        grid = tk.Frame(self, bg="#14161a")
        grid.pack(fill="both", expand=True, padx=6, pady=6)
        for r in range(2):
            grid.rowconfigure(r, weight=1)
        for c in range(4):
            grid.columnconfigure(c, weight=1)

        titles = ["1. Camera goc", "2. Tien xu ly", "3. White Mask", "4. Canny",
                  "5. Histogram", "6. Sliding Window", "7. Polynomial Fit", "8. Ket qua cuoi"]
        self.panels = []
        for idx, t in enumerate(titles):
            cell = tk.Frame(grid, bg="#1e2128", bd=1, relief="solid")
            cell.grid(row=idx // 4, column=idx % 4, sticky="nsew", padx=3, pady=3)
            cell.rowconfigure(1, weight=1)
            cell.columnconfigure(0, weight=1)
            tk.Label(cell, text=t, bg="#24272d", fg="white", anchor="w", padx=6, pady=2).grid(row=0, column=0, sticky="ew")
            lbl = tk.Label(cell, bg="#14161a")
            lbl.grid(row=1, column=0, sticky="nsew")
            self.panels.append(lbl)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(30, self._ui_tick)

    def reset_defaults(self):
        self.roi_var.set(DEFAULTS["roi_top_pct"])
        self.thr_var.set(DEFAULTS["white_thresh"])
        self.mode_var.set(DEFAULTS["filter_mode"])
        self.clahe_var.set(DEFAULTS["use_clahe"])
        self.morph_var.set(DEFAULTS["use_morph"])
        self.mk_var.set(DEFAULTS["morph_k"])
        self.nw_var.set(DEFAULTS["n_windows"])
        self.wm_var.set(DEFAULTS["win_margin"])
        self.mp_var.set(DEFAULTS["min_pts"])
        self.ema_var.set(DEFAULTS["ema_alpha"])

    def save_cfg(self):
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "roi_top_pct": self.roi_var.get(), "white_thresh": self.thr_var.get(),
            "filter_mode": self.mode_var.get(), "use_clahe": self.clahe_var.get(),
            "use_morph": self.morph_var.get(), "morph_k": self.mk_var.get(),
            "n_windows": self.nw_var.get(), "win_margin": self.wm_var.get(),
            "min_pts": self.mp_var.get(), "ema_alpha": self.ema_var.get(),
        }
        self.cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.lbl_status.configure(text=f"Đã lưu -> {self.cfg_path.name}")

    def toggle_freeze(self):
        self.frozen = not self.frozen
        self.btn_freeze.configure(text="Resume" if self.frozen else "Freeze", bg="#dc2626" if self.frozen else "#0f766e")

    def _on_close(self):
        self._stop.set()
        self.destroy()

    def _worker(self):
        last_stamp = None
        while not self._stop.is_set():
            try:
                if self.frozen and self._frozen_frame is not None:
                    bgr, fps, stamp = self._frozen_frame
                    time.sleep(0.05)
                else:
                    image, fps, stamp, _ = unpack_frame(self.snapshot.read_bytes())
                    if stamp == last_stamp or (time.monotonic() - stamp) > 0.5:
                        time.sleep(0.01)
                        continue
                    last_stamp = stamp
                    bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
                    self._frozen_frame = (bgr, fps, stamp)
                v = self.ver_var.get()
                pipe = self.pipe_scan if v == "SCANLINE" else (self.pipe_v3 if v == "V3" else self.pipe_v2)
                vis, info = pipe.process(
                    bgr, roi_top_pct=self.roi_var.get(), white_thresh=self.thr_var.get(),
                    filter_mode=self.mode_var.get(), use_clahe=self.clahe_var.get(),
                    use_morph=self.morph_var.get(), morph_k=self.mk_var.get(),
                    n_windows=self.nw_var.get(), win_margin=self.wm_var.get(),
                    min_pts=self.mp_var.get(), ema_alpha=self.ema_var.get(), debug=True,
                )
                with self._lock:
                    self.frame_id += 1
                    self._latest = (self.frame_id, fps, stamp, bgr, vis, info)
            except Exception as exc:
                traceback.print_exc()
                with self._lock:
                    self._last_error = str(exc)
                time.sleep(0.05)

    def _ui_tick(self):
        with self._lock:
            latest = self._latest
        if latest is not None:
            fid, _fps, _stamp, bgr, vis, info = latest
            self.lbl_status.configure(
                text=f"ID={fid} | {info['ms']:.1f}ms | valid={info['valid']} | {info['reason']} | L={len(info['left_pts'])} R={len(info['right_pts'])}"
            )
            imgs = [bgr, info["clahe_bgr"], info["mask_bgr"], info["canny_bgr"],
                    info["hist_bgr"], info["sliding_bgr"], info["polyfit_bgr"], vis]
            for lbl, im in zip(self.panels, imgs):
                pw, ph = lbl.winfo_width(), lbl.winfo_height()
                if pw > 20 and ph > 20:
                    photo = _fit_photo(im, pw, ph)
                    lbl.configure(image=photo)
                    lbl.image = photo
        self.after(30, self._ui_tick)


if __name__ == "__main__":
    DebugCWindow().mainloop()
