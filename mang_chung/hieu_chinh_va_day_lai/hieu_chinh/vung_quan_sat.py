"""Hai ROI tứ giác, lưu theo tọa độ chuẩn hóa; giữ nguyên hệ tọa độ ảnh."""
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageChops

TEP_CAU_HINH = Path(__file__).resolve().parents[3] / 'data_chay' / 'cau_hinh' / 'tool' / 'cau_hinh_vung_quan_sat.json'
MAC_DINH = {
    'tong': [(0.22, 0.22), (0.78, 0.22), (0.99, 0.98), (0.01, 0.98)],
    'lan': [(0.39, 0.36), (0.72, 0.36), (0.96, 0.96), (0.30, 0.96)],
}


def hop_le(diem):
    try:
        if len(diem) != 4 or any(len(p) != 2 for p in diem):
            return False
        if any(not math.isfinite(v) or not 0 <= v <= 1 for p in diem for v in p):
            return False
        # TL, TR, BR, BL: tứ giác lồi, đúng thứ tự, không tự cắt.
        for i in range(4):
            a, b, c = diem[i], diem[(i+1)%4], diem[(i+2)%4]
            if (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]) <= 0.0001:
                return False
        dien_tich = sum(diem[i][0]*diem[(i+1)%4][1]-diem[(i+1)%4][0]*diem[i][1] for i in range(4))/2
        return dien_tich >= 0.005
    except (TypeError, ValueError, OverflowError):
        return False


def doc_cau_hinh(tep=TEP_CAU_HINH):
    """Trả về ROI và cảnh báo nếu cấu hình chưa có/không hợp lệ."""
    mac_dinh = {k:list(v) for k,v in MAC_DINH.items()}
    try:
        data = json.loads(tep.read_text(encoding='utf-8'))
        if data.get('phien_ban') != 1 or not all(hop_le(data[k]) for k in MAC_DINH):
            raise ValueError('Tọa độ ROI không hợp lệ')
        return {k:[tuple(p) for p in data[k]] for k in MAC_DINH}, ''
    except FileNotFoundError:
        return mac_dinh, 'ROI mặc định — cần hiệu chỉnh trên sa hình.'
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as loi:
        return mac_dinh, f'Không đọc được ROI đã lưu: {loi}. Dùng tạm ROI mặc định.'


def luu_cau_hinh(cac_vung, kich_thuoc, tep=TEP_CAU_HINH):
    if not all(hop_le(cac_vung[k]) for k in MAC_DINH):
        raise ValueError('ROI không hợp lệ')
    tep.parent.mkdir(parents=True, exist_ok=True)
    tam = tep.with_suffix('.tmp')
    du_lieu = {'phien_ban':1, 'kich_thuoc_anh_tham_chieu':list(kich_thuoc),
               'thu_tu_diem':['tren_trai','tren_phai','duoi_phai','duoi_trai'],
               **{k:cac_vung[k] for k in MAC_DINH}}
    tam.write_text(json.dumps(du_lieu, ensure_ascii=False, indent=2), encoding='utf-8')
    tam.replace(tep)


def tao_mat_na(kich_thuoc, diem):
    rong, cao = kich_thuoc
    mat_na = Image.new('L', kich_thuoc, 0)
    ImageDraw.Draw(mat_na).polygon([(round(x*(rong-1)), round(y*(cao-1))) for x,y in diem], fill=255)
    return mat_na


def cat_vung(anh, cac_vung, che_do='lan'):
    """Không crop kích thước: pixel ngoài mặt nạ chuyển đen, BEV dùng cùng tọa độ."""
    mat_na = tao_mat_na(anh.size, cac_vung['tong'])
    if che_do == 'lan':
        mat_na = ImageChops.multiply(mat_na, tao_mat_na(anh.size, cac_vung['lan']))
    return Image.composite(anh, Image.new(anh.mode, anh.size), mat_na)
