"""Bản thử nghiệm quan sát. Không phát lệnh lái, không dự đoán biên bị mất."""
import cv2
import numpy as np


def _vung_tong(h,w,roi):
    mask=np.zeros((h,w),np.uint8)
    pts=np.asarray(roi.get('tong',[[0,.35],[1,.35],[1,1],[0,1]]),dtype=np.float32)
    if pts.shape!=(4,2) or not np.isfinite(pts).all() or np.any(pts<0) or np.any(pts>1):
        raise ValueError('ROI tong khong hop le')
    cv2.fillConvexPoly(mask,np.rint(pts*[w-1,h-1]).astype(np.int32),255)
    return mask


def _chuan(roi,y,h,w):
    # ROI lan chi la tham chieu be rong, khong dung de cat anh.
    p=np.asarray(roi.get('lan',[[.27,.50],[.60,.50],[.84,.99],[.02,.99]]),dtype=float)
    if p.shape!=(4,2) or not np.isfinite(p).all() or np.any(p<0) or np.any(p>1):
        raise ValueError('ROI lan khong hop le')
    p=p*[w-1,h-1]
    l=np.interp(y,[p[0,1],p[3,1]],[p[0,0],p[3,0]])
    r=np.interp(y,[p[1,1],p[2,1]],[p[1,0],p[2,0]])
    if r-l<.08*w: raise ValueError('ROI lan qua hep')
    return float((l+r)/2),float(r-l)


def _loc_vach(frame, gray, region, canny, nguong):
    """HLS is the pixel support; use contour geometry and local dark context
    at component level instead of requiring local contrast at every pixel.
    No extrapolation or bridging across separate dashes."""
    h,w=gray.shape
    hls=cv2.cvtColor(frame,cv2.COLOR_BGR2HLS)
    light=hls[:,:,1]
    chroma=frame.max(axis=2).astype(np.int16)-frame.min(axis=2).astype(np.int16)
    bright=((light>=nguong)&(chroma<=65)&(region>0)).astype(np.uint8)*255
    # A stripe can touch a bright floor component near the vanishing point.
    # Split broad regions using thin-feature top-hat support, not global threshold relaxation.
    size=max(9,round(.065*w)|1)
    ridge=cv2.morphologyEx(gray,cv2.MORPH_TOPHAT,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size)))
    n0,lab0,stats0,_=cv2.connectedComponentsWithStats(bright,8)
    dt0=cv2.distanceTransform(bright,cv2.DIST_L2,5)
    broad=np.zeros(n0,np.uint8)
    for j in range(1,n0):
        x,y,bw,bh,area=stats0[j];sl=np.s_[y:y+bh,x:x+bw];obj=lab0[sl]==j
        if area>.12*h*w or float(dt0[sl][obj].max())>max(4,.042*w):broad[j]=255
    wide=broad[lab0]>0
    ridge_support=cv2.dilate((ridge>=18).astype(np.uint8),np.ones((3,3),np.uint8))>0
    bright[wide & ~ridge_support]=0
    # Keep full white interiors. A contour must be thin and have an edge
    # near a darker surface. Reject broad bright background components.
    close=cv2.morphologyEx(bright,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    close=cv2.bitwise_and(close,region)
    n, labels, stats, _=cv2.connectedComponentsWithStats(close,8)
    dist=cv2.distanceTransform(close,cv2.DIST_L2,5)
    near=cv2.dilate(canny,np.ones((3,3),np.uint8))>0
    dark_near=cv2.dilate(((gray<max(40,min(140,nguong-18)))&(region>0)).astype(np.uint8),np.ones((9,9),np.uint8))>0
    keep=np.zeros(n,np.uint8)
    for j in range(1,n):
        x,y,bw,bh,area=stats[j];
        if area<4 or area>.12*h*w:continue
        sl=np.s_[y:y+bh,x:x+bw]; obj=labels[sl]==j
        # Large floor regions have a thick interior, unlike paint stripes.
        if float(dist[sl][obj].max())>max(4,.042*w):continue
        support=obj & near[sl] & dark_near[sl]
        if np.count_nonzero(support)<max(2,.045*area):continue
        keep[j]=255
    # Return observed bright pixels only, not synthetic morphology bridges.
    return cv2.bitwise_and(keep[labels],bright)


def phan_tich(frame,roi=None,nguong=140):
    """BGR uint8 -> overlay, Canny, mask, thong tin. Chi ghep cap quan sat duoc."""
    roi=roi or {}; h,w=frame.shape[:2]
    if h<60 or w<80: raise ValueError('Anh qua nho')
    gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
    blur=cv2.GaussianBlur(gray,(5,5),0)
    region=_vung_tong(h,w,roi)
    canny=cv2.bitwise_and(cv2.Canny(blur,40,115),region)
    white=_loc_vach(frame,gray,region,canny,nguong)
    # Canny chi la bang chung bo sung, khong buoc vet phai la duong thang.
    edge_near=cv2.dilate(canny,np.ones((3,3),np.uint8))
    out=frame.copy(); pairs=[]; prev=None; gap=0
    for y in np.linspace(.94*h,.49*h,13).astype(int):
        center,expected=_chuan(roi,y,h,w)
        b=max(2,round(h*.012)); low=max(0,y-b); hi=min(h,y+b+1)
        counts=np.count_nonzero(white[low:hi],axis=0)
        active=(counts>=max(2,(hi-low)//3)).astype(np.int8)
        changes=np.diff(np.r_[0,active,0]); starts=np.flatnonzero(changes==1); ends=np.flatnonzero(changes==-1)
        cand=[]
        for a,z in zip(starts,ends):
            if not 2<=z-a<=max(4,int(.12*w)): continue
            if not edge_near[low:hi,max(0,a-3):min(w,z+3)].any(): continue
            xx=(a+z-1)/2
            yy,xs=np.nonzero(white[low:hi,a:z]);
            if not len(xs): continue
            # Diem hien thi phai nam tren mot pixel trang co that trong band.
            k=int(np.argmin((xs+a-xx)**2+(yy+low-y)**2))
            cand.append((float(xs[k]+a),int(yy[k]+low)))
        best=None
        for i,l in enumerate(cand):
            for r in cand[i+1:]:
                width=r[0]-l[0]; c=(l[0]+r[0])/2
                if not .55*expected<=width<=1.35*expected: continue
                a=int(l[0]+width*.17); z=int(r[0]-width*.17)
                if z<=a or np.median(gray[low:hi,a:z])>min(140,nguong-12): continue
                if prev is None:
                    if y<.72*h or abs(c-center)>.18*w: continue
                    continuity=abs(c-center)/w
                else:
                    delta=abs(y-prev[0]); limit=.045*w+1.25*delta
                    if abs(c-prev[1])>limit: continue
                    if abs(width-prev[2])>.12*w+1.8*delta: continue
                    continuity=abs(c-prev[1])/w
                cost=abs(width-expected)/max(expected,1)+2.0*continuity
                if best is None or cost<best[0]: best=(cost,l,r,c,width)
        if best is None:
            if prev is not None:
                gap+=1
                if gap>=3: break
            continue
        _,l,r,c,width=best; gap=0; prev=(y,c,width)
        pairs.append((int(y),l,r,float(c)))
    # Khong ve bien noi qua khoang trong. Diem tam chi giua cap quan sat.
    for y,l,r,c in pairs:
        cv2.circle(out,tuple(map(int,l)),3,(55,230,55),-1,cv2.LINE_AA)
        cv2.circle(out,tuple(map(int,r)),3,(255,140,40),-1,cv2.LINE_AA)
        cv2.circle(out,(round(c),y),2,(0,230,255),-1,cv2.LINE_AA)
    near=pairs[0] if pairs else None
    ok=bool(len(pairs)>=3 and near[0]>=.77*h and near[0]-pairs[-1][0]>=.12*h)
    cx=w//2
    cv2.line(out,(cx-13,h-5),(cx+13,h-5),(255,0,255),2)
    # Chi sai lech anh o hang quan sat gan nhat, khong phai goc lai hay cm.
    info={'hop_le_thu_nghiem':ok,'so_cap':len(pairs),'lech_pixel':round(cx-near[3],1) if ok else None,'hang_gan':near[0] if ok else None}
    return out,canny,white,info


def detect_road_turn(frame):
    """Phat hien lan duong bang Canny + HoughLinesP + tinh goc cua Turn (giong video demo)."""
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    canny = cv2.Canny(blur, 50, 150)

    roi_pts = np.array([[(int(0.05 * w), h), (int(0.38 * w), int(0.55 * h)),
                         (int(0.62 * w), int(0.55 * h)), (int(0.95 * w), h)]], dtype=np.int32)
    mask = np.zeros_like(canny)
    cv2.fillPoly(mask, roi_pts, 255)
    masked = cv2.bitwise_and(canny, mask)

    lines = cv2.HoughLinesP(masked, 1, np.pi / 180, max(20, int(h * 0.05)),
                            minLineLength=max(15, int(h * 0.04)), maxLineGap=max(10, int(h * 0.04)))
    left_pts, right_pts = [], []
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            if y2 == y1:
                continue
            slope = (x2 - x1) / (y2 - y1)
            if not (0.15 <= abs(slope) <= 2.5):
                continue
            if slope < 0 and max(x1, x2) < w * 0.65:
                left_pts.extend([(x1, y1), (x2, y2)])
            elif slope > 0 and min(x1, x2) > w * 0.35:
                right_pts.extend([(x1, y1), (x2, y2)])

    out = frame.copy()
    y_bot, y_top = int(0.95 * h), int(0.58 * h)

    def fit_line(pts):
        if len(pts) < 2:
            return None
        arr = np.asarray(pts, dtype=np.float32)
        ys, xs = arr[:, 1], arr[:, 0]
        if np.ptp(ys) < 10:
            return None
        poly = np.polyfit(ys, xs, 1)
        return (int(np.polyval(poly, y_bot)), y_bot), (int(np.polyval(poly, y_top)), y_top)

    left_line = fit_line(left_pts)
    right_line = fit_line(right_pts)
    turn_deg = 0.0
    detected = bool(left_line and right_line)

    if left_line:
        cv2.line(out, left_line[0], left_line[1], (0, 255, 0), 3, cv2.LINE_AA)
    if right_line:
        cv2.line(out, right_line[0], right_line[1], (255, 100, 0), 3, cv2.LINE_AA)

    if detected:
        cx_bot = (left_line[0][0] + right_line[0][0]) / 2.0
        cx_top = (left_line[1][0] + right_line[1][0]) / 2.0
        dx = cx_top - cx_bot
        dy = float(y_bot - y_top)
        turn_deg = float(np.degrees(np.arctan2(dx, dy)))
        for k in range(0, 10, 2):
            p1 = (int(cx_bot + (cx_top - cx_bot) * k / 10), int(y_bot - dy * k / 10))
            p2 = (int(cx_bot + (cx_top - cx_bot) * (k + 1) / 10), int(y_bot - dy * (k + 1) / 10))
            cv2.line(out, p1, p2, (0, 255, 255), 2, cv2.LINE_AA)
        cv2.line(out, (w // 2 - 20, h - 10), (w // 2 + 20, h - 10), (255, 0, 255), 3)
        cv2.putText(out, f"Detected Road, Turn {turn_deg:.2f}", (16, 36),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2, cv2.LINE_AA)
    else:
        cv2.putText(out, "Searching Road...", (16, 36),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2, cv2.LINE_AA)

    return out, cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR), turn_deg, detected
