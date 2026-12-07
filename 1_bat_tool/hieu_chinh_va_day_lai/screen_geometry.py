"""Pure screen geometry shared by LDW and FCW; no control imports."""
import cv2
import numpy as np

def valid_quad(points):
    try:
        p = np.asarray(points, dtype=np.float32)
        if p.shape != (4, 2) or not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
            return False
        # Positive winding in image coordinates, starting at top left.
        e = np.roll(p, -1, axis=0) - p
        n = np.roll(e, -1, axis=0)
        cross = e[:, 0]*n[:, 1] - e[:, 1]*n[:, 0]
        return bool((cross > .001).all() and cv2.contourArea(p) >= .035
                    and p[0, 0] < p[1, 0] and p[3, 0] < p[2, 0]
                    and p[0, 1] < p[3, 1] and p[1, 1] < p[2, 1])
    except (ValueError, TypeError, cv2.error):
        return False


def warp_screen(rgb, points, aspect='16:9'):
    if not valid_quad(points):
        raise ValueError('Bốn góc chưa hợp lệ')
    h, w = rgb.shape[:2]
    ow, oh = (320, 180) if aspect == '16:9' else (320, 240)
    src = np.asarray(points, np.float32)*np.array([w-1,h-1],np.float32)
    dst = np.float32([[0,0],[ow-1,0],[ow-1,oh-1],[0,oh-1]])
    m = cv2.getPerspectiveTransform(src,dst)
    return cv2.warpPerspective(rgb,m,(ow,oh),flags=cv2.INTER_LINEAR)


def detect_screen(rgb):
    """Suggest one bright, large, convex screen outline; never auto-confirm."""
    h,w = rgb.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY),(5,5),0)
    masks = [cv2.Canny(gray,35,100)]
    for threshold in (35,55,80):
        masks.append(cv2.threshold(gray,threshold,255,cv2.THRESH_BINARY)[1])
    masks.append(cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1])
    kernel = np.ones((5,5),np.uint8)
    best = None
    for mask in masks:
        mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel,iterations=2)
        contours = cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[-2]
        for contour in sorted(contours,key=cv2.contourArea,reverse=True)[:15]:
            if cv2.contourArea(contour)<.10*w*h: continue
            hull=cv2.convexHull(contour)
            peri=cv2.arcLength(hull,True)
            for eps in (.015,.025,.04):
                q=cv2.approxPolyDP(hull,eps*peri,True).reshape(-1,2)
                if len(q)!=4: continue
                q=q[np.argsort(q[:,1])]
                top=q[:2][np.argsort(q[:2,0])]; bot=q[2:][np.argsort(q[2:,0])]
                q=np.array([top[0],top[1],bot[1],bot[0]],np.float32)
                if (q[:,0]<2).any() or (q[:,0]>w-3).any() or (q[:,1]<2).any() or (q[:,1]>h-3).any(): continue
                p=q/np.array([w-1,h-1],np.float32)
                if not valid_quad(p): continue
                area=cv2.contourArea(q)/(w*h)
                if not .12<=area<=.92: continue
                width=(np.linalg.norm(q[1]-q[0])+np.linalg.norm(q[2]-q[3]))/2
                height=(np.linalg.norm(q[3]-q[0])+np.linalg.norm(q[2]-q[1]))/2
                if not 1.05<=width/max(height,1)<=2.8: continue
                region=np.zeros_like(gray); cv2.fillConvexPoly(region,q.astype(np.int32),255)
                inside=cv2.erode(region,np.ones((9,9),np.uint8))
                outside=cv2.subtract(cv2.dilate(region,np.ones((13,13),np.uint8)),region)
                contrast=cv2.mean(gray,mask=inside)[0]-cv2.mean(gray,mask=outside)[0]
                if contrast<10: continue
                score=area*(1+min(contrast,130)/130)
                if best is None or score>best[0]: best=(score,p.tolist())
    return None if best is None else best[1]


