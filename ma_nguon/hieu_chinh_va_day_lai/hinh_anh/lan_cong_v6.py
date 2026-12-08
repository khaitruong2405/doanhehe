"""Experimental oriented 2-D boundary tracing in metric BEV. No motor transport.
Coordinates x right, z forward from bumper. Paths are ordered by arc length.
"""
import json, math
import cv2
import numpy as np
from .bev_theo_cm import _ban_do_chieu, TI_LE, pixel
from .nhan_dien_lan_opencv import _vung_tong
from .lan_metric_v4 import mask_than, analyze as baseline, WIDTH, HALF, CAR_W, CAR_L


def unit(v):
    return v/max(float(np.linalg.norm(v)),1e-9)

def arc(q):
    return np.r_[0.,np.cumsum(np.linalg.norm(np.diff(q,axis=0),axis=1))]

def resample(q,step=1.):
    q=np.asarray(q,float).reshape(-1,2)
    if len(q)<2:return q
    s=arc(q);ok=np.r_[True,np.diff(s)>.05];q=q[ok];s=s[ok]
    if len(q)<2:return q
    ss=np.r_[np.arange(0,s[-1],step),s[-1]]
    return np.c_[np.interp(ss,s,q[:,0]),np.interp(ss,s,q[:,1])]

def smooth(q):
    q=resample(q)
    if len(q)>=7:
        p=np.pad(q,((2,2),(0,0)),mode='edge');q=sum(w*p[i:i+len(q)] for i,w in enumerate([1,2,3,2,1]))/9
    return resample(q)

def tangent(q):
    i=np.arange(len(q));v=q[np.minimum(i+3,len(q)-1)]-q[np.maximum(i-3,0)]
    return v/np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-9)

def clean(q):
    q=np.asarray(q,float).reshape(-1,2)
    if len(q)<2 or not np.isfinite(q).all() or np.max(np.linalg.norm(np.diff(q,axis=0),axis=1))>10.5:return None
    q=resample(q)
    if len(q)<12 or arc(q)[-1]<14 or not np.isfinite(q).all():return None
    if q[0,1]>26 or q[0,1]<-1 or abs(q[0,0])>11:return None
    if np.any(np.abs(q[:,0])>53) or np.any(q[:,1]<-2) or np.any(q[:,1]>80):return None
    t=tangent(q)
    if t[0,1]<.10 or np.any(np.sum(t[1:]*t[:-1],axis=1)<.4):return None
    # No loopback close to an earlier segment.
    for i in range(12,len(q)):
        if np.min(np.linalg.norm(q[:i-10]-q[i],axis=1))<3:return None
    return q

def extract(frame,roi,cfg,body,white):
    h,w=frame.shape[:2]
    if [w,h]!=cfg['size']:raise ValueError('Can hieu chinh Metric BEV')
    _,mx,my,valid=_ban_do_chieu(json.dumps(cfg,sort_keys=True))
    out=cv2.remap(frame,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    region=cv2.bitwise_and(_vung_tong(h,w,roi),mask_than((w,h),body))
    valid=valid & (cv2.remap(region,mx,my,cv2.INTER_NEAREST)>0);out[~valid]=0
    gray=cv2.cvtColor(out,cv2.COLOR_BGR2GRAY);chroma=out.max(2).astype(np.int16)-out.min(2).astype(np.int16)
    ridge=cv2.morphologyEx(gray,cv2.MORPH_TOPHAT,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(17,17)))
    m=((gray>=max(80,white-35))&(chroma<=85)&(ridge>=12)&valid).astype(np.uint8)*255
    m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8));safe=cv2.erode(valid.astype(np.uint8),np.ones((3,3),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)>0;m[~safe]=0
    n,lab,stats,_=cv2.connectedComponentsWithStats(m,8);d=cv2.distanceTransform(m,cv2.DIST_L2,5);keep=np.zeros(n,np.uint8);marks=[]
    for i in range(1,n):
        x,y,w,h,a=stats[i];sel=lab[y:y+h,x:x+w]==i
        if a<9 or a>4500 or d[y:y+h,x:x+w][sel].max()>9:continue
        keep[i]=255;ys,xs=np.nonzero(sel);pts=np.c_[xs+x,ys+y].astype(np.float32)
        (u,v),(a,b),ang=cv2.minAreaRect(pts);long=max(a,b)/TI_LE;short=min(a,b)/TI_LE
        if 6.5<=long<=13.5 and .45<=short<=5 and long>=1.8*short:
            if b>a:ang+=90
            marks.append({'x_cm':round((u-159.5)/TI_LE,2),'z_cm':round((239-v)/TI_LE,2),'length_cm':round(long,2),'angle_deg':round(float(ang),1)})
    return out,keep[lab],valid,marks

def nodes(mask):
    # Morphological skeleton, then approximately 1 cm spatial sampling.
    sk=np.zeros_like(mask);m=mask.copy();k=cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3))
    for _ in range(12):
        e=cv2.erode(m,k);sk|=cv2.subtract(m,cv2.dilate(e,k));m=e
        if not cv2.countNonZero(m):break
    y,x=np.nonzero(sk);p=np.c_[(x-159.5)/TI_LE,(239-y)/TI_LE]
    if not len(p):return p,p
    cells=np.c_[x//3,y//3];_,inv=np.unique(cells,axis=0,return_inverse=True);n=inv.max()+1
    counts=np.bincount(inv);q=np.c_[np.bincount(inv,weights=p[:,0])/counts,np.bincount(inv,weights=p[:,1])/counts]
    if len(q)>1800:return np.empty((0,2)),np.empty((0,2))
    # Local unoriented tangent from neighbourhood covariance.
    dirs=[]
    for i in range(len(q)):
        v=q-q[i];sel=v[(v*v).sum(1)<=12.25]
        if len(sel)<4:dirs.append([0.,0.]);continue
        sel=sel-sel.mean(0);cov=sel.T@sel;val,vec=np.linalg.eigh(cov)
        dirs.append(vec[:,-1] if val[-1]>2.0*max(val[0],.01) else [0.,0.])
    return q,np.asarray(dirs)

def trace(mask):
    p,d=nodes(mask)
    if len(p)<10:return []
    out=[]
    for side in ('L','R'):
        sign=-1 if side=='L' else 1
        seeds=np.flatnonzero((p[:,1]>=2)&(p[:,1]<=29)&(p[:,0]*sign>=6)&(p[:,0]*sign<=23)&(abs(d[:,1])>.25))
        if not len(seeds):continue
        order=seeds[np.argsort(.35*p[seeds,1]+abs(abs(p[seeds,0])-HALF))]
        picked=[]
        for j in order:
            if any(np.linalg.norm(p[j]-p[k])<5 for k in picked):continue
            picked.append(j)
            if len(picked)>=6:break
        for j in picked:
            q=[p[j]];v=d[j]*np.sign(d[j,1]);gaps=0;observed=0.;length=0.;used={int(j)}
            for _ in range(50):
                delta=p-q[-1];dist=np.linalg.norm(delta,axis=1);u=delta/np.maximum(dist[:,None],1e-6);f=u@v;align=np.abs(np.sum(u*d,axis=1));orient=np.abs(d@v)
                valid=(dist>=1.5)&(dist<=10.5)&(f>.70)&(align>.72)&(orient>.40)
                valid[list(used)]=False
                # Short steps preferred; gap bridge needs stricter tangent agreement.
                # A dash gap on a bend changes tangent. Require its chord to
                # agree with the bisector of BOTH observed endpoint tangents.
                end=d*np.where((d@v)>=0,1.,-1.)[:,None]
                bisector=end+v
                bisector/=np.maximum(np.linalg.norm(bisector,axis=1,keepdims=True),1e-6)
                curved_gap=(np.sum(u*bisector,axis=1)>.96)&(f>.82)&(align>.82)&(orient>.60)
                valid&=((dist<=3.8)|curved_gap)
                ids=np.flatnonzero(valid)
                if not len(ids):break
                score=2*(1-f[ids])+1.4*(1-align[ids])+.13*abs(dist[ids]-2.5)+.2*(1-orient[ids])
                k=int(ids[np.argmin(score)])
                if any(np.linalg.norm(p[k]-old)<2 for old in q[:-3]):break
                step=dist[k];length+=step;observed+=min(step,3.8);gaps+=step>3.8
                q.append(p[k]);used.add(k);v=unit(.35*v+.65*u[k])
                if length>85:break
            if length<17 or observed/max(length,1)<.58 or len(q)<7:continue
            b=smooth(q);t=tangent(b);normal=np.c_[t[:,1],-t[:,0]]
            center=clean(b+(-sign*HALF)*normal)
            if center is None:continue
            # reject severe offset folds
            if np.any(np.sum(np.diff(b+(-sign*HALF)*normal,axis=0)*t[:-1],axis=1)<-.15):continue
            score=observed-1.5*gaps-.45*abs(center[0,0])-.25*max(center[0,1],0)
            out.append({'side':side,'boundary':b,'path':center,'score':float(score),'gaps':int(gaps)})
    return sorted(out,key=lambda x:x['score'],reverse=True)

def select(tracks):
    if not tracks:return None
    best=None
    for l in tracks:
        if l['side']!='L':continue
        for r in tracks:
            if r['side']!='R':continue
            a,b=l['path'],r['path'];dist=np.linalg.norm(a[:,None,:]-b[None,:,:],axis=2);j=dist.argmin(1);near=dist.min(1);ok=near<=4
            if ok.sum()<12 or np.median(near[ok])>2.5 or np.any(np.diff(j[ok])<0):continue
            if np.max(np.diff(np.flatnonzero(ok)))>3:continue
            q=clean((a[ok]+b[j[ok]])/2)
            if q is None:continue
            score=l['score']+r['score']+.5*ok.sum()
            if best is None or score>best[0]:best=(score,q,[l,r],'FULL')
    if best:return best[1:]
    a=tracks[0]
    # If two different plausible sides disagree, don't choose arbitrarily.
    for b in tracks[1:]:
        if a['score']-b['score']>3:break
        if a['side']!=b['side'] and np.linalg.norm(a['path'][0]-b['path'][0])>5:return None
    return a['path'],[a],'LEFT_ONLY' if a['side']=='L' else 'RIGHT_ONLY'

def curve(q):
    if len(q)<12:return {'huong':'UNKNOWN','khoang_cm':None,'curvature':None,'heading_deg':None}
    s=arc(q);t=tangent(q);ang=np.unwrap(np.arctan2(t[:,0],t[:,1]));base=float(np.median(ang[:min(5,len(ang))]));delta=ang-base
    k=np.gradient(ang)/np.maximum(np.gradient(s),.01);kmed=float(np.median(k));ix=np.flatnonzero((abs(delta)>.16)&(s>=7))
    direction='STRAIGHT';onset=None
    if len(ix)>=3:
        i=int(ix[0]);direction='RIGHT' if delta[i]>0 else 'LEFT';onset=round(float(s[i]+max(0,q[0,1])),2)
    return {'huong':direction,'khoang_cm':onset,'curvature':kmed,'heading_deg':float(np.degrees(base))}

def envelope(q,state):
    # Preview only, corners along centreline. Unknown where support is incomplete.
    if len(q)<28:return {'state':'UNKNOWN','clearance_cm':None,'samples':0}
    s=arc(q);t=tangent(q);vals=[]
    for i in np.flatnonzero((s>=CAR_L/2+2)&(s<=s[-1]-CAR_L/2-2))[::3]:
        normal=np.array([t[i,1],-t[i,0]]);corners=np.array([q[i]+a*CAR_L/2*t[i]+b*CAR_W/2*normal for a in (-1,1) for b in (-1,1)])
        for c in corners:vals.append(HALF-float(np.min(np.linalg.norm(q-c,axis=1))))
    if not vals:return {'state':'UNKNOWN','clearance_cm':None,'samples':0}
    v=min(vals);return {'state':'RISK' if v<1.5 else 'PREVIEW_ONLY' if state=='FULL' else 'UNKNOWN','clearance_cm':round(v,2),'samples':len(vals)}

def analyze(frame,roi,cfg,body=None,age=0.,white=140,tracker=None,stamp=None):
    # Extract and trace once. Compute the scanline fallback only if tracing fails.
    out,mask,valid,marks=extract(frame,roi,cfg,body,white);tracks=trace(mask)
    if tracker is not None:
        tracker.rank(tracks, stamp, cfg)
    sel=select(tracks)
    if sel is None:
        old_out,old=baseline(frame,roi,cfg,body,age,white)
        old['source']='V5_FALLBACK';old['path_2d']=False
        # A single scanline polynomial can jump to the opposite side on a hairpin.
        # Keep it diagnostic, but do not expose its inferred centre as a control path.
        if old['state'] != 'FULL':
            old['diagnostic_state']=old['state']
            old['state']='LOST';old['path_cm']=[]
            old['curve']={'huong':'UNKNOWN','khoang_cm':None,'curvature':None,'heading_deg':None}
            old['virtual_pwm']={'left':0,'right':0,'enabled_hardware':False,'reason':'NO_SUPPORTED_2D_PATH'}
            old_out=out
        if tracker is not None: tracker.observe(old, stamp)
        return old_out,old
    q,chosen,state=sel
    for tr in chosen:
        cv2.polylines(out,[np.array([pixel(p) for p in tr['boundary']],np.int32)],False,(70,235,80) if tr['side']=='L' else (255,145,35),2)
    cv2.polylines(out,[np.array([pixel(p) for p in q],np.int32)],False,(0,235,255),2)
    marks.sort(key=lambda m:m['z_cm'])
    for i,m in enumerate(marks,1):
        m['id']=f'V{i}';cv2.circle(out,pixel([m['x_cm'],m['z_cm']]),3,(255,210,30),1)
    for z in range(10,80,10):
        y=239-round(z*TI_LE);cv2.line(out,(0,y),(8,y),(170,170,170),1);cv2.putText(out,str(z),(10,y+3),0,.32,(200,200,200),1)
    cv2.line(out,(144,238),(176,238),(255,0,255),2)
    result={'state':state,'source':'V6_2D','path_2d':True,'center_inferred':True,'path_cm':q.round(3).tolist(),'width_cm':None,'marks':marks,'tracks':len(tracks),'curve':curve(q),'envelope':envelope(q,state),'virtual_pwm':{'left':0,'right':0,'enabled_hardware':False},'mask_confirmed':body is not None,'near_visible_cm':float((239-np.flatnonzero(valid.any(1))[-1])/TI_LE) if valid.any() else None}

    if tracker is not None: tracker.observe(result, stamp)
    return out,result


class BoundaryTracker:
    """Rank CURRENT observed boundaries by recent lane identity; never replay old paths.
    Old geometry is a weak selection prior, not registered vehicle motion.
    """
    def __init__(self): self.reset()
    def reset(self): self.last=None; self.path=None; self.cfg=None
    def rank(self,tracks,stamp,cfg):
        key=json.dumps(cfg,sort_keys=True)
        if key!=self.cfg:
            self.reset();self.cfg=key
        if stamp is None or self.last is None or not 0 < stamp-self.last <= .22:
            self.path=None;return
        if self.path is None:return
        for tr in tracks:
            q=tr['path'];prev=self.path
            # Allow real translation/rotation; bonus cannot rescue a rejected trace.
            distance=np.linalg.norm(q[:20,None,:]-prev[None,:30,:],axis=2).min(axis=1)
            overlap=float(np.mean(distance<5.))
            tr['score']+=3.*overlap
        tracks.sort(key=lambda t:t['score'],reverse=True)
    def observe(self,info,stamp):
        q=np.asarray(info.get('path_cm',[]),float).reshape(-1,2)
        usable=info.get('state') in ('FULL','LEFT_ONLY','RIGHT_ONLY') and len(q)>=12
        confirmed=False
        if usable and self.path is not None and stamp is not None and self.last is not None and 0 < stamp-self.last <= .22:
            distance=np.linalg.norm(q[:20,None,:]-self.path[None,:30,:],axis=2).min(axis=1)
            confirmed=bool(np.median(distance)<6.)
        info['tracking_confirmed']=confirmed
        info['tracking_note']='CURRENT_OBSERVATIONS_ONLY'
        self.last=stamp;self.path=q.copy() if usable else None
