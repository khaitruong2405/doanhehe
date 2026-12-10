"""Tool 00: Wi-Fi only. Unconfirmed ESP trials expire in firmware."""
import argparse
import sys
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from discover_devices import discover_devices, get_wifi_network
from wifi_https_client import WiFiHTTPSClient, validate_wifi, load_security
from windows_wifi import WindowsWiFi, create_profile_xml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from adas_core.paths import RUNTIME
from adas_core.device_manager import confirmed_cache, verified_identity
CONFIG_FILE = ROOT / 'config' / 'wifi.local.json'
TYPES = {'camera': 'esp32s3-cam', 'cyd': 'esp32-cyd'}


def save_target(ssid, password):
    validate_wifi(ssid, password)
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps({'hotspot_ssid': ssid,
                                'hotspot_password': password},
                               indent=4, ensure_ascii=False), encoding='utf-8')
    temp.replace(CONFIG_FILE)


def parallel(items, function):
    """Collect every result, even if one request fails or its reply is lost."""
    results, errors = {}, {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {name: pool.submit(function, name, item)
                   for name, item in items.items()}
        for name, future in futures.items():
            try:
                results[name] = future.result()
            except Exception as exc:
                errors[name] = str(exc)
    return results, errors


class WiFiManager:
    def __init__(self, interface='Wi-Fi'):
        self.interface = interface
        self.devices = {}

    def load_target(self):
        config = json.loads(CONFIG_FILE.read_text(encoding='utf-8-sig'))
        if not isinstance(config, dict):
            raise ValueError('Invalid Wi-Fi configuration')
        ssid = config.get('hotspot_ssid')
        password = config.get('hotspot_password')
        validate_wifi(ssid, password)
        return ssid, password

    def laptop_status(self):
        with WindowsWiFi(self.interface) as wifi:
            status = wifi.get_status()
        if not status.get('connected'):
            raise RuntimeError('Laptop chưa kết nối Wi-Fi')
        return {**status, **get_wifi_network(self.interface)}

    def scan_devices(self):
        results = discover_devices(interface=self.interface)
        self.devices = {}
        for name, kind in TYPES.items():
            matches = [d for d in results if d['device'] == kind]
            if len(matches) != 1:
                raise RuntimeError(f'{name}: tìm thấy {len(matches)} thiết bị; cần đúng một')
            self.devices[name] = matches[0]
        return self.devices.copy()

    @staticmethod
    def check_security():
        for name in TYPES:
            load_security(name)

    @staticmethod
    def _same_laptop(before, after):
        return all(before.get(k) == after.get(k) for k in ('ssid_hex', 'profile', 'ip', 'network'))

    @staticmethod
    def _status(name, device):
        status = WiFiHTTPSClient(name, device['ip']).get_status()
        if status.get('wifi_config_supported') is not True:
            raise RuntimeError(f'{name}: firmware chưa hỗ trợ đổi Wi-Fi')
        # Camera and CYD use different names for STA connectivity.
        field = 'connected' if name == 'camera' else 'wifi_connected'
        if status.get(field) is not True or status.get('ip') != device['ip']:
            raise RuntimeError(f'{name}: STA/IP chưa sẵn sàng')
        return status

    def verify_devices(self):
        results, errors = parallel(self.devices, self._status)
        if errors:
            raise RuntimeError('HTTPS chưa sẵn sàng: ' + str(errors))
        return results

    def preflight(self, verify_tls=False):
        ssid, password = self.load_target()
        create_profile_xml(ssid, password)
        before = self.laptop_status()
        self.check_security()
        devices = self.scan_devices()
        if not self._same_laptop(before, self.laptop_status()):
            raise RuntimeError('Laptop đổi mạng trong lúc quét')
        return {'laptop': before, 'target': {'ssid': ssid}, **devices,
                'tls_status': self.verify_devices() if verify_tls else None,
                'mode': 'READ_ONLY', 'network_changed': False}

    @staticmethod
    def _request_change(name, device, ssid, password):
        result = WiFiHTTPSClient(name, device['ip']).configure_wifi(ssid, password)
        # POST /api/wifi/config: Camera uses state, CYD uses trial_state.
        field = 'state' if name == 'camera' else 'trial_state'
        if result.get('ok') is not True or result.get(field) != 'PENDING':
            raise RuntimeError(f'{name}: Thiết bị không xác nhận PENDING ({field})')
        return result

    @staticmethod
    def _confirm(name, device, ssid):
        result = WiFiHTTPSClient(name, device['ip']).confirm_wifi(ssid)
        if result.get('saved') is not True:
            raise RuntimeError('Chưa có xác nhận lưu NVS')
        return result

    def sync(self, ssid, password, progress=lambda message: None):
        """Never change Wi-Fi through Tool 00 while a live ADAS Tool owns the lock."""
        import msvcrt
        lock_path = RUNTIME / 'exclusive_tool.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a+b') as lock:
            if lock_path.stat().st_size == 0:
                lock.write(b'0'); lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('Đóng Tool 1/2/3 trước khi đồng bộ Wi-Fi') from exc
            try:
                return self._sync(ssid, password, progress)
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def _sync(self, ssid, password, progress=lambda message: None):
        """Best-effort 2-device trial, NOT a distributed atomic transaction."""
        validate_wifi(ssid, password)
        self.check_security()
        progress('Kiểm tra mạng hiện tại và HTTPS...')
        old = self.laptop_status()
        devices = self.scan_devices()
        if not self._same_laptop(old, self.laptop_status()):
            raise RuntimeError('Laptop đổi mạng khi đang quét')
        initial = self.verify_devices()
        initial_ids = {name: verified_identity(name, devices[name], initial[name]) for name in TYPES}
        for name, status in initial.items():
            if status.get('ssid') != old['ssid']:
                raise RuntimeError(f'{name}: không cùng SSID với laptop')
            allowed = ('IDLE', 'FAILED') if name == 'cyd' else ('IDLE',)
            if status.get('trial_state') not in allowed:
                raise RuntimeError(f'{name}: đang có lần đổi mạng khác')
        if initial['cyd'].get('ap_enabled') is not True:
            raise RuntimeError('Bật SoftAP esp32_control trên CYD trước khi đồng bộ')

        # Recheck Windows before sending requests. The old profile is retained.
        with WindowsWiFi(self.interface) as wifi:
            if not self._same_laptop(old, self.laptop_status()):
                raise RuntimeError('Laptop đổi mạng trước khi đồng bộ')
            profile = wifi.prepare_profile(ssid, password)
            sent_at = time.monotonic()
            switch_attempted = False
            confirm_started = False
            try:
                progress('Gửi Wi-Fi mới tới Camera và CYD...')
                _, errors = parallel(devices, lambda n, d: self._request_change(n, d, ssid, password))
                if errors:
                    raise RuntimeError('Yêu cầu đổi mạng chưa được cả hai xác nhận: ' + str(errors))
                progress('Laptop đang chuyển Wi-Fi...')
                switch_attempted = True
                wifi.connect_profile(profile)
                laptop = wifi.wait_connected(ssid, profile, timeout=30)
                # The firmware gives each device 90s to confirm after obtaining IP.
                # Leave a margin; do not start a new scan too late in the trial.
                deadline = sent_at + 65
                ready = None
                while time.monotonic() < deadline - 15:
                    progress('Tìm IP mới và kiểm tra SSID của hai ESP32...')
                    try:
                        candidates = self.scan_devices()
                        statuses = self.verify_devices()
                        if any(verified_identity(n, candidates[n], statuses[n]) != initial_ids[n] for n in TYPES):
                            raise RuntimeError("Device ID changed during Wi-Fi trial")
                        now = self.laptop_status()
                        if now['ssid_hex'] != ssid.encode('utf-8').hex() or now['profile'] != profile:
                            raise RuntimeError('Laptop không còn ở mạng đích')
                        if all(s.get('ssid') == ssid and s.get('trial_state') == 'WAIT_CONFIRM'
                               for s in statuses.values()):
                            ready, laptop = candidates, now
                            break
                    except Exception:
                        pass
                    time.sleep(1)
                if ready is None or time.monotonic() >= deadline:
                    raise RuntimeError('Không tìm thấy cả hai ESP32 ở trạng thái WAIT_CONFIRM')
                progress('Cả ba đã kết nối; xác nhận lưu NVS...')
                confirm_started = True
                _, errors = parallel(ready, lambda n, d: self._confirm(n, d, ssid))
                if errors:
                    raise RuntimeError('Xác nhận NVS không đầy đủ: ' + str(errors))
                final = self.verify_devices()
                if any(verified_identity(n, ready[n], final[n]) != initial_ids[n] for n in TYPES):
                    raise RuntimeError("Device ID changed after Wi-Fi confirmation")
                laptop = self.laptop_status()
                if (laptop['ssid_hex'] != ssid.encode('utf-8').hex()
                    or laptop['profile'] != profile
                    or not all(s.get('ssid') == ssid and s.get('trial_state') == 'IDLE'
                               for s in final.values())):
                    raise RuntimeError('Không xác minh được trạng thái cuối')
                confirmed_cache(laptop, ready, final)
                save_target(ssid, password)
                return {'laptop': laptop, **ready, 'tls_status': final}
            except Exception as exc:
                if confirm_started:
                    # A lost HTTP response may mean NVS was already committed.
                    # Do not claim rollback or switch the laptop away blindly.
                    raise RuntimeError(f'{exc}. Có thể một ESP đã lưu mạng mới; giữ laptop trên mạng hiện tại, quét lại và kiểm tra từng thiết bị.') from exc
                if switch_attempted:
                    progress('Thử đưa laptop về Wi-Fi cũ...')
                    try:
                        wifi.connect_profile(old['profile'])
                        wifi.wait_connected(old['ssid'], old['profile'], timeout=30)
                    except Exception:
                        raise RuntimeError(f'{exc}. Không xác minh được laptop về mạng cũ; hãy kết nối lại thủ công. ESP chưa xác nhận sẽ tự hết hạn thử.') from exc
                raise RuntimeError(f'{exc}. Chưa gửi xác nhận lưu NVS; các ESP đã nhận yêu cầu sẽ tự hết hạn thử và khôi phục mạng cũ nếu còn khả dụng.') from exc


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--interface', default='Wi-Fi')
    args = parser.parse_args()
    if not (args.check or args.verify):
        parser.print_help()
    else:
        try:
            print(json.dumps(WiFiManager(args.interface).preflight(args.verify), indent=4, ensure_ascii=False))
            print('PREFLIGHT PASSED — No Wi-Fi configuration changed.')
        except Exception as exc:
            print('PREFLIGHT FAILED:', exc)
            raise SystemExit(1)
