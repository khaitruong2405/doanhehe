"""LDW bench demonstration for a calibrated model track."""
import json
import math
from http.client import HTTPConnection

import numpy as np

LOOK_AHEAD_CM = 15.0
ENTER_CM = 4.0
EXIT_CM = 2.5
MAX_AGE = .30


def offset(observation):
    if not observation or observation.get('state') != 'FULL' or not observation.get('tracking_confirmed'):
        return None
    points = np.asarray(observation.get('path_cm', []), dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 2 or not np.isfinite(points).all():
        return None
    points = points[np.argsort(points[:, 1])]
    k = np.searchsorted(points[:, 1], LOOK_AHEAD_CM)
    if not 0 < k < len(points) or points[k, 1] - points[k-1, 1] > 5:
        return None
    return -float(np.interp(LOOK_AHEAD_CM, points[:, 1], points[:, 0]))


class LaneWarning:
    def __init__(self):
        self.reset()
        self.event_id = 0

    def reset(self):
        self.last = None
        self.pending = None
        self.started = None
        self.active = None
        self.label = 'Chờ camera xác nhận hai biên làn'

    def update(self, frame_stamp, observation, now):
        if frame_stamp is None or not 0 <= now - frame_stamp <= MAX_AGE:
            self.reset()
            return None
        if self.last == frame_stamp:
            return None
        if self.last is not None and not 0 < frame_stamp - self.last <= .22:
            self.reset()
        self.last = frame_stamp
        value = offset(observation)
        if value is None or not math.isfinite(value):
            self.reset()
            return None
        side = 'trái' if value < 0 else 'phải'
        detail = f'{abs(value):.1f} cm tại mốc nhìn trước {LOOK_AHEAD_CM:g} cm'
        if self.active and side == self.active and abs(value) >= EXIT_CM:
            self.label = f'Lệch {side} · {detail}'
            return None
        self.active = None
        if abs(value) < ENTER_CM:
            self.pending = self.started = None
            self.label = f'Trong ngưỡng thử · {detail}'
            return None
        if self.pending != side:
            self.pending, self.started = side, frame_stamp
        if frame_stamp - self.started < .18:
            self.label = f'Đang xác nhận lệch {side} · {detail}'
            return None
        self.active = side
        self.label = f'Lệch {side} · {detail}'
        self.event_id += 1
        return self.event_id, (6 if side == 'trái' else 7), frame_stamp


def notify_cyd(ip, code):
    connection = HTTPConnection(ip, 80, timeout=.5)
    try:
        connection.request('POST', '/api/alert', json.dumps({'alert_id': code}),
                           {'Content-Type': 'application/json'})
        response = connection.getresponse()
        if response.status != 200 or json.loads(response.read(1024)).get('ok') is not True:
            raise OSError(f'CYD HTTP {response.status}')
    finally:
        connection.close()
