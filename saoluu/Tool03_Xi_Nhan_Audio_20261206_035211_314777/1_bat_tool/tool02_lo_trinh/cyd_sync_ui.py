"""Tool 03 feature controls through the existing local ADAS Core."""
import threading
from tkinter import messagebox

from . import gauge

try:
    from adas_core.client import IPC_ERRORS, command, subscribe
    from adas_core.feed import Feed
    from adas_core.settings import can_sync_feature
except ImportError:
    Feed = None
    subscribe = None

FEATURES = ('ldw', 'lka', 'aeb', 'fcw')


# TOOL03_CYD_LAMP_NOTICE
def _lamp_notice(data):
    settings = data.get('settings') or {}
    if settings.get('ecu_online') is not True or settings.get('lamp_valid') is not True:
        return ''
    return {
        'L': 'Xe đang rẽ trái',
        'R': 'Xe đang rẽ phải',
        'H': 'Hazard · Xe gặp sự cố',
    }.get(settings.get('lamp_mode'), '')


class CydSync:
    def __init__(self):
        self.feed = Feed(('lane', 'bev')) if Feed is not None else None
        self.busy = None
        self.message = ''

    @property
    def data(self):
        return self.feed.data if self.feed is not None else {}

    def start_camera(self, stop, frames, messages, direct):
        subscribe(stop, frames, messages, direct)

    def caption(self, key):
        data = self.data
        value = data.get('settings', {}).get(key)
        if self.busy == key or (data.get('pending') or {}).get('feature') == key:
            return 'Chờ ACK'
        if self.feed is not None and not can_sync_feature(data.get('settings', {}), key):
            return 'Chưa đồng bộ F103'
        if type(value) is not bool:
            return 'Chưa đồng bộ'
        return 'Bật' if value else 'Tắt'

    def can_switch(self, key):
        data = self.data
        settings = data.get('settings', {})
        value = settings.get(key)
        return (self.feed is not None and self.busy is None and not data.get('pending')
                and not settings.get('pending')
                and can_sync_feature(settings, key)
                and settings.get('ready') is True and type(value) is bool
                and not (key == 'lka' and not value and data.get('screen')))

    def toggle(self, key, parent):
        if not self.can_switch(key):
            return
        snapshot = self.data['settings']
        desired = not snapshot[key]
        if key == 'lka' and desired and not messagebox.askyesno(
                'LKA sa hình', 'Đã nhả nút TIẾN và xe mô hình đang trong vùng thử trống?',
                parent=parent):
            return
        self.busy = key
        self.message = ''

        def send():
            try:
                command('/feature', feature=key, value=desired,
                        boot=snapshot.get('boot'), revision=snapshot.get('revision'))
            except IPC_ERRORS as error:
                self.message = str(error)
            finally:
                self.busy = None

        threading.Thread(target=send, daemon=True).start()

    def lane_image(self, mode):
        if self.feed is None or self.data.get('screen'):
            return None
        lane = self.feed.data.get('images', {}).get('lane', {})
        if mode == 'LKA':
            pair = self.feed.image('bev', .30)
            if not pair:
                return None
            meta, image = pair
            obs = lane.get('observation', {}) if lane.get('stamp') == meta.get('stamp') else {}
            offset, curve = obs.get('offset'), meta.get('curve')
            deviation = f'{-offset:+.1%}' if offset is not None else '—'
            turn = f'{curve:+.1f} px' if curve is not None else '—'
            label = f'LKA · Murtaza BEV · Cong {turn} · Lệch tâm {deviation}'
        else:
            pair = self.feed.image('lane', .30)
            if not pair:
                return None
            meta, image = pair
            side = meta.get('observation', {}).get('ldw')
            enabled = self.data.get('settings', {}).get('ldw')
            label = 'LDW · ' + ({'LEFT':'Lệch trái','RIGHT':'Lệch phải','OK':'Trong làn'}.get(side, 'Chưa đủ dữ liệu')
                                if enabled else self.caption('ldw'))
            image = gauge.draw(image, side if enabled else None)
        return {'lane_view': label}, image

    def describe(self):
        signal = _lamp_notice(self.data)
        detail = self._describe_without_lamp_notice()
        return ' · '.join(part for part in (signal, detail) if part)

    def _describe_without_lamp_notice(self):
        if self.feed is None:
            return 'Đồng bộ CYD: cần ADAS Core'
        data = self.data
        reply = data.get('ack') or {}
        if reply.get('active') is True:
            left, right = reply.get('cyd_cmd_left'), reply.get('cyd_cmd_right')
            trim = reply.get('trim')
            if all(type(value) is int for value in (left, right, trim)):
                return f'CYD ACK · Trim {trim:+d} · PWM yêu cầu trái/phải {left}/{right}'
            return 'CYD ACK · LKA đang hỗ trợ'
        enabled = data.get('settings', {}).get('lka')
        result = (data.get('last_request') or {}).get('result')
        if self.message or data.get('trim_error') or data.get('cyd_error'):
            return self.message or data.get('trim_error') or data['cyd_error']
        if enabled:
            return 'LKA bật · Chưa can thiệp' + (f' · {result}' if result else '')
        return result or ''

    def close(self):
        if self.feed is not None:
            self.feed.close()

# TOOL03_AEB_F103_ACK

# ADAS_FEATURE_SYNC_V1
