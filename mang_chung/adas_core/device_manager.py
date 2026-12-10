"""Per-process connection registry. Never sends motion commands or changes Wi-Fi.
Tool 00 writes confirmed addresses; tools verify TLS + identity before use.
Discovery and health checks run off the UI thread.
"""
import ipaddress
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from tools.discover_devices import check_device, discover_devices, get_wifi_network
from tools.windows_wifi import WindowsWiFi
from tools.wifi_https_client import WiFiHTTPSClient

CACHE = Path(__file__).resolve().parents[1] / 'config' / 'devices.local.json'
TYPES = {'camera': 'esp32s3-cam', 'cyd': 'esp32-cyd'}
POLL = 2.0
RESCAN = 4.0


def identity(device):
    return str(device.get('device_id') or '').strip().lower()


def verified_identity(role, device, status):
    """Camera /health may omit device_id; authenticated Wi-Fi status provides STA MAC."""
    health_id = identity(device)
    secure_id = identity(status)
    if role == 'camera':
        mac = str(status.get('mac') or '').strip().lower()
        if mac:
            parts = mac.split(':')
            if len(parts) != 6 or any(len(part) != 2 or any(c not in '0123456789abcdef' for c in part) for part in parts):
                raise RuntimeError('camera: invalid authenticated MAC')
            if secure_id and secure_id != mac:
                raise RuntimeError('camera: authenticated identity mismatch')
            secure_id = mac
        if not secure_id:
            raise RuntimeError('camera: authenticated identity missing')
    elif not health_id:
        raise RuntimeError('cyd: health device_id missing')
    if health_id and secure_id and health_id != secure_id:
        raise RuntimeError(f'{role}: device identity mismatch')
    result = secure_id or health_id
    if not result:
        raise RuntimeError(f'{role}: device identity missing')
    return result


def network_key(laptop):
    return (laptop['ssid_hex'], laptop['ip'], laptop['network'])


def current_network(interface='Wi-Fi'):
    with WindowsWiFi(interface) as wifi:
        first = wifi.get_status()
    if not first.get('connected'):
        raise OSError('Wi-Fi offline')
    net = get_wifi_network(interface)
    with WindowsWiFi(interface) as wifi:
        after = wifi.get_status()
    if not after.get('connected') or first.get('ssid_hex') != after.get('ssid_hex'):
        raise OSError('Wi-Fi changing')
    if ipaddress.ip_address(net['ip']).is_link_local:
        raise OSError('Waiting for DHCP')
    return {**after, **net}


def on_network(ip, laptop):
    try:
        addr = ipaddress.IPv4Address(ip)
        net = ipaddress.IPv4Network(laptop['network'])
        return addr in net and str(addr) != laptop['ip'] and addr not in (net.network_address, net.broadcast_address)
    except (KeyError, ValueError, TypeError):
        return False


def read_cache(path=None):
    try:
        result = json.loads(Path(path or CACHE).read_text(encoding='utf-8-sig'))
        if result.get('schema') == 1 and isinstance(result.get('devices'), dict):
            return result
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def confirmed_cache(laptop, devices, statuses, path=None):
    """Called only after Tool 00 confirms both ESPs and rechecks the network."""
    data = {'schema': 1, 'ssid': laptop['ssid'], 'ssid_hex': laptop['ssid_hex'],
            'network': laptop['network'], 'devices': {}}
    for role, kind in TYPES.items():
        d, s = devices[role], statuses[role]
        connected = s.get('connected' if role == 'camera' else 'wifi_connected')
        if (d.get('device') != kind or not on_network(d['ip'], laptop)
                or s.get('device') != kind or s.get('ip') != d['ip'] or connected is not True
                or s.get('ssid') != laptop['ssid'] or s.get('trial_state') != 'IDLE'):
            raise RuntimeError(f'{role}: unconfirmed device cache')
        ident = verified_identity(role, d, s)
        data['devices'][role] = {'ip': d['ip'], 'device_id': ident, 'device': kind}
    target = Path(path or CACHE)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='devices.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return data


class DeviceManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.laptop = None
        self.key = None
        self.epoch = 0
        self.endpoints = {role: None for role in TYPES}
        self.revision = {role: 0 for role in TYPES}
        self.cache = read_cache()
        self.pinned = {role: identity(self.cache.get('devices', {}).get(role, {})) for role in TYPES}
        self.last_scan = 0.0
        self.scan_delay = RESCAN
        self.changed_at = time.monotonic()
        self.last_network_ok = 0.0
        self.scanning = False
        self.thread = None

    def start(self):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name='adas-device-monitor')
                self.thread.start()
        return self

    def snapshot(self):
        with self.lock:
            # Never expose old endpoints if network monitoring stalls.
            if self.key and time.monotonic() - self.last_network_ok > 10.0:
                self._network(None)
                self.wake.set()
            return {role: self.endpoints[role]['ip'] if self.endpoints[role] else None for role in TYPES} | {
                'epoch': self.epoch, 'camera_rev': self.revision['camera'], 'cyd_rev': self.revision['cyd'], 'changed_at': self.changed_at}

    def _set(self, role, value):
        # Caller holds lock. A lost/restored endpoint increments its revision even if IP is unchanged.
        if self.endpoints[role] != value:
            self.endpoints[role] = value
            self.revision[role] += 1
            self.changed_at = time.monotonic()

    def _network(self, laptop):
        key = network_key(laptop) if laptop else None
        with self.lock:
            if key != self.key:
                self.key = key
                self.epoch += 1
                self.changed_at = time.monotonic()
                for role in TYPES:
                    self._set(role, None)
                self.last_scan = 0.
                self.scan_delay = RESCAN
            self.laptop = laptop
            self.last_network_ok = time.monotonic() if laptop else 0.0

    def invalidate(self, role, ip=None, revision=None):
        with self.lock:
            old = self.endpoints[role]
            if old and (ip is None or old['ip'] == ip) and (revision is None or revision == self.revision[role]):
                self._set(role, None)
                self.last_scan = 0.
                self.scan_delay = RESCAN
                self.wake.set()

    def _match(self, role, d, laptop):
        if not d or d.get('device') != TYPES[role] or not on_network(d.get('ip'), laptop):
            return False
        ident = identity(d)
        # An ID-less camera health response is only a discovery hint, never authentication.
        return bool((ident and (not self.pinned[role] or self.pinned[role] == ident))
                    or (role == 'camera' and not ident))

    def _authenticate(self, role, d, laptop):
        if not self._match(role, d, laptop):
            return None
        try:
            s = WiFiHTTPSClient(role, d['ip']).get_status()
            if (s.get('device') != TYPES[role] or s.get('ip') != d['ip']
                    or s.get('ssid') != laptop['ssid'] or s.get('trial_state') != 'IDLE'
                    or s.get('connected' if role == 'camera' else 'wifi_connected') is not True):
                raise RuntimeError('Wi-Fi status not ready or wrong network')
            ident = verified_identity(role, d, s)
            if self.pinned[role] and self.pinned[role] != ident:
                raise RuntimeError('Pinned identity mismatch')
            return {'ip': d['ip'], 'device_id': ident, 'device': TYPES[role]}
        except Exception as exc:
            # Do not print exception payloads, credentials or tokens.
            print(f'[DeviceManager] {role} {d["ip"]}: verification failed ({type(exc).__name__})', flush=True)
            return None

    def _discover(self, laptop, epoch, missing, revisions):
        try:
            cache = read_cache()
            candidates = {}
            # Cached addresses are hints only. Confirm /health and authenticated HTTPS.
            if cache.get('ssid_hex') == laptop['ssid_hex'] and cache.get('network') == laptop['network']:
                for role in missing:
                    hint = cache.get('devices', {}).get(role, {})
                    if on_network(hint.get('ip'), laptop):
                        d = check_device(hint['ip'], laptop['ip'])
                        if self._match(role, d, laptop):
                            value = self._authenticate(role, d, laptop)
                            if value and identity(value) == identity(hint):
                                candidates[role] = value
            unresolved = [role for role in missing if not candidates.get(role)]
            if unresolved:
                found = discover_devices(interface=laptop['interface'])
                for role in unresolved:
                    matches = [d for d in found if self._match(role, d, laptop)]
                    if len(matches) == 1:
                        candidates[role] = self._authenticate(role, matches[0], laptop)
            if network_key(current_network(laptop['interface'])) != network_key(laptop):
                return
            with self.lock:
                if epoch != self.epoch or self.key != network_key(laptop):
                    return
                for role, value in candidates.items():
                    if value and self.revision[role] == revisions[role] and not self.endpoints[role]:
                        self.pinned[role] = identity(value)
                        self._set(role, value)
        except Exception as exc:
            print('[DeviceManager] Discovery:', type(exc).__name__, flush=True)
        finally:
            with self.lock:
                self.scanning = False
                self.last_scan = time.monotonic() if epoch == self.epoch else 0.
                self.scan_delay = min(30., max(RESCAN, self.scan_delay * 2)) if epoch == self.epoch and any(not self.endpoints[r] for r in missing) else RESCAN

    def _cycle(self):
        try:
            laptop = current_network()
        except Exception:
            self._network(None)
            return
        self._network(laptop)
        with self.lock:
            epoch = self.epoch
            known = {role: (d, self.revision[role]) for role, d in self.endpoints.items() if d}
        def probe(item):
            role, (d, rev) = item
            try:
                result = check_device(d['ip'], laptop['ip'])
                ok = self._match(role, result, laptop) and (identity(result) == identity(d)
                     or (role == 'camera' and not identity(result)))
            except Exception:
                ok = False
            return role, d, rev, ok
        if known:
            with ThreadPoolExecutor(max_workers=2) as pool:
                for role, d, rev, ok in pool.map(probe, known.items()):
                    if not ok:
                        self.invalidate(role, d['ip'], rev)
        with self.lock:
            missing = [role for role, d in self.endpoints.items() if not d]
            if missing and not self.scanning and time.monotonic()-self.last_scan >= self.scan_delay:
                self.scanning = True
                threading.Thread(target=self._discover, args=(laptop, epoch, missing, dict(self.revision)),
                                 daemon=True, name='adas-device-discovery').start()

    def _run(self):
        while not self.stop.is_set():
            try:
                self._cycle()
            except Exception:
                self._network(None)
            self.wake.wait(POLL)
            self.wake.clear()


_manager = DeviceManager()


def manager():
    return _manager.start()
