"""Camera Live previews for Tool 01 using the Video Test V3 detector."""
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
}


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
    white_min = getattr(app, '_live_v3_min_white', 73)
    key = (mode, repr(app.cac_vung), repr(app._body_cfg), white_min)
    cached = getattr(app, '_live_v3_preview', None)
    if cached is None or cached[0] is not raw or cached[1] != key:
        start = time.perf_counter()
        try:
            image, detail = preview(raw, mode, app.cac_vung, app._body_cfg, white_min)
            color = '#e5e7eb'
        except (ValueError, KeyError, TypeError, cv2.error) as error:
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
