"""CYD is authoritative. HTTP enqueue and F103 heartbeat are not feature ACKs."""
import http.client
import json
import time
import uuid

FEATURES = ('ldw', 'lka', 'fcw', 'aeb')
PATH = '/api/car/adas'
VERSION = 2


def has_aeb_ack(status):
    return ((status.get('features_protocol') == 1 or status.get('aeb_protocol') == 1
             or status.get('protocol') == VERSION)
            and status.get('ecu_online') is True
            and status.get('aeb_confirmed') is True
            and type(status.get('boot')) is int
            and type(status.get('revision')) is int)


def can_sync_feature(status, key):
    if status.get('features_protocol') == 1:
        return has_aeb_ack(status)
    if key == 'aeb':
        return has_aeb_ack(status)
    return status.get('protocol') == VERSION


class CydHTTPError(OSError):
    def __init__(self, path, status):
        super().__init__(f'{path} HTTP {status}')
        self.status = status


def exchange(host, path, data=None, token=None, *, transport=None):
    headers = {'Connection': 'close', 'Content-Type': 'application/json'}
    if token:
        headers['X-ADAS-Key'] = token
    method = 'GET' if data is None else 'POST'
    body = None if data is None else json.dumps(data)
    if transport is not None:
        status, raw = transport.request(host, method, path, body, headers,
                                        timeout=.35, limit=8192)
    else:
        conn = http.client.HTTPConnection(host, 80, timeout=.35)
        try:
            conn.request(method, path, body, headers)
            r = conn.getresponse()
            status, raw = r.status, r.read(8193)
        finally:
            conn.close()
    try:
        if status != 200:
            raise CydHTTPError(path, status)
        if len(raw) > 8192:
            raise ValueError(f'{path}: phản hồi quá lớn')
        obj = json.loads(raw)
        if not isinstance(obj, dict) or obj.get('ok') is not True:
            raise ValueError(f'{path}: phản hồi không hợp lệ')
        return obj
    except Exception:
        if transport is not None:
            transport.close()
        raise


class Settings:
    def __init__(self):
        self.data = {}
        self.pending = None
        self.result = None
        self.stamp = 0.
        self.arm = False
        self.arm_note = 'Core chưa kích hoạt phiên LKA'
        self.poll_gap_ms = None

    def disarm(self, reason):
        if self.arm:
            self.arm_note = reason
        self.arm = False

    def finish(self, result):
        if self.pending is not None:
            self.result = {**self.pending, 'result': result}
            self.pending = None

    def invalidate(self, reason="Mất đồng bộ CYD"):
        self.data = {}
        self.stamp = 0.
        self.disarm(reason)
        if self.pending:
            detail = self.pending.get('send_error')
            self.finish(f'Mất đồng bộ · {detail}' if detail else 'Mất đồng bộ')

    def accept(self, status, now):
        if not status.get('ready') or any(type(status.get(key)) is not bool for key in FEATURES):
            self.invalidate()
            return
        old = self.data
        gap = now - self.stamp if old else None
        self.poll_gap_ms = round(gap * 1000, 1) if gap is not None else None
        reasons = []
        if old.get('boot') is None:
            reasons.append('Chưa có phiên CYD trước')
        elif old['boot'] != status.get('boot'):
            reasons.append('Mã khởi động CYD thay đổi')
        if gap is not None and not 0 <= gap <= .8:
            reasons.append(f'Khoảng cách hai lần cập nhật {self.poll_gap_ms:g} ms, ngoài ngưỡng 800 ms')
        if old.get('ecu_online') is not True or status.get('ecu_online') is not True:
            reasons.append('F103 chưa online liên tục')
        if not status['lka']:
            reasons.append('CYD báo LKA tắt')
        if status.get('protocol') != VERSION:
            reasons.append('Giao thức LKA không phù hợp')
        if reasons:
            self.disarm(' · '.join(reasons))
        elif not old['lka'] and status['lka']:
            self.arm = not status.get('lka_request') and status.get('ack') == old.get('ack')
        elif old.get('lka_generation') != status.get('lka_generation'):
            self.disarm('Mã phiên LKA thay đổi')
        self.data = status
        self.stamp = now
        p = self.pending
        if not p:
            return
        if status.get('boot') != p['boot']:
            self.invalidate()
        elif now > p['deadline']:
            detail = p.get('send_error')
            self.finish(f'Quá hạn ACK · {detail}' if detail else 'Quá hạn ACK')
        elif status.get('ack') == p['id']:
            applied = (status.get('applied') is True
                       and status.get(p['feature']) is p['value']
                       and (p['feature'] != 'aeb' and status.get('features_protocol') != 1
                            or has_aeb_ack(status)))
            if applied and p['feature'] == 'lka' and status.get('protocol') == VERSION:
                self.arm = p['value'] and status.get('ecu_online') is True
                self.arm_note = 'Đã nhận đúng ACK bật LKA' if self.arm else 'Đã nhận ACK tắt LKA'
            self.result = {**p, 'result': 'CYD xác nhận' if applied else 'Xung đột hoặc CYD từ chối'}
            self.pending = None

    def prepare(self, feature, value, now, boot, revision):
        if feature not in FEATURES or type(value) is not bool:
            raise ValueError('Yêu cầu chức năng không hợp lệ.')
        s = self.data
        if not can_sync_feature(s, feature):
            raise ValueError('AEB chưa đồng bộ ACK với F103.')
        if self.pending or s.get('pending'):
            raise ValueError('Đang chờ CYD xác nhận yêu cầu trước.')
        if not s.get('ready') or not 0 <= now - self.stamp <= .8:
            raise ValueError('Cần phản hồi CYD mới với giao thức ADAS v2.')
        if boot != s.get('boot') or revision != s.get('revision'):
            raise ValueError('CYD đã đổi trạng thái. Kiểm tra lại trước khi gửi.')
        if feature in ('aeb', 'lka') and value and s.get('ecu_online') is not True:
            raise ValueError('Chưa có phản hồi ECU mới.')
        self.pending = dict(feature=feature, value=value, id=uuid.uuid4().hex[:16],
                            boot=s['boot'], revision=s['revision'], deadline=now + 3.2)
        return self.pending.copy()

# TOOL03_AEB_F103_ACK

# ADAS_FEATURE_SYNC_V1

# ADAS_CORE_WEB_RELIABILITY_V2

# LKA_SESSION_DIAGNOSTICS_V1

# LKA_SESSION_DIAGNOSTICS_V2
