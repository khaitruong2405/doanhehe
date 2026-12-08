"""Murtaza Tool 04 processing snapshot; preserves its HSV/BEV/histogram math."""
import time
import cv2
import numpy as np
from .nhan_dien_lan_opencv import _loc_vach

DEFAULTS = {
    "top_w": 55, "top_y": 58, "bot_w": 92, "bot_y": 96,
    "white_thr": 160, "avg_frames": 10, "cyd_host": "192.168.1.196",
    "tool01_filter": False,
}

def process_murtaza(frame_bgr, cfg, history):
    t0 = time.perf_counter_ns()
    h, w = frame_bgr.shape[:2]

    tw = cfg["top_w"] / 100.0 * w * 0.5
    bw = cfg["bot_w"] / 100.0 * w * 0.5
    ty = cfg["top_y"] / 100.0 * h
    by = cfg["bot_y"] / 100.0 * h
    cx = w * 0.5

    pts_src = np.float32([
        [cx - tw, ty], [cx + tw, ty],
        [cx - bw, by], [cx + bw, by],
    ])
    pts_dst = np.float32([[0, 0], [w, 0], [0, h], [w, h]])

    orig_vis = frame_bgr.copy()
    cv2.polylines(orig_vis, [np.int32([pts_src[0], pts_src[1], pts_src[3], pts_src[2]])], True, (0, 255, 0), 2)

    mat = cv2.getPerspectiveTransform(pts_src, pts_dst)
    warp = cv2.warpPerspective(frame_bgr, mat, (w, h))

    # Reference-style baseline: HSV threshold before perspective warp.
    # The existing White slider now controls HSV V, not HLS L.
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, int(cfg["white_thr"])), (179, 100, 255))
    roi_ok = 0 <= ty < by <= h and (by - ty) >= 4
    filter_on = bool(cfg.get("tool01_filter", False))
    before_px = after_px = None
    if filter_on and roi_ok:
        # Reuse the actual Tool 01 white-stripe filter in ORIGINAL image
        # coordinates: its thickness and area limits depend on source width.
        # Keep the current Warp ROI; no manual Tool 01 ROI or metric BEV.
        region = np.zeros((h, w), np.uint8)
        polygon = np.rint(pts_src[[0, 1, 3, 2]]).astype(np.int32)
        cv2.fillConvexPoly(region, polygon, 255)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        canny = cv2.bitwise_and(cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0),
                                           40, 115), region)
        white_roi = cv2.bitwise_and(white, region)
        before_px = cv2.countNonZero(white_roi)
        tool01_mask = _loc_vach(frame_bgr, gray, region, canny, int(cfg["white_thr"]))
        # Intersection: Tool 01 may reject candidates, never add pixels
        # absent from the baseline HSV mask.
        white = cv2.bitwise_and(white_roi, tool01_mask)
        after_px = cv2.countNonZero(white)
    mask = cv2.warpPerspective(white, mat, (w, h), flags=cv2.INTER_NEAREST)

    def _hist_center(img_bin, min_per):
        col_sum = np.count_nonzero(img_bin, axis=0)
        max_v = int(np.max(col_sum))
        # Reject empty or very weak evidence, rather than fabricate a point.
        if max_v < 4:
            return None
        idx = np.flatnonzero(col_sum >= min_per * max_v)
        return float(np.mean(idx)) if idx.size else None

    mid_pt = _hist_center(mask[int(0.75 * h):, :], 0.5) if roi_ok else None
    base_pt = _hist_center(mask, 0.9) if roi_ok else None
    valid = mid_pt is not None and base_pt is not None
    raw_curve = (base_pt - mid_pt) if valid else None
    n = max(1, min(20, int(cfg.get("avg_frames", 10))))
    if valid:
        history.append(raw_curve)
        while len(history) > n:
            history.popleft()
        curve = float(np.mean(history))
    else:
        history.clear()
        curve = 0.0  # invalid; never sent as a valid trim

    res_vis = warp.copy()
    if valid:
        cv2.circle(res_vis, (int(mid_pt), int(0.87 * h)), 6, (0, 255, 255), -1)
        cv2.circle(res_vis, (int(base_pt), int(0.50 * h)), 6, (0, 255, 0), -1)
        cv2.line(res_vis, (int(mid_pt), int(0.87 * h)), (int(base_pt), int(0.50 * h)), (0, 255, 255), 2)
    cv2.putText(res_vis, f"Curve: {curve:+.1f}" if valid else "NO_LANE", (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255) if valid else (0, 100, 255), 2)

    dt_ms = (time.perf_counter_ns() - t0) / 1e6
    mask_bgr = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
    return orig_vis, mask_bgr, res_vis, {"valid": valid, "curve": curve, "raw_curve": raw_curve, "samples": len(history), "window": n, "ms": dt_ms,
                                    "tool01_filter": filter_on, "before_px": before_px, "after_px": after_px}
