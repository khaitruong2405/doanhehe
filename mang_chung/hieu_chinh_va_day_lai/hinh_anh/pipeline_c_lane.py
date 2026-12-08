"""Experimental Pipeline C: Live-tunable preprocessing + Sliding Window + Polyfit + EMA (no motor output)."""
import time
import cv2
import numpy as np


class PipelineCLane:
    def __init__(self, roi_top_pct=55, white_thresh=140, min_width_px=40, max_width_px=280):
        self.roi_top_pct = roi_top_pct
        self.white_thresh = white_thresh
        self.min_width_px = min_width_px
        self.max_width_px = max_width_px
        self._ema_center = None
        self._ema_turn = 0.0
        self._clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))

    def process(self, frame_bgr, roi_top_pct=None, white_thresh=None, filter_mode="ALL",
                use_clahe=True, use_morph=True, morph_k=5, n_windows=8, win_margin=32,
                min_pts=3, ema_alpha=0.3, debug=False):
        t0 = time.perf_counter_ns()
        if roi_top_pct is not None:
            self.roi_top_pct = roi_top_pct
        if white_thresh is not None:
            self.white_thresh = white_thresh

        h, _ = frame_bgr.shape[:2]
        y0 = int(h * max(10, min(90, self.roi_top_pct)) / 100.0)
        roi = frame_bgr[y0:, :]
        rh, rw = roi.shape[:2]

        lab = cv2.cvtColor(roi, cv2.COLOR_BGR2LAB)
        l_chan, _, _ = cv2.split(lab)
        prep = self._clahe.apply(l_chan) if use_clahe else cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(prep, (5, 5), 0)

        thr = int(self.white_thresh)
        if filter_mode == "GRAY":
            combined = cv2.inRange(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), thr, 255)
        elif filter_mode == "HLS":
            hls = cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)
            combined = cv2.inRange(hls, (0, max(50, thr - 20), 0), (180, 255, 95))
        elif filter_mode == "LAB":
            combined = cv2.inRange(blur, thr, 255)
        elif filter_mode == "ADAPTIVE":
            combined = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -10)
        else:
            adapt = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -10)
            hls = cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)
            white_hls = cv2.inRange(hls, (0, max(50, thr - 30), 0), (180, 255, 95))
            combined = cv2.bitwise_or(cv2.bitwise_and(adapt, white_hls), cv2.inRange(blur, thr, 255))

        if use_morph:
            k = max(3, int(morph_k) | 1)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, k))
            binary = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)
        else:
            binary = combined
        canny = cv2.Canny(blur, 50, 150)

        hist = np.sum(binary[rh // 2:, :] > 0, axis=0)
        mid = rw // 2
        left_base = int(np.argmax(hist[:mid])) if np.max(hist[:mid]) > 2 else None
        right_base = int(np.argmax(hist[mid:]) + mid) if np.max(hist[mid:]) > 2 else None

        n_win = max(4, min(12, int(n_windows)))
        win_h = max(4, rh // n_win)
        margin = max(12, int(win_margin))
        nz_y, nz_x = binary.nonzero()

        left_pts, right_pts = [], []
        lx, rx = left_base, right_base
        sliding_vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if debug else None
        for win in range(n_win):
            wy_low = rh - (win + 1) * win_h
            wy_high = rh - win * win_h
            if lx is not None:
                if debug:
                    cv2.rectangle(sliding_vis, (max(0, lx - margin), wy_low), (min(rw - 1, lx + margin), wy_high), (0, 255, 0), 1)
                good_l = (nz_y >= wy_low) & (nz_y < wy_high) & (nz_x >= lx - margin) & (nz_x < lx + margin)
                if np.count_nonzero(good_l) > 2:
                    lx = int(np.mean(nz_x[good_l]))
                    left_pts.append((lx, (wy_low + wy_high) // 2))
            if rx is not None:
                if debug:
                    cv2.rectangle(sliding_vis, (max(0, rx - margin), wy_low), (min(rw - 1, rx + margin), wy_high), (255, 140, 0), 1)
                good_r = (nz_y >= wy_low) & (nz_y < wy_high) & (nz_x >= rx - margin) & (nz_x < rx + margin)
                if lx is not None:
                    good_r = good_r & (nz_x > lx + margin // 2)
                if np.count_nonzero(good_r) > 2:
                    rx = int(np.mean(nz_x[good_r]))
                    right_pts.append((rx, (wy_low + wy_high) // 2))

        vis = frame_bgr.copy()
        polyfit_vis = np.zeros_like(roi) if debug else None
        reason = "OK"
        valid = False
        conf = 0.0
        center_offset = 0.0
        turn_deg = 0.0
        req_pts = max(2, int(min_pts))

        if len(left_pts) >= req_pts and len(right_pts) >= req_pts:
            ly = np.array([p[1] for p in left_pts], dtype=np.float32)
            lx_a = np.array([p[0] for p in left_pts], dtype=np.float32)
            ry = np.array([p[1] for p in right_pts], dtype=np.float32)
            rx_a = np.array([p[0] for p in right_pts], dtype=np.float32)
            pl = np.polyfit(ly, lx_a, 2)
            pr = np.polyfit(ry, rx_a, 2)
            res_l = np.abs(lx_a - np.polyval(pl, ly))
            res_r = np.abs(rx_a - np.polyval(pr, ry))
            if np.count_nonzero(res_l <= 12.0) >= req_pts and np.any(res_l > 12.0):
                m_l = res_l <= 12.0
                pl = np.polyfit(ly[m_l], lx_a[m_l], 2)
                res_l = np.abs(lx_a[m_l] - np.polyval(pl, ly[m_l]))
            if np.count_nonzero(res_r <= 12.0) >= req_pts and np.any(res_r > 12.0):
                m_r = res_r <= 12.0
                pr = np.polyfit(ry[m_r], rx_a[m_r], 2)
                res_r = np.abs(rx_a[m_r] - np.polyval(pr, ry[m_r]))

            eval_ys = np.array([0.0, 0.33 * (rh - 1), 0.66 * (rh - 1), float(rh - 1)], dtype=np.float32)
            widths = np.polyval(pr, eval_ys) - np.polyval(pl, eval_ys)
            xl_bot = float(np.polyval(pl, float(rh - 1)))
            xr_bot = float(np.polyval(pr, float(rh - 1)))
            if float(np.mean(res_l)) > 12.0 or float(np.mean(res_r)) > 12.0:
                reason = "FIT_RESIDUAL_HIGH"
            elif np.any(widths < self.min_width_px) or np.any(widths > self.max_width_px):
                reason = f"LANES_CROSS_OR_CONVERGE:{float(np.min(widths)):.0f}..{float(np.max(widths)):.0f}"
            else:
                valid = True
                conf = min(1.0, (len(left_pts) + len(right_pts)) / (2.0 * n_win))
                cx = 0.5 * (xl_bot + xr_bot)
                center_offset = cx - mid
                a_ema = max(0.05, min(0.95, float(ema_alpha)))
                self._ema_center = center_offset if self._ema_center is None else (1 - a_ema) * self._ema_center + a_ema * center_offset
                dx_top = 0.5 * (float(np.polyval(pl, 0.0)) + float(np.polyval(pr, 0.0))) - cx
                turn_deg = float(np.degrees(np.arctan2(dx_top, max(1.0, float(rh)))))
                self._ema_turn = (1 - a_ema) * self._ema_turn + a_ema * turn_deg
                for yv in np.linspace(0, rh - 1, 16):
                    xl_v, xr_v = int(np.polyval(pl, yv)), int(np.polyval(pr, yv))
                    xc_v = (xl_v + xr_v) // 2
                    cv2.circle(vis, (xl_v, int(y0 + yv)), 2, (0, 255, 0), -1)
                    cv2.circle(vis, (xr_v, int(y0 + yv)), 2, (255, 140, 0), -1)
                    cv2.circle(vis, (xc_v, int(y0 + yv)), 2, (0, 255, 255), -1)
                    if debug:
                        cv2.circle(polyfit_vis, (xl_v, int(yv)), 2, (0, 255, 0), -1)
                        cv2.circle(polyfit_vis, (xr_v, int(yv)), 2, (255, 140, 0), -1)
                        cv2.circle(polyfit_vis, (xc_v, int(yv)), 2, (0, 255, 255), -1)
        elif len(left_pts) >= req_pts or len(right_pts) >= req_pts:
            reason = "SINGLE_LANE"
            conf = 0.35
            for px, py in left_pts:
                cv2.circle(vis, (px, y0 + py), 3, (0, 255, 0), -1)
            for px, py in right_pts:
                cv2.circle(vis, (px, y0 + py), 3, (255, 140, 0), -1)
        else:
            reason = "NO_LANES"

        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        info = {
            "valid": valid, "confidence": conf, "reason": reason,
            "center_offset_px": center_offset, "turn_deg": self._ema_turn if valid else 0.0,
            "ms": dt_ms, "left_pts": left_pts, "right_pts": right_pts,
        }
        if debug:
            hist_img = np.zeros((100, rw, 3), dtype=np.uint8)
            hmax = max(1, int(np.max(hist)))
            for x in range(rw):
                vh = int(95 * hist[x] / hmax)
                cv2.line(hist_img, (x, 99), (x, 99 - vh), (200, 220, 255), 1)
            info["clahe_bgr"] = cv2.cvtColor(prep, cv2.COLOR_GRAY2BGR)
            info["mask_bgr"] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
            info["canny_bgr"] = cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
            info["hist_bgr"] = hist_img
            info["sliding_bgr"] = sliding_vis
            info["polyfit_bgr"] = polyfit_vis
        return vis, info


class PipelineScanline(PipelineCLane):
    """Multi-Scanline Lane Detection + Edge Tracking with Road Surface Gating (no motor output)."""

    def process(self, frame_bgr, roi_top_pct=None, white_thresh=None, filter_mode="ADAPTIVE",
                use_clahe=False, use_morph=False, morph_k=5, n_windows=9, win_margin=30,
                min_pts=3, ema_alpha=0.3, debug=False):
        t0 = time.perf_counter_ns()
        if roi_top_pct is not None:
            self.roi_top_pct = roi_top_pct
        if white_thresh is not None:
            self.white_thresh = white_thresh

        h, _ = frame_bgr.shape[:2]
        y0 = int(h * max(10, min(90, self.roi_top_pct)) / 100.0)
        roi = frame_bgr[y0:, :]
        rh, rw = roi.shape[:2]

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        prep = self._clahe.apply(gray) if use_clahe else gray
        blur = cv2.GaussianBlur(prep, (5, 5), 0)
        binary = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -10)
        canny = cv2.Canny(blur, 50, 150)

        # Road Surface Gating
        hls_l = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)[:, :, 1], 5)
        rk = max(3, int(round(rw * 0.032)) | 1)
        dark = cv2.morphologyEx((hls_l <= 95).astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rk, rk)))
        rn, rlabels, _, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
        rhist = np.bincount(rlabels[int(0.80 * rh):rh, int(0.20 * rw):int(0.80 * rw)].ravel(), minlength=rn)
        rhist[0] = 0
        ridx = int(np.argmax(rhist))
        if ridx > 0:
            road_mask = cv2.dilate((rlabels == ridx).astype(np.uint8) * 255,
                                   cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            binary = cv2.bitwise_and(binary, road_mask)
        else:
            road_mask = np.zeros_like(binary)

        n_scan = max(6, min(12, int(n_windows)))
        scan_ys = np.linspace(int(rh * 0.92), int(rh * 0.12), n_scan, dtype=int)
        mid = rw // 2
        left_pts, right_pts, center_pts = [], [], []
        scan_vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if debug else None
        vis = frame_bgr.copy()

        for sy in scan_ys:
            row = binary[sy, :]
            if debug:
                cv2.line(scan_vis, (0, sy), (rw - 1, sy), (50, 50, 50), 1)
            # Find white runs [x0, x1] with width 2..26 px
            padded = np.pad(row > 0, (1, 1), constant_values=False)
            diffs = np.diff(padded.astype(np.int8))
            starts = np.where(diffs == 1)[0]
            ends = np.where(diffs == -1)[0] - 1
            runs = [(0.5 * (s + e), int(e - s + 1)) for s, e in zip(starts, ends) if 2 <= (e - s + 1) <= 26]
            l_cands = [cx for cx, _ in runs if cx < mid]
            r_cands = [cx for cx, _ in runs if cx >= mid]
            xl = max(l_cands) if l_cands else None
            xr = min(r_cands) if r_cands else None
            if xl is not None and xr is not None and self.min_width_px <= (xr - xl) <= self.max_width_px:
                xc = 0.5 * (xl + xr)
                left_pts.append((int(xl), int(sy)))
                right_pts.append((int(xr), int(sy)))
                center_pts.append((int(xc), int(sy)))
                if debug:
                    cv2.circle(scan_vis, (int(xl), sy), 3, (0, 255, 0), -1)
                    cv2.circle(scan_vis, (int(xr), sy), 3, (255, 140, 0), -1)
                    cv2.circle(scan_vis, (int(xc), sy), 3, (0, 255, 255), -1)
            elif xl is not None:
                left_pts.append((int(xl), int(sy)))
            elif xr is not None:
                right_pts.append((int(xr), int(sy)))

        valid = len(center_pts) >= max(3, int(min_pts))
        if valid:
            reason = "OK"
            conf = min(1.0, len(center_pts) / float(n_scan))
            center_offset = float(center_pts[0][0] - mid)
            dx = float(center_pts[-1][0] - center_pts[0][0])
            dy = float(max(1, center_pts[0][1] - center_pts[-1][1]))
            turn_deg = float(np.degrees(np.arctan2(dx, dy)))
            for (xl, yl), (xr, yr), (xc, yc) in zip(left_pts, right_pts, center_pts):
                cv2.circle(vis, (xl, y0 + yl), 2, (0, 255, 0), -1)
                cv2.circle(vis, (xr, y0 + yr), 2, (255, 140, 0), -1)
                cv2.circle(vis, (xc, y0 + yc), 2, (0, 255, 255), -1)
        elif len(left_pts) >= 2 or len(right_pts) >= 2:
            reason = "SINGLE_LANE"
            conf = 0.35
            center_offset = 0.0
            turn_deg = 0.0
        else:
            reason = "UNKNOWN"
            conf = 0.0
            center_offset = 0.0
            turn_deg = 0.0

        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        info = {
            "valid": valid, "confidence": conf, "reason": reason,
            "center_offset_px": center_offset, "turn_deg": turn_deg,
            "ms": dt_ms, "left_pts": left_pts, "right_pts": right_pts,
        }
        if debug:
            hist = np.sum(binary[rh // 2:, :] > 0, axis=0)
            hist_img = np.zeros((100, rw, 3), dtype=np.uint8)
            hmax = max(1, int(np.max(hist)))
            for x in range(rw):
                cv2.line(hist_img, (x, 99), (x, 99 - int(95 * hist[x] / hmax)), (200, 220, 255), 1)
            info["clahe_bgr"] = cv2.cvtColor(prep, cv2.COLOR_GRAY2BGR)
            info["mask_bgr"] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
            info["canny_bgr"] = cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
            info["hist_bgr"] = hist_img
            info["sliding_bgr"] = scan_vis
            info["polyfit_bgr"] = scan_vis
        return vis, info



class PipelineCV3(PipelineCLane):
    """V3: Connected-component contour tracking + parametric (x(t), y(t)) fit for sharp curves."""

    def process(self, frame_bgr, roi_top_pct=None, white_thresh=None, filter_mode="ADAPTIVE",
                use_clahe=False, use_morph=False, morph_k=5, n_windows=9, win_margin=30,
                min_pts=3, ema_alpha=0.3, debug=False):
        t0 = time.perf_counter_ns()
        if roi_top_pct is not None:
            self.roi_top_pct = roi_top_pct
        if white_thresh is not None:
            self.white_thresh = white_thresh

        h, _ = frame_bgr.shape[:2]
        y0 = int(h * max(10, min(90, self.roi_top_pct)) / 100.0)
        roi = frame_bgr[y0:, :]
        rh, rw = roi.shape[:2]

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        prep = self._clahe.apply(gray) if use_clahe else gray
        blur = cv2.GaussianBlur(prep, (5, 5), 0)
        binary = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -10)
        if use_morph:
            k = max(3, int(morph_k) | 1)
            binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, k)))
        canny = cv2.Canny(blur, 50, 150)

        # Road Surface Gating: keep only lanes on/adjacent to the dark sa-hinh surface
        hls_l = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)[:, :, 1], 5)
        rk = max(3, int(round(rw * 0.032)) | 1)
        dark = cv2.morphologyEx((hls_l <= 95).astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rk, rk)))
        rn, rlabels, _, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
        ryy = slice(int(0.80 * rh), rh)
        rxx = slice(int(0.20 * rw), int(0.80 * rw))
        rhist = np.bincount(rlabels[ryy, rxx].ravel(), minlength=rn)
        rhist[0] = 0
        ridx = int(np.argmax(rhist))
        if ridx > 0:
            road_mask = cv2.dilate((rlabels == ridx).astype(np.uint8) * 255,
                                   cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            binary = cv2.bitwise_and(binary, road_mask)
        else:
            road_mask = np.zeros_like(binary)

        num, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)
        mid = rw // 2
        comps = []
        sliding_vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if debug else None
        for cid in range(1, num):
            x, y, cw, ch, area = stats[cid]
            if area < 15 or ch < 4 or (cw > 110 and ch < 12):
                continue
            cx, cy = float(centroids[cid][0]), float(centroids[cid][1])
            comps.append((cid, x, y, cw, ch, cx, cy))

        # Chain components bottom-to-top by best-match distance
        comps.sort(key=lambda c: -c[6])
        chains = []
        for comp in comps:
            cid, x, y, cw, ch, cx, cy = comp
            best_ch, best_score = None, 1e9
            for ch_list in chains:
                _, _, _, _, _, lx, ly = ch_list[-1]
                dy = ly - cy
                dx = abs(cx - lx)
                if 0 <= dy <= 55 and dx <= 45:
                    score = dx + 0.5 * dy
                    if score < best_score:
                        best_score = score
                        best_ch = ch_list
            if best_ch is not None:
                best_ch.append(comp)
            else:
                chains.append([comp])

        def _chain_span(ch_list):
            return max(c[2] + c[4] for c in ch_list) - min(c[2] for c in ch_list)

        left_chain, right_chain = None, None
        left_cands = [c for c in chains if c[0][5] < mid and _chain_span(c) >= 0.20 * rh]
        right_cands = [c for c in chains if c[0][5] >= mid and _chain_span(c) >= 0.20 * rh]
        if left_cands:
            left_chain = max(left_cands, key=lambda c: c[0][5])
        if right_cands:
            right_chain = min(right_cands, key=lambda c: c[0][5])

        left_pts, right_pts = [], []
        if left_chain is not None:
            for cid, x, y, cw, ch, cx, cy in left_chain:
                ys_c, xs_c = np.where(labels == cid)
                pts = list(zip(xs_c.tolist(), ys_c.tolist()))
                left_pts.extend(pts[::max(1, len(pts) // 6)])
                if debug:
                    cv2.rectangle(sliding_vis, (x, y), (x + cw, y + ch), (0, 255, 0), 1)
                    cv2.putText(sliding_vis, f"L{cid}", (x, max(10, y - 2)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)
        if right_chain is not None:
            for cid, x, y, cw, ch, cx, cy in right_chain:
                ys_c, xs_c = np.where(labels == cid)
                pts = list(zip(xs_c.tolist(), ys_c.tolist()))
                right_pts.extend(pts[::max(1, len(pts) // 6)])
                if debug:
                    cv2.rectangle(sliding_vis, (x, y), (x + cw, y + ch), (255, 140, 0), 1)
                    cv2.putText(sliding_vis, f"R{cid}", (x, max(10, y - 2)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 140, 0), 1)

        vis = frame_bgr.copy()
        polyfit_vis = np.zeros_like(roi) if debug else None
        valid = False
        conf = 0.0
        reason = "LOST"
        center_offset = 0.0
        turn_deg = 0.0

        def _fit_param(pts):
            arr = np.array(sorted(pts, key=lambda p: -p[1]), dtype=np.float32)
            d = np.sqrt(np.sum(np.diff(arr, axis=0) ** 2, axis=1))
            t = np.concatenate([[0.0], np.cumsum(d)])
            if t[-1] < 1e-3:
                return None
            t /= t[-1]
            return np.polyfit(t, arr[:, 0], 2), np.polyfit(t, arr[:, 1], 2)

        has_l = len(left_pts) >= max(4, int(min_pts))
        has_r = len(right_pts) >= max(4, int(min_pts))
        if has_l and has_r:
            fl, fr = _fit_param(left_pts), _fit_param(right_pts)
            if fl is not None and fr is not None:
                ts = np.linspace(0.0, 1.0, 16)
                xl = np.polyval(fl[0], ts)
                yl = np.polyval(fl[1], ts)
                xr = np.polyval(fr[0], ts)
                yr = np.polyval(fr[1], ts)
                widths = xr - xl
                if np.any(widths < self.min_width_px) or np.any(widths > self.max_width_px):
                    reason = f"LANES_CROSS_OR_CONVERGE:{float(np.min(widths)):.0f}..{float(np.max(widths)):.0f}"
                else:
                    valid = True
                    reason = "OK"
                    conf = min(1.0, (len(left_pts) + len(right_pts)) / 24.0)
                    center_offset = float(0.5 * (xl[0] + xr[0]) - mid)
                    dx = float(0.5 * (xl[-1] + xr[-1]) - 0.5 * (xl[0] + xr[0]))
                    dy = float(max(1.0, abs(0.5 * (yl[0] + yr[0]) - 0.5 * (yl[-1] + yr[-1]))))
                    turn_deg = float(np.degrees(np.arctan2(dx, dy)))
                    a_ema = max(0.05, min(0.95, float(ema_alpha)))
                    self._ema_turn = (1 - a_ema) * self._ema_turn + a_ema * turn_deg
                    for i in range(len(ts)):
                        cv2.circle(vis, (int(xl[i]), int(y0 + yl[i])), 2, (0, 255, 0), -1)
                        cv2.circle(vis, (int(xr[i]), int(y0 + yr[i])), 2, (255, 140, 0), -1)
                        cv2.circle(vis, (int(0.5 * (xl[i] + xr[i])), int(y0 + 0.5 * (yl[i] + yr[i]))), 2, (0, 255, 255), -1)
                        if debug:
                            cv2.circle(polyfit_vis, (int(xl[i]), int(yl[i])), 2, (0, 255, 0), -1)
                            cv2.circle(polyfit_vis, (int(xr[i]), int(yr[i])), 2, (255, 140, 0), -1)
                            cv2.circle(polyfit_vis, (int(0.5 * (xl[i] + xr[i])), int(0.5 * (yl[i] + yr[i]))), 2, (0, 255, 255), -1)
        elif has_l:
            reason = "LEFT_ONLY"
            conf = 0.35
            for px, py in left_pts:
                cv2.circle(vis, (px, y0 + py), 2, (0, 255, 0), -1)
        elif has_r:
            reason = "RIGHT_ONLY"
            conf = 0.35
            for px, py in right_pts:
                cv2.circle(vis, (px, y0 + py), 2, (255, 140, 0), -1)

        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        info = {
            "valid": valid, "confidence": conf, "reason": reason,
            "center_offset_px": center_offset, "turn_deg": self._ema_turn if valid else 0.0,
            "ms": dt_ms, "left_pts": left_pts, "right_pts": right_pts,
        }
        if debug:
            hist = np.sum(binary[rh // 2:, :] > 0, axis=0)
            hist_img = np.zeros((100, rw, 3), dtype=np.uint8)
            hmax = max(1, int(np.max(hist)))
            for x in range(rw):
                cv2.line(hist_img, (x, 99), (x, 99 - int(95 * hist[x] / hmax)), (200, 220, 255), 1)
            info["clahe_bgr"] = cv2.cvtColor(prep, cv2.COLOR_GRAY2BGR)
            info["mask_bgr"] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
            info["canny_bgr"] = cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
            info["hist_bgr"] = hist_img
            info["sliding_bgr"] = sliding_vis
            info["polyfit_bgr"] = polyfit_vis
        return vis, info


class PipelineScanline(PipelineCLane):
    """Multi-Scanline Lane Detection + Edge Tracking with Road Surface Gating (no motor output)."""

    def process(self, frame_bgr, roi_top_pct=None, white_thresh=None, filter_mode="ADAPTIVE",
                use_clahe=False, use_morph=False, morph_k=5, n_windows=9, win_margin=30,
                min_pts=3, ema_alpha=0.3, debug=False):
        t0 = time.perf_counter_ns()
        if roi_top_pct is not None:
            self.roi_top_pct = roi_top_pct
        if white_thresh is not None:
            self.white_thresh = white_thresh

        h, _ = frame_bgr.shape[:2]
        y0 = int(h * max(10, min(90, self.roi_top_pct)) / 100.0)
        roi = frame_bgr[y0:, :]
        rh, rw = roi.shape[:2]

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        prep = self._clahe.apply(gray) if use_clahe else gray
        blur = cv2.GaussianBlur(prep, (5, 5), 0)
        binary = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -10)
        canny = cv2.Canny(blur, 50, 150)

        # Road Surface Gating
        hls_l = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)[:, :, 1], 5)
        rk = max(3, int(round(rw * 0.032)) | 1)
        dark = cv2.morphologyEx((hls_l <= 95).astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rk, rk)))
        rn, rlabels, _, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
        rhist = np.bincount(rlabels[int(0.80 * rh):rh, int(0.20 * rw):int(0.80 * rw)].ravel(), minlength=rn)
        rhist[0] = 0
        ridx = int(np.argmax(rhist))
        if ridx > 0:
            road_mask = cv2.dilate((rlabels == ridx).astype(np.uint8) * 255,
                                   cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            binary = cv2.bitwise_and(binary, road_mask)
        else:
            road_mask = np.zeros_like(binary)

        n_scan = max(6, min(12, int(n_windows)))
        scan_ys = np.linspace(int(rh * 0.92), int(rh * 0.12), n_scan, dtype=int)
        mid = rw // 2
        left_pts, right_pts, center_pts = [], [], []
        scan_vis = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR) if debug else None
        vis = frame_bgr.copy()

        for sy in scan_ys:
            row = binary[sy, :]
            if debug:
                cv2.line(scan_vis, (0, sy), (rw - 1, sy), (50, 50, 50), 1)
            # Find white runs [x0, x1] with width 2..26 px
            padded = np.pad(row > 0, (1, 1), constant_values=False)
            diffs = np.diff(padded.astype(np.int8))
            starts = np.where(diffs == 1)[0]
            ends = np.where(diffs == -1)[0] - 1
            runs = [(0.5 * (s + e), int(e - s + 1)) for s, e in zip(starts, ends) if 2 <= (e - s + 1) <= 26]
            l_cands = [cx for cx, _ in runs if cx < mid]
            r_cands = [cx for cx, _ in runs if cx >= mid]
            xl = max(l_cands) if l_cands else None
            xr = min(r_cands) if r_cands else None
            if xl is not None and xr is not None and self.min_width_px <= (xr - xl) <= self.max_width_px:
                xc = 0.5 * (xl + xr)
                left_pts.append((int(xl), int(sy)))
                right_pts.append((int(xr), int(sy)))
                center_pts.append((int(xc), int(sy)))
                if debug:
                    cv2.circle(scan_vis, (int(xl), sy), 3, (0, 255, 0), -1)
                    cv2.circle(scan_vis, (int(xr), sy), 3, (255, 140, 0), -1)
                    cv2.circle(scan_vis, (int(xc), sy), 3, (0, 255, 255), -1)
            elif xl is not None:
                left_pts.append((int(xl), int(sy)))
            elif xr is not None:
                right_pts.append((int(xr), int(sy)))

        valid = len(center_pts) >= max(3, int(min_pts))
        if valid:
            reason = "OK"
            conf = min(1.0, len(center_pts) / float(n_scan))
            center_offset = float(center_pts[0][0] - mid)
            dx = float(center_pts[-1][0] - center_pts[0][0])
            dy = float(max(1, center_pts[0][1] - center_pts[-1][1]))
            turn_deg = float(np.degrees(np.arctan2(dx, dy)))
            for (xl, yl), (xr, yr), (xc, yc) in zip(left_pts, right_pts, center_pts):
                cv2.circle(vis, (xl, y0 + yl), 2, (0, 255, 0), -1)
                cv2.circle(vis, (xr, y0 + yr), 2, (255, 140, 0), -1)
                cv2.circle(vis, (xc, y0 + yc), 2, (0, 255, 255), -1)
        elif len(left_pts) >= 2 or len(right_pts) >= 2:
            reason = "SINGLE_LANE"
            conf = 0.35
            center_offset = 0.0
            turn_deg = 0.0
        else:
            reason = "UNKNOWN"
            conf = 0.0
            center_offset = 0.0
            turn_deg = 0.0

        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        info = {
            "valid": valid, "confidence": conf, "reason": reason,
            "center_offset_px": center_offset, "turn_deg": turn_deg,
            "ms": dt_ms, "left_pts": left_pts, "right_pts": right_pts,
        }
        if debug:
            hist = np.sum(binary[rh // 2:, :] > 0, axis=0)
            hist_img = np.zeros((100, rw, 3), dtype=np.uint8)
            hmax = max(1, int(np.max(hist)))
            for x in range(rw):
                cv2.line(hist_img, (x, 99), (x, 99 - int(95 * hist[x] / hmax)), (200, 220, 255), 1)
            info["clahe_bgr"] = cv2.cvtColor(prep, cv2.COLOR_GRAY2BGR)
            info["mask_bgr"] = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
            info["canny_bgr"] = cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
            info["hist_bgr"] = hist_img
            info["sliding_bgr"] = scan_vis
            info["polyfit_bgr"] = scan_vis
        return vis, info


