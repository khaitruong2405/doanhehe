"""Tải bộ PNG Tabler Icons (MIT) một lần; không tải mạng khi mở Camera."""
from pathlib import Path
from urllib.request import Request, urlopen
from io import BytesIO
from PIL import Image

THU_MUC = Path(__file__).resolve().parent / 'bieu_tuong'
BASE = 'https://cdn.jsdelivr.net/npm/@tabler/icons-png@latest/'
DANH_SACH = {
    'camera': 'camera',
    'roi': 'scan',
    'bev': 'perspective',
    'loc': 'road',
    'day_lai': 'steering-wheel',
    'vua': 'aspect-ratio',
    'day': 'maximize',
    'goc': 'crop-1-1',
    'luu': 'device-floppy',
    'cong': 'zoom-in',
    'tru': 'zoom-out',
}


def tai(url):
    with urlopen(Request(url, headers={'User-Agent': 'ADAS-Icon-Installer/1.0'}), timeout=15) as phan_hoi:
        data = phan_hoi.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError('File vượt giới hạn kích thước')
    return data


def chuyen_mau(data):
    with Image.open(BytesIO(data)) as anh:
        if anh.format != 'PNG' or anh.width > 1024 or anh.height > 1024:
            raise ValueError('Không phải PNG hợp lệ')
        anh = anh.convert('RGBA')
    alpha = anh.getchannel('A')
    if alpha.getextrema()[0] != 0 or alpha.getextrema()[1] == 0:
        raise ValueError('Icon không có nền trong suốt hợp lệ')
    moi = Image.new('RGBA', anh.size, '#ECECEC')
    moi.putalpha(alpha)
    return moi


def chay():
    THU_MUC.mkdir(exist_ok=True)
    # Giữ giấy phép chính thức cùng tài nguyên.
    loi = None
    for url in (BASE + 'LICENSE', 'https://raw.githubusercontent.com/tabler/tabler-icons/main/LICENSE'):
        try:
            license_data = tai(url)
            if b'Permission is hereby granted' not in license_data:
                raise ValueError('Không nhận được giấy phép MIT hợp lệ')
            (THU_MUC / 'GIAY_PHEP_TABLER.txt').write_bytes(license_data)
            loi = None
            break
        except Exception as e:
            loi = e
    if loi is not None:
        print(f'Không tải được giấy phép Tabler: {loi}')
        return 1
    that_bai = []
    for ma, ten in DANH_SACH.items():
        try:
            data = tai(BASE + 'icons/outline/' + ten + '.png')
            anh = chuyen_mau(data)
            tam = THU_MUC / (ma + '.tmp')
            anh.save(tam, format='PNG')
            tam.replace(THU_MUC / (ma + '.png'))
            print(f'OK: {ma} ({ten})')
        except Exception as e:
            that_bai.append(ma)
            print(f'LOI: {ma} ({ten}): {e}')
    if that_bai:
        print('Chưa tải đủ: ' + ', '.join(that_bai))
        print('Chương trình vẫn dùng icon dự phòng nếu thiếu. Chạy lại khi có Internet.')
        return 1
    print('Đã tải đủ bộ icon Tabler. Có thể mở Camera không cần Internet để tải icon.')
    return 0


if __name__ == '__main__':
    raise SystemExit(chay())
