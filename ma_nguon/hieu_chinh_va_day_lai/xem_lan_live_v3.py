"""Camera Live previews for Tool 01 using the Video Test V3 detector."""
from collections import deque
import json
from pathlib import Path
import time
import tkinter as tk

import cv2
import numpy as np
from PIL import Image

from . import lan_dashcam, gauge
from .hieu_chinh.hieu_chinh_phoi_canh import tao_anh_bev
from .hinh_anh.lan_metric_v4 import mask_than

MODES = {
    'live_v3_gray': 'Ảnh xám',
    'live_v3_blur': 'Gaussian Blur',
    'live_v3_roi': 'Vùng quan sát (ROI)',
    'live_v3_canny': 'Canny',
    'live_v3_white': 'Lọc vạch trắng',
    'live_v3_bev': 'Phối cảnh BEV',
    'live_v3_lane': 'Nhận diện làn',
    'live_v3_dynamic': 'ROI động theo biên',
    'live_v3_lka': 'Hỗ trợ lệch làn',
}


LANE_MODES = ('live_v3_lane', 'live_v3_dynamic', 'live_v3_lka')


def load_murtaza(defaults):
    path = Path(__file__).resolve().parents[2] / 'data_chay' / 'cau_hinh' / 'murtaza_cfg.json'
    limits = {
        'top_w': (20, 95), 'top_y': (20, 85), 'bot_w': (40, 100), 'bot_y': (70, 100),
        'white_thr': (80, 240), 'avg_frames': (1, 20),
    }
    try:
        saved = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(saved, dict):
            raise ValueError('Murtaza configuration must be an object')
        cfg = dict(defaults)
        for key, (low, high) in limits.items():
            value = int(saved[key])
            if not low <= value <= high:
                raise ValueError(key)
            cfg[key] = value
        if cfg['bot_y'] - cfg['top_y'] < 2:
            raise ValueError('Warp ROI')
        cfg['tool01_filter'] = bool(saved.get('tool01_filter', False))
        return cfg, True
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return dict(defaults), False


def lka_preview(app, raw, stamp, white_min):
    from .hinh_anh.murtaza_core import DEFAULTS, process_murtaza

    last_config = getattr(app, '_live_murtaza_config', None)
    if last_config is None or stamp - last_config[0] >= 1 or stamp < last_config[0]:
        cfg, calibrated = load_murtaza(DEFAULTS)
        app._live_murtaza_config = (stamp, cfg, calibrated)
    else:
        _, cfg, calibrated = last_config

    history_key = (repr(cfg), raw.size, repr(app.cac_vung), repr(app._body_cfg), white_min)
    previous = getattr(app, '_live_murtaza_history', None)
    if previous is None or previous[0] != history_key or not 0 < stamp - previous[1] <= .5:
        history = deque()
    else:
        history = previous[2]
    app._live_murtaza_history = (history_key, stamp, history)

    frame = cv2.cvtColor(np.asarray(raw.convert('RGB')), cv2.COLOR_RGB2BGR)
    body = mask_than(raw.size, app._body_cfg)
    work = cv2.bitwise_and(frame, frame, mask=body)
    _, _, bev, info = process_murtaza(work, cfg, history)
    picture = Image.fromarray(cv2.cvtColor(bev, cv2.COLOR_BGR2RGB))

    observation = {}
    inputs = lan_dashcam.prepare(frame, .44, .74, roi=app.cac_vung['lan'], body=body, white_min=white_min)
    lan_dashcam.overlay(inputs, observation=observation)
    offset = observation.get('offset')
    curve = f"{info['curve']:+.1f} px" if info['valid'] else 'chưa đủ dữ liệu'
    deviation = 'chưa đủ hai biên' if offset is None else f'{-offset:+.1%} (trái − / phải +)'
    detail = f'Cong BEV: {curve} · Lệch tâm làn: {deviation}'
    if not calibrated:
        detail += ' · Warp mặc định'
    return picture, detail


def settings(toolbar):
    app = toolbar.app
    existing = getattr(app, '_live_v3_settings', None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        return
    toolbar.show_live('process', 'live_v3_white')
    window = app._live_v3_settings = tk.Toplevel(app._root)
    window.title('Hiệu chỉnh Camera Live')
    tk.Label(window, text='Độ sáng tối thiểu của vạch (0–255)').pack(padx=10, pady=(8, 0))

    def refresh(_):
        if app.trang == 'bev' and app._cv_mode in MODES:
            app.ve_anh()

    scale = tk.Scale(window, from_=0, to=255, orient='horizontal', length=260)
    scale.set(getattr(app, '_live_v3_min_white', 73))

    def change(value):
        app._live_v3_min_white = int(value)
        refresh(value)

    scale.configure(command=change)
    scale.pack(padx=10)
    tk.Button(window, text='Mặc định', command=lambda: scale.set(73)).pack(pady=5)
    tk.Button(window, text='Chỉnh mask thân xe', command=app._open_body).pack(pady=(0, 5))
    tk.Button(window, text='Chỉnh vùng quan sát (ROI)', command=toolbar.show_roi).pack(pady=(0, 8))


def preview(raw, mode, roi, body_cfg, white_min):
    if mode in ('live_v3_gray', 'live_v3_blur'):
        gray = cv2.cvtColor(np.asarray(raw.convert('RGB')), cv2.COLOR_RGB2GRAY)
        return Image.fromarray(gray if mode == 'live_v3_gray' else cv2.GaussianBlur(gray, (5, 5), 0)), ''
    rgb = raw.convert('RGB')
    body = mask_than(rgb.size, body_cfg)
    if mode == 'live_v3_bev':
        mask = Image.fromarray(body)
        work = Image.composite(rgb, Image.new('RGB', rgb.size), mask)
        return tao_anh_bev(work, roi), ''
    frame = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    inputs = lan_dashcam.prepare(frame, .44, .74, roi=roi['lan'], body=body, white_min=white_min)
    img, _, _, region, _, white, support = inputs
    detail = ''
    if mode == 'live_v3_roi':
        result = cv2.bitwise_and(img, img, mask=region)
    elif mode == 'live_v3_white':
        result = white
    elif mode == 'live_v3_canny':
        result, detail = support, 'Cạnh gần vùng vạch trắng'
    else:
        result, detail = lan_dashcam.overlay(inputs, show_roi=mode == 'live_v3_dynamic')
    if result.shape[1::-1] != raw.size:
        result = cv2.resize(result, raw.size, interpolation=cv2.INTER_NEAREST)
    if result.ndim == 3:
        result = cv2.cvtColor(result, cv2.COLOR_BGR2RGB)
    return Image.fromarray(result), detail


def render(app, draw, *args, **kwargs):
    raw = app.anh_goc
    stamp = float(app.thoi_diem_anh or 0.)
    if raw is None or time.monotonic() - stamp > .5:
        app._cv_clear('Chờ ảnh mới từ camera')
        return
    if raw is not app._cv_source:
        app._cv_source, app._cv_stamp, app._cv_key = raw, stamp, None
    mode = app._cv_mode
    if mode != 'live_v3_lka':
        app._live_murtaza_history = None
    white_min = getattr(app, '_live_v3_min_white', 73)
    key = (mode, repr(app.cac_vung), repr(app._body_cfg), white_min)
    cached = getattr(app, '_live_v3_preview', None)
    if cached is None or cached[0] is not raw or cached[1] != key:
        start = time.perf_counter()
        try:
            if mode == 'live_v3_lka':
                image, detail = lka_preview(app, raw, stamp, white_min)
            else:
                image, detail = preview(raw, mode, app.cac_vung, app._body_cfg, white_min)
            color = '#e5e7eb'
        except (ValueError, KeyError, TypeError, ImportError, cv2.error) as error:
            image, detail, color = raw, str(error), '#facc15'
        elapsed = (time.perf_counter() - start) * 1000
        cached = app._live_v3_preview = (raw, key, image.convert('RGB'), detail, color, elapsed)
    _, _, picture, detail, color, elapsed = cached
    if mode in ('live_v3_lane', 'live_v3_dynamic'):
        picture = gauge.draw(picture, gauge.state(app, stamp))
    app._cv_display = picture
    status = MODES[mode] + (' · ' + detail if detail else '')
    app._cv_status.configure(text=f'{status} | OpenCV: {elapsed:.1f} ms | Chỉ quan sát', fg=color)
    tab = app.trang
    app._cv_rendering = True
    app.anh_goc, app.trang = app._cv_display, 'camera'
    try:
        return draw(*args, **kwargs)
    finally:
        app.anh_goc, app.trang, app._cv_rendering = raw, tab, False
