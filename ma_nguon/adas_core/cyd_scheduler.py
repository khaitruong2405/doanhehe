"""Single CYD network owner. No drive commands; only existing feature/assist/voice APIs."""
import http.client
import json
import math
import time
from collections import deque

from .settings import exchange, PATH, VERSION
from .cyd_transport import CydTransport

ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, http.client.HTTPException)
POLL_PERIOD = .28
ASSIST_PERIOD = .15
LDW_PERIOD = .18
OBS_PERIOD = .45
SETTINGS_TTL = .8
LANE_TTL = .30
MIN_GAP = .02
STATUS_URGENT = .30
# No optional observation HTTP in Light mode. LDW remains best effort.
LDW_STATUS_HEADROOM = .22
LDW_ASSIST_HEADROOM = .20


class Scheduler:
    def __init__(self, core, root):
        self.core, self.root = core, root
        self.transport = CydTransport()
        self.host = None
        self.token = None
        self.token_due = 0.
        self.due = dict(status=0., assist=0., ldw=0., observation=0.)
        self.stats = {}
        self.last_request = ''
        self.last_error = ''
        self.last_error_at = None
        self.trim_requested = None
        self.assist_gap_ms = None
        self.last_assist_start = None
        self.last_poll_success = None
        self.max_poll_gap_ms = None
        self.max_assist_gap_ms = None
        self.disarms = 0
        self._previous_armed = False
        self.last_voice_at = {}

    def record(self, job, began, error=None):
        with self.core.lock:
            end = time.monotonic()
            st = self.stats.setdefault(job, dict(count=0, errors=0, timeouts=0,
                                                samples=deque(maxlen=256), max_ms=0.,
                                                last_ms=None, last_error='', last_error_at=None))
            ms = (end-began)*1000
            st['count'] += 1
            st['samples'].append(ms)
            st['max_ms'] = max(st['max_ms'], ms)
            st['last_ms'] = round(ms,1)
            st['last_error'] = str(error) if error else ''
            if error:
                st['errors'] += 1
                if isinstance(error, TimeoutError) or 'timed out' in str(error).lower():
                    st['timeouts'] += 1
                st['last_error_at'] = end
                self.last_error, self.last_error_at = f'{job}: {error}', end
            self.last_request = job

    def diagnostics(self):
        # Called under core.lock. Never expose pairing credentials.
        out = {}
        now = time.monotonic()
        for key, st in self.stats.items():
            a = sorted(st['samples'])
            out[key] = {k:v for k,v in st.items() if k != 'samples'}
            out[key]['mean_ms'] = round(sum(a)/len(a),1)
            out[key]['p95_ms'] = round(a[max(0,math.ceil(.95*len(a))-1)],1)
            out[key]['p99_ms'] = round(a[max(0,math.ceil(.99*len(a))-1)],1)
            out[key]['window_samples'] = len(a)
        return dict(version='LKA_LIGHT_V4', observation_enabled=False, display_fps_cap=8, endpoints=out,
                    http=self.transport.diagnostics(), perception=dict(self.core.perception_diagnostics),
                    last_request=self.last_request, last_error=self.last_error,
                    last_error_at=self.last_error_at, assist_gap_ms=self.assist_gap_ms,
                    trim_requested=self.trim_requested,
                    max_poll_gap_ms=self.max_poll_gap_ms,
                    max_assist_gap_ms=self.max_assist_gap_ms,
                    disarms=self.disarms,
                    voice_age_ms={k:round((now-v)*1000,1) for k,v in self.last_voice_at.items()},
                    settings_age_ms=round((now-self.core.settings.stamp)*1000,1)
                       if self.core.settings.stamp else None,
                    frame_age_ms=round((now-self.core.control_images['lane']['stamp'])*1000,1)
                       if 'lane' in self.core.control_images else None)

    def refresh_token(self, now):
        if now < self.token_due:
            return
        old = self.token
        self.token_due = now+5.
        try:
            key = json.loads((self.root/'mang_chung/config/gateway.local.json').read_text(
                encoding='utf-8-sig'))['token']
            self.token = key if isinstance(key,str) and key and key.isascii() else None
        except ERRORS:
            self.token = None
        if old != self.token and old is not None:
            self.transport.close()
            with self.core.lock:
                self.core.settings.disarm('Khóa ghép nối CYD thay đổi')
                self.core.ack = None

    def poll(self, host):
        c = self.core
        began = time.monotonic()
        endpoint = '/api/car/status'
        try:
            telemetry = exchange(host, endpoint, transport=self.transport)
            embedded = telemetry.get('adas')
            if (isinstance(embedded,dict) and embedded.get('features_protocol') == 1
                    and embedded.get('protocol') == VERSION
                    and type(embedded.get('lka_generation')) is int
                    and type(embedded.get('boot')) is int
                    and type(embedded.get('revision')) is int):
                settings = embedded
            else:
                # Legacy CYD: preserve the existing protocol fallback.
                # Do not pretend that telemetry alone is an ADAS settings ACK.
                self.record('status', began)
                endpoint = PATH
                fallback_began = time.monotonic()
                settings = exchange(host, endpoint, transport=self.transport)
                self.record('adas', fallback_began)
        except ERRORS as error:
            self.record('adas' if endpoint == PATH else 'status', fallback_began if endpoint == PATH else began, error)
            with c.lock:
                c.lka_last_poll_error = f'{endpoint}: {error}'
                c.settings.invalidate(f'Mất dữ liệu CYD tại {c.lka_last_poll_error}')
                c.telemetry, c.cyd_at, c.cyd_error, c.ack = {}, 0., str(error), None
            return False
        now = time.monotonic()
        with c.lock:
            if host != c.devices.get('cyd_ip'):
                return False
            if self.last_poll_success is not None:
                gap = (now-self.last_poll_success)*1000
                self.max_poll_gap_ms = round(max(self.max_poll_gap_ms or 0,gap),1)
            self.last_poll_success = now
            old_stamp = c.settings.stamp
            old_gen = c.settings.data.get('lka_generation')
            c.settings.accept(settings, now)
            if old_stamp and not 0 <= now-old_stamp <= SETTINGS_TTL:
                c.settings.disarm('Khoảng cách cập nhật vượt ngưỡng 800 ms')
            if old_gen != settings.get('lka_generation'):
                c.ack = None
            if c.settings.arm and not c.ack and telemetry.get('throttle_cmd') != 0:
                c.settings.disarm('Lệnh tiến khác 0 hoặc không có lúc kích hoạt')
            c.telemetry, c.cyd_at, c.cyd_ms = telemetry, now, (now-began)*1000
            c.cyd_error = ''
            c.lka_last_poll_error = ''
        if endpoint != PATH:
            self.record('status', began)
        return True

    def guidance(self, host):
        c = self.core
        began = time.monotonic()
        with c.lock:
            if self.last_assist_start is not None:
                self.assist_gap_ms = round((began-self.last_assist_start)*1000,1)
                self.max_assist_gap_ms = max(self.max_assist_gap_ms or 0,self.assist_gap_ms)
            self.last_assist_start = began
        sent, error, requested = c.send_guidance(host, self.token, transport=self.transport)
        with c.lock:
            self.trim_requested = requested
        if sent:
            self.record('assist', began, error)

    def voice_exchange(self, host, payload, timeout):
        status, raw = self.transport.request(
            host, 'POST', '/api/voice', json.dumps(payload),
            {'Content-Type':'application/json','X-ADAS-Key':self.token},
            timeout=timeout, limit=1024)
        try:
            if status != 200:
                raise OSError(f'Voice HTTP {status}')
            if json.loads(raw).get('ok') is not True:
                raise ValueError('Voice ACK không hợp lệ')
        except Exception:
            self.transport.close()
            raise

    def voice(self, host, kind, timeout):
        c = self.core
        snap = c.voice_snapshot(host)
        if not self.token or snap is None:
            return
        raw_stamp, lane, now, ldw_enabled = snap
        age = now-lane.get('stamp',0.)
        fresh = 0 <= age <= LANE_TTL
        obs = lane.get('observation',{}) if fresh else {}
        if kind == 'ldw':
            if not ldw_enabled:
                return
            c.ldw_sequence += 1
            state = obs.get('ldw','LOST') if fresh else 'LOST'
            if state not in ('LEFT','RIGHT','OK','LOST'):
                state = 'LOST'
            payload = dict(protocol=1,action='ldw',client_id=c.ldw_client,
                           sequence=c.ldw_sequence,state=state,
                           observed_age_ms=round(age*1000) if fresh else 0)
        else:
            online = raw_stamp>0 and 0<=now-raw_stamp<=.5
            fresh = online and fresh
            known = bool(fresh and obs.get('tracking_confirmed') is True
                         and obs.get('state') in ('FULL','LEFT_ONLY','RIGHT_ONLY'))
            direction = (obs.get('curve') or {}).get('huong') if known else None
            c.voice.sequence += 1
            payload = dict(protocol=1,action='observation',client_id=c.voice.client_id,
                           sequence=c.voice.sequence,camera_online=online,lane_known=known,
                           predicted_turn={'LEFT':-1,'RIGHT':1}.get(direction,0),
                           observed_age_ms=round(age*1000) if fresh else 0)
        began = time.monotonic()
        error = None
        try:
            self.voice_exchange(host,payload,timeout)
        except ERRORS as exc:
            error = exc
        with c.lock:
            if kind=='ldw':
                c.ldw_error = str(error) if error else ''
            else:
                c.voice.error = str(error) if error else ''
        if error is None:
            with c.lock:
                self.last_voice_at[kind] = time.monotonic()
        self.record(kind,began,error)

    def step(self):
        """At most one scheduled job per step (legacy status fallback excepted)."""
        c = self.core
        now = time.monotonic()
        with c.lock:
            host = c.devices.get('cyd_ip')
        if not host:
            return .10
        if host != self.host:
            self.transport.close()
            self.host = host
            self.due = dict(status=0.,assist=0.,ldw=0.,observation=0.)
            self.last_assist_start = None
            self.last_poll_success = None
            with c.lock:
                c.ack = None
                c.assist_maybe_enabled = False
                c.settings.invalidate('Địa chỉ CYD thay đổi hoặc Core mới khởi động')
        self.refresh_token(now)
        now = time.monotonic()
        with c.lock:
            stamp = c.settings.stamp
            if c.settings.arm and not 0 <= now-stamp <= SETTINGS_TTL:
                c.settings.disarm('Trạng thái CYD quá hạn 800 ms')
            armed = c.settings.arm
            if self._previous_armed and not armed:
                self.disarms += 1
            self._previous_armed = armed
            need_assist = bool(self.token) and (armed or c.assist_maybe_enabled or bool(c.ack and c.ack.get('enabled')))
            feature = not c.commands.empty()
            ldw = c.settings.data.get('ldw') is True
        poll_due = now >= self.due['status'] or (bool(stamp) and now-stamp >= STATUS_URGENT)
        assist_due = need_assist and now >= self.due['assist']
        urgent = not stamp or now-stamp >= STATUS_URGENT
        # Allow LDW only with recent confirmed status and recent Assist start.
        # Never let it precede an Assist disable or pending feature change.
        # A request's socket timeout is not a guaranteed wall-clock deadline.
        status_age = now-stamp if stamp else float('inf')
        assist_age = now-self.last_assist_start if self.last_assist_start is not None else float('inf')
        ldw_slot = (self.token and ldw and not feature and not urgent
                    and now >= self.due['ldw']
                    and 0 <= status_age <= LDW_STATUS_HEADROOM
                    and (not need_assist or
                         (armed and 0 <= assist_age <= LDW_ASSIST_HEADROOM)))
        if poll_due and (urgent or not assist_due):
            ok = self.poll(host)
            self.due['status'] = max(now+POLL_PERIOD,time.monotonic()+MIN_GAP)
            if not ok:
                self.due['status'] = max(self.due['status'],time.monotonic()+.10)
        elif feature and not assist_due:
            began = time.monotonic()
            sent, error = c.send_feature(host,self.token,transport=self.transport)
            if sent:
                self.record('feature',began,error)
            self.due['status'] = min(self.due['status'],time.monotonic())
        elif ldw_slot:
            self.voice(host,'ldw',.18)
            self.due['ldw'] = max(now+LDW_PERIOD,time.monotonic()+MIN_GAP)
        elif assist_due:
            self.guidance(host)
            self.due['assist'] = max(now+ASSIST_PERIOD,time.monotonic()+MIN_GAP)
        else:
            deadlines = [self.due['status']]
            if need_assist:
                deadlines.append(self.due['assist'])
            slack = min(deadlines)-now
            return max(.005,min(.02,slack))
        return .005

    def run(self):
        try:
            while not self.core.stop.is_set():
                self.core.stop.wait(self.step())
        finally:
            self.transport.close()
