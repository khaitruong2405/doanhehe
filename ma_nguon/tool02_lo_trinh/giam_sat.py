# TOOL03_MENU_FPS
"""Live camera and perception viewer for the model vehicle."""
import csv
import http.client
import json
import threading
import time
from pathlib import Path
from queue import Queue, Empty
from collections import deque
import tkinter as tk
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk
from hieu_chinh_va_day_lai.yolo.yolo_worker import YoloWorker
from .voice_bridge import VoiceBridge
from .do_hieu_nang import Measurement
from .ldw_test import LaneWarning, notify_cyd
from .cyd_link import Link
from .thanh_cong_cu_tool3 import ThanhCongCu
# TOOL03_LANE_FIT
# TOOL03_CYD_SYNC
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh
from hieu_chinh_va_day_lai.hinh_anh.ghi_cyd import _read
from hieu_chinh_va_day_lai.hinh_anh.bev_theo_cm import doc, ma_tran
from hieu_chinh_va_day_lai.hinh_anh.lan_cong_v6 import analyze, BoundaryTracker
from hieu_chinh_va_day_lai.giao_dien import GoiY
from hieu_chinh_va_day_lai.giao_dien_moi import GiaoDienMoi

CONFIG = Path(__file__).resolve().parents[1] / 'cau_hinh'
RUNS = CONFIG.parent.parent / 'data_chay' / 'yolo_dataset' / 'runs'
REFERENCE = CONFIG.parent / 'hieu_chinh_va_day_lai' / 'yolo' / 'Model' / 'autonomous_vehicle.pt'
BG = '#111111'
BAR = '#303030'
FG = '#f5f5f5'
ACCENT = '#2563eb'
CAMERA_MAX_AGE = .5
LANE_MAX_AGE = .3
BENCHMARK = CONFIG.parent.parent / 'data_chay' / 'ket_qua' / 'benchmark_nhanh_3.csv'


def load_config():
    return (json.loads((CONFIG/'cau_hinh_vung_quan_sat.json').read_text(encoding='utf-8-sig')),
            doc(CONFIG/'cau_hinh_bev_cm.json'),
            json.loads((CONFIG/'cau_hinh_mask_than_xe.json').read_text(encoding='utf-8-sig')))


def current_model():
    try:
        relative = (RUNS / 'active_model.txt').read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError):
        return REFERENCE
    try:
        best = (RUNS / relative).resolve()
    except (OSError, RuntimeError, ValueError):
        return REFERENCE
    if best.is_relative_to(RUNS.resolve()) and best.name == 'best.pt' and best.is_file():
        return best
    return REFERENCE


def describe(mode, observation, status):
    if mode == 'camera':
        return 'Camera trực tiếp'
    if mode in ('LKA', 'LWD'):
        if not observation or observation.get('tracking_confirmed') is not True:
            return f"{'LDW' if mode == 'LWD' else mode} | Chưa xác nhận được làn"
        if mode == 'LKA':
            state = {'FULL':'Hai biên', 'LEFT_ONLY':'Chỉ biên trái', 'RIGHT_ONLY':'Chỉ biên phải'}
            return 'LKA | Quan sát làn: ' + state.get(observation.get('state'), 'Không xác định') + ' | Lái tay'
        return 'LDW | Quan sát biên làn | Cảnh báo lệch làn chưa được hiệu chỉnh'
    if not status or status.get('ecu_online') is not True:
        return f'{mode} | Chưa có dữ liệu F103 mới'
    if mode == 'ABE':
        return 'ABE | ' + ('F103/CYD báo AEB STOP' if status.get('auto_stop_reason') == 'AEB_STOP' else 'Không có thông báo AEB STOP từ CYD')
    distance = status.get('distance_cm')
    if isinstance(distance, (int,float)) and 2 <= distance <= 400:
        return f'FCW | Khoảng cách trước: {distance:g} cm | Chỉ giám sát'
    return 'FCW | Chưa có khoảng cách trước hợp lệ'


class Viewer:
    def __init__(self, root, start_capture=True, integrated=False):
        self.root=root;self._root=root;self._max=False;self._normal_geometry=None;self._minimizing=False;self.stop_event=threading.Event()
        self.frames=Queue(1);self.messages=Queue();self.analysis_queue=Queue(1)
        self.mode='camera';self.frame=None;self.photo=None;self.stamp=0.;self.fps=0.
        self.camera_since = 0.
        self.observation=None;self.overlay=None;self.result_stamp=0.;self.cyd_ip=None;self.voice_bridge=VoiceBridge()
        self.cyd_link = Link()
        self.lane_lock = threading.Lock()
        self.lane_generation = 0
        self.lane_sample = None
        self.lane_stats = deque(maxlen=100)
        self.yolo_stats = deque(maxlen=100)
        self.yolo_worker = None
        self.yolo_since = 0.
        self.yolo_stamp = 0.
        self.yolo_overlay = self.yolo_error = None
        self.yolo_device = ''
        self.last_yolo_submit = 0.
        self.camera_status = 'Đang tìm camera…'
        self.camera_was_fresh = False
        self.lane_error = ''
        self.measurement = None
        self.benchmark_status = ''
        self.yolo_limit = tk.StringVar(root, '20' if integrated else '10')
        self.yolo_limit.trace_add('write', self.change_yolo_limit)
        try:
            self.yolo_font = ImageFont.truetype('arial.ttf', 13)
        except OSError:
            self.yolo_font = ImageFont.load_default()
        self.lane_enabled = tk.BooleanVar(root, not integrated)
        self.yolo_enabled = tk.BooleanVar(root, False)
        self.integrated = integrated
        self.ldw = LaneWarning()
        self.ldw_audio = tk.BooleanVar(root, False)
        self.ldw_event = None
        self.ldw_message = ''
        self.image_cache = {}
        from .cyd_sync_ui import CydSync
        self.sync = CydSync() if integrated and start_capture else None
        self.fit_mode = 'vua'
        root.title('ADAS · Tool 3' if integrated else 'CAMERA ADAS')
        root.geometry('1000x680');root.minsize(640,420);root.configure(bg=BG)
        # Use the native Windows title bar for Alt+Tab and the taskbar.
        tk.Frame(root,height=3,bg='#303030').pack(fill='x')
        toolbar = tk.Frame(root, bg=BAR)
        toolbar.pack(fill='x')
        if integrated:
            self.make_controls(toolbar)
        else:
            self.make_legacy_controls(toolbar)
        footer = tk.Frame(root, bg='#212121', padx=8, pady=6)
        footer.pack(side='bottom', fill='x')
        self.info = tk.Label(footer, bg='#212121', fg=FG, anchor='w', justify='left',
                             font=('Segoe UI', 9))
        self.info.pack(fill='x')
        if integrated:
            self.link_info = tk.Label(footer, bg='#212121', fg='#b4b4b4', anchor='w',
                                      justify='left', font=('Segoe UI', 9))
            self.link_info.pack(fill='x', pady=(2, 0))
        footer.bind('<Configure>', self.resize_footer)
        self.canvas=tk.Canvas(root,bg=BG,highlightthickness=0);self.canvas.pack(fill='both',expand=True,padx=6,pady=(4,0))
        self.image_item=self.canvas.create_image(0,0,anchor='nw')
        self.yolo_item = self.canvas.create_image(0, 0, anchor='nw')
        self.yolo_caption = self.canvas.create_text(0, 16, fill='white', font=('Segoe UI', 10, 'bold'))
        self.lane_caption = self.canvas.create_text(0, 16, fill='white', font=('Segoe UI', 10, 'bold'))
        self.notice=self.canvas.create_text(0,0,text='Đang tìm camera…',fill='#d0d0d0',font=('Segoe UI',11))
        self.canvas.bind('<Configure>',lambda e:self.render())
        root.protocol('WM_DELETE_WINDOW',self.close)
        if start_capture:
            threading.Thread(target=self.capture, name="adas-camera", daemon=True).start()
            threading.Thread(target=self.perception,daemon=True).start()
            threading.Thread(target=self.telemetry, name='adas-cyd-status', daemon=True).start()
            if not self.integrated:
                threading.Thread(target=self.audio, name='adas-cyd-voice', daemon=True).start()
        root.after(50,self.tick)

    def make_legacy_controls(self, toolbar):
        root = self.root
        self.groups=[]
        for name,icon,modes in [('Camera','camera',()),('Làn đường','lane',('LKA','LWD')),('Giám sát','monitor',('ABE','FCW'))]:
            box=tk.Frame(toolbar,bg=BAR);box.pack(side='left')
            button=tk.Canvas(box,width=48,height=36,bg=BAR,highlightthickness=0,cursor='hand2',takefocus=1);button.pack(side='left',padx=3,pady=2)
            self.draw_icon(button,icon);GoiY(button,name)
            submenu=tk.Frame(box,bg=BAR)
            for mode in modes:
                b=tk.Button(submenu,text=mode,command=lambda m=mode:self.select(m),bg=BAR,fg=FG, activebackground=ACCENT, activeforeground='white',relief='flat',font=('Segoe UI',10,'bold'),padx=10)
                b.pack(side='left');GoiY(b,mode)
            if modes:
                button.bind('<Enter>',lambda e,s=submenu:s.pack(side='left'),add='+')
                button.bind('<Button-1>',lambda e,s=submenu:s.pack(side='left'))
                button.bind('<Return>',lambda e,s=submenu:s.pack(side='left'))
                box.bind('<Leave>',lambda e,b=box,s=submenu:root.after(150,lambda:self.hide_menu(b,s)))
            else:
                button.bind('<Button-1>',lambda e:self.select('camera'));button.bind('<Return>',lambda e:self.select('camera'))
            self.groups.append((button,submenu))
        self.mode_label=tk.Label(toolbar,text='CAMERA',bg=BAR,fg=FG,font=('Segoe UI',9,'bold'));self.mode_label.pack(side='right',padx=12)

    def make_controls(self, toolbar):
        self.toolbar = ThanhCongCu(toolbar, self)

    def resize_footer(self, event):
        width = max(1, event.width - 16)
        self.info.configure(wraplength=width)
        if self.integrated:
            self.link_info.configure(wraplength=width)

    def set_measurement_label(self, text):
        if self.integrated:
            self.toolbar.measurement_label(text)
            self.toolbar.refresh()

    def capture(self):
        if self.sync is not None and self.sync.feed is not None:
            self.sync.start_camera(self.stop_event, self.frames, self.messages, thu_nhan_hinh_anh)
            return
        while not self.stop_event.is_set():
            thu_nhan_hinh_anh(self.stop_event, self.frames, self.messages)
            if not self.integrated or self.stop_event.wait(2.0):
                return

    # Reuse existing tested window dragging/resizing/taskbar behaviour.
    _taskbar=GiaoDienMoi._taskbar
    _minimize=GiaoDienMoi._minimize
    _map=GiaoDienMoi._map
    _restore_chrome=GiaoDienMoi._restore_chrome
    _workarea=GiaoDienMoi._workarea
    _toggle_max=GiaoDienMoi._toggle_max
    _drag_start=GiaoDienMoi._drag_start
    _drag_move=GiaoDienMoi._drag_move
    _tao_vien_resize=GiaoDienMoi._tao_vien_resize
    _resize_start=GiaoDienMoi._resize_start
    _resize_move=GiaoDienMoi._resize_move

    def make_title(self):
        root=self.root
        root.overrideredirect(True)
        self._title=tk.Frame(root,bg='#eee8ef',height=32)
        self._title.pack(fill='x');self._title.pack_propagate(False)
        label=tk.Label(self._title,text='ADAS · Tool 3' if self.integrated else 'CAMERA ADAS',bg='#eee8ef',fg='#171717',font=('Segoe UI',10,'bold'))
        label.place(relx=.5,rely=.5,anchor='center')
        for widget in (self._title,label):
            widget.bind('<ButtonPress-1>',self._drag_start);widget.bind('<B1-Motion>',self._drag_move)
            widget.bind('<Double-Button-1>',lambda e:self._toggle_max())
        for i,(symbol,action) in enumerate((('×',self.close),('□',self._toggle_max),('−',self._minimize))):
            button=tk.Canvas(self._title,width=42,height=30,bg='#eee8ef',highlightthickness=0,cursor='hand2')
            button.place(relx=1,x=-42*i,anchor='ne')
            button.create_text(21,15,text=symbol,fill='#202020',font=('Segoe UI',13))
            button.bind('<Button-1>',lambda e,fn=action:fn())
            if i==1:self._max_button=button
        root.bind('<Map>',self._map,add='+')
        root.bind('<Alt-F4>',lambda e:self.close())
        root.after_idle(self._taskbar)
        root.after_idle(self._tao_vien_resize)

    def hide_menu(self,box,submenu):
        if not self.stop_event.is_set():
            x,y=self.root.winfo_pointerxy()
            if not (box.winfo_rootx()<=x<box.winfo_rootx()+box.winfo_width() and box.winfo_rooty()<=y<box.winfo_rooty()+box.winfo_height()):submenu.pack_forget()

    @staticmethod
    def draw_icon(c,kind):
        color='#414141'
        if kind=='camera':
            c.create_rectangle(8,10,39,29,outline=color,width=2);c.create_rectangle(13,6,23,10,outline=color);c.create_oval(17,12,31,26,outline=color,width=2)
        elif kind=='lane':
            c.create_polygon(14,5,34,5,40,31,8,31,fill='',outline=color,width=2)
            for y in (7,17,27):c.create_line(24,y,24,y+5,fill=color,width=2)
        else:
            c.create_rectangle(8,5,39,26,outline=color,width=2);c.create_line(24,26,24,31,fill=color,width=2);c.create_line(15,32,33,32,fill=color,width=2);c.create_line(12,20,18,13,24,19,31,10,35,15,fill=color)

    def reset_ldw(self):
        self.ldw.reset()
        self.ldw_event = None
        self.ldw_message = ''

    def select(self,mode):
        previous = self.mode
        self.mode = mode
        if previous != mode:
            self.clear_lane()
        if self.integrated:
            self.toolbar.refresh()
        else:
            self.mode_label.configure(text={'LWD':'LDW', 'ABE':'AEB'}.get(mode, mode.upper()))
        self.render()

    def clear_lane(self):
        self.reset_ldw()
        with self.lane_lock:
            self.lane_generation += 1
            self.lane_sample = None
            self.observation = self.overlay = None
            self.result_stamp = 0.
        self.lane_stats.clear()
        self.lane_error = ''
        try:
            self.analysis_queue.get_nowait()
        except Empty:
            pass

    def switch_lane(self):
        self.clear_lane()
        self.cancel_measurement('Đã đổi chế độ OpenCV')
        self.render()

    def clear_yolo(self):
        self.yolo_since = time.monotonic()
        self.last_yolo_submit = self.yolo_stamp = 0.
        self.yolo_overlay = self.yolo_error = None
        self.yolo_stats.clear()
        if self.yolo_worker is not None:
            self.yolo_worker.discard_pending()

    def switch_yolo(self):
        self.clear_yolo()
        self.cancel_measurement('Đã đổi chế độ YOLO')
        if self.yolo_enabled.get() and self.yolo_worker is None:
            path = current_model()
            self.yolo_worker = YoloWorker(path)
            self.yolo_model = path.name if path == REFERENCE else path.parent.parent.name
        self.render()

    def change_yolo_limit(self, *_):
        self.clear_yolo()
        self.cancel_measurement('Đã đổi giới hạn FPS của YOLO')

    def yolo_rate(self):
        value = self.yolo_limit.get()
        return int(value) if value.isdecimal() else 0

    def camera_fresh(self, now):
        return self.frame is not None and 0 <= now - self.stamp <= CAMERA_MAX_AGE

    def lose_camera(self):
        with self.lane_lock:
            self.frame, self.stamp, self.fps = None, 0., 0.
        self.camera_since = time.monotonic()
        self.clear_lane()
        self.clear_yolo()
        self.camera_was_fresh = False
        self.cancel_measurement('Mất khung hình camera')

    def perception(self):
        if self.integrated:
            return self.preview_lanes()
        tracker=BoundaryTracker();key=None;last_generation=None;projection_key=None
        while not self.stop_event.is_set():
            try:generation,raw,stamp=self.analysis_queue.get(timeout=.2)
            except Empty:continue
            try:
                newkey=tuple((CONFIG/n).stat().st_mtime_ns for n in ('cau_hinh_vung_quan_sat.json','cau_hinh_bev_cm.json','cau_hinh_mask_than_xe.json'))
                if generation != last_generation:
                    tracker.reset()
                    last_generation = generation
                if newkey!=key:roi,cfg,body=load_config();tracker.reset();key=newkey
                age = time.monotonic() - stamp
                if age > CAMERA_MAX_AGE:
                    continue
                frame=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2BGR)
                _,a=analyze(frame,roi,cfg,body,age,140,tracker,stamp)
                q=np.asarray(a.get('path_cm',[]),np.float32).reshape(-1,2)
                if len(q) and a.get('tracking_confirmed') is True:
                    size = (frame.shape[1], frame.shape[0])
                    if projection_key != (newkey, size):
                        inverse = np.linalg.inv(ma_tran(cfg, size))
                        projection_key = (newkey, size)
                    uv=cv2.perspectiveTransform(q[None],inverse)[0]
                    cv2.polylines(frame,[np.rint(uv).astype(np.int32)],False,(0,230,255),2)
                overlay = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                with self.lane_lock:
                    if generation == self.lane_generation:
                        self.lane_sample = (stamp, a, overlay, '')
            except Exception as exc:
                tracker.reset()
                with self.lane_lock:
                    if generation == self.lane_generation:
                        self.lane_sample = (stamp, None, None, 'Hiệu chỉnh Tool 01: ' + str(exc))

    def preview_lanes(self):
        from .lane_view import LanePreview
        preview = LanePreview(CONFIG)
        last_generation = None
        while not self.stop_event.is_set():
            try:
                generation, raw, stamp = self.analysis_queue.get(timeout=.2)
            except Empty:
                continue
            with self.lane_lock:
                if generation != self.lane_generation:
                    continue
                mode = self.mode
            if time.monotonic() - stamp > CAMERA_MAX_AGE:
                continue
            if generation != last_generation:
                last_generation = generation
                preview.reset()
            try:
                observation, overlay = preview.process(raw, stamp, mode)
                sample = stamp, observation, overlay, ''
            except (OSError, KeyError, ValueError, TypeError, cv2.error) as error:
                preview.reset()
                sample = stamp, None, None, str(error)
            with self.lane_lock:
                if generation == self.lane_generation:
                    self.lane_sample = sample

    def set_fit(self, mode):
        self.fit_mode = mode
        self.render()


    def telemetry(self):
        while not self.stop_event.is_set():
            ip = self.cyd_ip
            if ip:
                if self.integrated:
                    # Core is the sole device poller. Use the actual receipt stamp,
                    # never promote stale IPC data to a new successful response.
                    snapshot = self.sync.data if self.sync is not None else {}
                    status = snapshot.get('cyd') or {}
                    stamp = snapshot.get('cyd_stamp')
                    now = time.monotonic()
                    if (status and isinstance(stamp,(int,float))
                            and 0 <= now-stamp <= .8):
                        self.cyd_link = self.cyd_link.success(ip,status,stamp)
                    else:
                        self.cyd_link = Link(ip, error=snapshot.get('cyd_error') or 'Chờ dữ liệu ADAS Core')
                else:
                    try:
                        status = _read(ip, timeout=.8)
                    except (OSError, ValueError, http.client.HTTPException) as error:
                        self.cyd_link = self.cyd_link.failure(ip, error)
                    else:
                        self.cyd_link = self.cyd_link.success(ip, status, time.monotonic())
            self.stop_event.wait(.10 if self.integrated else .65)

    def audio(self):
        last_alert = 0
        while not self.stop_event.is_set():
            ip = self.cyd_ip
            if ip:
                with self.lane_lock:
                    frame_stamp = self.stamp
                    result_stamp, observation = self.result_stamp, self.observation
                self.voice_bridge.publish(ip, frame_stamp, result_stamp, observation)
                event = self.ldw_event
                if event and event[0] != last_alert and 0 <= time.monotonic() - result_stamp <= .30:
                    last_alert = event[0]
                    try:
                        notify_cyd(ip, event[1])
                    except (OSError, ValueError, http.client.HTTPException) as error:
                        self.ldw_message = f'CYD lỗi: {error}'
                    else:
                        self.ldw_message = 'CYD đã nhận cảnh báo'

            self.stop_event.wait(.5)

    def read_camera_messages(self):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except Empty:
                return
            if kind == 'cyd_ip':
                self.cyd_ip = value
            elif kind in ('loi', 'trang_thai'):
                self.camera_status = str(value)
            elif kind == 'ket_thuc' and self.integrated:
                if self.camera_was_fresh:
                    self.lose_camera()

    def submit_frame(self, stamp, frame, now):
        measurement = self.measurement
        measuring = measurement is not None and measurement.start <= now < measurement.end
        if measuring:
            measurement.preview_frames += 1
        if self.lane_enabled.get():
            try:
                self.analysis_queue.get_nowait()
            except Empty:
                pass
            self.analysis_queue.put_nowait((self.lane_generation, frame, stamp))
            if measuring:
                measurement.lane_submitted += 1
        if not self.yolo_enabled.get() or self.yolo_worker is None or stamp < self.yolo_since:
            return
        rate = self.yolo_rate()
        if rate and stamp - self.last_yolo_submit < 1 / rate:
            return
        self.yolo_worker.submit(np.asarray(frame), source=stamp)
        self.last_yolo_submit = stamp
        if measuring:
            measurement.yolo_submitted += 1

    def collect_lane(self):
        with self.lane_lock:
            pair = self.lane_sample
            self.lane_sample = None
            if pair is not None:
                self.result_stamp, self.observation, self.overlay, self.lane_error = pair
        if pair is not None and pair[2] is not None:
            self.lane_stats.append((time.monotonic(), pair[0]))
            return pair[0]
        return None

    def collect_yolo(self):
        result, self.yolo_error = self.yolo_worker.snapshot()
        if not result or result[0] < self.yolo_since or result[0] <= self.yolo_stamp:
            return None
        self.yolo_stamp, raw, detections, _, self.yolo_device = result
        self.yolo_stats.append((time.monotonic(), self.yolo_stamp))
        self.yolo_overlay = Image.fromarray(raw).copy()
        draw = ImageDraw.Draw(self.yolo_overlay)
        for detection in detections:
            x1, y1, x2, y2 = detection['xyxy']
            draw.rectangle((x1, y1, x2, y2), outline='#57e3a7', width=2)
            label = f"{detection['label']} {detection['conf']:.0%}"
            try:
                draw.text((x1 + 2, max(0, y1 - 12)), label, fill='white', font=self.yolo_font)
            except UnicodeEncodeError:
                draw.text((x1 + 2, max(0, y1 - 12)), label.encode('ascii', 'replace').decode(),
                          fill='white', font=self.yolo_font)
        return self.yolo_stamp

    def tick(self):
        if self.stop_event.is_set():
            return
        self.read_camera_messages()
        try:
            frame, fps, stamp = self.frames.get_nowait()
        except Empty:
            pass
        else:
            now = time.monotonic()
            if stamp >= self.camera_since and 0 <= now - stamp <= CAMERA_MAX_AGE:
                with self.lane_lock:
                    self.frame, self.fps, self.stamp = frame, fps, stamp
                self.camera_was_fresh = True
                self.submit_frame(stamp, frame, now)
        now = time.monotonic()
        fresh = self.camera_fresh(now)
        if not fresh and self.camera_was_fresh:
            self.lose_camera()
            self.camera_status = 'Camera mất khung hình · Đang chờ kết nối'
        lane = self.collect_lane() if fresh and self.lane_enabled.get() else None
        if self.integrated and self.mode == 'LWD' and self.lane_enabled.get():
            event = self.ldw.update(self.result_stamp if fresh else None, self.observation, now)
            if self.ldw.active is None:
                self.ldw_event = None
            elif self.ldw_audio.get() and (event or self.ldw_event):
                active_event = event or self.ldw_event
                self.ldw_event = active_event
        yolo = self.collect_yolo() if fresh and self.yolo_enabled.get() and self.yolo_worker else None
        self.render()
        now = time.monotonic()
        if self.measurement is not None:
            if lane is not None and now-lane <= LANE_MAX_AGE:
                self.measurement.add_result('lane', lane, now)
            if yolo is not None and now-yolo <= CAMERA_MAX_AGE:
                self.measurement.add_result('yolo', yolo, now)
            if self.lane_error or self.yolo_error:
                self.cancel_measurement('Nhánh xử lý báo lỗi')
            elif now >= self.measurement.end:
                self.save_sample()
        self.root.after(16 if self.integrated else 80, self.tick)

    @staticmethod
    def measure(samples, now):
        recent = [(completed, stamp) for completed, stamp in samples if now - completed <= 2.]
        if not recent:
            return None
        fps = (len(recent)-1) / (recent[-1][0]-recent[0][0]) if len(recent)>1 else 0.
        p95 = np.percentile([(completed - stamp)*1000 for completed, stamp in recent], 95)
        return fps, p95, len(recent)

    @classmethod
    def performance(cls, samples, now):
        metric = cls.measure(samples, now)
        return f'{metric[0]:.1f} FPS · P95 {metric[1]:.0f} ms' if metric else '—'

    def start_measurement(self):
        if self.measurement is not None:
            self.cancel_measurement('Đã dừng')
            return
        now = time.monotonic()
        if not self.camera_fresh(now):
            self.benchmark_status = 'Cần ảnh camera mới để bắt đầu đo.'
        elif self.lane_enabled.get() and (not self.lane_stats or now-self.lane_stats[-1][0] > .8):
            self.benchmark_status = 'Chờ kết quả OpenCV để bắt đầu đo.'
        elif self.yolo_enabled.get() and (not self.yolo_stats or now-self.yolo_stats[-1][0] > 1.):
            self.benchmark_status = 'Chờ YOLO chạy xong khung đầu để bắt đầu đo.'
        else:
            self.measurement = Measurement(now, self.lane_enabled.get(),
                                           self.yolo_enabled.get(), self.yolo_rate())
            self.benchmark_status = ''
            self.set_measurement_label('Dừng đo')
        self.render()

    def cancel_measurement(self, reason):
        if self.measurement is not None:
            self.measurement = None
            self.benchmark_status = f'Hủy phép đo · {reason}'
            self.set_measurement_label('Đo 10 giây')

    def save_sample(self):
        measurement, self.measurement = self.measurement, None
        self.set_measurement_label('Đo 10 giây')
        try:
            BENCHMARK.parent.mkdir(parents=True, exist_ok=True)
            with BENCHMARK.open('a', newline='', encoding='utf-8') as output:
                writer = csv.writer(output)
                if output.tell() == 0:
                    writer.writerow(('datetime', 'lane_enabled', 'yolo_enabled', 'yolo_limit_fps',
                                     'preview_input_fps', 'lane_submitted', 'lane_displayed', 'lane_fps',
                                     'lane_p95_ms', 'yolo_submitted', 'yolo_displayed', 'yolo_fps',
                                     'yolo_p95_ms', 'camera_width', 'camera_height', 'yolo_device',
                                     'yolo_model'))
                writer.writerow((time.strftime('%Y-%m-%dT%H:%M:%S'), *measurement.row(),
                                 *self.frame.size, self.yolo_device if measurement.yolo_enabled else '',
                                 self.yolo_model if measurement.yolo_enabled else ''))
        except OSError as exc:
            self.benchmark_status = f'Lỗi lưu số đo: {exc}'
        else:
            self.benchmark_status = f'Đã lưu số đo · {BENCHMARK.name}'
        self.render()

    def show_image(self, item, image, x, y, width, height):
        from hieu_chinh_va_day_lai.giao_dien import tinh_khung_anh

        key = (x, y, width, height, self.fit_mode)
        saved = self.image_cache.get(item)
        if saved is not None and saved[0] is image and saved[1] == key:
            return saved[2]
        if image is None:
            self.canvas.itemconfigure(item, image='')
            self.image_cache[item] = (None, key, None)
            return None
        width, height = max(1, width), max(1, height)
        iw, ih = image.size
        left, top, rw, rh = tinh_khung_anh(width, height, iw, ih, self.fit_mode)
        x0, y0 = max(0, -left), max(0, -top)
        x1, y1 = min(rw, width-left), min(rh, height-top)
        region = (x0*iw/rw, y0*ih/rh, x1*iw/rw, y1*ih/rh)
        scaled = image.resize((x1-x0, y1-y0), Image.Resampling.BILINEAR, box=region)
        photo = ImageTk.PhotoImage(scaled)
        self.canvas.itemconfigure(item, image=photo)
        self.canvas.coords(item, x+left+x0, y+top+y0)
        self.image_cache[item] = (image, key, photo)
        return photo


    def render(self):
        w=max(1,self.canvas.winfo_width());h=max(1,self.canvas.winfo_height());now=time.monotonic()
        fresh = self.camera_fresh(now)
        lane_on, yolo_on = self.lane_enabled.get(), self.yolo_enabled.get()
        lane_fresh = fresh and lane_on and 0 <= now-self.result_stamp <= LANE_MAX_AGE
        a = self.observation if lane_fresh else None
        link = self.cyd_link
        known_status = link.latest(self.cyd_ip, now)
        status = known_status if not link.error else None
        lane_picture = self.overlay if lane_fresh and self.overlay is not None else (self.frame if fresh else None)
        if fresh and lane_on and self.mode in ('LWD', 'LKA') and self.sync is not None:
            core_image = self.sync.lane_image(self.mode)
            if core_image is not None:
                a, lane_picture = core_image
                lane_fresh = True
        yolo_fresh = fresh and 0 <= now - self.yolo_stamp <= CAMERA_MAX_AGE
        yolo_picture = self.yolo_overlay if yolo_fresh else (self.frame if fresh else None)
        split = self.integrated and lane_on and yolo_on
        if not self.integrated and self.mode not in ('LKA','LWD'):
            lane_picture = self.frame if fresh else None
        picture = yolo_picture if yolo_on and not split else lane_picture
        column = w // 2 if split else w
        top = 26 if split else 0
        self.photo = self.show_image(self.image_item, picture, 0, top, column, h-top)
        self.yolo_photo = self.show_image(self.yolo_item, yolo_picture if split else None,
                                          column, top, w-column, h-top)
        self.canvas.coords(self.lane_caption, column//2, 13)
        self.canvas.coords(self.yolo_caption, column+(w-column)//2, 13)
        self.canvas.itemconfigure(self.lane_caption, text=('OpenCV' if lane_fresh else 'OpenCV · Chờ kết quả mới') if split else '')
        self.canvas.itemconfigure(self.yolo_caption, text=('YOLO' if yolo_fresh else 'YOLO · Chờ kết quả mới') if split else '')
        self.canvas.coords(self.notice,w//2,h//2)
        self.canvas.itemconfigure(self.notice,text='' if fresh else self.camera_status)
        detail = describe(self.mode, a, status)
        if self.integrated:
            if self.mode in ('LWD', 'LKA') or lane_on:
                if not lane_on:
                    lane_detail = 'OpenCV đang tắt'
                elif a is None:
                    lane_detail = 'OpenCV · Chờ khung xử lý mới'
                else:
                    lane_detail = a.get('lane_view', 'OpenCV')
                detail = lane_detail if self.mode in ('LWD', 'LKA', 'camera') else detail + ' | ' + lane_detail
            lane = self.performance(self.lane_stats, now) if lane_on else 'Tắt'
            yolo = self.performance(self.yolo_stats, now) if yolo_on else 'Tắt'
            if yolo_on and self.yolo_error:
                yolo = self.yolo_error[:140]
            elif yolo_on and self.yolo_device:
                yolo += f' · {self.yolo_device} · {self.yolo_model}'
            source = f'Camera: {self.fps:.0f} FPS' if fresh else 'Camera: chờ ảnh'
            self.link_info.configure(text=f'{source}  ·  {link.describe(self.cyd_ip, now)}')
            enabled = []
            if lane_on:
                enabled.append(f'OpenCV {lane}')
            if yolo_on:
                enabled.append(f'YOLO {yolo}')
            if enabled:
                detail += '  ·  ' + '  ·  '.join(enabled)
            if self.measurement is not None:
                remaining = max(0, self.measurement.end - now)
                detail += f'  |  Đang đo {remaining:.0f} giây'
            elif self.benchmark_status:
                detail += f'  |  {self.benchmark_status}'
        if lane_on and self.lane_error:
            detail += f'  |  {self.lane_error}'
        if self.integrated and self.sync is not None:
            synced = self.sync.describe()
            if synced:
                detail += ' | ' + synced
        self.info.configure(text=detail)

    def close(self):
        if self.sync is not None:
            self.sync.close()
        self.stop_event.set()
        if self.yolo_worker is not None:
            self.yolo_worker.stop()
        self.root.destroy()


def main(integrated=False):
    cv2.setNumThreads(1);root=tk.Tk();Viewer(root, integrated=integrated);root.mainloop()


if __name__=='__main__':main()
