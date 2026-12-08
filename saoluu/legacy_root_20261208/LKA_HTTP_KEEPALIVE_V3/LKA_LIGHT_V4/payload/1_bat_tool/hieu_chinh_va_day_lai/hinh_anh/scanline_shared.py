"""Exact Video Test scanline pipeline, with structured live observation (no control)."""
import math
import cv2
import numpy as np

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

    # Same scoring and candidate order, evaluated in batches instead of
    # thousands of small Python/NumPy calls per frame.
    if lc and rc:
        lm = np.asarray([m for m, _ in lc])
        rm = np.asarray([m for m, _ in rc])
        ls = np.asarray([v for _, v in lc])
        rs = np.asarray([v for _, v in rc])
        ii, jj = np.meshgrid(np.arange(len(lc)), np.arange(len(rc)), indexing="ij")
        ii, jj = ii.ravel(), jj.ravel()
        widths = rm[jj] - lm[ii]
        ok = (np.all(widths > .015, axis=1)
              & (widths[:, 0] > .12) & (widths[:, 0] < .93)
              & (widths[:, -1] < widths[:, 0]*1.15))
        if previous is None:
            ok &= (lm[ii, 0]-.025 <= .5) & (.5 <= rm[jj, 0]+.025)
        ii, jj, widths = ii[ok], jj[ok], widths[ok]
        if len(ii):
            score = ls[ii]+rs[jj]
            score -= 12*np.maximum(np.diff(widths,axis=1),0).sum(axis=1)
            if previous is None:
                score -= 2*widths[:,0]
            else:
                old_left,old_right = previous
                score -= 25*np.mean(np.abs(lm[ii]-old_left)+np.abs(rm[jj]-old_right),axis=1)
            middle = np.concatenate((lm,rm),axis=0)
            ms = np.concatenate((ls,rs))
            margin = .10*widths[:,:12]
            inside = ((middle[None,:,:12] > lm[ii,None,:12]+margin[:,None,:])
                      & (middle[None,:,:12] < rm[jj,None,:12]-margin[:,None,:]))
            eligible = ((ms[None,:] >= .65*np.minimum(ls[ii],rs[jj])[:,None])
                        & (inside.mean(axis=2) >= .75))
            score -= np.maximum(0.,np.max(np.where(eligible,.9*ms[None,:],0.),axis=1))
            # Keep original left-major enumeration and stable sort below.
            pairs = [(float(v),lc[i][0],rc[j][0]) for v,i,j in zip(score,ii,jj)]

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

    observation = {"state": "LOST", "tracking_confirmed": False, "offset": None, "turn": None, "ldw": "LOST", "predicted": bool(predicted)}
    status = "Lane lost"

    if valid or predicted:
        center = (left+right)/2
        observation["state"] = "PREDICTED" if predicted else "NEAR_UNCERTAIN"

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
            observation.update(state="FULL", tracking_confirmed=True, offset=float(offset), turn=float(turn), ldw=side if warning else "OK", left=[float(x) for x in left], right=[float(x) for x in right], center=[float(x) for x in center], rows=[float(y/h) for y in rows])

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

    state["observation"] = observation
    return out,status
