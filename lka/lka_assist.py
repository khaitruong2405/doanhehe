"""Hỗ trợ uốn nắn giữ làn (LKA) nhẹ nhàng kết hợp với lộ trình Teach & Repeat.

Không bao giờ tự dừng xe: nếu không thấy rõ vạch đường thì trả về nguyên route_pwm.
"""
import cv2
import numpy as np


def blend_lka(rgb: np.ndarray, route_pwm: tuple[int, int], polygon=None, gain: float = 4.0, max_corr: int = 3) -> tuple[tuple[int, int], float | None]:
    """Tính cặp PWM đã uốn nắn nhẹ theo vạch làn đường phía trước mũi xe.

    Dùng lọc tương phản ngang để bỏ qua nền sáng rộng/bóng đèn, chỉ bắt vạch mảnh.
    """
    l_cmd, r_cmd = int(route_pwm[0]), int(route_pwm[1])
    if l_cmd == 0 and r_cmd == 0:
        return (0, 0), None

    if rgb is None or rgb.shape != (240, 320, 3):
        return (l_cmd, r_cmd), None

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if polygon is not None:
        gray = gray.copy()
        cv2.fillPoly(gray, [polygon], 0)

    # Vùng mặt đường phía trước mũi xe
    roi = gray[120:190, 25:295]
    if roi.size == 0:
        return (l_cmd, r_cmd), None

    # Lọc vạch trắng mảnh: trừ nền mờ theo chiều ngang để loại bỏ nền gạch sáng & chói rộng
    bg = cv2.GaussianBlur(roi, (21, 1), 0)
    diff = cv2.subtract(roi, bg)
    mask = (diff >= 28) & (roi >= 140)

    left_xs = np.nonzero(mask[:, :135])[1]
    right_xs = np.nonzero(mask[:, 135:])[1] + 135

    if len(left_xs) < 15 and len(right_xs) < 15:
        return (l_cmd, r_cmd), None

    if len(left_xs) >= 15 and len(right_xs) >= 15:
        lane_center = 0.5 * (float(np.median(left_xs)) + float(np.median(right_xs)))
    elif len(left_xs) >= 15:
        lane_center = float(np.median(left_xs)) + 75.0
    else:
        lane_center = float(np.median(right_xs)) - 75.0

    error = float(np.clip((lane_center - 135.0) / 135.0, -1.0, 1.0))
    corr = int(round(np.clip(error * gain, -max_corr, max_corr)))

    l_out = int(np.clip(l_cmd - corr, -50, 0))
    r_out = int(np.clip(r_cmd + corr, -50, 0))
    return (l_out, r_out), error
