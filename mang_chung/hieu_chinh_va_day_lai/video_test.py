"""Phát video kiểm thử dùng chung cho Nhận diện làn và YOLO."""
from pathlib import Path
import math
import tkinter as tk
from tkinter import filedialog, messagebox

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk



def select_road_lines(segments, width, height):
    """Tìm hai biên từ các đoạn thẳng trong vùng nhìn phía trước."""
    top, bottom = int(height * .64), int(height * .91)
    midpoint = width / 2
    candidates = {'left': [], 'right': []}
    for x1, y1, x2, y2 in segments:
        dy = y2 - y1
        if max(y1, y2) < height * .57 or abs(dy) < height * .018:
            continue
        slope = (x2 - x1) / dy
        if not .12 <= abs(slope) <= 3:
            continue
        intercept = x1 - slope * y1
        xt, xb = slope * top + intercept, slope * bottom + intercept
        side = 'left' if slope < 0 else 'right'
        if side == 'left' and not (.03 * width <= xb <= .48 * width and .25 * width <= xt <= .64 * width):
            continue
        if side == 'right' and not (.52 * width <= xb <= .97 * width and .36 * width <= xt <= .78 * width):
            continue
        candidates[side].append((xt, xb, math.hypot(x2-x1, dy)))

    def representative(items):
        if not items:
            return None
        values = np.asarray(items, dtype=float)
        best = max(values, key=lambda row: values[np.abs(values[:, 1] - row[1]) < width*.075, 2].sum())
        cluster = values[np.abs(values[:, 1]-best[1]) < width*.075]
        if cluster[:, 2].sum() < height * .045:
            return None
        xt, xb = np.average(cluster[:, :2], axis=0, weights=cluster[:, 2])
        return ((round(xt), top), (round(xb), bottom))

    left, right = representative(candidates['left']), representative(candidates['right'])
    if left and right and (left[0][0] >= right[0][0] or left[1][0] >= midpoint or right[1][0] <= midpoint):
        return None, None
    return left, right




def road_lanes(frame, mode):
    if mode == 'canny_turn':
        from .hinh_anh.nhan_dien_lan_opencv import detect_road_turn
        out, canny_bgr, turn_deg, detected = detect_road_turn(frame)
        state = f"Detected Road, Turn {turn_deg:.2f}" if detected else "Searching Road..."
        return np.hstack([out, canny_bgr]), state
    original_height, original_width = frame.shape[:2]
    scale = min(1., 800 / original_width)
    view = cv2.resize(frame, None, fx=scale, fy=scale) if scale < 1 else frame
    height, width = view.shape[:2]
    hls = cv2.cvtColor(view, cv2.COLOR_BGR2HLS)
    white = cv2.inRange(hls, (0, 155, 0), (180, 255, 120))
    yellow = cv2.inRange(hls, (13, 70, 95), (38, 255, 255))
    markings = cv2.bitwise_or(white, yellow)
    edges = cv2.Canny(cv2.GaussianBlur(markings, (5, 5), 0), 45, 130)
    lines = cv2.HoughLinesP(edges, 1, np.pi/180, max(15, int(height*.048)),
                            minLineLength=max(12, int(height*.035)), maxLineGap=max(5, int(height*.025)))
    segments = lines.reshape(-1,4) if lines is not None else []
    left, right = select_road_lines(segments, width, height)
    if mode == 'white':
        support = np.zeros_like(white)
        for line in (left, right):
            if line is not None:
                cv2.line(support, *line, 255, max(8, round(width * .035)))
        layer = cv2.bitwise_and(white, support)
        if layer.shape[:2] != (original_height, original_width):
            layer = cv2.resize(layer, (original_width, original_height), interpolation=cv2.INTER_NEAREST)
        state = 'Vùng quanh biên làn' if left or right else 'Chưa thấy vạch đủ rõ'
        return cv2.cvtColor(layer, cv2.COLOR_GRAY2BGR), state
    # ADAS_SQUARE_LDW_V5
    outcome = frame.copy()
    step = max(3, round(height * .018))
    rows = range(height - 1, 0, -step)

    def track(line):
        if line is None:
            return {}

        (xt, yt), (xb, yb) = line

        if yb <= yt:
            return {}

        points = {}
        correction = 0.0
        missing = 0

        for y in rows:
            if not yt <= y <= yb:
                continue

            t = (y - yt) / (yb - yt)
            anchor = xt + (xb - xt) * t
            expected = anchor + correction

            row = np.pad(
                markings[y] > 0, (1, 1)
            ).astype(np.int8)

            edges = np.flatnonzero(np.diff(row))
            candidates = []

            for a, b in zip(edges[::2], edges[1::2]):
                stripe_width = b - a

                if not 2 <= stripe_width <= width * .07:
                    continue

                x = (a + b - 1) / 2
                distance = abs(x - expected)

                if distance <= width * .065:
                    candidates.append((distance, x))

            if not candidates:
                missing += 1

                if missing > 3:
                    correction *= .5

                continue

            _, x = min(candidates)

            correction = float(np.clip(
                .35 * correction + .65 * (x - anchor),
                -width * .18,
                width * .18
            ))

            points[y] = x
            missing = 0

        return points

    left_points = track(left)
    right_points = track(right)

    center_points = {}

    for y in left_points.keys() & right_points.keys():
        lx = left_points[y]
        rx = right_points[y]

        if width * .035 < rx - lx < width * .95:
            center_points[y] = (lx + rx) / 2

    sx = original_width / width
    sy = original_height / height

    def draw_squares(points, color):
        for y, x in points.items():
            px = round(x * sx)
            py = round(y * sy)

            size = max(
                2,
                round(original_width * .0025)
            )

            cv2.rectangle(
                outcome,
                (px - size, py - size),
                (px + size, py + size),
                color,
                -1
            )

    draw_squares(left_points, (0, 255, 0))
    draw_squares(right_points, (255, 80, 0))
    draw_squares(center_points, (0, 255, 255))

    # Purple reference bar.
    car_x = original_width // 2
    bar_y = round(original_height * .94)
    tolerance = max(5, round(original_width * .04))

    cv2.line(
        outcome,
        (car_x - tolerance, bar_y),
        (car_x + tolerance, bar_y),
        (255, 0, 255),
        max(3, original_width // 180),
        cv2.LINE_AA
    )

    pairs = sorted(
        center_points.items(), reverse=True
    )

    if (
        len(pairs) >= 4
        and pairs[0][0] >= height * .75
        and pairs[0][0] - pairs[-1][0] >= height * .10
    ):
        near = float(np.median([
            x for y, x in pairs[:3]
        ]))

        far = float(np.median([
            x for y, x in pairs[-3:]
        ]))

        error = near * sx - car_x
        turn = (far - near) / (width / 2)

        if error > tolerance:
            state = "LDW: LEFT"
        elif error < -tolerance:
            state = "LDW: RIGHT"
        else:
            state = "Detected Road"

        status = (
            f"{state} | Turn: {turn:+.3f}"
            f" | ERR: {error:+.0f}px"
        )

    elif left_points or right_points:
        state = "Lane uncertain"
        status = state

    else:
        state = "Lane lost"
        status = state

    cv2.putText(
        outcome, status, (15, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        .65, (0, 0, 0), 4, cv2.LINE_AA
    )

    cv2.putText(
        outcome, status, (15, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        .65, (0, 0, 255), 2, cv2.LINE_AA
    )

    return outcome, status






LANE_MODES = {'lane': 'Nhận diện làn', 'canny': 'Canny', 'white': 'Lọc vạch trắng'}
CAMERA_MODES = {'nhan_dien': 'lane', 'canny': 'canny', 'mask': 'white'}




# ADAS_SCANLINE_TRACKING_V6

def _scanline_inputs_v6(frame, horizon=None):
    h, w = frame.shape[:2]
    scale = min(1.0, 640 / w)

    img = cv2.resize(
        frame, None, fx=scale, fy=scale,
        interpolation=cv2.INTER_AREA
    ) if scale < 1 else frame

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)

    kernel = np.ones(
        (1, max(11, round(img.shape[1] * .035) | 1)),
        np.uint8
    )

    contrast = cv2.morphologyEx(
        gray, cv2.MORPH_TOPHAT, kernel
    )

    sat_contrast = cv2.morphologyEx(
        hsv[:, :, 1], cv2.MORPH_TOPHAT, kernel
    )

    white = (
        (hsv[:, :, 1] <= 115)
        & (gray >= 70)
        & (contrast >= 6)
    )

    yellow = (
        (hsv[:, :, 0] >= 12)
        & (hsv[:, :, 0] <= 45)
        & (hsv[:, :, 1] >= 60)
        & (hsv[:, :, 2] >= 70)
        & ((contrast >= 5) | (sat_contrast >= 12))
    )

    mask = (white | yellow).astype(np.uint8) * 255

    mask = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE,
        np.ones((3, 3), np.uint8)
    )

    white = white.astype(np.uint8) * 255
    if horizon is not None:
        first = int(img.shape[0] * horizon)
        edges[:first] = 0
        mask[:first] = 0
        white[:first] = 0
    return img, edges, mask, white


def _scanline_white_v6(frame):
    _, _, _, white = _scanline_inputs_v6(frame)

    h, w = frame.shape[:2]

    white = cv2.resize(
        white, (w, h),
        interpolation=cv2.INTER_NEAREST
    )

    return cv2.cvtColor(white, cv2.COLOR_GRAY2BGR), "White mask"


def _scanline_detect_v6(frame, state, inputs=None, horizon=None):
    img, edges, mask, _ = inputs if inputs is not None else _scanline_inputs_v6(frame)

    h, w = img.shape[:2]
    oh, ow = frame.shape[:2]

    out = frame.copy()

    # Fixed image scan rows; no manual calibration.
    far = .59 if horizon is None else max(.49, horizon + .025)
    rows = np.linspace(.84 * h, far * h, 21).astype(int)
    t = np.linspace(0, 1, len(rows))

    edge_support = cv2.dilate(
        edges, np.ones((3, 5), np.uint8)
    )


    # ADAS_FUSION_V9
    observations = []

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    def runs(row):
        d = np.diff(
            np.pad(row.astype(np.int8), (1,1))
        )

        b = np.flatnonzero(d)

        return list(zip(b[::2], b[1::2]))

    for y in rows:

        y1 = max(0,y-1)
        y2 = min(h,y+2)

        color_row = np.any(
            mask[y1:y2] > 0, axis=0
        )

        edge_row = np.any(
            edges[y1:y2] > 0, axis=0
        )

        edge_runs = runs(edge_row)

        edge_x = [
            (a+b-1)//2
            for a,b in edge_runs
            if b-a <= max(3,w*.012)
        ]

        candidates_row = []

        # Source A: color-supported stripes.
        for a,b in runs(color_row):

            if not 1 <= b-a <= max(3,w*.045):
                continue

            x = (a+b-1)/2

            both = (
                any(abs(e-a)<=3 for e in edge_x)
                and any(abs(e-b)<=3 for e in edge_x)
            )

            weight = 1.35 if both else .85

            candidates_row.append((x,weight))

        # Source B: Canny edge pairs.
        signal = gray[y1:y2].mean(axis=0)

        for i,a in enumerate(edge_x):

            for b in edge_x[i+1:]:

                width_px = b-a

                if width_px > max(4,w*.04):
                    break

                if width_px < 2:
                    continue

                if a < 4 or b >= w-4:
                    continue

                inside = signal[a+1:b]

                outside = np.r_[
                    signal[a-4:a],
                    signal[b+1:b+5]
                ]

                if not len(inside):
                    continue

                contrast = (
                    np.mean(inside)
                    - np.mean(outside)
                )

                # Reject edges without stripe evidence.
                if contrast < 5:
                    continue

                x = (a+b)/2

                color_support = np.mean(
                    color_row[a:b+1]
                )

                weight = (
                    1.35 if color_support > .35
                    else .75
                )

                candidates_row.append((x,weight))

        # Merge duplicate observations.
        merged = []

        for x,weight in sorted(
            candidates_row,
            key=lambda z:z[1],
            reverse=True
        ):

            if not w*.02 < x < w*.98:
                continue

            if any(
                abs(x-q[0]) < 3
                for q in merged
            ):
                continue

            merged.append((x,weight))

        observations.append((
            np.asarray([x/w for x,_ in merged]),
            np.asarray([v for _,v in merged])
        ))

    previous = state.get("previous")


    # ADAS_DASHED_LANE_V8

    def candidates(side):

        # Wider search area, no fixed vanishing point.
        near = (
            np.arange(.03, .70, .025)
            if side == 0 else
            np.arange(.30, .98, .025)
        )

        far = np.arange(.05, .98, .025)

        n, f, bend = np.meshgrid(
            near, far, [-.10, -.05, 0, .05, .10],
            indexing="ij"
        )

        n = n.ravel()
        f = f.ravel()
        bend = bend.ravel()

        models = (
            n[:, None] * (1-t)
            + f[:, None] * t
            + bend[:, None] * 4*t*(1-t)
        )

        models = models[
            np.all(
                (models > .01) & (models < .99),
                axis=1
            )
        ]

        if previous is not None:
            prior = previous[side]

            extra = [
                prior + a*(1-t) + b*t
                for a in [-.08,-.04,0,.04,.08]
                for b in [-.06,0,.06]
            ]

            models = np.vstack((models, extra))

        scores = np.zeros(len(models))
        hits = np.zeros(len(models))

        first = np.full(len(models), len(rows))
        last = np.full(len(models), -1)

        for j, (xs, weights) in enumerate(observations):

            if not len(xs):
                continue

            tol = .025 - .010*t[j]

            distance = np.abs(
                models[:,j,None] - xs[None,:]
            )

            hit = distance.min(axis=1) <= tol

            quality = (
                np.maximum(0,1-distance/tol)
                * weights
            )

            scores += (
                1.0 + .35*(1-t[j])
            ) * quality.max(axis=1)

            hits += hit
            first[hit] = np.minimum(first[hit],j)
            last[hit] = j

        # Dashed lines need spatial support,
        # not consecutive occupied rows.
        scores[hits < 4] = -1000
        scores[last-first < 7] = -1000

        if previous is not None:
            scores -= 18*np.mean(
                np.abs(models-previous[side]),
                axis=1
            )

        result = []

        for idx in np.argsort(scores)[::-1]:

            if scores[idx] <= 0:
                break

            model = models[idx]

            if any(
                np.mean(np.abs(model-m)) < .025
                for m,_ in result
            ):
                continue

            result.append((model,scores[idx]))

            if len(result) >= 18:
                break

        return result

    def geometry_ok(left,right):

        widths = right-left

        return (
            np.all(widths > .015)
            and .12 < widths[0] < .93
            and widths[-1] < widths[0]*1.15
        )

    def refine(model):

        indices = []
        values = []

        for j,(xs,weights) in enumerate(observations):

            if not len(xs):
                continue

            dist = np.abs(xs-model[j])
            k = np.argmin(dist)

            if dist[k] <= .028-.009*t[j]:
                indices.append(j)
                values.append(xs[k])

        if len(indices) < 4:
            return None, []

        ii = np.asarray(indices)
        vv = np.asarray(values)

        for _ in range(3):

            if ii[-1]-ii[0] < 7:
                return None, []

            degree = 2 if len(ii) >= 7 else 1

            coeff = np.polyfit(
                t[ii],vv,degree
            )

            residual = np.abs(
                vv-np.polyval(coeff,t[ii])
            )

            keep = residual <= max(
                .009,2.5*np.median(residual)
            )

            if keep.all():
                break

            if keep.sum() < 4:
                return None, []

            ii = ii[keep]
            vv = vv[keep]

        if ii[-1]-ii[0] < 7:
            return None, []

        coeff = np.polyfit(
            t[ii],vv,
            2 if len(ii)>=7 else 1
        )

        fitted = np.polyval(coeff,t)

        if np.max(np.abs(fitted-model)) > .10:
            return None, []

        return fitted,ii.tolist()

    # Select the pair belonging to the current lane.
    pairs = []

    lc = candidates(0)
    rc = candidates(1)

    for left,sl in lc:
        for right,sr in rc:

            if not geometry_ok(left,right):
                continue

            widths = right-left

            score = sl+sr

            expansion = np.maximum(
                np.diff(widths),0
            ).sum()

            score -= 12*expansion


            if previous is None:

                # Initial acquisition: the lane should
                # contain the vehicle reference point.
                if not left[0]-.025 <= .5 <= right[0]+.025:
                    continue

                score -= 2*widths[0]

            else:

                # Maintain the previously tracked lane.
                old_left,old_right = previous

                score -= 25*np.mean(
                    np.abs(left-old_left)
                    + np.abs(right-old_right)
                )

            # Penalize selecting two outer boundaries
            # when a credible boundary lies between.
            interior_penalty = 0.0

            for middle,ms in lc+rc:

                if ms < .65*min(sl,sr):
                    continue

                margin = .10*widths[:12]

                inside = (
                    (middle[:12] > left[:12]+margin)
                    & (middle[:12] < right[:12]-margin)
                )

                if inside.mean() >= .75:

                    interior_penalty = max(
                        interior_penalty,
                        .9*ms
                    )

            score -= interior_penalty

            pairs.append((score,left,right))

    pairs.sort(
        key=lambda x:x[0],
        reverse=True
    )

    valid = False
    li,ri = [],[]

    for _,l,r in pairs[:20]:

        left,li = refine(l)
        right,ri = refine(r)

        if left is None or right is None:
            continue

        if not geometry_ok(left,right):
            continue

        if previous is not None:

            jump = max(
                np.max(np.abs(left-previous[0])),
                np.max(np.abs(right-previous[1]))
            )

            if jump > .12:
                continue

        valid = True
        break

    if valid and previous is not None:
        jump = max(
            np.max(np.abs(left-previous[0])),
            np.max(np.abs(right-previous[1]))
        )

        if jump > .12:
            valid = False
        else:
            # Temporal smoothing.
            left = .45*left + .55*previous[0]
            right = .45*right + .55*previous[1]

    predicted = False

    if valid:
        state["previous"] = (left, right)
        state["miss"] = 0

    elif previous is not None:
        state["miss"] = state.get("miss", 0)+1

        if state["miss"] <= 2:
            left, right = previous
            predicted = True
        else:
            state.clear()

    car_x = ow//2
    bar_y = round(oh*.87)

    cv2.line(
        out,
        (car_x-round(ow*.04),bar_y),
        (car_x+round(ow*.04),bar_y),
        (255,0,255), 4
    )

    status = "Lane lost"

    if valid or predicted:
        center = (left+right)/2

        size = max(1, round(ow*.0025))

        def squares(model, color, observed, span=None):
            for j, y in enumerate(rows):
                if not predicted:
                    bounds = span if span is not None else observed

                    if not len(bounds):
                        continue

                    if j < min(bounds) or j > max(bounds):
                        continue

                x = round(model[j]*ow)
                yy = round(y*oh/h)

                if not 0 <= x < ow:
                    continue

                inferred = predicted or j not in observed

                c = tuple(
                    int(v*.5) for v in color
                ) if inferred else color

                cv2.rectangle(
                    out,
                    (x-size,yy-size),
                    (x+size,yy+size),
                    c,-1
                )

        squares(left, (0,255,0), li)
        squares(right, (255,80,0), ri)

        common = sorted(set(li) & set(ri))

        if predicted:
            squares(center,(0,255,255),[])

        elif li and ri:

            lo = max(min(li),min(ri))
            hi = min(max(li),max(ri))

            if hi >= lo:
                squares(
                    center,(0,255,255),
                    common,span=[lo,hi]
                )

        if predicted:
            status = "Lane predicted - uncertain"
            state["ldw_count"] = 0
            state["ldw_side"] = ""

        elif min(li) <= 4 and min(ri) <= 4:
            lane_width = right[0]-left[0]

            offset = (center[0]-.5)/lane_width

            turn = (
                center[-1]-center[0]
            ) / lane_width

            side = (
                "LEFT" if offset > .15
                else "RIGHT" if offset < -.15
                else ""
            )

            if side == state.get("ldw_side"):
                state["ldw_count"] = state.get(
                    "ldw_count",0
                )+1
            else:
                state["ldw_side"] = side
                state["ldw_count"] = 1

            warning = (
                side and state["ldw_count"] >= 3
            )

            status = (
                f"LDW: {side}" if warning
                else "Detected Road"
            )

            status += f", Turn: {turn:+.3f}"

        else:
            status = "Lane detected - near uncertain"
            state["ldw_count"] = 0
            state["ldw_side"] = ""

    cv2.putText(
        out,status,
        (max(8,ow//20),max(22,oh//12)),
        cv2.FONT_HERSHEY_SIMPLEX,
        max(.4,ow/1600),
        (0,0,255),2,cv2.LINE_AA
    )

    return out,status


def _scanline_video_v6(self, frame):
    number = self.frame_number
    capture = self.capture

    cache = getattr(self, "_scanline_cache_v6", None)

    if (
        cache is not None
        and cache["capture"] is capture
        and cache["number"] == number
        and cache["frame"] is frame
    ):
        return cache["result"]

    if (
        cache is None
        or cache["capture"] is not capture
        or number != cache["number"]+1
    ):
        tracker = {}
    else:
        tracker = cache["tracker"]

    result = _scanline_detect_v6(frame, tracker)

    self._scanline_cache_v6 = {
        "capture": capture,
        "number": number,
        "frame": frame,
        "tracker": tracker,
        "result": result
    }

    return result



class VideoTest(tk.Frame):
    def __init__(self, app):
        super().__init__(app._root, bg='#24272d')
        self.app = app
        self.mode = None
        self.capture = None
        self.worker = None
        self.frame = None
        self.photo = None
        self.result = None
        self.canny_frame = None
        self.version = 0
        self.pending = False
        self.playing = False
        self.job = None
        self.frame_number = 0
        self.fps = 25
        self.total = 0
        self.enabled = {mode: tk.BooleanVar(self, False) for mode in ('loc', 'yolo')}
        self.group = tk.StringVar(self, 'Tất cả')
        self.lane_view = tk.StringVar(self, 'lane')

        body = tk.Frame(self, bg='#16181b')
        self.sidebar = tk.Frame(body, bg='#303238', padx=7, pady=6)
        self.sidebar.pack(side='left', fill='y')
        self.title = tk.Label(self.sidebar, bg='#303238', fg='white')
        self.title.pack(fill='x', pady=(0, 5))
        for label, command in (
            ('+ Thêm video', self.open), ('Từng khung', self.step), ('Đóng video', self.close_clip)
        ):
            tk.Button(self.sidebar, text=label, command=command).pack(fill='x', pady=2)
        self.check = tk.Checkbutton(self.sidebar, text='Nhận diện', command=self.toggle_detection)
        self.check.pack(fill='x', pady=3)
        self.filter = tk.OptionMenu(self.sidebar, self.group, 'Tất cả', 'Ô tô', 'Người', 'Biển báo',
                                    command=lambda _: self.draw())
        self.lane_views = tk.Frame(self.sidebar, bg='#303238')
        for key, label in LANE_MODES.items():
            tk.Radiobutton(self.lane_views, text=label, value=key, variable=self.lane_view,
                           command=self.change_lane_view, indicatoron=False, anchor='w',
                           bg='#42454d', fg='white', selectcolor='#2563eb',
                           activebackground='#3b63b4', activeforeground='white',
                           relief='flat', padx=6, pady=4).pack(fill='x', pady=2)


        controls = tk.Frame(self, bg='#303238')
        controls.pack(side='bottom', fill='x')
        self.play_button = tk.Button(controls, text='Phát', command=self.toggle_play)
        self.play_button.pack(side='left', padx=3)
        self.time_label = tk.Label(controls, text='00:00 / --:--', bg='#303238', fg='white')
        self.time_label.pack(side='right', padx=4)
        self.position = tk.Scale(controls, from_=0, to=1, orient='horizontal', showvalue=False,
                                 highlightthickness=0, bg='#303238', state='disabled')
        self.position.pack(side='left', expand=True, fill='x')
        self.position.bind('<ButtonPress-1>', self.begin_seek)
        self.position.bind('<ButtonRelease-1>', self.end_seek)
        self.position.bind('<KeyRelease>', lambda _: self.end_seek())
        self.resume_seek = False

        self.status = tk.Label(self, bg='#24272d', fg='#A4DFB8', anchor='w', padx=5)
        self.status.pack(side='bottom', fill='x')
        body.pack(expand=True, fill='both')
        self.canvas = tk.Canvas(body, bg='#16181b', highlightthickness=0)
        self.canvas.pack(expand=True, fill='both')
        self.bitmap = self.canvas.create_image(0, 0)
        self.canvas.bind('<Configure>', lambda _: self.draw())

    def select_mode(self, mode):
        if mode != self.mode:
            self.invalidate()
            self.mode = mode
        self.place_forget()
        if mode not in self.enabled or self.capture is None:
            self.set_playing(False)
            return
        self.check.configure(variable=self.enabled[mode])
        self.title.configure(text='Nhận diện YOLO' if mode == 'yolo' else 'Nhận diện làn')
        if mode == 'yolo':
            self.lane_views.pack_forget()
            self.filter.pack(fill='x', pady=2)
        else:
            self.filter.pack_forget()
            if self.app._bev_filtered:
                self.lane_view.set(CAMERA_MODES.get(self.app._cv_mode, self.lane_view.get()))
            self.lane_views.pack(fill='x', pady=2)
        self.place(in_=self.app.man_hinh, x=0, y=0, relwidth=1, relheight=1)
        self.lift()
        self.process()

    def open(self):
        path = filedialog.askopenfilename(parent=self.app._root,
                                          filetypes=[('Video MP4', '*.mp4'), ('Video', '*.avi *.mov *.mkv')])
        if not path:
            return
        capture = cv2.VideoCapture(path)
        ok, frame = capture.read() if capture.isOpened() else (False, None)
        if not ok:
            capture.release()
            messagebox.showerror('Video test', 'Không đọc được khung hình từ video.', parent=self.app._root)
            return
        self.close_clip(restore=False)
        self.video_path = path
        self.capture = capture
        fps = capture.get(cv2.CAP_PROP_FPS)
        total = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        self.fps = fps if math.isfinite(fps) and fps > 0 else 25
        self.total = int(total) if math.isfinite(total) and total > 0 else 0
        self.frame, self.frame_number = frame, 0
        self.position.configure(to=max(1, self.total - 1),
                                state='normal' if self.total > 1 else 'disabled')
        for enabled in self.enabled.values():
            enabled.set(False)
        self.select_mode('loc' if self.app.trang == 'bev' else self.app.trang)
        self.update_time()

    def invalidate(self):
        self.version += 1
        self.pending = False
        self.result = None
        self.canny_frame = None

    def toggle_detection(self):
        self.invalidate()
        self.process()
        if self.enabled[self.mode].get():
            self.set_playing(True)

    def toggle_play(self):
        self.set_playing(not self.playing)

    def set_playing(self, value):
        self.playing = value
        self.play_button.configure(text='Tạm dừng' if value else 'Phát')
        self.schedule()

    def schedule(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        if self.pending:
            self.job = self.after(20, self.tick)
        elif self.playing:
            self.job = self.after(max(1, round(1000 / self.fps)), self.tick)

    def tick(self):
        self.job = None
        if self.pending:
            result, error = self.worker.snapshot()
            if result is not None and result[0] == self.version:
                self.result = result[2]
                self.pending = False
                self.status.configure(text=f'YOLO · {result[4]} · {result[3]:.0f} ms')
                self.draw()
            elif error:
                self.pending = False
                self.set_playing(False)
                self.status.configure(text=error[:120])
        elif self.playing:
            self.advance()
        self.schedule()

    def step(self):
        self.set_playing(False)
        self.advance()

    def advance(self):
        if self.capture is None:
            return
        ok, frame = self.capture.read()
        if not ok:
            self.set_playing(False)
            return
        self.frame, self.frame_number = frame, self.frame_number + 1
        self.update_time()
        self.invalidate()
        self.process()

    def begin_seek(self, _):
        self.resume_seek = self.playing
        self.set_playing(False)

    def end_seek(self, _=None):
        if self.capture is None or self.total <= 1:
            return
        number = int(self.position.get())
        self.capture.set(cv2.CAP_PROP_POS_FRAMES, number)
        ok, frame = self.capture.read()
        if ok:
            self.frame, self.frame_number = frame, number
            self.invalidate()
            self.update_time()
            self.process()
        self.set_playing(self.resume_seek)

    def update_time(self):
        def stamp(seconds):
            return f'{int(seconds)//60:02d}:{int(seconds)%60:02d}'
        if self.total > 1:
            self.position.set(self.frame_number)
        duration = stamp(self.total / self.fps) if self.total else '--:--'
        self.time_label.configure(text=f'{stamp(self.frame_number / self.fps)} / {duration}')

    def process(self):
        if self.frame is None:
            return
        self.status.configure(text='Video gốc')
        if self.enabled[self.mode].get():
            if self.mode == 'loc':
                self.process_lane()
            else:
                if self.worker is None:
                    from fcw.yolo.yolo_worker import YoloWorker
                    self.worker = YoloWorker(Path(__file__).resolve().parents[2] / 'data_chay' / 'mo_hinh' / 'autonomous_vehicle.pt')
                self.worker.submit(cv2.cvtColor(self.frame, cv2.COLOR_BGR2RGB), source=self.version)
                self.pending = True
                self.status.configure(text='Đang nhận diện YOLO…')
        self.draw()
        self.schedule()

    def change_lane_view(self):
        mode = self.lane_view.get()
        self.app._cv_mode = {'lane': 'nhan_dien', 'canny': 'canny', 'white': 'mask'}[mode]
        self.app._bev_filtered = True
        self.app._metric_enabled = False
        self.app._cv_key = None
        self.invalidate()
        self.process()

    def process_lane(self):
        mode = self.lane_view.get()

        # ADAS_COMPARE_DISPLAY_V4
        self.canny_frame = None
        frame = self.frame

        if mode == "lane":
            self.result, state = _scanline_video_v6(self, frame)

        else:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            blur = cv2.GaussianBlur(gray, (5, 5), 0)
            edges = cv2.Canny(blur, 50, 150)
            canny = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)

            h, w = frame.shape[:2]

            if mode == "canny":
                left, state = _scanline_video_v6(self, frame)
                right = canny

            elif mode == "white":
                left = canny
                right, state = _scanline_white_v6(frame)

            else:
                left = frame.copy()
                right = canny
                state = "Video"

            left = left.copy()
            right = right.copy()

            divider = np.full(
                (h, 4, 3), 80, dtype=np.uint8
            )

            self.result = np.hstack(
                (left, divider, right)
            )

        label = LANE_MODES[mode]
        self.status.configure(text=f'{label} · {state}' if state else label)

    def draw(self):
        if self.frame is None:
            return
        frame = self.result if self.mode == 'loc' and self.result is not None else self.frame
        width, height = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        image = ImageOps.contain(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), (width, height))
        if self.mode == 'loc' and self.canny_frame is not None and self.enabled['loc'].get():
            gutter, header = 8, 22
            panel_width = max(1, (width - gutter) // 2)
            panel_height = max(1, height - header)
            canvas = Image.new('RGB', (panel_width * 2 + gutter, panel_height + header), '#16181b')
            draw = ImageDraw.Draw(canvas)
            for index, (panel, title) in enumerate(((image, 'Lane detection'), (self.canny_frame, 'Canny Frame'))):
                x = index * (panel_width + gutter)
                draw.rectangle((x, 0, x + panel_width - 1, header - 1), fill='#303238')
                draw.text((x + 8, 4), title, fill='#f3f4f6')
                fitted = ImageOps.contain(panel.convert('RGB'), (panel_width, panel_height))
                canvas.paste(fitted, (x + (panel_width - fitted.width) // 2,
                                      header + (panel_height - fitted.height) // 2))
            image = canvas
        if self.mode == 'yolo' and self.result:
            draw = ImageDraw.Draw(image)
            try:
                font = ImageFont.truetype('arial.ttf', 13)
            except OSError:
                font = ImageFont.load_default()
            group = {'Ô tô': 'car', 'Người': 'person', 'Biển báo': 'sign'}.get(self.group.get())
            sx, sy = image.width / frame.shape[1], image.height / frame.shape[0]
            for detection in self.result:
                from fcw.yolo.yolo_panel import label_info
                kind, label, color = label_info(detection['label'])
                if group is not None and kind != group:
                    continue
                x1, y1, x2, y2 = detection['xyxy']
                box = (x1*sx, y1*sy, x2*sx, y2*sy)
                draw.rectangle(box, outline=color, width=2)
                draw.text((box[0]+2, box[1]+2), f"{label} · {detection['conf']:.0%}",
                          font=font, fill=color, stroke_width=1, stroke_fill='#14161b')
        self.photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.coords(self.bitmap, width // 2, height // 2)
        self.canvas.itemconfigure(self.bitmap, image=self.photo)

    def close_clip(self, restore=True):
        self.invalidate()
        self.set_playing(False)
        if self.capture is not None:
            self.capture.release()
            self.capture = None
        self.frame = None
        self.place_forget()
        if restore:
            self.app.chon_trang(self.app.trang)

    def close(self):
        self.close_clip(restore=False)
        if self.worker is not None:
            self.worker.stop()

