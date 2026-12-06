"""Huong cua quan sat: khong PWM, khong du doan ngoai pham vi quan sat.
BEV tham chieu (khong phai he met); phan biet huong tuyen va do cong.
"""
import cv2
import numpy as np
from .nhan_dien_lan_opencv import _chuan


def theo_bien(candidates,roi,gray,side,step):
    """Tim chuoi diem doc lap, neo gan theo ROI chuan; khong doi vai tro giua frame.
    Chi la ung vien bien, khong xac nhan ego lane hay du dieu kien dieu khien."""
    h,w=gray.shape
    levels=[]; winners=[]; gap=max(step,round(.13*h))
    for y,xs in candidates:
        c,ref=_chuan(roi,y,h,w); anchor=c+side*ref/2
        nodes=[]
        for x in xs:
            # Mat duong toi nam ve phia trong bien; khong can co bien doi dien.
            a,b=sorted((x-side*max(5,round(.20*ref)),x-side*max(3,round(.05*ref))))
            a=max(0,a); b=min(w,b+1)
            if b<=a or np.median(gray[max(0,y-1):y+2,a:b])>145:continue
            best=None
            if y>=.78*h and abs(x-anchor)<=min(.13*w,.28*ref):
                best=(1.-2*abs(x-anchor)/w,[(y,x)],0.)
            for yp,prev in reversed(levels):
                dy=yp-y
                if dy>gap:break
                for score,path,slope in prev:
                    dx=x-path[-1][1]; ns=dx/dy
                    if abs(dx)>.022*w+2.8*dy:continue
                    if len(path)>1 and abs(ns-slope)>1.6+.035*dy:continue
                    val=score+1.-.24*(dy/step-1)-.18*abs(ns-slope)
                    if best is None or val>best[0]:best=(val,path+[(y,x)],ns)
            if best is not None:nodes.append(best);winners.append(best)
        # Bound per-row search cost on noisy images.
        levels.append((y,sorted(nodes,key=lambda n:n[0],reverse=True)[:8]))
    good=[n for n in winners if len(n[1])>=5 and n[1][0][0]-n[1][-1][0]>=.15*h and len(n[1])*step>=.42*(n[1][0][0]-n[1][-1][0]+step)]
    return max(good,key=lambda n:n[0])[1] if good else []


def huong_xa(roi,shape,paths):
    """Fit near/far tangents separately to observed points only.
    Return ordinal curve direction; not steering angle, not calibrated curvature.
    Use independent boundaries so perspective midpoint bias cannot flip sign."""
    h,w=shape[:2]; p=np.asarray(roi.get('lan',[]),np.float32)
    unknown={'huong_xa':'UNKNOWN','do_doi_huong':None,'muc_bang_chung':'NONE','diem_huong':None}
    if p.shape!=(4,2) or not np.isfinite(p).all():return unknown
    src=p*np.array([w-1,h-1],np.float32)
    dst=np.array([[.1*(w-1),0],[.9*(w-1),0],[.9*(w-1),h-1],[.1*(w-1),h-1]],np.float32)
    H=cv2.getPerspectiveTransform(src,dst)
    if not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-12:return unknown
    sign=np.sign((H@np.r_[src.mean(axis=0),1.])[2]); estimates=[]
    for path in paths:
        if len(path)<8:continue
        pts=np.array([(x,y) for y,x in path],np.float64)
        hp=np.c_[pts,np.ones(len(pts))]@H.T
        keep=(hp[:,2]*sign>.08)
        pts=pts[keep];hp=hp[keep]
        if len(pts)<8:continue
        q=hp[:,:2]/hp[:,2,None]; z=(h-1-q[:,1])/h; x=q[:,0]/w
        valid=np.isfinite(q).all(axis=1)&(z>=-.1)&(z<=1.30)&(abs(x)<2.5)
        z=z[valid];x=x[valid];pts=pts[valid]
        if len(z)<8 or np.ptp(z)<.30:continue
        idx=np.argsort(z);z=z[idx];x=x[idx];pts=pts[idx]
        # Fixed fractional splits of observed range, no extrapolation.
        span=z[-1]-z[0];lo=z<=z[0]+.38*span;hi=z>=z[-1]-.38*span
        def slope(sel):
            zz=z[sel];xx=x[sel]
            if len(zz)<3 or np.ptp(zz)<.07:return None
            fit=np.polyfit(zz,xx,1);err=np.median(abs(xx-np.polyval(fit,zz)))
            if err>.035:return None
            return float(np.arctan(fit[0]))
        a,b=slope(lo),slope(hi)
        if a is None or b is None:continue
        estimates.append((b-a,pts[lo].mean(axis=0),pts[hi].mean(axis=0)))
    if not estimates:return unknown
    vals=[i[0] for i in estimates];delta=float(np.mean(vals));threshold=.13
    # Do not hide disagreement behind an average.
    if len(vals)>1 and (max(vals)-min(vals)>.42 or (min(vals)<-threshold and max(vals)>threshold)):return unknown
    label='RIGHT' if delta>threshold else 'LEFT' if delta<-threshold else 'STRAIGHT'
    near=np.mean([i[1] for i in estimates],axis=0);far=np.mean([i[2] for i in estimates],axis=0)
    return {'huong_xa':label,'do_doi_huong':round(delta,3),'muc_bang_chung':'TWO' if len(vals)>1 else 'ONE','diem_huong':(tuple(map(int,near)),tuple(map(int,far)))}
