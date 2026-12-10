"""Tool 3 - LKA (Lane Keeping Assist): steering-only assist; Web CYD retains motion authority."""
import http.client
import ipaddress
import json
import os
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
for _base in ("mang_chung", "1_bat_tool"):
    _path = str(Path(__file__).resolve().parents[2] / _base)
    if _path not in sys.path: sys.path.insert(0, _path)

if not __package__: __package__ = "ung_dung.LKA"
from adas_core.paths import LKA_CONFIG, MURTAZA
from adas_core.tool_protocol import pairing_key, exchange, lka_session_reasons
from adas_core.device_manager import manager
import cv2
import numpy as np
from PIL import Image, ImageTk
from tkinter import messagebox, filedialog
from hieu_chinh_va_day_lai.giao_dien import ve_bieu_tuong, GoiY, NEN, KHUNG, CHU, PHU, FONT, XANH, NUT, tinh_khung_anh
from hieu_chinh_va_day_lai.hinh_anh.giao_dien_metric import BangHieuChinh
from hieu_chinh_va_day_lai.hinh_anh.bev_theo_cm import doc, _ban_do_chieu

from queue import Queue, Empty
from collections import deque
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh

DEFAULTS = {
    "top_w": 55, "top_y": 58, "bot_w": 92, "bot_y": 96,
    "white_thr": 160, "avg_frames": 10, "cyd_host": "",
    "gain": 0.35, "deadband": 5, "max_trim": 15, "camera_ip": "", "lane_width_pct": 0,
}


TUNING_KEYS = ("gain", "deadband", "max_trim")
TUNING_LIMITS = {"gain": (0.0, 1.0), "deadband": (0, 30), "max_trim": (0, 15)}


def normalized_tuning(cfg):
    """Clamp saved tuning to the supported UI/firmware bounds."""
    result = {}
    for key in TUNING_KEYS:
        lo, hi = TUNING_LIMITS[key]
        try:
            value = float(cfg.get(key, DEFAULTS[key]))
            if not np.isfinite(value):
                raise ValueError("non-finite tuning")
        except (TypeError, ValueError, OverflowError):
            value = DEFAULTS[key]
        value = max(lo, min(hi, value))
        result[key] = round(value, 2) if key == "gain" else int(round(value))
    return result


def calculate_trim(curve, cfg):
    """Steering trim only; invalid lane/freshness gates stay in the worker."""
    tuning = normalized_tuning(cfg)
    if not np.isfinite(curve) or abs(curve) <= tuning["deadband"]:
        return 0
    limit = tuning["max_trim"]
    return int(max(-limit, min(limit, round(curve * tuning["gain"]))))


def _fit_photo(img_bgr, pw, ph):
    pw, ph = max(32, pw), max(24, ph)
    ih, iw = img_bgr.shape[:2]
    scale = min(pw / max(1, iw), ph / max(1, ih))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    rgb = cv2.cvtColor(cv2.resize(img_bgr, (nw, nh)), cv2.COLOR_BGR2RGB)
    return ImageTk.PhotoImage(Image.fromarray(rgb))


def applied_pwm(status):
    """STM32-reported applied PWM, never substitute a CYD command for telemetry."""
    if status.get("ecu_online") is not True or status.get("aeb_test_valid") is not True:
        return None
    left, right = status.get("applied_left"), status.get("applied_right")
    if any(type(v) is not int or not -100 <= v <= 100 for v in (left, right)):
        return None
    return left, right


def boundary_candidates(mask):
    """Independent connected white traces; fit each in near and far bands."""
    h, w = mask.shape
    joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, 8)
    candidates = []
    for i in range(1, count):
        x, y, bw, bh, area = stats[i]
        if bh < .22*h or area < 12:
            continue
        ys, xs = np.where((labels == i) & (mask != 0))
        points = []
        for row in np.unique(ys):
            xx = xs[ys == row]
            if len(xx) <= .35*w:
                points.append((row, float(np.median(xx))))
        if len(points) < max(6, int(.12*h)):
            continue
        p = np.asarray(points)
        # Independent robust fits; do not require simultaneous white rows.
        fitted = []
        for lo, hi in ((.70,.99),(.32,.68)):
            q = p[(p[:,0]>=lo*h)&(p[:,0]<hi*h)]
            if len(q) < max(4, int(.035*h)):
                break
            yy = (lo+hi)*h/2
            if np.ptp(q[:,0]) < .025*h:
                break
            coef = np.polyfit(q[:,0], q[:,1], 1)
            residual = np.abs(q[:,1]-np.polyval(coef,q[:,0]))
            keep = residual <= max(3., 2.5*np.median(residual))
            if np.count_nonzero(keep)<4 or np.ptp(q[keep,0]) < .025*h:
                break
            coef = np.polyfit(q[keep,0], q[keep,1], 1)
            fitted.append(float(np.polyval(coef,yy)))
        if len(fitted)==2 and all(-.04*w <= v <= 1.04*w for v in fitted):
            candidates.append(tuple(fitted))
    return candidates


def select_lane(mask, tracker=None, width_pct=0):
    """Track observed boundaries; never update learned width from inferred sides."""
    h,w=mask.shape
    candidates=boundary_candidates(mask)
    center=(w-1)/2
    now=time.monotonic()
    previous=tracker.get("pair") if tracker is not None else None
    if previous and now-tracker.get("stamp",0)>.50:
        previous=None
    pairs=[]
    for left in candidates:
        for right in candidates:
            widths=[right[i]-left[i] for i in (0,1)]
            if min(widths)<.12*w or max(widths)>1.05*w or max(widths)>2.5*min(widths):
                continue
            if previous:
                score=sum(abs(left[i]-previous[0][i])+abs(right[i]-previous[1][i]) for i in (0,1))
                if score>.65*w:
                    continue
            else:
                if not left[0]<center<right[0]:
                    continue
                score=abs((left[0]+right[0])/2-center)+.25*abs(widths[0]-widths[1])
            pairs.append((score,left,right))
    if pairs:
        _,left,right=min(pairs)
        if tracker is not None:
            widths=tuple(right[i]-left[i] for i in (0,1))
            samples=tracker.setdefault("width_samples",deque(maxlen=15))
            if samples and now-tracker.get("full_stamp",0)>.50:
                samples.clear()
            if samples:
                median=np.median(np.asarray(samples),axis=0)
                if any(abs(widths[i]-median[i])>.25*median[i] for i in (0,1)):
                    samples.clear()
            samples.append(widths)
            tracker.update(pair=(left,right),stamp=now,full_stamp=now)
        state="FULL"
    elif previous and candidates and now-tracker.get("full_stamp",0)<=3.0:
        samples=tracker.get("width_samples",())
        if 10<=width_pct<=100:
            widths=(w*width_pct/100,)*2
        elif len(samples)>=3:
            widths=tuple(np.median(np.asarray(samples),axis=0))
        else:
            return None,"LOST"
        matches=sorted((sum(abs(c[i]-old[i]) for i in (0,1)),side,c)
                       for c in candidates for side,old in enumerate(previous))
        dist,side,trace=matches[0]
        if dist>.20*w or (len(matches)>1 and matches[1][0]-dist<.06*w):
            return None,"LOST"
        left,right=(trace,tuple(x+widths[i] for i,x in enumerate(trace))) if side==0 else (tuple(x-widths[i] for i,x in enumerate(trace)),trace)
        if not all(-.15*w <= (left[i]+right[i])/2 <= 1.15*w for i in (0,1)):
            return None,"LOST"
        tracker.update(pair=(left,right),stamp=now)
        state="LEFT_ONLY" if side==0 else "RIGHT_ONLY"
    else:
        return None,"LOST"
    pair=tuple(((left[i]+right[i])/2, (.845 if i==0 else .50)*h, right[i]-left[i]) for i in (0,1))
    return pair,state


def steering_error(curve, offset_px):
    """Pixel-domain lookahead error; positive image error requests right turn."""
    return float(curve)+.5*float(offset_px)


def paired_lane_centers(mask):
    return select_lane(mask)[0]


def slew_trim(previous, target, elapsed, limit):
    """Slew normal trim only; invalid lane/STOP bypass this function."""
    step=12.0*max(0.,min(.25,elapsed))
    value=previous+max(-step,min(step,target-previous))
    return max(-limit,min(limit,value))


def process_lka_lane(frame_bgr, cfg, history, tracker=None):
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

    pair, lane_state = select_lane(mask, tracker, cfg.get('lane_width_pct', 0)) if roi_ok else (None, 'LOST')
    if lane_state == 'LOST' and tracker is not None and not roi_ok:
        tracker.clear()
    valid = pair is not None
    mid_pt, near_y, _ = pair[0] if valid else (None, None, None)
    base_pt, far_y, _ = pair[1] if valid else (None, None, None)
    raw_curve = (base_pt - mid_pt) if valid else None
    offset_px = (mid_pt - (w-1)/2) if valid else None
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
    cv2.line(res_vis, (w//2, int(.38*h)), (w//2, h-1), (180,180,180), 1)
    if valid:
        cv2.circle(res_vis, (int(mid_pt), int(near_y)), 6, (0, 255, 255), -1)
        cv2.circle(res_vis, (int(base_pt), int(far_y)), 6, (0, 255, 0), -1)
        cv2.line(res_vis, (int(mid_pt), int(near_y)), (int(base_pt), int(far_y)), (0, 255, 255), 2)
    cv2.putText(res_vis, f"{lane_state} Curve: {curve:+.1f}" if valid else "NO_LANE", (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255) if valid else (0, 100, 255), 2)

    dt_ms = (time.perf_counter_ns() - t0) / 1e6
    mask_bgr = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
    return orig_vis, mask_bgr, res_vis, {"valid": valid, "lane_state": lane_state, "curve": curve, "raw_curve": raw_curve, "offset_px": offset_px, "width_pct": (100*pair[0][2]/w if valid else None), "samples": len(history), "window": n, "ms": dt_ms}


class LKAWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Tool 3 - LKA")
        self.geometry('800x640')
        self.minsize(560, 420)
        self.configure(bg=NEN)
        self._view = 'camera'
        self._fit_mode = 'vua'
        self._shown = None
        self._settings_open = False
        self.cfg_path = MURTAZA
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._frames = Queue(1)
        self._msgs = Queue()
        self._camera_status = 'Đang tìm camera...'
        self._camera_wake = threading.Event()
        self._camera_retry = threading.Event()
        self._latest = None
        self._metric_raw = None
        self._metric_path = LKA_CONFIG / 'cau_hinh_bev_cm.json'
        self._metric_window = None
        self._curve_history = deque(maxlen=20)
        self._lane_tracker = {}
        self._history_cfg = None
        self.frame_id = 0
        self._assist_requested = False
        self._assist_reply = None
        self._assist_error = "Waiting for CYD"
        self._assist_reply_at = 0.0
        self._pwm_sample = None
        self._pwm_request_at = 0.0
        self._pwm_rtt_ms = None
        self._pwm_age_ms = None
        self._pwm_reason = 'WAIT_STATUS'
        self._pwm_command = None
        self._post_rtt_ms = None
        self._assist_wake = threading.Event()
        self._last_stamp = None

        init_cfg = dict(DEFAULTS)
        if self.cfg_path.is_file():
            try:
                init_cfg.update(json.loads(self.cfg_path.read_text(encoding="utf-8")))
            except Exception:
                pass
        init_cfg.update(normalized_tuning(init_cfg))
        self._cfg_snap = dict(init_cfg)
        self._devices = manager()
        self._device_revs = None
        self._armed_revs = None
        self._frame_rev = 0
        self._cyd_host = ""
        self._camera_ip = ""

        # Tool 1 visual vocabulary, without importing its LDW runtime.
        bar = tk.Frame(self, bg=NUT)
        bar.pack(side='top', fill='x')
        self._view_buttons = {}
        def icon(key, glyph, tip, callback, side='left'):
            button = tk.Canvas(bar, width=48, height=48, bg=NUT,
                               bd=0, highlightthickness=0, cursor='hand2', takefocus=1)
            button.pack(side=side, padx=2, pady=3)
            ve_bieu_tuong(button, glyph)
            for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
                button.bind(event, lambda _, fn=callback: fn())
            GoiY(button, tip)
            self._view_buttons[key] = button
            return button

        icon('camera', 'camera', 'Ảnh đầu vào / ROI', lambda: self._select_view('camera'))
        process = icon('process', 'roi', 'Xử lý ảnh', lambda: self._open_menu('process'))
        lane = icon('lane', 'loc', 'Histogram Curve', lambda: self._select_view('curve'))
        icon('metric', 'bev', 'BEV centimet (quan sát)', self._open_metric_preview)
        icon('save', 'luu', 'Lưu ảnh đang hiển thị', self._save_image, 'right')
        for key, tip in [('goc', 'Kích thước gốc 1:1'), ('day', 'Lấp đầy khung'), ('vua', 'Vừa khung')]:
            icon(key, key, tip, lambda k=key: self._set_fit(k), 'right')
        self._process_menu = tk.Menu(process, tearoff=False)
        self._process_menu.add_command(label='Camera + ROI', command=lambda: self._select_view('camera'))
        self._process_menu.add_command(label='Tự tìm lại Camera', command=self._camera_dialog)
        self._process_menu.add_command(label='BEV White Mask', command=lambda: self._select_view('mask'))
        self._process_menu.add_command(label='Histogram Curve', command=lambda: self._select_view('curve'))
        self._process_menu.add_separator()
        self._process_menu.add_command(label='Điều chỉnh ROI / ngưỡng / Gain', command=self._toggle_settings)
        self._process_menu.add_command(label='Hiệu chỉnh BEV centimet', command=self._open_metric_calibration)

        footer = tk.Frame(self, bg=NEN)
        footer.pack(side='bottom', fill='x', padx=8, pady=(5, 6))
        self.lbl_status = tk.Label(footer, text='Chờ camera trực tiếp...', bg=NEN, fg=CHU,
                                   font=(FONT, 9), anchor='w', justify='left')
        self.lbl_status.pack(fill='x')
        self.lbl_assist = tk.Label(footer, text='Assist OFF | PWM Applied: UNKNOWN',
                                   bg=NEN, fg='#fbbf24', font=(FONT, 9), anchor='w', justify='left')
        self.lbl_assist.pack(fill='x')
        for label in (self.lbl_status, self.lbl_assist):
            label.bind('<Configure>', lambda e: e.widget.configure(wraplength=max(100, e.width-4)))
        control = tk.Frame(footer, bg=NEN)
        control.pack(fill='x')
        self.assist_var = tk.BooleanVar(value=False)
        tk.Checkbutton(control, text='LKA Assist', variable=self.assist_var,
                       command=self._toggle_assist, bg=NEN, fg=CHU,
                       activebackground=NEN, activeforeground=CHU, selectcolor=KHUNG).pack(side='left')
        tk.Label(control, text='CYD IP:', bg=NEN, fg=PHU, font=(FONT, 9)).pack(side='left', padx=(10, 4))
        self.host_var = tk.StringVar(value=self._cyd_host)
        self.host_entry = tk.Entry(control, textvariable=self.host_var, width=17, state="readonly")
        self.host_entry.pack(side='left')
        self.host_entry.configure(takefocus=False)

        self._settings = tk.Frame(self, bg=NUT, padx=8, pady=4)
        self.vars = {key: tk.IntVar(value=init_cfg[key]) for key in
                     ('top_w', 'top_y', 'bot_w', 'bot_y', 'white_thr', 'avg_frames')}
        self.vars['gain'] = tk.DoubleVar(value=init_cfg['gain'])
        for key in ('deadband', 'max_trim', 'lane_width_pct'):
            self.vars[key] = tk.IntVar(value=init_cfg[key])
        for i, (key, label, lo, hi) in enumerate([
            ('top_w', 'Top Width %', 20, 95), ('top_y', 'Top Y %', 20, 85),
            ('bot_w', 'Bottom Width %', 40, 100), ('bot_y', 'Bottom Y %', 70, 100),
            ('white_thr', 'Ngưỡng trắng', 80, 240), ('avg_frames', 'Average Frames', 1, 20),
            ('gain', 'Gain (Kp)', 0, 1), ('deadband', 'Deadband (px)', 0, 30),
            ('max_trim', 'Max bù mỗi bánh (%)', 0, 15),
            ('lane_width_pct', 'BEV lane width % (0=auto)', 0, 100),
        ]):
            cell = tk.Frame(self._settings, bg=NUT)
            cell.grid(row=i//3, column=i%3, sticky='ew', padx=4)
            self._settings.columnconfigure(i%3, weight=1)
            tk.Label(cell, text=label, bg=NUT, fg=CHU, font=(FONT, 9)).pack(anchor='w')
            tk.Scale(cell, from_=lo, to=hi, orient='horizontal', variable=self.vars[key],
                     bg=NUT, fg=CHU, highlightthickness=0, length=120,
                     resolution=0.01 if key == 'gain' else 1).pack(fill='x')
        tk.Button(self._settings, text='Mặc định', command=self.reset_cfg,
                  bg='#424242', fg=CHU, relief='flat').grid(row=4, column=0, sticky='ew', padx=4)
        tk.Button(self._settings, text='Lưu cấu hình', command=self.save_cfg,
                  bg=XANH, fg=CHU, relief='flat').grid(row=4, column=1, sticky='ew', padx=4)
        tk.Button(self._settings, text='Đóng', command=self._toggle_settings,
                  bg='#424242', fg=CHU, relief='flat').grid(row=4, column=2, sticky='ew', padx=4)

        self._canvas = tk.Canvas(self, bg=KHUNG, highlightthickness=0)
        self._canvas.pack(fill='both', expand=True, padx=6, pady=(4, 0))
        self._image_item = self._canvas.create_image(0, 0, anchor='nw')
        self._message_item = self._canvas.create_text(0, 0, text='Đang tìm camera...', fill=PHU, font=(FONT, 11))
        self._canvas.bind('<Configure>', lambda _: self._render_view())
        self._photo = None
        self._select_view('camera')
        self._set_fit('vua')

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self._camera_loop, daemon=True).start()
        threading.Thread(target=self._worker, daemon=True).start()
        self._assist_thread = threading.Thread(target=self._assist_worker, daemon=True)
        self._assist_thread.start()
        self.after(30, self._ui_tick)

    def _camera_loop(self):
        # Reuse the shared capture function unchanged; only Tool 3 retries.
        while not self._stop.is_set():
            self._camera_wake.clear()
            self._camera_retry.clear()
            class StopView:
                def is_set(inner):
                    return self._stop.is_set() or self._camera_retry.is_set()
            thu_nhan_hinh_anh(StopView(), self._frames, self._msgs)
            if self._stop.is_set():
                break
            self._camera_wake.wait(3.0)

    def _camera_dialog(self):
        # A source change requires a fresh explicit Assist request.
        self.assist_var.set(False)
        self._toggle_assist()
        self._devices.invalidate('camera')
        self._camera_retry.set()
        self._camera_wake.set()
        self._camera_status = 'Đang tự tìm lại Camera theo Device ID...'

    def _open_menu(self, key):
        button = self._view_buttons[key]
        try:
            self._process_menu.tk_popup(button.winfo_rootx(), button.winfo_rooty()+button.winfo_height())
        finally:
            self._process_menu.grab_release()

    def _select_view(self, view):
        self._view = view
        selected = {'camera': 'camera', 'mask': 'process', 'curve': 'lane'}[view]
        for key in ('camera', 'process', 'lane'):
            self._view_buttons[key].configure(bg=XANH if key == selected else NUT)
        self._render_view()

    def _set_fit(self, mode):
        self._fit_mode = mode
        for key in ('vua', 'day', 'goc'):
            self._view_buttons[key].configure(bg=XANH if key == mode else NUT)
        self._render_view()

    def _toggle_settings(self):
        self._settings_open = not self._settings_open
        if self._settings_open:
            self._settings.pack(fill='x', before=self._canvas)
        else:
            self._settings.pack_forget()

    def _render_view(self):
        with self._lock:
            latest = self._latest
        w, h = self._canvas.winfo_width(), self._canvas.winfo_height()
        if latest is None or not 0 <= time.monotonic()-latest[6] <= .30:
            self._shown = None
            self._canvas.itemconfigure(self._image_item, image='')
            self._canvas.coords(self._message_item, w//2, h//2)
            self._canvas.itemconfigure(self._message_item, text=self._camera_status or 'Chờ ảnh camera mới...')
            return
        if w < 2 or h < 2:
            return
        frame = latest[{'camera': 2, 'mask': 3, 'curve': 4}[self._view]]
        self._shown = frame
        ih, iw = frame.shape[:2]
        x, y, nw, nh = tinh_khung_anh(w, h, iw, ih, self._fit_mode)
        rgb = cv2.cvtColor(cv2.resize(frame, (nw, nh)), cv2.COLOR_BGR2RGB)
        self._photo = ImageTk.PhotoImage(Image.fromarray(rgb), master=self._canvas)
        self._canvas.coords(self._image_item, x, y)
        self._canvas.itemconfigure(self._image_item, image=self._photo)
        self._canvas.itemconfigure(self._message_item, text='')

    def _save_image(self):
        if self._shown is None:
            return
        frame = self._shown.copy()
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.png',
                                            filetypes=[('PNG', '*.png'), ('JPEG', '*.jpg')])
        if path:
            try:
                Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).save(path)
            except (OSError, ValueError) as exc:
                messagebox.showerror('Lưu ảnh', str(exc), parent=self)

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
        data.update(normalized_tuning(data))
        # Endpoint cache is independent from LKA tuning.
        data.pop("cyd_host", None)
        data.pop("camera_ip", None)
        self.cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.lbl_status.configure(text=f"Đã lưu -> {self.cfg_path.name}")

    def _toggle_assist(self):
        requested = bool(self.assist_var.get())
        devices = self._devices.snapshot()
        revs = (devices['camera_rev'], devices['cyd_rev'], devices['epoch'])
        with self._lock:
            fresh = self._latest is not None and self._latest[6]>=devices["changed_at"] and 0 <= time.monotonic()-self._latest[6] <= .30
            if requested and (not devices['cyd'] or not devices['camera'] or not fresh or revs != self._device_revs):
                requested = False
            self._armed_revs = revs if requested else None
            self._assist_requested = requested
            self._assist_reply = None
            self._pwm_sample = None
            self._assist_error = "Waiting for CYD ACK" if requested else "Assist OFF; verify devices and fresh camera before enabling"
        self.assist_var.set(requested)
        self._assist_wake.set()

    def _on_close(self):
        with self._lock:
            self._assist_requested = False
        self._stop.set()
        self._camera_wake.set()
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
        # Single network worker. Reuse the session GET for PWM observation.
        last_off_host = None
        smooth = 0.0
        smooth_at = time.monotonic()
        smooth_host = None
        last_revs = None
        while True:
            cycle_at = time.monotonic()
            closing = self._stop.is_set()
            devices = self._devices.snapshot()
            revs = (devices['camera_rev'], devices['cyd_rev'], devices['epoch'])
            if revs != last_revs:
                smooth, smooth_at, smooth_host = 0., time.monotonic(), None
                last_off_host = None
                last_revs = revs
            with self._lock:
                if self._assist_requested and (self._armed_revs != revs or not devices['camera'] or not devices['cyd'] or self._latest is None or self._latest[6] < devices["changed_at"] or not 0 <= time.monotonic()-self._latest[6] <= .30):
                    self._assist_requested = False
                    self._armed_revs = None
                    self._assist_reply = None
                    self._assist_error = "Connection/frame lost; re-arm required"
                enabled = self._assist_requested and not closing
                host = devices['cyd']
            if not host:
                with self._lock:
                    self._pwm_reason = "CYD_OFFLINE / AUTO_DISCOVERY"
                    self._pwm_sample = None
                if closing: break
                self._assist_wake.wait(.25)
                self._assist_wake.clear()
                continue
            try:
                generation = 0
                if not closing:
                    request_at = time.monotonic()
                    try:
                        telemetry = exchange(host, "/api/car/status")
                    except Exception:
                        self._devices.invalidate("cyd", host, devices["cyd_rev"])
                        raise
                    with self._lock:
                        if self._cyd_host == host:
                            self._pwm_sample = applied_pwm(telemetry)
                            self._pwm_command = (telemetry.get('manual_left'), telemetry.get('manual_right'), telemetry.get('command_age_ms'), telemetry.get('command_id'))
                            self._pwm_request_at = request_at
                            self._pwm_rtt_ms = (time.monotonic()-request_at)*1000
                            reported_age = telemetry.get('applied_age_ms')
                            self._pwm_age_ms = reported_age if type(reported_age) is int and 0<=reported_age<=350 else 350
                            self._pwm_reason = 'ECU_OFFLINE' if telemetry.get('ecu_online') is not True else 'UART_STALE_OR_MISSING'
                    if enabled:
                        reasons = lka_session_reasons(telemetry)
                        if reasons:
                            raise OSError("LKA session: " + " | ".join(reasons))
                        generation = telemetry["adas"]["lka_generation"]
                if enabled or last_off_host != host or closing:
                    # Re-read the newest frame and arm state AFTER the potentially slow GET.
                    with self._lock:
                        if not closing and (self._assist_requested != enabled or self._cyd_host != host):
                            continue
                        latest = self._latest
                        tuning = dict(self._cfg_snap)
                    valid = False
                    trim = 0
                    if enabled and latest is not None:
                        info = latest[5]
                        age = time.monotonic() - latest[6]
                        valid = bool(info["valid"] and 0 <= age <= .30 and np.isfinite(info["curve"]))
                        if valid:
                            target = calculate_trim(steering_error(info["curve"], info["offset_px"]), tuning)
                            now = time.monotonic()
                            if smooth_host != host:
                                smooth = 0.0
                            limit = normalized_tuning(tuning)["max_trim"]
                            if info["lane_state"] != "FULL":
                                limit = min(limit, 5)
                            smooth = slew_trim(smooth, target, now-smooth_at, limit)
                            smooth_at, smooth_host = now, host
                            trim = int(round(smooth))
                    if not valid:
                        smooth, smooth_at, smooth_host = 0.0, time.monotonic(), None
                    post_at = time.monotonic()
                    now_devices = self._devices.snapshot()
                    if (now_devices["cyd_rev"], now_devices["camera_rev"], now_devices["epoch"]) != (devices["cyd_rev"], devices["camera_rev"], devices["epoch"]):
                        continue
                    with self._lock:
                        if enabled and (not self._assist_requested or self._armed_revs != revs or latest is None or not 0 <= time.monotonic()-latest[6] <= .30):
                            continue
                    try:
                        reply = self._post_assist(host, enabled, valid, trim, generation=generation)
                    except Exception:
                        self._devices.invalidate("cyd", host, devices["cyd_rev"])
                        raise
                    last_off_host = None if enabled else host
                    with self._lock:
                        if self._assist_requested == enabled and self._cyd_host == host:
                            self._assist_reply = reply
                            self._post_rtt_ms = (time.monotonic()-post_at)*1000
                            self._assist_error = ""
                            self._assist_reply_at = time.monotonic()
            except Exception as exc:
                smooth, smooth_at, smooth_host = 0.0, time.monotonic(), None
                last_off_host = None
                with self._lock:
                    if self._assist_requested == enabled and self._cyd_host == host:
                        self._assist_reply = None
                        self._assist_requested = False
                        self._armed_revs = None
                        self._assist_error = str(exc) + " | Re-arm required"
                        self._pwm_sample = None
                        if not self._pwm_request_at or time.monotonic()-self._pwm_request_at>.5:
                            self._pwm_reason = 'HTTP_OR_SESSION_ERROR'
                # Even when status GET fails, try the original OFF command.
                current = self._devices.snapshot()
                if current["cyd"] == host and current["cyd_rev"] == devices["cyd_rev"]:
                    try:
                        reply = self._post_assist(host, False, False, 0, generation=0)
                        last_off_host = host
                        with self._lock:
                            if not self._assist_requested and self._cyd_host == host:
                                self._assist_reply = reply
                                self._assist_reply_at = time.monotonic()
                    except Exception:
                        pass
            if closing:
                break
            self._assist_wake.wait(max(.025, (.15 if enabled else .5)-(time.monotonic()-cycle_at)))
            self._assist_wake.clear()

    def _worker(self):
        while not self._stop.is_set():
            try:
                image, fps, stamp = self._frames.get(timeout=0.1)
                devices = self._devices.snapshot()
                if not devices["camera"] or stamp < devices["changed_at"]:
                    continue
                if stamp == self._last_stamp:
                    continue
                previous_stamp = self._last_stamp
                self._last_stamp = stamp
                with self._lock:
                    cfg = dict(self._cfg_snap)
                    frame_rev = self._frame_rev
                bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
                cfg_key = tuple(sorted((k, v) for k, v in cfg.items() if k not in TUNING_KEYS))
                if (cfg_key != self._history_cfg or previous_stamp is None
                        or not 0 < stamp - previous_stamp <= 0.30):
                    self._curve_history.clear()
                    self._lane_tracker.clear()
                    self._history_cfg = cfg_key
                o, m, r, info = process_lka_lane(bgr, cfg, self._curve_history, self._lane_tracker)
                with self._lock:
                    if frame_rev != self._frame_rev or stamp < self._devices.snapshot()["changed_at"]:
                        continue
                    self._metric_raw = (image, stamp)
                    self.frame_id += 1
                    self._latest = (self.frame_id, fps, o, m, r, info, stamp)
            except Empty:
                continue
            except Exception:
                time.sleep(0.05)

    def _ui_tick(self):
        devices = self._devices.snapshot()
        revs = (devices['camera_rev'], devices['cyd_rev'], devices['epoch'])
        if revs != self._device_revs:
            with self._lock:
                self._device_revs = revs
                self._cyd_host = devices['cyd'] or ''
                self._camera_ip = devices['camera'] or ''
                self._assist_requested = False
                self._armed_revs = None
                self._assist_reply = self._pwm_sample = self._pwm_command = None
                self._latest = self._metric_raw = None
                self._frame_rev += 1
                self._assist_error = 'Endpoint changed; re-arm required'
            self.host_var.set(self._cyd_host)
            self.assist_var.set(False)
            self._assist_wake.set()
        while True:
            try:
                kind, value = self._msgs.get_nowait()
            except Empty:
                break
            if kind in ('trang_thai', 'loi'):
                self._camera_status = str(value)
            elif kind in ('camera_invalid', 'ket_thuc'):
                with self._lock:
                    self._assist_requested = False
                    self._armed_revs = None
                    self._latest = self._metric_raw = None
                    self._frame_rev += 1
                    self._assist_reply = self._pwm_sample = None
                    self._assist_error = 'Camera disconnected; re-arm required'
                self.assist_var.set(False)
                self._assist_wake.set()
                self._camera_status = 'Đang tự kết nối lại camera...'
            elif kind == 'ip':
                self._camera_status = f'Camera {value}:81/stream — chờ ảnh'
        snap = {k: v.get() for k, v in self.vars.items()}
        snap.update(normalized_tuning(snap))
        with self._lock:
            self._cfg_snap = snap
            latest = self._latest
        with self._lock:
            reply = self._assist_reply
            error = self._assist_error
            reply_age = time.monotonic() - self._assist_reply_at
            enabled = self._assist_requested
            pwm_sample = self._pwm_sample
            pwm_elapsed = time.monotonic() - self._pwm_request_at
            pwm_age = self._pwm_age_ms
            pwm_rtt = self._pwm_rtt_ms
            pwm_reason = self._pwm_reason
            pwm_command = self._pwm_command
            post_rtt = self._post_rtt_ms
        if self.assist_var.get() and not enabled:
            self.assist_var.set(False)
        if reply is None or reply_age > 0.55:
            if not enabled and reply is not None and reply.get("enabled") is False:
                status = "Assist OFF | CYD OFF acknowledged"
            else:
                status = ("Assist ON" if enabled else "Assist OFF") + " | " + (error or "ACK STALE")
        else:
            if reply.get("blocked"):
                state = "STOP - " + ("NO_LANE / STALE FRAME" if not reply.get("valid") else "ASSIST BLOCKED")
            elif not enabled:
                state = "OFF"
            elif not reply.get("valid"):
                state = "NO_LANE / STALE FRAME"
            else:
                state = "ACTIVE" if reply.get("active") else "READY - press TIEN"
            status = (f"Assist {state} | CYD ACK | Trim={reply['trim']:+d} | "
                      f"CYD cmd L/R={reply['cyd_cmd_left']},{reply['cyd_cmd_right']}")
        # CYD aeb_test_valid guarantees at most 350 ms at status generation.
        # Add local elapsed time as a conservative upper bound, not measured UART age.
        if pwm_sample is not None and 0 <= pwm_elapsed <= .50:
            pwm_text = f"STM32 PWM L/R={pwm_sample[0]:+d},{pwm_sample[1]:+d} (age ≤ {(pwm_age if pwm_age is not None else 350)+int(pwm_elapsed*1000)}ms)"
        else:
            pwm_text = "STM32 PWM: " + (pwm_reason if pwm_sample is None else "STATUS_STALE")
        if pwm_rtt is not None:
            pwm_text += f" | GET={pwm_rtt:.0f}ms"
        if post_rtt is not None:
            pwm_text += f" POST={post_rtt:.0f}ms"
        if pwm_sample is not None and pwm_elapsed<=.50 and pwm_command is not None:
            l,r,cmd_age,cid = pwm_command
            pwm_text += f" | Same GET CMD={l},{r}"
            if type(cmd_age) is int:
                pwm_text += f" age={cmd_age}ms ID={cid}"
        self.lbl_assist.configure(text=status + " | " + pwm_text)
        if latest is not None:
            fid, fps, o, m, r, info, stamp = latest
            age = time.monotonic() - stamp
            if info["valid"] and 0 <= age <= 0.30:
                curve_text = (f"{info['lane_state']} | Raw={info['raw_curve']:+.1f} | Avg={info['curve']:+.1f} "
                              f"({info['samples']}/{info['window']}) | Offset={info['offset_px']:+.1f}px | "
                              f"Err={steering_error(info['curve'],info['offset_px']):+.1f} | W={info['width_pct']:.0f}%")
            else:
                curve_text = "NO_LANE" if not info["valid"] else "STALE FRAME"
            self.lbl_status.configure(text=f"ID={fid} | FPS={fps:.1f} | {info['ms']:.1f}ms | "
                                           f"{curve_text} | Age={age*1000:.0f}ms | "
                                           f"Kp={snap['gain']:.2f} DB={snap['deadband']} Max={snap['max_trim']}")
        self._render_view()
        self.after(30, self._ui_tick)


def main():
    import os
    os.environ["ADAS_CAMERA_PROFILE"] = "LKA"
    LKAWindow().mainloop()

if __name__ == "__main__":
    main()
