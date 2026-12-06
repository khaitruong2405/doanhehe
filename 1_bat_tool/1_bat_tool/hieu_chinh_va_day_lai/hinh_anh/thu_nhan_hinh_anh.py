import http.client
import time
from collections import deque
from io import BytesIO
from queue import Empty, Full

from PIL import Image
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


def thu_nhan_hinh_anh(dung, hang_anh, hang_trang_thai):
    ket_noi = None
    phan_hoi = None
    try:
        hang_trang_thai.put(('trang_thai', 'Đang tìm camera...'))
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
        ket_noi = http.client.HTTPConnection(ip, 81, timeout=5)
        ket_noi.request('GET', '/stream', headers={'Connection': 'close'})
        phan_hoi = ket_noi.getresponse()
        if phan_hoi.status != 200:
            raise RuntimeError(f'MJPEG HTTP {phan_hoi.status}')
        bo_dem = bytearray()
        moc_anh = deque(maxlen=120)
        moc_cuoi = time.monotonic()
        while not dung.is_set():
            du_lieu = phan_hoi.read1(8192)
            if not du_lieu:
                raise RuntimeError('Camera đã đóng luồng hình ảnh')
            for jpeg in tach_anh_jpeg(bo_dem, du_lieu):
                if dung.is_set():
                    break
                try:
                    with Image.open(BytesIO(jpeg)) as anh_goc:
                        anh = anh_goc.convert('RGB')
                except OSError:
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
            hang_trang_thai.put(('loi', str(loi)))
    finally:
        if phan_hoi is not None:
            phan_hoi.close()
        if ket_noi is not None:
            ket_noi.close()
        hang_trang_thai.put(('ket_thuc', None))
