"""One camera, one live lane worker, one YOLO model, one CYD guidance sender."""
import http.client
import json
import logging
import socket
import sys
from collections import deque
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue, Empty, Full
import threading
import time
import uuid
from urllib.parse import urlsplit, parse_qs

import cv2
import numpy as np
from PIL import Image

from hieu_chinh_va_day_lai.hinh_anh.camera_chung import latest
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh
from hieu_chinh_va_day_lai.hinh_anh.scanline_shared import _scanline_detect_v6
from hieu_chinh_va_day_lai.hinh_anh.murtaza_core import process_murtaza
from .lane_support import load_murtaza, CFG, trim_for, post
from hieu_chinh_va_day_lai.yolo.yolo_worker import YoloWorker
from tool02_lo_trinh.voice_bridge import VoiceBridge
from .client import PORT, ROOT
from .settings import CydHTTPError, Settings, exchange, PATH, VERSION
from .warnings import evaluate_fcw
from .service_images import encode, encode_overlay

CAMERA_TTL = .8
LANE_TTL = .30
ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, http.client.HTTPException)
LOG = logging.getLogger('adas_core')


def fps(times):
    return (len(times)-1) / (times[-1]-times[0]) if len(times)>1 and times[-1]>times[0] else 0.


class Core:
    def __init__(self):
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.frames, self.events, self.lane_queue, self.commands = Queue(1), Queue(), Queue(1), Queue(1)
        self.images = {}
        self.settings = Settings()
        self.lka_last_poll_error = ''
        self.telemetry, self.cyd_at, self.cyd_ms = {}, 0., None
        self.camera_error = 'Đang tìm ESP32-S3'
        self.cyd_error = self.lane_error = self.murtaza_error = self.trim_error = ''
        self.devices = {}
        self.ack = None
        self.ack_at = 0.
        self.seq = 0
        try:
            self.screen = (ROOT/'data_chay'/'screen_test.flag').read_text() == 'test'
        except OSError:
            self.screen = False
        self.source_epoch = 0
        self.demand = {}
        self.yolo = None
        self.yolo_error = ''
        self.offline = {}
        self.voice = VoiceBridge()
        self.voice_jobs = Queue(1)
        self.ldw_sequence = 0
        self.ldw_client = uuid.uuid4().hex
        self.ldw_error = ""

    def start(self):
        for f in (self.capture, self.publish_camera, self.perception, self.cyd, self.voice_loop, self.yolo_loop):
            threading.Thread(target=f, name=f.__name__, daemon=True).start()

    # TOOL03_DIRECT_CAMERA
    def discover_cyd(self):
        from tools.discover_devices import discover_devices
        while not self.stop.is_set():
            try:
                devices = discover_devices()
                cyd = [item for item in devices if item['device'] == 'esp32-cyd']
                if len(cyd) == 1:
                    self.events.put(('cyd_ip', cyd[0]['ip']))
                    return
            except Exception:
                logging.exception('CYD discovery failed')
            self.stop.wait(3)

    def capture(self):
        threading.Thread(target=self.discover_cyd, daemon=True).start()
        while not self.stop.is_set():
            try:
                thu_nhan_hinh_anh(self.stop, self.frames, self.events,
                                 camera_ip='192.168.1.62')
            except (OSError, UnicodeError, http.client.HTTPException) as error:
                self.events.put(('loi', f'Lỗi camera: {error}'))
            self.stop.wait(1.)

    def publish_camera(self):
        while not self.stop.is_set():
            try:
                while True:
                    kind, value = self.events.get_nowait()
                    with self.lock:
                        if kind in ('ip', 'cyd_ip'):
                            if kind == 'cyd_ip' and value != self.devices.get(kind):
                                self.settings.invalidate('Địa chỉ CYD thay đổi')
                                self.telemetry = {}
                                self.cyd_at = 0.
                            self.devices[kind] = value
                        elif kind in ('loi', 'trang_thai'):
                            self.camera_error = str(value)
            except Empty:
                pass
            try:
                image, rate, stamp = self.frames.get(timeout=.08)
            except Empty:
                continue
            rgb = np.asarray(image)
            jpeg = encode(rgb)
            with self.lock:
                self.seq += 1
                camera_fps = image.info.get('transport_fps', rate)
                distinct = image.info.get('distinct_fps', rate)
                meta = dict(stamp=stamp, seq=self.seq, ip=self.devices.get('ip'),
                            cyd_ip=self.devices.get('cyd_ip'), fps=camera_fps, distinct_fps=distinct,
                            width=image.width, height=image.height, test=self.screen, epoch=self.source_epoch)
                self.images['raw'] = meta, jpeg
                self.raw_rgb = rgb
                self.camera_error = ''
                latest(self.lane_queue, (meta, rgb))

    def perception(self):
        tracker, history, times = {}, deque(maxlen=20), deque()
        last, epoch = 0., None
        cfg, cfg_ok = load_murtaza()
        config_checked = 0.
        while not self.stop.is_set():
            try:
                source, rgb = self.lane_queue.get(timeout=.1)
            except Empty:
                continue
            stamp = source['stamp']
            now = time.monotonic()
            if now - stamp > LANE_TTL:
                continue
            if now - config_checked > .5:
                new_cfg, cfg_ok = load_murtaza()
                if new_cfg != cfg:
                    cfg = new_cfg
                    history.clear()
                    with self.lock:
                        self.settings.disarm('Cấu hình Murtaza thay đổi')
                config_checked = now
            if epoch != source['epoch'] or not 0 < stamp-last <= LANE_TTL:
                tracker.clear()
                history.clear()
            epoch, last = source['epoch'], stamp
            frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            started = time.perf_counter()
            lane, bev = None, None
            lane_error, murtaza_error = '', ''
            obs = {}
            curve = None
            try:
                overlay, status = _scanline_detect_v6(frame, tracker)
                obs = tracker['observation']
                done = time.monotonic()
                times.append(done)
                while times and done-times[0] > 2:
                    times.popleft()
                lane = dict(source, observation=obs, status=status, processing_fps=fps(times),
                            ms=(time.perf_counter()-started)*1000), encode_overlay(overlay[:, :, ::-1])
            except (cv2.error, *ERRORS) as error:
                tracker.clear()
                lane_error = str(error)
                LOG.exception('Lane')
            try:
                _, mask, warped, info = process_murtaza(frame, cfg, history)
                curve = float(info['curve']) if info['valid'] else None
                bev = {**source, **info, "curve": curve, "configured": cfg_ok}, encode(warped[:, :, ::-1])
            except (cv2.error, *ERRORS) as error:
                history.clear()
                murtaza_error = str(error)
                LOG.exception('Murtaza')
            with self.lock:
                if epoch != self.source_epoch:
                    continue
                self.lane_error, self.murtaza_error = lane_error, murtaza_error
                if lane:
                    self.images['lane'] = lane
                else:
                    self.images.pop('lane', None)
                if bev:
                    self.images['bev'] = bev
                else:
                    self.images.pop('bev', None)

    def cyd(self):
        token = None
        token_at = 0.
        while not self.stop.is_set():
            with self.lock:
                host = self.devices.get('cyd_ip')
            if not host:
                self.stop.wait(.2)
                continue
            if token is None or (time.monotonic() - token_at) >= 5.0:
                try:
                    t_val = json.loads((ROOT/'mang_chung/config/gateway.local.json').read_text(
                        encoding='utf-8-sig'))['token']
                    if isinstance(t_val, str) and t_val and t_val.isascii():
                        token = t_val
                    else:
                        token = None
                except ERRORS:
                    token = None
                token_at = time.monotonic()
            began = time.monotonic()
            endpoint = '/api/car/status'
            try:
                telemetry = exchange(host, endpoint)
                embedded = telemetry.get('adas')
                if (isinstance(embedded, dict) and embedded.get('features_protocol') == 1
                        and embedded.get('protocol') == VERSION
                        and type(embedded.get('lka_generation')) is int
                        and type(embedded.get('boot')) is int
                        and type(embedded.get('revision')) is int):
                    settings = embedded
                else:
                    endpoint = PATH
                    settings = exchange(host, endpoint)
            except ERRORS as error:
                with self.lock:
                    self.lka_last_poll_error = f'{endpoint}: {error}'
                    self.settings.invalidate(f'Mất dữ liệu CYD tại {self.lka_last_poll_error}')
                    self.telemetry = {}
                    self.cyd_at = 0.
                    self.cyd_error = str(error)
                    self.ack = None
                self.stop.wait(.22)
                continue
            now = time.monotonic()
            with self.lock:
                if host != self.devices.get('cyd_ip'):
                    continue
                self.settings.accept(settings, now)
                if self.settings.arm and not self.ack and telemetry.get('throttle_cmd') != 0:
                    self.settings.disarm('Lệnh tiến khác 0 hoặc không có lúc kích hoạt')
                self.telemetry, self.cyd_at, self.cyd_ms = telemetry, now, (now-began)*1000
                self.cyd_error = ''
            self.send_feature(host, token)
            self.send_guidance(host, token)
            if token:
                latest(self.voice_jobs, (host, token))
            self.stop.wait(.02)

    def send_feature(self, host, token):
        try:
            payload = self.commands.get_nowait()
        except Empty:
            return
        with self.lock:
            if (self.settings.pending is None or
                    payload['id'] != self.settings.pending['id']):
                return
            test = self.screen
        failure = None
        transport_error = None
        if not token:
            failure = 'Thiếu khóa ghép nối CYD trong gateway.local.json'
        elif test and payload['feature'] == 'lka' and payload['value']:
            failure = 'Camera đang ở chế độ thử màn hình'
        else:
            try:
                exchange(host, PATH, payload, token)
            except CydHTTPError as error:
                failure = {
                    400: 'CYD từ chối dữ liệu công tắc (HTTP 400)',
                    403: 'Khóa ghép nối CYD không khớp (HTTP 403)',
                    404: 'CYD thiếu API công tắc (HTTP 404)',
                    409: 'CYD bận hoặc trạng thái đã đổi (HTTP 409)',
                }.get(error.status)
                if not failure:
                    transport_error = str(error)
            except ERRORS as error:
                transport_error = str(error)
        with self.lock:
            pending = self.settings.pending
            if not pending or pending['id'] != payload['id']:
                return
            if failure:
                self.settings.finish(failure)
            elif transport_error:
                # Delivery is uncertain. A later correlated ACK can still succeed.
                pending['send_error'] = transport_error

    def send_guidance(self, host, token):
        now = time.monotonic()
        with self.lock:
            lane = self.images.get('lane', ({}, None))[0]
            bev = self.images.get('bev', ({}, None))[0]
            raw = self.images.get('raw', ({}, None))[0]
            obs = lane.get('observation', {})
            settings = self.settings.data
            if not 0 <= now-raw.get('stamp', 0.) <= CAMERA_TTL:
                self.settings.disarm('Khung CAM3 quá hạn hoặc chưa có ảnh')
            test = self.screen
            armed = self.settings.arm
            was_enabled = bool(self.ack and self.ack.get('enabled'))
            fresh = 0 <= now-lane.get('stamp', 0.) <= LANE_TTL
            murtaza_ready = (bev.get('stamp') == lane.get('stamp')
                             and bev.get('configured') and bev.get('curve') is not None)
            trim_ok, trim = trim_for(obs, bev['curve'], True) if murtaza_ready else (False, 0)
            enabled = bool(token and armed and not test and settings.get('ecu_online')
                           and settings.get('lka') and settings.get('protocol') == VERSION)
            valid = enabled and trim_ok and fresh
        if enabled or was_enabled:
            try:
                reply = post(host, enabled, valid, trim if valid else 0, token=token,
                             generation=settings.get('lka_generation'))
            except ERRORS as error:
                with self.lock:
                    self.ack = None
                    self.settings.disarm(f'Lỗi phản hồi hiệu chỉnh từ CYD: {error}')
                    self.trim_error = str(error)
            else:
                with self.lock:
                    self.ack, self.ack_at, self.trim_error = reply, time.monotonic(), ''
    def voice_loop(self):
        while not self.stop.is_set():
            try:
                host, token = self.voice_jobs.get(timeout=.2)
            except Empty:
                continue
            snapshot = self.voice_snapshot(host)
            if snapshot is None:
                continue
            raw_stamp, lane, now, ldw_enabled = snapshot
            lane_stamp = lane.get('stamp', 0.)
            obs = lane.get('observation') if 0 <= now-lane_stamp <= LANE_TTL else None
            self.voice.publish(host, raw_stamp, lane_stamp, obs)
            if not ldw_enabled:
                continue
            # Recheck after observation HTTP, which may have blocked.
            snapshot = self.voice_snapshot(host)
            if snapshot is None or not snapshot[3]:
                continue
            _, lane, now, _ = snapshot
            age = now - lane.get('stamp', 0.)
            fresh = 0 <= age <= LANE_TTL
            obs = lane.get('observation', {})
            self.ldw_sequence += 1
            try:
                exchange(host, '/api/voice', dict(protocol=1, action='ldw',
                         client_id=self.ldw_client, sequence=self.ldw_sequence,
                         state=obs.get('ldw', 'LOST') if fresh else 'LOST',
                         observed_age_ms=round(age*1000) if fresh else 0), token)
            except ERRORS as error:
                with self.lock:
                    self.ldw_error = str(error)
            else:
                with self.lock:
                    self.ldw_error = ''

    def voice_snapshot(self, host):
        with self.lock:
            now = time.monotonic()
            if (self.stop.is_set() or self.screen or host != self.devices.get('cyd_ip')
                    or not 0 <= now-self.cyd_at <= .8):
                return None
            raw = self.images.get('raw', ({}, None))[0]
            lane = self.images.get('lane', ({}, None))[0]
            return raw.get('stamp', 0.), lane, now, self.settings.data.get('ldw') is True

    def yolo_loop(self):
        from .model import current_model
        pending, live, seen = None, None, 0.
        finished = deque()
        while not self.stop.wait(.025):
            now = time.monotonic()
            with self.lock:
                self.demand = {k:v for k,v in self.demand.items() if v > now}
                self.offline = {k:v for k,v in self.offline.items() if now-v['when'] < 20}
                jobs = [k for k,v in self.offline.items() if v['status'] == 'queued']
                source = self.images.get('raw', ({}, None))[0]
                run_live = (self.demand and source and source['stamp'] > seen and
                            now-source['stamp'] <= CAMERA_TTL)
                if self.yolo is None and (jobs or run_live):
                    self.yolo = YoloWorker(current_model())
                if not self.yolo:
                    continue
                result, error = self.yolo.snapshot()
                self.yolo_error = error
                if pending and (error or (result and result[0] == pending)):
                    if pending in self.offline:
                        job = self.offline[pending]
                        job.pop('rgb', None)
                        job.update(status='error' if error else 'ready', error=error)
                        if not error:
                            job.update(detections=result[2], ms=result[3], device=result[4])
                    elif live and not error and live['epoch'] == self.source_epoch:
                        _, rgb, detections, ms, device = result
                        finished.append(now)
                        while finished and now-finished[0] > 2:
                            finished.popleft()
                        self.images['yolo'] = (dict(live, detections=detections, ms=ms, device=device,
                                                    processing_fps=fps(finished)), encode(rgb))
                    pending, live = None, None
                if pending or (error and not jobs):
                    continue
                if jobs:
                    pending = jobs[0]
                    job = self.offline[pending]
                    job['status'] = 'running'
                    self.yolo.submit(job['rgb'], source=pending)
                elif run_live and source['stamp']-seen >= .095:
                    seen = source['stamp']
                    live = source
                    pending = f'live:{source["seq"]}'
                    self.yolo.submit(self.raw_rgb, source=pending)

    def summary(self):
        now = time.monotonic()
        with self.lock:
            fresh = {name: value[0] for name,value in self.images.items()
                     if 0 <= now-value[0]['stamp'] <= (LANE_TTL if name in ('lane','bev') else CAMERA_TTL)}
            connected = 0 <= now-self.cyd_at <= .8
            return dict(project=str(ROOT), protocol=1, images=fresh, camera_error=self.camera_error,
                        settings=self.settings.data if connected else {}, pending=self.settings.pending,
                        last_request=self.settings.result, cyd=self.telemetry if connected else {},
                        cyd_ms=self.cyd_ms if connected else None, cyd_error=self.cyd_error,
                        ack=self.ack if connected and now-self.ack_at <= .55 else None,
                        armed=self.settings.arm and connected, screen=self.screen,
                        lka_arm_note=self.settings.arm_note,
                        lka_poll_gap_ms=self.settings.poll_gap_ms,
                        lka_last_poll_error=self.lka_last_poll_error,
                        lane_error=self.lane_error, murtaza_error=self.murtaza_error,
                        trim_error=self.trim_error, ldw_error=self.ldw_error, yolo_error=self.yolo_error,
                        fcw=evaluate_fcw(self.settings.data if connected else {}, self.telemetry if connected else {}, self.screen))

    def screen_test(self, value):
        if type(value) is not bool:
            raise ValueError('Chế độ nguồn không hợp lệ.')
        with self.lock:
            if self.screen != value:
                if value and (self.ack and self.ack.get('active') or self.telemetry.get('throttle_cmd', 0)):
                    raise ValueError('Nhả điều khiển xe trước khi thử màn hình.')
                path = ROOT/'data_chay'/'screen_test.flag'
                temp = path.with_suffix('.tmp')
                temp.write_text('test' if value else 'live')
                temp.replace(path)
                self.settings.disarm('Đổi chế độ camera')
                self.screen = value
                self.source_epoch += 1
                self.images.clear()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(2.)

    def respond(self, value, status=200):
        binary = isinstance(value, bytes)
        payload = value if binary else json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/octet-stream' if binary else 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def authorize(self):
        return (self.headers.get('X-ADAS-Local') == 'core-v1'
                and self.headers.get('Host') == f'127.0.0.1:{PORT}'
                and self.headers.get('Origin') is None)

    def do_GET(self):
        if not self.authorize():
            return self.respond({'error':'local IPC only'}, 403)
        core = self.server.core
        url = urlsplit(self.path)
        if url.path == '/state':
            return self.respond(core.summary())
        if url.path.startswith('/image/'):
            name = url.path.rsplit('/', 1)[-1]
            try:
                since = float(parse_qs(url.query).get('since', ['0'])[0])
            except ValueError:
                return self.respond({'error':'timestamp'}, 400)
            with core.lock:
                pair = core.images.get(name)
            if (not pair or not since < pair[0]['stamp'] or
                    not 0 <= time.monotonic()-pair[0]['stamp'] <= (LANE_TTL if name in ('lane','bev') else CAMERA_TTL)):
                return self.respond({'error':'no new frame'}, 404)
            return self.respond(json.dumps(pair[0], allow_nan=False).encode()+b'\n'+pair[1])
        return self.respond({'error':'unknown path'}, 404)

    def do_POST(self):
        if not self.authorize():
            return self.respond({'error':'local IPC only'}, 403)
        core = self.server.core
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 8*1024*1024:
                raise ValueError('Invalid body size')
            data = self.rfile.read(size)
            if self.path.startswith('/offline/'):
                key = self.path.split('/')[-1]
                if not key.isalnum() or len(key) != 32:
                    raise ValueError('Invalid job ID')
                with core.lock:
                    if len(core.offline) >= 24 and key not in core.offline:
                        raise ValueError('YOLO đang bận')
                    if data == b'get':
                        result = core.offline.get(key)
                        if result is None:
                            raise ValueError('Kết quả YOLO hết hạn')
                        value = {k:v for k,v in result.items() if k != 'rgb'}
                    elif data == b'cancel':
                        core.offline.pop(key, None)
                        value = {'status':'cancelled'}
                    else:
                        image = Image.open(BytesIO(data))
                        if image.width*image.height > 8_500_000:
                            raise ValueError('Ảnh quá lớn')
                        core.offline[key] = dict(when=time.monotonic(), status='queued',
                                                 rgb=np.asarray(image.convert('RGB')))
                        value = {'status':'queued'}
                return self.respond(value)
            d = json.loads(data)
            if self.path == '/feature':
                with core.lock:
                    if d['feature'] == 'lka' and d['value'] and core.screen:
                        raise ValueError('Tắt chế độ quay màn hình trước.')
                    if d['feature']=='lka' and d['value'] and core.telemetry.get('throttle_cmd') != 0:
                        raise ValueError('Nhả TIẾN trước khi bật LKA.')
                    payload = core.settings.prepare(d['feature'], d['value'], time.monotonic(),
                                                    d['boot'], d['revision'])
                    if core.commands.full():
                        core.commands.get_nowait()
                    core.commands.put_nowait({k:v for k,v in payload.items() if k != 'deadline'})
            elif self.path == '/screen':
                core.screen_test(d['value'])
            elif self.path == '/yolo':
                with core.lock:
                    key = d['client']
                    if not isinstance(key, str) or len(key)>64:
                        raise ValueError('Invalid client')
                    if d['value'] is True:
                        core.demand[key] = time.monotonic()+1.5
                    else:
                        core.demand.pop(key, None)
            else:
                raise ValueError('Unknown command')
            self.respond({'ok':True})
        except (*ERRORS, Full) as error:
            self.respond({'error':str(error)}, 409)


class CoreServer(ThreadingHTTPServer):
    def server_bind(self):
        exclusive = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)
        if exclusive is not None:
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    def handle_error(self, request, address):
        if isinstance(sys.exc_info()[1],
                      (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, address)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    logging.basicConfig(level=logging.INFO)
    cv2.setNumThreads(1)
    try:
        server = CoreServer(('127.0.0.1', PORT), Handler)
    except OSError:
        LOG.info('ADAS Core: cannot bind local port %s', PORT)
        return
    server.core = Core()
    server.core.start()
    try:
        server.serve_forever()
    finally:
        server.core.stop.set()
        server.server_close()


if __name__ == '__main__':
    main()

# ADAS_CORE_WEB_RELIABILITY_V2

# LKA_SESSION_DIAGNOSTICS_V1

# CYD_COMBINED_ADAS_POLL_V1

# LKA_SESSION_DIAGNOSTICS_V2

# LKA_VOICE_WORKER_V1
