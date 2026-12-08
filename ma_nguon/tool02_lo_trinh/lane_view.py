"""Read-only lane previews using the Tool 01 V3 and Tool 04 processing."""
from collections import deque
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from hieu_chinh_va_day_lai.hinh_anh.lan_metric_v4 import mask_than
from hieu_chinh_va_day_lai.hinh_anh.murtaza_core import DEFAULTS, process_murtaza
from . import lan_dashcam, gauge


class LanePreview:
    def __init__(self, config):
        self.roi = config / 'cau_hinh_vung_quan_sat.json'
        self.body = config / 'cau_hinh_mask_than_xe.json'
        self.warp = config.parents[1] / 'data_chay' / 'cau_hinh' / 'murtaza_cfg.json'
        self.key = None
        self.history = deque()
        self.reset()

    def reset(self):
        self.history.clear()
        self.stamp = 0.
        self.side = None
        self.count = 0

    @staticmethod
    def read(path, default=None):
        try:
            return json.loads(path.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            if default is None:
                raise
            return default

    def process(self, raw, stamp, mode):
        roi = self.read(self.roi)
        body_config = self.read(self.body, {})
        saved = self.read(self.warp, {}) if mode == 'LKA' else {}
        cfg = dict(DEFAULTS)
        for name in ('top_w','top_y','bot_w','bot_y','white_thr','avg_frames'):
            if name in saved:
                cfg[name] = int(saved[name])
        cfg['tool01_filter'] = bool(saved.get('tool01_filter', False))
        key = (roi, body_config, cfg, raw.size, mode)
        if key != self.key or not 0 < stamp-self.stamp <= .5:
            self.reset()
            self.key = key
        self.stamp = stamp
        frame = cv2.cvtColor(np.asarray(raw.convert('RGB')), cv2.COLOR_RGB2BGR)
        body = mask_than(raw.size, body_config or None)
        inputs = lan_dashcam.prepare(frame, .44, .74, roi=roi['lan'], body=body)
        obs = {}
        view, detail = lan_dashcam.overlay(inputs, observation=obs)
        offset = obs.get('offset')
        if mode == 'LKA':
            work = cv2.bitwise_and(frame, frame, mask=body)
            _, _, view, info = process_murtaza(work, cfg, self.history)
            curve = f"{info['curve']:+.1f} px" if info['valid'] else '—'
            deviation = '—' if offset is None else f'{-offset:+.1%}'
            detail = f'LKA · Murtaza BEV · Cong {curve} · Lệch tâm {deviation} (trái − / phải +) · Quan sát'
            if not saved:
                detail += ' · Warp mặc định'
        side = None if offset is None else 'LEFT' if offset > .15 else 'RIGHT' if offset < -.15 else 'OK'
        self.count = self.count + 1 if side == self.side else 1
        self.side = side
        confirmed = side if side == 'OK' or self.count >= 3 else None
        photo = Image.fromarray(cv2.cvtColor(view, cv2.COLOR_BGR2RGB))
        if mode == 'LWD':
            label = {'LEFT':'Lệch trái', 'RIGHT':'Lệch phải', 'OK':'Trong làn'}.get(confirmed)
            if label is None:
                label = detail if offset is None else 'Đang xác nhận độ lệch'
            detail = 'LDW · ' + label
            photo = gauge.draw(photo, confirmed)
        return {'lane_view': detail}, photo
