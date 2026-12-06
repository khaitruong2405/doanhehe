"""Perspective lane candidates for the prerecorded dashcam preview."""
import cv2
import numpy as np


def region_for(frame, top, bottom):
    h, w = frame.shape[:2]
    points = np.rint(np.array([(.04, bottom), (.27, top), (.73, top), (.96, bottom)])
                     * [w - 1, h - 1]).astype(np.int32)
    region = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(region, points, 255)
    return region


def prepare(frame, top, bottom=.74, *, roi=None, body=None, white_min=73):
    h, w = frame.shape[:2]
    img = frame if w <= 640 else cv2.resize(frame, (640, max(1, round(h * 640 / w))),
                                             interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    if roi is None:
        region = region_for(img, top, bottom)
    else:
        points = np.asarray(roi, dtype=float)
        if points.shape != (4, 2) or not np.isfinite(points).all() or np.any((points < 0) | (points > 1)):
            raise ValueError('ROI camera không hợp lệ')
        h_img, w_img = img.shape[:2]
        vertices = np.rint(points * [w_img - 1, h_img - 1]).astype(np.int32)
        if not cv2.isContourConvex(vertices) or cv2.contourArea(vertices) < 1:
            raise ValueError('ROI camera quá hẹp hoặc sai thứ tự điểm')
        region = np.zeros((h_img, w_img), dtype=np.uint8)
        cv2.fillConvexPoly(region, vertices, 255)
    if body is not None:
        mask = cv2.resize(body, img.shape[1::-1], interpolation=cv2.INTER_NEAREST)
        region = cv2.bitwise_and(region, mask)
    hls = cv2.cvtColor(img, cv2.COLOR_BGR2HLS)
    ridge = cv2.morphologyEx(blur, cv2.MORPH_TOPHAT, np.ones((1, 13), np.uint8))
    white = ((hls[..., 2] <= 100) & (gray >= white_min) & (ridge >= 6)).astype(np.uint8) * 255
    white = cv2.bitwise_and(white, region)
    edges = cv2.bitwise_and(cv2.Canny(blur, 32, 95), region)
    support = cv2.bitwise_and(edges, cv2.dilate(white, np.ones((5, 5), np.uint8)))
    return img, gray, blur, region, edges, white, support


def candidates(lines):
    sides = [[], []]
    for x1, y1, x2, y2 in lines:
        dy = y2 - y1
        if abs(dy) < .012:
            continue
        slope = (x2 - x1) / dy
        if not .18 <= abs(slope) <= 2.7:
            continue
        sides[int(slope > 0)].append((slope, x1 - slope * y1, min(y1, y2), max(y1, y2)))

    results = []
    for side in sides:
        fits = []
        if side:
            obj = np.asarray(side)
            for slope, intercept, _, _ in obj:
                err = np.abs((obj[:, 0] - slope) * obj[:, 2:4].T + obj[:, 1] - intercept)
                group = obj[err.max(axis=0) <= .023]
                start, end = group[:, 2].min(), group[:, 3].max()
                covered = np.zeros(100, dtype=bool)
                for lo, hi in group[:, 2:4]:
                    covered[int(lo*100):int(hi*100)+1] = True
                if end-start < .065 or covered.sum() < 5:
                    continue
                y = group[:, 2:4].ravel()
                x = (group[:, :1] * group[:, 2:4] + group[:, 1:2]).ravel()
                model = np.polyfit(y, x, 1)
                if any(np.max(abs(np.polyval(model-old[1], [start, end]))) < .012 for old in fits):
                    continue
                fits.append((covered.mean(), model, start, end))
        results.append(sorted(fits, key=lambda fit: fit[0], reverse=True)[:12])
    return results


def pick_pair(lefts, rights):
    best = None
    for left in lefts:
        for right in rights:
            top, bottom = max(left[2], right[2]), min(left[3], right[3])
            if bottom - top < .055:
                continue
            lf, ln = np.polyval(left[1], [top, bottom])
            rf, rn = np.polyval(right[1], [top, bottom])
            near_width, far_width = rn - ln, rf - lf
            if not (.105 <= near_width <= .80 and .025 <= far_width < near_width):
                continue
            center = (ln + rn) / 2
            if not (ln < .55 and rn > .45 and .27 <= center <= .73):
                continue
            score = left[0] + right[0] + .65 * (bottom - top) - .4 * abs(center - .5) - 1.1 * near_width
            if best is None or score > best[0]:
                best = score, left, right, top, bottom
    return None if best is None else best[1:]


def overlay(inputs, show_roi=False, *, observation=None):
    img, _, _, _, _, _, support = inputs
    h, w = img.shape[:2]
    out = img.copy()
    lines = cv2.HoughLinesP(support, 1, np.pi / 180, 9,
                           minLineLength=max(8, round(h * .025)), maxLineGap=max(4, round(h * .025)))
    if lines is None:
        return out, 'Chưa đủ bằng chứng làn'
    lefts, rights = candidates(np.asarray(lines).reshape(-1, 4) / [w, h, w, h])
    pair = pick_pair(lefts, rights)

    def point(model, y):
        return round(np.polyval(model, y) * w), round(y * h)

    if pair is not None:
        left, right, first, last = pair
        if observation is not None:
            left_x, right_x = np.polyval(left[1], last), np.polyval(right[1], last)
            observation['offset'] = float(((left_x + right_x) / 2 - .5) / (right_x - left_x))
        if show_roi:
            vertices = [point(left[1], first), point(right[1], first),
                        point(right[1], last), point(left[1], last)]
            cv2.polylines(out, [np.asarray(vertices, np.int32)], True, (0, 210, 255), 2, cv2.LINE_AA)
        else:
            for model, color in ((left[1], (80, 220, 80)), (right[1], (255, 150, 45)),
                                 ((left[1] + right[1]) / 2, (0, 220, 255))):
                cv2.line(out, point(model, first), point(model, last), color, 2, cv2.LINE_AA)
        return out, 'Có ứng viên hai biên làn'

    # Only display a single side when it is the sole supported side.
    if bool(lefts) != bool(rights):
        side = lefts or rights
        _, model, first, last = side[0]
        cv2.line(out, point(model, first), point(model, last), (0, 165, 255), 2, cv2.LINE_AA)
        return out, 'Chỉ thấy ứng viên biên ' + ('trái' if lefts else 'phải')
    return out, 'Chưa đủ bằng chứng để ghép hai biên'
