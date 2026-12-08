"""Nhận diện làn cong: tái sử dụng tiền xử lý/HoughLinesP của Video Test kết hợp 2 scanline (0.90h, 0.75h)."""
import cv2
import numpy as np


def _fit_side_line(lines):
    pts = []
    for x1, y1, x2, y2 in lines:
        if abs(y2 - y1) < 4:
            continue
        pts.append((x1, y1))
        pts.append((x2, y2))
    if len(pts) < 2:
        return None
    arr = np.array(pts, dtype=np.float32)
    m, b = np.polyfit(arr[:, 1], arr[:, 0], 1)
    return float(m), float(b)


def detect_curved_lane(frame_bgr):
    """
    Hệ tọa độ ảnh: gốc (0, 0) ở góc trên-trái, x tăng sang phải, y tăng xuống dưới.
    y1 = 0.90*h (gần xe), y2 = 0.75*h (xa hơn), x_ref = w // 2.
    """
    h, w = frame_bgr.shape[:2]
    vis = frame_bgr.copy()

    y_top = int(0.60 * h)
    y1 = int(0.90 * h)
    y2 = int(0.75 * h)
    x_ref = w // 2

    # 2 đường ngang đỏ + 1 đường dọc tham chiếu cố định
    cv2.line(vis, (0, y1), (w - 1, y1), (0, 0, 255), 1)
    cv2.line(vis, (0, y2), (w - 1, y2), (0, 0, 255), 1)
    cv2.line(vis, (x_ref, y2 - 15), (x_ref, h - 1), (0, 0, 255), 1)

    roi = frame_bgr[y_top:, :]
    rh, rw = roi.shape[:2]

    # Chỉ giữ cạnh thuộc vùng mặt đường tối (loại tường, tủ, đồ vật)
    hls_l = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)[:, :, 1], 5)
    rk = max(3, int(round(rw * 0.032)) | 1)
    dark = cv2.morphologyEx((hls_l <= 95).astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rk, rk)))
    rn, rlabels, _, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    rhist = np.bincount(rlabels[int(0.75 * rh):rh, int(0.20 * rw):int(0.80 * rw)].ravel(), minlength=rn)
    rhist[0] = 0
    ridx = int(np.argmax(rhist))
    road_mask = cv2.dilate((rlabels == ridx).astype(np.uint8) * 255,
                           cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) if ridx > 0 else np.zeros_like(dark)

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    edges = cv2.bitwise_and(edges, road_mask)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=18, minLineLength=12, maxLineGap=20)

    left_segs, right_segs = [], []
    if lines is not None:
        for x1, ly1, x2, ly2 in np.reshape(lines, (-1, 4)):
            ly1 += y_top
            ly2 += y_top
            if abs(ly2 - ly1) < 4:
                continue
            slope = (x2 - x1) / float(ly2 - ly1)
            cx = 0.5 * (x1 + x2)
            if slope < -0.12 and cx < x_ref + 15:
                left_segs.append((x1, ly1, x2, ly2))
            elif slope > 0.12 and cx > x_ref - 15:
                right_segs.append((x1, ly1, x2, ly2))

    fl = _fit_side_line(left_segs)
    fr = _fit_side_line(right_segs)

    direction = "UNKNOWN"
    cos_alpha = None
    offset_px = None
    valid = False

    if fl is not None and fr is not None:
        xl1, xl2 = fl[0] * y1 + fl[1], fl[0] * y2 + fl[1]
        xr1, xr2 = fr[0] * y1 + fr[1], fr[0] * y2 + fr[1]
        if (xr1 - xl1) >= 35 and (xr2 - xl2) >= 25:
            valid = True
            # 2 đường xanh dương mảnh chỉ vẽ trong đoạn [y2, y1]
            cv2.line(vis, (int(xl1), y1), (int(xl2), y2), (255, 120, 0), 1)
            cv2.line(vis, (int(xr1), y1), (int(xr2), y2), (255, 120, 0), 1)
            for px, py in [(xl1, y1), (xr1, y1), (xl2, y2), (xr2, y2)]:
                cv2.circle(vis, (int(px), int(py)), 3, (0, 255, 0), -1)

            c1x = 0.5 * (xl1 + xr1)
            c2x = 0.5 * (xl2 + xr2)
            cv2.circle(vis, (int(c1x), y1), 4, (0, 255, 0), -1)
            cv2.circle(vis, (int(c2x), y2), 4, (0, 255, 0), -1)
            cv2.line(vis, (int(c1x), y1), (int(c2x), y2), (0, 255, 255), 1)

            vx, vy = (c2x - c1x), float(y2 - y1)
            norm = float(np.hypot(vx, vy))
            cos_alpha = float((-vy) / norm) if norm > 1e-3 else 0.0
            offset_px = float(c1x - x_ref)
            if vx < -5.0:
                direction = "CONG TRAI"
            elif vx > 5.0:
                direction = "CONG PHAI"
            else:
                direction = "THANG"

    label = f"{direction} | cos={cos_alpha:.3f} | off={offset_px:+.1f}px" if valid else "UNKNOWN"
    cv2.putText(vis, label, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.50,
                (0, 255, 255) if valid else (0, 120, 255), 1, cv2.LINE_AA)
    return vis, {
        "valid": valid,
        "direction": direction,
        "cos_alpha": cos_alpha if valid else 0.0,
        "offset_px": offset_px if valid else 0.0,
    }
