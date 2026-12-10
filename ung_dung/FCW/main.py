"""Tool 2 - FCW (Forward Collision Warning): standalone foreground tool with YOLO."""
import gc
import http.client
import json
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
for _base in ("mang_chung", "1_bat_tool"):
    _path = str(Path(__file__).resolve().parents[2] / _base)
    if _path not in sys.path: sys.path.insert(0, _path)

if not __package__: __package__ = "ung_dung.FCW"
from adas_core.paths import FCW_MODEL, FCW_SCREEN, SAMPLES

import cv2
from PIL import Image, ImageTk
import numpy as np
from hieu_chinh_va_day_lai.giao_dien import ve_bieu_tuong, GoiY, tinh_khung_anh
from hieu_chinh_va_day_lai.yolo.yolo_worker import YoloWorker
from hieu_chinh_va_day_lai.yolo.yolo_panel import label_info

from adas_core.perf_logger import PerfCsvLogger
from tool_camera import Camera
from adas_core.tool_protocol import pairing_key, exchange
from adas_core.device_manager import manager
from .network import FCWNetwork
from .screen import gallery_paths, load_points, load_aspect, save_points, rectify, validate_points
from .screen_dialog import ScreenDialog


MODEL_PATH = FCW_MODEL
DEFAULTS = {
    "cyd_host": None,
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
        self._video_paused = False
        self._video_total = 0
        self._video_seeking = False
        self._gallery = []
        self._gallery_index = 0
        self._screen_original = None
        self._screen_config = FCW_SCREEN
        self._screen_points = load_points(self._screen_config)
        self._screen_aspect = load_aspect(self._screen_config)
        self._screen_dialog = None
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
        self._devices = manager()
        self._device_revs = None

        self.configure(bg="#212121")
        self.minsize(640,360)
        self._view = "vua"
        self._overlay = True
        self._zone = False
        self._group = "all"
        self._epoch = 0
        self._last_result = None
        self._photo = None
        self._raw = None
        self._shown = None
        self._cam_fps = 0.
        self._times = []
        self._last_input_at = 0.
        self._next_video = 0.
        self._last_poll = 0.
        self._dist = None
        self._buttons = {}
        bar = tk.Frame(self,bg="#303030")
        bar.pack(fill="x")
        def button(key, icon, tip, fn, side="left"):
            c = tk.Canvas(bar,width=48,height=48,bg="#303030",highlightthickness=0,cursor="hand2")
            c.pack(side=side,padx=2,pady=3)
            if icon=="risk":
                c.create_polygon(24,9,39,36,9,36,outline="white",fill="",width=2)
                c.create_line(24,17,24,26,fill="white",width=2)
                c.create_oval(23,30,25,32,fill="white",outline="")
            elif icon=="video":
                c.create_rectangle(9,12,39,36,outline="white",width=2)
                c.create_line(24,18,24,30,fill="white",width=2)
                c.create_line(18,24,30,24,fill="white",width=2)
            elif icon=="gallery":
                c.create_line(9,17,9,12,20,12,24,16,39,16,39,36,9,36,9,17,fill="white",width=2,joinstyle="round")
                c.create_line(14,31,20,25,25,30,30,23,35,31,fill="white",width=2)
            elif icon=="image":
                c.create_rectangle(9,10,39,38,outline="white",width=2)
                c.create_oval(15,15,21,21,outline="white",width=2)
                c.create_line(12,34,23,23,30,31,35,25,fill="white",width=2)
            else:
                ve_bieu_tuong(c,icon)
            c.configure(takefocus=1)
            for event in ("<ButtonRelease-1>","<Return>","<space>"):
                c.bind(event,lambda e:fn())
            c.bind("<Enter>",lambda e:c.configure(bg="#454545") if c.cget("bg")!="#2563eb" else None)
            c.bind("<Leave>",lambda e:self._refresh_buttons())
            GoiY(c,tip)
            self._buttons[key]=c
        button("real","camera","Camera thực tế",lambda:self._set_mode("real"))
        button("detect","yolo","Bật/tắt khung nhận diện",self._toggle_boxes)
        button("risk","risk","Hiện vùng nguy cơ FCW",self._toggle_zone)
        button("image","image","Thử ảnh mẫu",self._pick_image)
        button("gallery","gallery","Mở thư mục ảnh mẫu",self._pick_gallery)
        button("video","video","Thêm video test",self._pick_video)
        button("save","luu","Lưu ảnh đang hiển thị",self._save_image,"right")
        for key,title in (("goc","Kích thước gốc"),("day","Lấp đầy"),("vua","Vừa khung")):
            button(key,key,title,lambda k=key:self._set_view(k),"right")
        foot=tk.Frame(self,bg="#212121")
        foot.pack(side="bottom",fill="x",padx=8,pady=5)
        self._status=tk.Label(foot,text="Khởi tạo YOLO...",anchor="w",bg="#212121",fg="#ececec",font=("Segoe UI",9))
        self._status.pack(fill="x")
        self._detail=tk.Label(foot,text="FCW: --",anchor="w",bg="#212121",fg="#b4b4b4",font=("Segoe UI",9))
        self._detail.pack(fill="x")
        filters=tk.Frame(foot,bg="#212121")
        filters.pack(fill="x")
        self._filter=tk.StringVar(value="all")
        for key,title in (("all","Tất cả"),("car","Ô tô"),("person","Người"),("sign","Biển báo")):
            tk.Radiobutton(filters,text=title,variable=self._filter,value=key,command=self._redraw,bg="#212121",fg="#ececec",selectcolor="#303030",activebackground="#303030",activeforeground="white").pack(side="left")
        self._imgsz_btn = tk.Button(
            filters, text="YOLO: 320", command=self._toggle_imgsz,
            bg="#303030", fg="white", relief="flat", padx=8, cursor="hand2"
        )
        self._imgsz_btn.pack(side="right", padx=4)
        roi_bar = tk.Frame(foot, bg="#212121")
        roi_bar.pack(fill="x", pady=(2, 0))
        tk.Label(roi_bar, text="Khung vàng (%):", bg="#212121", fg="#f59e0b", font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        for label, key in (("X min", "risk_x_min"), ("X max", "risk_x_max"), ("Y min", "risk_y_min"), ("Y max", "risk_y_max")):
            tk.Label(roi_bar, text=label, bg="#212121", fg="#cccccc", font=("Segoe UI", 8)).pack(side="left", padx=(4, 2))
            var = tk.IntVar(value=int(round(DEFAULTS.get(key, 0.5) * 100)))
            sb = tk.Spinbox(
                roi_bar, from_=0, to=100, width=4, textvariable=var,
                bg="#303030", fg="white", buttonbackground="#404040", relief="flat",
                command=lambda k=key, v=var: self._set_roi(k, v)
            )
            sb.pack(side="left", padx=(0, 6))
            sb.bind("<Return>", lambda e, k=key, v=var: self._set_roi(k, v))
        self._crop_roi = tk.BooleanVar(value=False)
        tk.Checkbutton(
            roi_bar, text="Cắt theo khung", variable=self._crop_roi,
            bg="#212121", fg="#ececec", selectcolor="#303030",
            activebackground="#212121", activeforeground="white", font=("Segoe UI", 8)
        ).pack(side="left", padx=(8, 0))
        # Gallery navigation belongs to image mode only; no calibration controls here.
        self._gallery_bar=tk.Frame(foot,bg="#212121")
        self._gallery_label=tk.Label(self._gallery_bar,text="",bg="#212121",fg="#ececec",anchor="w")
        self._gallery_label.pack(side="left",padx=5)
        self._local_buttons={}
        for key,tip,delta in (("prev","Ảnh trước",-1),("next","Ảnh sau",1)):
            c=tk.Canvas(self._gallery_bar,width=32,height=30,bg="#303030",highlightthickness=0,cursor="hand2",takefocus=1)
            c.pack(side="right" if key=="next" else "left",padx=2)
            x=11 if delta<0 else 21
            c.create_line(32-x,7,x,15,32-x,23,fill="white",width=2,capstyle="round",joinstyle="round",tags="arrow")
            for event in ("<ButtonRelease-1>","<Return>","<space>"):
                c.bind(event,lambda e,n=delta:self._step_image(n))
            GoiY(c,tip)
            self._local_buttons[key]=c
        self.bind("<Left>",lambda e:self._step_image(-1))
        self.bind("<Right>",lambda e:self._step_image(1))
        self._video_bar = tk.Frame(self, bg="#252525", height=32)
        self._play_btn = tk.Button(
            self._video_bar, text="⏸ Tạm dừng", command=self._toggle_video_pause,
            bg="#303030", fg="white", relief="flat", padx=10, cursor="hand2"
        )
        self._play_btn.pack(side="left", padx=(6, 4), pady=3)
        self._video_scale = tk.Scale(
            self._video_bar, from_=0, to=100, orient="horizontal", showvalue=False,
            bg="#252525", fg="white", troughcolor="#404040", highlightthickness=0,
            command=self._on_video_seek
        )
        self._video_scale.pack(side="left", fill="x", expand=True, padx=6)
        self._video_lbl = tk.Label(self._video_bar, text="0 / 0", bg="#252525", fg="#cccccc", width=14)
        self._video_lbl.pack(side="right", padx=(4, 8))
        self._canvas=tk.Canvas(self,bg="#111111",highlightthickness=0)
        self._canvas.pack(fill="both",expand=True,padx=6,pady=4)
        self._image_item=self._canvas.create_image(0,0,anchor="nw")
        self._canvas.bind("<Configure>",lambda e:self._redraw())
        self.protocol("WM_DELETE_WINDOW",self._on_close)
        self.bind("<Escape>",lambda e:self._on_close())
        self._imgsz=int(os.environ.get('FCW_IMGSZ','320'))
        if self._imgsz not in (256,320,640): raise ValueError('FCW_IMGSZ must be 256, 320 or 640')
        self._half=self._use_cuda and os.environ.get('FCW_HALF','0')=='1'
        self._worker=YoloWorker(MODEL_PATH,conf=DEFAULTS['conf_thr'],imgsz=self._imgsz,half=self._half)
        self._net=FCWNetwork()
        self._on_mode_change()
        self.after(30,self._tick)

    def _set_mode(self,mode):
        if self._mode.get()!=mode:
            self._mode.set(mode)
            self._on_mode_change()

    def _refresh_buttons(self):
        for k,c in self._buttons.items():
            active=k==self._mode.get() or k==self._view or (k=="detect" and self._overlay) or (k=="risk" and self._zone)
            c.configure(bg="#2563eb" if active else "#303030")
        if self._mode.get()=="image" and self._gallery:
            if not self._gallery_bar.winfo_manager():
                self._gallery_bar.pack(fill="x")
            self._gallery_label.configure(text=f"{self._gallery_index+1}/{len(self._gallery)}  {self._gallery[self._gallery_index].name}")
            for c in self._local_buttons.values():
                if len(self._gallery)>1:
                    c.itemconfigure("arrow",fill="white")
                    c.configure(cursor="hand2")
                else:
                    c.itemconfigure("arrow",fill="#777777")
                    c.configure(cursor="")
        else:
            self._gallery_bar.pack_forget()

    def _set_view(self,key):
        self._view=key
        self._refresh_buttons()
        self._redraw()

    def _toggle_boxes(self):
        self._overlay=not self._overlay
        self._refresh_buttons()
        self._redraw()

    def _toggle_zone(self):
        self._zone=not self._zone
        self._refresh_buttons()
        self._redraw()

    def _pick_image(self):
        path=filedialog.askopenfilename(filetypes=[("Ảnh","*.jpg *.jpeg *.png *.bmp *.webp")])
        if not path:return
        p=Path(path)
        self._open_gallery(p.parent,p)

    def _pick_gallery(self):
        root=SAMPLES
        folder=filedialog.askdirectory(initialdir=str(root))
        if folder:self._open_gallery(folder)

    def _open_gallery(self, folder, selected=None):
        try:paths=gallery_paths(folder)
        except OSError as exc:
            messagebox.showerror("Gallery",str(exc));return
        if not paths:
            messagebox.showinfo("Gallery","Không có ảnh trong thư mục")
            return
        self._gallery=paths
        self._gallery_index=paths.index(selected) if selected in paths else 0
        self._show_gallery_image()

    def _step_image(self, delta):
        if self._mode.get()!="image" or len(self._gallery)<2:return
        self._gallery_index=(self._gallery_index+delta)%len(self._gallery)
        self._show_gallery_image()

    def _show_gallery_image(self):
        path=self._gallery[self._gallery_index]
        self._mode.set("image")
        self._on_mode_change()
        try:
            with Image.open(path) as im: rgb=np.asarray(im.convert("RGB")).copy()
        except Exception as exc:
            messagebox.showerror("Ảnh mẫu",str(exc));return
        self._raw=rgb
        self._redraw()
        self._worker.submit(rgb,source=(self._epoch,time.monotonic()))

    def _invalidate_screen(self):
        self._epoch+=1
        self._worker.discard_pending()
        self._last_result=self._raw=self._shown=None
        self._refresh_buttons()
        self._redraw()

    def _reset_screen(self):
        if self._mode.get()!="screen_cam":return
        try:self._screen_config.unlink(missing_ok=True)
        except OSError as exc:
            messagebox.showerror("Reset",str(exc));return False
        self._screen_points=None
        self._invalidate_screen()
        return True

    def _open_screen(self):
        self._set_mode("screen_cam")
        self._calibrate_screen()

    def _calibrate_screen(self):
        if self._mode.get()!="screen_cam":return
        if self._screen_dialog is not None:
            self._screen_dialog.win.lift()
            return
        self._screen_dialog=ScreenDialog(self)

    def _apply_screen(self, points, aspect):
        save_points(self._screen_config,points,aspect)
        self._screen_points=points
        self._screen_aspect=aspect
        self._invalidate_screen()

    def _save_image(self):
        if self._shown is None:return
        path=filedialog.asksaveasfilename(defaultextension=".png",filetypes=[("PNG","*.png")])
        if path: Image.fromarray(self._shown).save(path)

    def _redraw(self):
        if self._raw is None:
            self._shown=None
            self._canvas.itemconfigure(self._image_item,image="")
            return
        result=self._last_result
        frame=(result[1] if result is not None and self._overlay else self._raw).copy()
        h,w=frame.shape[:2]
        if self._zone:
            cv2.rectangle(frame,(int(w*DEFAULTS["risk_x_min"]),int(h*DEFAULTS["risk_y_min"])),(int(w*DEFAULTS["risk_x_max"]),h-1),(255,180,40),2)
        if result is not None and self._overlay:
            for d in result[2]:
                group,label,color=label_info(str(d["label"]))
                if self._filter.get() not in ("all",group):continue
                x1,y1,x2,y2=d["xyxy"]
                rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
                cv2.rectangle(frame,(x1,y1),(x2,y2),rgb,2)
                cv2.putText(frame,f"{d['label']} {d['conf']:.0%}",(x1,max(14,y1-5)),cv2.FONT_HERSHEY_SIMPLEX,.45,rgb,1,cv2.LINE_AA)
        self._shown=frame
        x,y,dw,dh=tinh_khung_anh(max(1,self._canvas.winfo_width()),max(1,self._canvas.winfo_height()),w,h,self._view)
        self._photo=ImageTk.PhotoImage(Image.fromarray(frame).resize((dw,dh),Image.Resampling.BILINEAR))
        self._canvas.coords(self._image_item,x,y)
        self._canvas.itemconfigure(self._image_item,image=self._photo)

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
            self._net.clear(DEFAULTS['cyd_host'],self._epoch+1)
        if self._screen_dialog is not None:self._screen_dialog.close()
        self._release_sources()
        self._epoch += 1
        self._worker.discard_pending()
        self._raw = self._shown = self._last_result = None
        self._screen_original = None
        self._times = []
        self._cam_fps = 0.
        self._last_input_at = 0.
        self._next_video = 0.
        self._refresh_buttons()
        self._redraw()
        m = self._mode.get()
        self._last_real = m == 'real'
        if m == "video":
            self._video_bar.pack(fill="x", padx=6, pady=(0, 2), before=self._canvas)
            self._video_paused = False
            self._play_btn.configure(text="⏸ Tạm dừng")
            if self._video_path:
                self._cap = cv2.VideoCapture(self._video_path)
                self._video_total = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                self._video_scale.configure(to=max(1, self._video_total - 1))
                self._video_scale.set(0)
                self._video_lbl.configure(text=f"0 / {self._video_total}")
        else:
            self._video_bar.pack_forget()
            if m in ("real","screen_cam"):
                self._cam = Camera()
                self._cam.start()

    def _toggle_imgsz(self):
        self._imgsz = 640 if self._imgsz == 320 else 320
        self._imgsz_btn.configure(text=f"YOLO: {self._imgsz}")
        self._worker.close()
        self._worker = YoloWorker(MODEL_PATH, conf=DEFAULTS['conf_thr'], imgsz=self._imgsz, half=self._half)
        if self._raw is not None:
            self._worker.submit(self._epoch, self._raw)

    def _set_roi(self, key, var):
        try:
            val = max(0.0, min(1.0, float(var.get()) / 100.0))
            DEFAULTS[key] = val
            self._redraw()
        except Exception:
            pass

    def _toggle_video_pause(self):
        if self._mode.get() != "video":
            return
        self._video_paused = not self._video_paused
        self._play_btn.configure(text="▶ Phát" if self._video_paused else "⏸ Tạm dừng")

    def _on_video_seek(self, val):
        if self._mode.get() != "video" or self._cap is None or self._video_seeking:
            return
        idx = int(float(val))
        self._video_seeking = True
        try:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = self._cap.read()
            if ok:
                fps = self._cap.get(cv2.CAP_PROP_FPS) or 25
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                self._raw = rgb
                self._cam_fps = fps
                self._last_input_at = time.monotonic()
                self._worker.submit(self._epoch, rgb)
                self._redraw()
            self._video_lbl.configure(text=f"{idx} / {self._video_total}")
        finally:
            self._video_seeking = False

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
        if self._stop:return
        now=time.monotonic()
        mode=self._mode.get()
        devices=self._devices.snapshot()
        revs=(devices["camera_rev"],devices["cyd_rev"],devices["epoch"])
        if revs != self._device_revs:
            self._device_revs=revs
            if mode in ("real", "screen_cam"):
                self._epoch += 1
                self._worker.discard_pending()
                self._raw = self._last_result = self._screen_original = None
                self._last_input_at = 0.
                self._cam_fps = 0.
                self._redraw()
        DEFAULTS["cyd_host"]=devices["cyd"]
        sample=None
        if mode=="video" and self._cap is not None and not self._video_paused and not self._video_seeking and now>=self._next_video:
            fps=self._cap.get(cv2.CAP_PROP_FPS)
            self._next_video=now+1/max(1,min(120,fps if fps>0 else 25))
            ok,frame=self._cap.read()
            if not ok:
                self._cap.set(cv2.CAP_PROP_POS_FRAMES,0)
                ok,frame=self._cap.read()
            if ok:
                sample=(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB),fps,now)
                pos = int(self._cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
                self._video_seeking = True
                try:
                    self._video_scale.set(pos)
                    self._video_lbl.configure(text=f"{pos} / {self._video_total}")
                finally:
                    self._video_seeking = False
        elif self._cam is not None:
            from queue import Empty
            while True:
                try:
                    kind,value=self._cam.events.get_nowait()
                    # IP events are informational; registry is authoritative.
                    if kind=="camera_invalid":
                        self._epoch += 1
                        self._worker.discard_pending()
                        self._raw = self._last_result = self._screen_original = None
                        self._last_input_at = 0.
                        if mode == "real": self._net.submit(DEFAULTS["cyd_host"],self._epoch,0.,"UNKNOWN")
                except Empty:break
            packet=self._cam.latest()
            if packet is not None and devices["camera"] and packet[2] >= devices["changed_at"]:
                image,fps,stamp=packet
                sample=(np.asarray(image),fps,stamp)
        if sample is not None:
            rgb,self._cam_fps,stamp=sample
            self._last_input_at=stamp
            if mode=="screen_cam":
                self._screen_original=rgb.copy()
                if self._screen_points is not None:rgb=rectify(rgb,self._screen_points,self._screen_aspect)
            if self._crop_roi.get():
                h, w = rgb.shape[:2]
                x1 = max(0, min(w - 2, int(w * DEFAULTS.get("risk_x_min", 0.25))))
                x2 = max(x1 + 2, min(w, int(w * DEFAULTS.get("risk_x_max", 0.75))))
                y1 = max(0, min(h - 2, int(h * DEFAULTS.get("risk_y_min", 0.35))))
                y2 = max(y1 + 2, min(h, int(h * DEFAULTS.get("risk_y_max", 0.90))))
                rgb = np.ascontiguousarray(rgb[y1:y2, x1:x2])
            self._raw=rgb
            self._worker.submit(rgb,source=(self._epoch,stamp))
        result,error=self._worker.snapshot()
        valid=result is not None and result[0][0]==self._epoch and (mode=="image" or 0<=now-result[0][1]<=.6)
        if valid and result is not self._last_result:
            self._last_result=result
            self._times=[t for t in self._times if now-t<=2]+[now]
            self._redraw()
        elif not valid:
            self._last_result=None
            if sample is not None:self._redraw()
        if mode in ("real","screen_cam") and now-self._last_input_at>.6:
            self._raw=self._last_result=self._screen_original=None
            self._redraw()
        rate=self._worker.throughput()
        if now-self._last_poll>=.25:
            self._last_poll=now
            net=self._net.snapshot()
            fresh_net=mode=="real" and bool(devices["cyd"]) and net[0]==self._epoch and devices["changed_at"]<=net[3] and 0<=now-net[3]<1
            self._dist=net[1] if fresh_net else None
            self._network_error=net[2] if fresh_net else (("WAIT ACK" if devices["cyd"] else "CYD OFFLINE / AUTO DISCOVERY") if mode=="real" else "")
            state="UNKNOWN";count=0
            if valid:
                h,w=result[1].shape[:2]
                # Sign recognition is presentation only, not an obstacle warning.
                boxes=[d["xyxy"] for d in result[2] if label_info(str(d["label"]))[0] in ("car","person")]
                state,count=evaluate_fcw_risk(boxes,w,h,None)
            if mode=="real" and (not valid or time.monotonic()-result[0][1]>.6):state="UNKNOWN"
            if mode=="real":
                self._net.submit(DEFAULTS["cyd_host"],self._epoch,result[0][1] if valid else 0.,state)
            vision_state=state
            source="VISION_TEST" if mode!="real" else "WAIT_DATA"
            if mode=="real":
                state=net[5] if fresh_net else "UNKNOWN"
                source=net[6] if fresh_net else "WAIT_DATA"
            lat=net[4] if fresh_net else None
            self._status.configure(text=f'Mode: {mode} | FPS nhận: {self._cam_fps:.1f} | YOLO FPS: {rate:.1f} | {self._imgsz} / {"FP16" if self._half else "FP32"} | '+(f"{result[4]} | {result[3]:.1f} ms" if valid else error or "Chờ ảnh / YOLO"))
            self._detail.configure(text=f"FCW: {state} ({source}) | YOLO: {vision_state} | Vùng nguy cơ: {count} | Radar: "+(f"{self._dist:.1f} cm" if self._dist is not None else "--")+" | "+(self._network_error or ("CYD" if mode=="real" else "LOCAL TEST")))
            self._logger.log(mode=mode,cam_fps=self._cam_fps,proc_fps=rate,infer_ms=result[3] if valid else None,frame_age_ms=max(0,(time.monotonic()-result[0][1])*1000) if valid else None,http_latency_ms=lat,conn_state=self._network_error or ("ACK" if mode=="real" else "LOCAL_TEST"),warn_state=state,use_cuda=self._use_cuda)
        self.after(30,self._tick)

    def _on_close(self):
        self._stop = True
        if self._screen_dialog is not None:self._screen_dialog.close()
        self._net.close(DEFAULTS["cyd_host"] if self._last_real else None,self._epoch+1)
        self._release_sources()
        self._worker.stop()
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
    import os
    os.environ["ADAS_CAMERA_PROFILE"] = "FCW"
    app = FCWWindow()
    app.mainloop()


if __name__ == "__main__":
    main()
