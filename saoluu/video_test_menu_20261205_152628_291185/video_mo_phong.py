"""Process prerecorded frames using Tool 1 diagnostics and offline lane preview."""
import tkinter as tk
import threading

import cv2
import numpy as np
from PIL import Image

from .hieu_chinh.hieu_chinh_phoi_canh import tao_anh_bev
from .hinh_anh.dieu_khien_lka_v6 import LKA
from .hinh_anh.giam_sat_bien_sa_hinh import giam_sat
from .hinh_anh.lan_cong_v6 import BoundaryTracker, analyze
from .hinh_anh.lan_metric_v4 import mask_than
from .hinh_anh.nhan_dien_lan_opencv import _vung_tong, phan_tich
from .hinh_anh.roi_dong import tim_roi_dong
from .video_test import VideoTest
from . import lan_dashcam

PROCESS = {
    'gray': 'Ảnh xám', 'blur': 'Gaussian Blur', 'roi': 'Vùng quan sát (ROI)',
    'canny': 'Canny', 'white': 'Lọc vạch trắng', 'bev': 'Phối cảnh BEV',
}
LANE = {
    'lane': 'Nhận diện làn', 'dynamic': 'ROI động theo biên',
    'boundary': 'Giám sát biên sa hình', 'lka': 'LKA V6 · PWM ảo',
}
NAMES = {'original': 'Ảnh gốc', **PROCESS, **LANE}


def road_roi(horizon):
    return {
        'tong': [(0, horizon), (1, horizon), (1, 1), (0, 1)],
        'lan': [(.40, horizon), (.60, horizon), (.91, .99), (.09, .99)],
    }


class VideoMoPhong(VideoTest):
    def __init__(self, window):
        super().__init__(window)
        self.source = window.app
        self.view = 'original'
        self.profile = tk.StringVar(self, 'Video đường thực')
        self.roi_top = tk.IntVar(self, 44)
        self.roi_bottom = tk.IntVar(self, 74)
        self.white = tk.IntVar(self, self.source._cv_white.get())
        self.dark = tk.IntVar(self, self.source._cv_dark.get())
        self.use_body = tk.BooleanVar(self, True)
        self.view_label = tk.StringVar(self, NAMES[self.view])
        self.frame_cache = None
        self.seek_job = None
        self.seek_state = None
        self.metric_last = None
        self.metric_tracker = BoundaryTracker()
        self.lka = LKA()

    def add_controls(self, before):
        bar = tk.Frame(self.app._root, bg='#202b3a', padx=8, pady=6)
        bar.pack(fill='x', before=before)
        tk.Button(bar, text='Ảnh gốc', command=lambda: self.choose('original')).pack(side='left', padx=3)
        for title, options in (('Xử lý ảnh', PROCESS), ('Nhận diện làn', LANE)):
            button = tk.Menubutton(bar, text=title + ' ▾', relief='raised', padx=7)
            menu = tk.Menu(button, tearoff=False)
            for key, label in options.items():
                menu.add_command(label=label, command=lambda key=key: self.choose(key))
            if title == 'Xử lý ảnh':
                menu.add_separator()
                menu.add_command(label='Điều chỉnh ngưỡng / mask thân xe', command=self.show_settings)
            button.configure(menu=menu)
            button.pack(side='left', padx=3)
        tk.Label(bar, textvariable=self.view_label, bg='#202b3a', fg='white').pack(side='right', padx=5)
        tk.OptionMenu(bar, self.profile, 'Video đường thực', 'Video sa hình',
                      command=self.change_settings).pack(side='left', padx=3)

    def show_settings(self):
        window = tk.Toplevel(self.app._root)
        window.title('Thiết lập video')
        if self.profile.get() == 'Video đường thực':
            sliders = (('Mép trên ROI (%)', self.roi_top, 30, 65),
                       ('Mép dưới ROI (%)', self.roi_bottom, 67, 95))
        else:
            tk.Checkbutton(window, text='Áp dụng mask thân xe đã lưu', variable=self.use_body,
                           command=self.change_settings).pack(anchor='w', padx=10)
            sliders = (('Ngưỡng trắng', self.white, 90, 210), ('Ngưỡng tối', self.dark, 35, 130))
        for label, value, low, high in sliders:
            tk.Scale(window, label=label, variable=value, from_=low, to=high,
                     orient='horizontal', length=250, command=self.change_settings).pack(padx=10)

    def select_mode(self, mode):
        super().select_mode(mode)
        if mode == 'loc':
            self.check.pack_forget()
            self.lane_views.pack_forget()
            self.title.configure(text='Video test')

    def choose(self, view):
        self.view = view
        self.view_label.set(NAMES[view])
        self.process()

    def change_settings(self, *_):
        self.frame_cache = None
        self.metric_last = None
        self.process()

    def cancel_seek(self):
        if self.seek_job is not None:
            self.after_cancel(self.seek_job)
            self.seek_job = None
        if self.seek_state is not None:
            lock, state = self.seek_state
            with lock:
                state['cancelled'] = True
                result = state.get('result')
            if result is not None and result[0] is not None:
                result[0].release()
            self.seek_state = None

    def close_clip(self, restore=True):
        self.cancel_seek()
        super().close_clip(restore=restore)

    def step(self):
        if self.seek_state is None:
            super().step()

    def toggle_play(self):
        if self.seek_state is None:
            super().toggle_play()

    def end_seek(self, _event=None):
        if self.capture is None or self.total <= 1 or self.seek_state is not None:
            return
        self.set_playing(False)
        path, number = self.video_path, int(self.position.get())
        lock, state = threading.Lock(), {}
        self.seek_state = (lock, state)
        self.position.configure(state='disabled')
        self.status.configure(text='Đang tua video…')

        def decode():
            capture = None
            ok, frame = False, None
            try:
                capture = cv2.VideoCapture(path)
                if capture.isOpened() and capture.set(cv2.CAP_PROP_POS_FRAMES, number):
                    ok, frame = capture.read()
            except (cv2.error, OSError):
                pass
            with lock:
                if state.get('cancelled'):
                    if capture is not None:
                        capture.release()
                else:
                    state['result'] = (capture, ok, frame)

        threading.Thread(target=decode, daemon=True).start()
        self.seek_job = self.after(25, self.finish_seek, number, self.resume_seek)

    def finish_seek(self, number, resume):
        lock, state = self.seek_state
        with lock:
            result = state.get('result')
        if result is None:
            self.seek_job = self.after(25, self.finish_seek, number, resume)
            return
        self.seek_job = self.seek_state = None
        capture, ok, frame = result
        self.position.configure(state='normal')
        if not ok:
            if capture is not None:
                capture.release()
            self.update_time()
            self.status.configure(text='Không đọc được vị trí đã chọn.')
            return
        self.capture.release()
        self.capture, self.frame, self.frame_number = capture, frame, number
        self.invalidate()
        self.frame_cache = self.metric_last = None
        self.update_time()
        self.process()
        self.set_playing(resume)

    def process(self):
        if self.mode != 'loc':
            super().process()
            return
        if self.frame is None:
            return
        self.result = None
        label = NAMES[self.view]
        try:
            if self.view != 'original':
                image, detail = self.render_view()
                self.result = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image
                if detail:
                    label += ' · ' + detail
        except (cv2.error, ValueError, KeyError, TypeError) as error:
            label += f' · {error}'
        self.status.configure(text=label)
        self.draw()
        self.schedule()

    def prepared(self):
        """Retain intermediate images when changing views on a paused frame."""
        dashcam = self.profile.get() == 'Video đường thực'
        roi = road_roi(self.roi_top.get() / 100) if dashcam else self.source.cac_vung
        body_cfg = None if dashcam or not self.use_body.get() else self.source._body_cfg
        key = (dashcam, repr(roi), repr(body_cfg), self.white.get(), self.dark.get(), self.roi_bottom.get())
        if (self.frame_cache is not None and self.frame_cache[0] is self.frame
                and self.frame_cache[1] == key):
            return self.frame_cache[2]
        frame = self.frame
        if body_cfg is not None:
            width, height = body_cfg['size']
            h, w = frame.shape[:2]
            if w * height != h * width:
                raise ValueError('Video khác tỷ lệ camera đã hiệu chỉnh. Chọn Video đường thực hoặc tắt mask.')
            if (w, h) != (width, height):
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        h, w = frame.shape[:2]
        body = mask_than((w, h), body_cfg)
        work = cv2.bitwise_and(frame, frame, mask=body)
        region = cv2.bitwise_and(_vung_tong(h, w, roi), body)
        values = {'frame': frame, 'work': work, 'roi': roi, 'region': region,
                  'body': body, 'body_cfg': body_cfg, 'dashcam': dashcam}
        self.frame_cache = (self.frame, key, values)
        return values

    def render_view(self):
        values = self.prepared()
        frame, work, roi, area = (values[key] for key in ('frame', 'work', 'roi', 'region'))
        dashcam = values['dashcam']
        view = self.view
        if dashcam and view in ('gray', 'blur', 'roi', 'canny', 'white', 'lane', 'dynamic'):
            top = self.roi_top.get() / 100
            if 'road' not in values:
                values['road'] = lan_dashcam.prepare(frame, top, self.roi_bottom.get() / 100)
            inputs = values['road']
            if view in ('lane', 'dynamic'):
                return lan_dashcam.overlay(inputs, show_roi=view == 'dynamic')
            img, gray, blur, region, _, white, support = inputs
            if view == 'roi':
                return cv2.bitwise_and(img, img, mask=region), 'ROI hình thang'
            lookup = {'gray': gray, 'blur': blur, 'canny': support, 'white': white}
            notice = 'Canny · Chỉ cạnh có bằng chứng vạch trắng' if view == 'canny' else ''
            return lookup[view], notice
        if view in ('gray', 'blur'):
            preview = work
            if dashcam and frame.shape[1] > 640:
                scale = 640 / frame.shape[1]
                preview = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY)
            return (gray if view == 'gray' else cv2.GaussianBlur(gray, (5, 5), 0)), ''
        if view == 'roi':
            return cv2.bitwise_and(work, work, mask=area), ''
        if view == 'bev':
            rgb = Image.fromarray(cv2.cvtColor(work, cv2.COLOR_BGR2RGB))
            bird_eye = np.asarray(tao_anh_bev(rgb, roi))
            return cv2.cvtColor(bird_eye, cv2.COLOR_RGB2BGR), ('Minh họa, chưa hiệu chỉnh cm' if dashcam else '')
        if view == 'boundary':
            if dashcam:
                raise ValueError('Chế độ kiểm tra nền của sa hình. Chọn Video sa hình.')
            image, _, info = giam_sat(work, area, self.dark.get())
            messages = {'RISK': 'Có vùng sáng rộng', 'DARK_CANDIDATE': 'Có ứng viên vùng nền tối',
                        'UNKNOWN': 'Chưa đủ dữ liệu mặt đường'}
            return image, messages.get(info['trang_thai'], 'Chưa xác định')
        if view == 'lka':
            return self.metric_preview(values)
        if 'lanes' not in values:
            overlay, edges, white, info = phan_tich(work, roi, self.white.get())
            values['lanes'] = (overlay, cv2.bitwise_and(edges, values['body']),
                               cv2.bitwise_and(white, values['body']), info)
        overlay, edges, white, info = values['lanes']
        if view == 'lane':
            detail = f'{info["so_cap"]} cặp biên'
            if not info['hop_le_thu_nghiem']:
                detail += ' · Chưa đủ bằng chứng làn'
            return overlay, detail
        if view in ('canny', 'white'):
            return (edges if view == 'canny' else white), 'Video sa hình'
        return tim_roi_dong(work, roi, edges, white, self.white.get())[0], 'Ứng viên biên'

    def metric_preview(self, values):
        if values['dashcam']:
            raise ValueError('PWM ảo cần clip từ camera đã hiệu chỉnh. Chọn Video sa hình.')
        cfg = self.source._metric_cfg
        if cfg is None or values['body_cfg'] is None:
            raise ValueError('Cần cấu hình BEV centimet và mask thân xe của camera đã quay clip.')
        frame = values['frame']
        if list(frame.shape[1::-1]) != list(cfg['size']):
            raise ValueError('Kích thước video không khớp cấu hình BEV centimet.')
        if 'metric' not in values:
            if self.metric_last != (self.capture, self.frame_number - 1):
                self.metric_tracker.reset()
                self.lka.reset()
            stamp = self.frame_number / self.fps
            image, lane = analyze(frame, values['roi'], cfg, values['body_cfg'], 0,
                                  self.white.get(), tracker=self.metric_tracker, stamp=stamp)
            pwm = self.lka.update(lane, stamp)
            values['metric'] = image, f'PWM ảo trái/phải {pwm["left"]}/{pwm["right"]} · {pwm["reason"]}'
            self.metric_last = (self.capture, self.frame_number)
        return values['metric']
