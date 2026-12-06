"""ROI dong quan sat: chi dung bang chung frame hien tai, khong dieu khien xe.
Giu nguyen ROI tong, ROI lan chuan va BEV. Noi suy hien thi co gioi han,
khong ngoai suy qua diem dau/cuoi, khong luu de ROI da hieu chinh.
"""
import cv2
import numpy as np
from .nhan_dien_lan_opencv import _chuan, _vung_tong
from .huong_duong_xa import theo_bien, huong_xa


def _ung_vien(mask, edge, y, w):
    row=mask[y]>0
    changes=np.diff(np.r_[False,row,False].astype(np.int8))
    starts=np.flatnonzero(changes==1); ends=np.flatnonzero(changes==-1)
    groups=[]
    for a,b in zip(starts,ends):
        a,b=int(a),int(b)
        if groups and a-groups[-1][1]<=max(1,round(w*.009)):
            groups[-1]=(groups[-1][0],b)
        else: groups.append((a,b))
    out=[]
    for a,b in groups:
        if not 2<=b-a<=max(4,int(.22*w)):continue
        if not edge[max(0,y-2):min(mask.shape[0],y+3),max(0,a-3):min(w,b+3)].any():continue
        xs=np.flatnonzero(row[a:b])+a
        if len(xs)<2:continue
        out.append(int(xs[np.argmin(np.abs(xs-(a+b-1)/2))]))
    return out


def tim_roi_dong(frame,roi,canny,mask,nguong=140):
    """Return BGR overlay, diagnostic info. Mask/Canny from existing pipeline.
    DP paths over observed pairs, no temporal hold and no motor output.
    """
    h,w=frame.shape[:2]; out=frame.copy()
    if mask.shape!=(h,w) or canny.shape!=(h,w):raise ValueError('Kich thuoc mask khong khop')
    region=_vung_tong(h,w,roi)
    mask=cv2.bitwise_and(mask,region)
    edge=cv2.dilate(canny,np.ones((3,3),np.uint8))
    gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
    # Integral image makes checking the dark region between marks inexpensive.
    dark=cv2.integral((gray<min(145,max(75,nguong-10))).astype(np.uint8))
    step=max(2,round(h*.013)); max_gap=max(step,round(h*.13))
    levels=[]; winners=[]; candidates=[]
    for y in range(int(.96*h),max(0,int(.37*h))-1,-step):
        c0,ref=_chuan(roi,y,h,w)
        # Width reference is not a clipping polygon; curved cross sections may be wider.
        xs=_ung_vien(mask,edge,y,w)
        candidates.append((y,xs))
        pairs=[]
        for i,l in enumerate(xs):
            for r in xs[i+1:]:
                width=r-l; c=(r+l)*.5
                if not max(.09*w,.42*ref)<=width<=min(.94*w,1.95*ref):continue
                a=int(l+.16*width); b=int(r-.16*width)+1
                lo=max(0,y-1); hi=min(h,y+2)
                n=(hi-lo)*(b-a)
                if n<=0:continue
                frac=float(dark[hi,b]-dark[lo,b]-dark[hi,a]+dark[lo,a])/n
                if frac<.60:continue
                local=abs(np.log(width/ref))+.35*(1-frac)
                pairs.append((local,l,r,c,width))
        pairs.sort(key=lambda a:a[0]); pairs=pairs[:12]
        nodes=[]
        for local,l,r,c,width in pairs:
            best=None
            # Near anchor from calibration; cannot start from a distant adjacent lane.
            if y>=.78*h and abs(c-c0)<=.20*w:
                best=(1.5-local-2.4*abs(c-c0)/w,[(y,l,r)],0.)
            for yp,prevs in reversed(levels):
                dy=yp-y
                if dy>max_gap:break
                for score,path,slope in prevs:
                    _,pl,pr=path[-1]; pc=(pl+pr)*.5; pw=pr-pl
                    dc=c-pc; dw=width-pw
                    if abs(dc)>.035*w+2.5*dy or abs(dw)>.045*w+1.8*dy:continue
                    if max(abs(l-pl),abs(r-pr))>.045*w+3.2*dy:continue
                    if not .52<=width/pw<=1.85:continue
                    ns=dc/dy
                    if len(path)>1 and abs(ns-slope)>2.0+.03*dy:continue
                    # Penalize discontinuity, long missing sections and deviation from reference width.
                    val=score+1.45-local-.17*(dy/step-1)-.10*abs(ns-slope)-.40*abs(dw)/max(pw,1)
                    if best is None or val>best[0]:best=(val,path+[(y,l,r)],ns)
            if best is not None:nodes.append(best); winners.append(best)
        levels.append((y,nodes))
    # Do not draw a corridor based on an isolated near fragment or one missing border.
    eligible=[n for n in winners if len(n[1])>=6 and n[1][0][0]-n[1][-1][0]>=.15*h and len(n[1])*step>=.55*(n[1][0][0]-n[1][-1][0]+step)]
    best=max(eligible,key=lambda n:n[0],default=None)
    fallback=max(winners,key=lambda n:n[0],default=None)
    path=best[1] if best else (fallback[1] if fallback else [])
    span=(path[0][0]-path[-1][0]) if path else 0
    count=len(path); gaps=sum(max(0,(a[0]-b[0])-step) for a,b in zip(path,path[1:]))
    # Require at least 55% sampled rows in the visible span.
    ok=bool(best and count*step>=.55*(span+step))
    # Show interpolated areas with low opacity and dashed lines, only between observations.
    # If the calibrated ROI excludes part of the polygon, clip it to ROI total.
    if ok:
        fill=np.zeros((h,w),np.uint8)
        for a,b in zip(path,path[1:]):
            ya,la,ra=a;yb,lb,rb=b
            cv2.fillConvexPoly(fill,np.array([[la,ya],[ra,ya],[rb,yb],[lb,yb]],np.int32),255)
        fill=cv2.bitwise_and(fill,region)
        colored=out.copy(); colored[fill>0]=(60,160,45)
        out=cv2.addWeighted(out,.78,colored,.22,0)
        for a,b in zip(path,path[1:]):
            ya,la,ra=a; yb,lb,rb=b
            for x1,x2,col in [(la,lb,(80,235,80)),(ra,rb,(255,145,35)),((la+ra)//2,(lb+rb)//2,(0,235,255))]:
                if ya-yb<=step*1.2:cv2.line(out,(x1,ya),(x2,yb),col,1,cv2.LINE_AA)
                else:
                    # Dashed display interpolation, never additional observed pairs.
                    for k in np.arange(0.,1.,.35):
                        t=min(1.,k+.17)
                        cv2.line(out,(round(x1+(x2-x1)*k),round(ya+(yb-ya)*k)),(round(x1+(x2-x1)*t),round(ya+(yb-ya)*t)),col,1,cv2.LINE_AA)
    for y,l,r in (path if ok else []):
        cv2.circle(out,(l,y),2,(80,235,80),-1,cv2.LINE_AA)
        cv2.circle(out,(r,y),2,(255,145,35),-1,cv2.LINE_AA)
        cv2.circle(out,((l+r)//2,y),1,(0,235,255),-1,cv2.LINE_AA)
    cv2.line(out,(w//2-12,h-5),(w//2+12,h-5),(255,0,255),2)
    left=[(y,l) for y,l,r in path] if ok else theo_bien(candidates,roi,gray,-1,step)
    right=[(y,r) for y,l,r in path] if ok else theo_bien(candidates,roi,gray,1,step)
    if not ok:
        # Refuse duplicate/crossing independent hypotheses, never fabricate a second edge.
        ld=dict(left);rd=dict(right);common=set(ld)&set(rd)
        if common and any(rd[y]-ld[y]<.07*w for y in common):left=[];right=[]
        for pts,col in [(left,(80,235,80)),(right,(255,145,35))]:
            for y,x in pts:cv2.circle(out,(x,y),2,col,-1,cv2.LINE_AA)
            for (y,x),(yy,xx) in zip(pts,pts[1:]):
                if y-yy<=step*1.2:cv2.line(out,(x,y),(xx,yy),col,1,cv2.LINE_AA)
    state='FULL' if ok else 'UNPAIRED' if left and right else 'LEFT_ONLY' if left else 'RIGHT_ONLY' if right else 'LOST'
    # Two unpaired hypotheses are not a confirmed lane; do not classify direction.
    preview=huong_xa(roi,frame.shape,[p for p in (left,right) if p]) if state not in ('UNPAIRED','LOST') else huong_xa(roi,frame.shape,[])
    if preview['diem_huong'] and preview['huong_xa']!='UNKNOWN':
        a,b=preview['diem_huong']
        # Mark near/far support windows, not a fictitious path or a motor command.
        for label,pt in [('N',a),('F',b)]:
            cv2.circle(out,pt,4,(0,200,255),1,cv2.LINE_AA)
            cv2.putText(out,label,(max(0,min(w-12,pt[0]+5)),max(10,pt[1]-4)),cv2.FONT_HERSHEY_SIMPLEX,.35,(0,200,255),1,cv2.LINE_AA)
        direction=preview['huong_xa']; cx=w-27; cy=23
        end={'LEFT':(cx-14,cy),'RIGHT':(cx+14,cy),'STRAIGHT':(cx,cy-14)}[direction]
        start={'LEFT':(cx+10,cy),'RIGHT':(cx-10,cy),'STRAIGHT':(cx,cy+10)}[direction]
        cv2.arrowedLine(out,start,end,(0,200,255),2,cv2.LINE_AA,tipLength=.35)
    return out,{**preview,'trang_thai_lan':state,'bien_trai':left,'bien_phai':right,'hop_le_thu_nghiem':ok,'so_cap':count,'span_px':span,'noi_suy_px':gaps,'lech_pixel':round(w/2-(path[0][1]+path[0][2])/2,1) if ok else None,'diem':path,'hang_gan':path[0][0] if ok else None}
