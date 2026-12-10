"""BEV từ ROI làn đã hiệu chỉnh; không thay đổi cấu hình ROI hay điều khiển xe."""
import cv2
import numpy as np
from PIL import Image
from .vung_quan_sat import hop_le, cat_vung


def ma_tran_phoi_canh(kich_thuoc, diem):
    """TL, TR, BR, BL → hình chữ nhật với lề ngang 10% để giữ ngữ cảnh."""
    if not hop_le(diem):
        raise ValueError('Bốn điểm ROI làn không hợp lệ.')
    rong, cao = kich_thuoc
    if rong < 2 or cao < 2:
        raise ValueError('Kích thước ảnh không hợp lệ.')
    nguon = np.asarray(diem, dtype=np.float32) * np.array([rong-1, cao-1], np.float32)
    dich = np.array([[.1*(rong-1), 0], [.9*(rong-1), 0],
                     [.9*(rong-1), cao-1], [.1*(rong-1), cao-1]], np.float32)
    ma_tran = cv2.getPerspectiveTransform(nguon, dich)
    if not np.isfinite(ma_tran).all() or abs(np.linalg.det(ma_tran)) < 1e-12:
        raise ValueError('Không thể tính ma trận phối cảnh.')
    return ma_tran


def tao_anh_bev(anh, cac_vung):
    """Warp vùng tổng, dùng ROI làn làm chuẩn; đầu ra giữ nguyên kích thước.
    Không cắt cứng theo làn để tránh mất vạch khi xe lệch nhẹ.
    """
    ma_tran = ma_tran_phoi_canh(anh.size, cac_vung['lan'])
    nguon = np.asarray(cat_vung(anh.convert('RGB'), cac_vung, 'tong'))
    ket_qua = cv2.warpPerspective(nguon, ma_tran, anh.size,
                                 flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0,0,0))
    return Image.fromarray(ket_qua)
