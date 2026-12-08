import http.client
import time
from collections import deque
from io import BytesIO
from queue import Empty, Full

from PIL import Image
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None
from tools.discover_devices import discover_devices

GIOI_HAN = 2 * 1024 * 1024


def tach_anh_jpeg(bo_dem, du_lieu):
    bo_dem.extend(du_lieu)
    while True:
        dau = bo_dem.find(b'\xff\xd8')
        if dau < 0:
            del bo_dem[:-1]
            return
        if dau:
            del bo_dem[:dau]
        cuoi = bo_dem.find(b'\xff\xd9', 2)
        if cuoi < 0:
            if len(bo_dem) > GIOI_HAN:
                raise RuntimeError('Khung JPEG vượt giới hạn bộ đệm')
            return
        if cuoi + 2 > GIOI_HAN:
            raise RuntimeError('Khung JPEG quá lớn')
        anh = bytes(bo_dem[:cuoi + 2])
        del bo_dem[:cuoi + 2]
        yield anh


# TOOL03_DIRECT_CAMERA
def thu_nhan_hinh_anh(dung, hang_anh, hang_trang_thai, *, camera_ip=None):
    ket_noi = None
    phan_hoi = None
    # TOOL01_CAMERA_STREAM_STATUS
    buoc = 'Tìm địa chỉ camera'
    try:
        hang_trang_thai.put(('trang_thai', 'Đang tìm camera...'))
        if camera_ip:
            ip = camera_ip
        else:
            danh_sach = discover_devices()
            if dung.is_set():
                return
            camera = [d for d in danh_sach if d['device'] == 'esp32s3-cam']
            cyd = [d for d in danh_sach if d['device'] == 'esp32-cyd']
            if len(cyd)==1:hang_trang_thai.put(('cyd_ip',cyd[0]['ip']))
            if len(camera) != 1:
                raise RuntimeError(f'Tìm thấy {len(camera)} camera, cần đúng một')
            ip = camera[0]['ip']
        hang_trang_thai.put(('ip', ip))
        hang_trang_thai.put(('trang_thai', 'Đang mở luồng hình ảnh...'))
        dia_chi = f'{ip}:81/stream'
        buoc = f'Kết nối {dia_chi}'
        ket_noi = http.client.HTTPConnection(ip, 81, timeout=5)
        ket_noi.request('GET', '/stream', headers={'Connection': 'close'})
        buoc = f'Chờ phản hồi {dia_chi}'
        phan_hoi = ket_noi.getresponse()
        if phan_hoi.status != 200:
            ly_do = ' · camera bận hoặc chưa sẵn sàng' if phan_hoi.status == 503 else ''
            raise RuntimeError(f'HTTP {phan_hoi.status}{ly_do}')
        buoc = f'Đọc JPEG từ {dia_chi}'
        bo_dem = bytearray()
        moc_anh = deque(maxlen=120)
        moc_cuoi = time.monotonic()
        while not dung.is_set():
            du_lieu = phan_hoi.read1(8192)
            if not du_lieu:
                raise RuntimeError('Camera đã đóng luồng hình ảnh')
            latest_jpeg = None
            for jpeg in tach_anh_jpeg(bo_dem, du_lieu):
                if dung.is_set():
                    break
                latest_jpeg = jpeg
            if latest_jpeg is not None:
                try:
                    if cv2 is not None and np is not None:
                        arr = cv2.imdecode(np.frombuffer(latest_jpeg, np.uint8), cv2.IMREAD_COLOR)
                        if arr is None:
                            if time.monotonic() - moc_cuoi > 5:
                                raise RuntimeError('Camera liên tục gửi JPEG lỗi')
                            continue
                        anh = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB))
                    else:
                        with Image.open(BytesIO(latest_jpeg)) as anh_goc:
                            anh = anh_goc.convert('RGB')
                except OSError:
                    if time.monotonic() - moc_cuoi > 5:
                        raise RuntimeError('Camera liên tục gửi JPEG lỗi') from None
                    continue
                bay_gio = time.monotonic()
                moc_cuoi = bay_gio
                moc_anh.append(bay_gio)
                while len(moc_anh) > 1 and bay_gio - moc_anh[0] > 2:
                    moc_anh.popleft()
                khoang = moc_anh[-1] - moc_anh[0]
                fps = (len(moc_anh) - 1) / khoang if khoang > 0 else 0
                try:
                    hang_anh.get_nowait()
                except Empty:
                    pass
                try:
                    hang_anh.put_nowait((anh, fps, bay_gio))
                except Full:
                    pass
            if time.monotonic() - moc_cuoi > 5:
                raise RuntimeError('Không nhận được khung JPEG hợp lệ')
    except Exception as loi:
        if not dung.is_set():
            chi_tiet = f'{buoc}: {str(loi) or type(loi).__name__}'
            hang_trang_thai.put(('loi', chi_tiet))
            # Redirected Windows consoles may not support Vietnamese. Logging
            # must not stop the capture worker and its reconnect loop.
            try:
                print(f'[Camera Live] {chi_tiet}', flush=True)
            except (UnicodeError, OSError):
                pass
    finally:
        if phan_hoi is not None:
            phan_hoi.close()
        if ket_noi is not None:
            ket_noi.close()
        hang_trang_thai.put(('ket_thuc', None))
