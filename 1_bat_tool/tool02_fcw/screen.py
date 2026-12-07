"""Local-only FCW gallery and screen rectification."""
import json
from pathlib import Path
import cv2
import numpy as np

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
OUTPUT_SIZE = (320, 240)

def gallery_paths(folder):
    return sorted((p for p in Path(folder).iterdir()
                   if p.is_file() and p.suffix.lower() in EXTENSIONS),
                  key=lambda p: (p.name.casefold(), p.name))

def validate_points(points):
    p = np.asarray(points, dtype=np.float32)
    if p.shape != (4, 2) or not np.isfinite(p).all() or np.any(p < 0) or np.any(p > 1):
        raise ValueError("Cần bốn điểm hợp lệ trong ảnh")
    e = np.roll(p, -1, axis=0) - p
    cross = e[:, 0] * np.roll(e[:, 1], -1) - e[:, 1] * np.roll(e[:, 0], -1)
    if np.min(cross) <= .002 or cv2.contourArea(p) < .025:
        raise ValueError("Bốn góc phải tạo tứ giác lồi, không giao nhau")
    if not (p[0,0] < p[1,0] and p[3,0] < p[2,0] and p[0,1] < p[3,1] and p[1,1] < p[2,1]):
        raise ValueError("Chọn theo thứ tự TL, TR, BR, BL")
    return p

def rectify(rgb, points):
    h,w = rgb.shape[:2]
    p = validate_points(points) * np.array([w-1,h-1], dtype=np.float32)
    ow,oh = OUTPUT_SIZE
    dst=np.array([[0,0],[ow-1,0],[ow-1,oh-1],[0,oh-1]],np.float32)
    return cv2.warpPerspective(rgb,cv2.getPerspectiveTransform(p,dst),OUTPUT_SIZE)

def load_points(path):
    try:
        return validate_points(json.loads(Path(path).read_text(encoding="utf-8"))["points"]).tolist()
    except (OSError, ValueError, TypeError, KeyError):
        return None

def save_points(path, points):
    path = Path(path)
    p = validate_points(points).tolist()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"points":p}, indent=2), encoding="utf-8")
    tmp.replace(path)
