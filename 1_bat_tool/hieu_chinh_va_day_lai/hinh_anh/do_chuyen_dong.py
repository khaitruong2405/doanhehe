"""Visual odometry 2D, centimetres, x right/z forward. Observation only.
Tracks ground paint features in raw frames. Never sends motor commands.
"""
import math
import json
import time
from functools import lru_cache
from collections import deque
import cv2
import numpy as np
from .bev_theo_cm import ma_tran, chieu

@lru_cache(maxsize=4)
def _geometry(key):
    cfg=json.loads(key);w,h=cfg['size'];H=ma_tran(cfg,(w,h))
    y,x=np.indices((h,w));q,ok=chieu(np.c_[x.ravel(),y.ravel()],H,cfg)
    # Limited extrapolation, never use the sky or the entire image as ground.
    n=cfg['near_cm'];d=cfg['depth_cm'];half=cfg['width_cm']/2
    core=ok&(abs(q[:,0])<=half)&(q[:,1]>=n)&(q[:,1]<=n+d)
    ext=ok&(abs(q[:,0])<=half+25)&(q[:,1]>=max(0,n-5))&(q[:,1]<=min(239/3,n+d+25))
    return H,core.reshape(h,w),ext.reshape(h,w)

def _fit(p,q,dt,diag=None):
    """Map earlier ground points into current vehicle coordinates, rigid SE(2).
    Diagnostics report the actual failed gate; unchanged acceptance thresholds.
    """
    d=diag if diag is not None else {}
    p=np.asarray(p,np.float64);q=np.asarray(q,np.float64)
    d.update(projected=len(p),dt_s=float(dt))
    def reject(reason):
        d['gate']=reason
        return None
    if len(p)<8:return reject('PROJECTED_LT8')
    if not np.isfinite(p).all() or not np.isfinite(q).all():return reject('NONFINITE')
    if not math.isfinite(dt) or dt<=0:return reject('TIMESTAMP')
    a,m=cv2.estimateAffinePartial2D(p,q,method=cv2.RANSAC,ransacReprojThreshold=.8,maxIters=300,confidence=.99,refineIters=5)
    if a is None or m is None:return reject('RANSAC_NONE')
    use=m.ravel().astype(bool);n=int(use.sum());ratio=n/len(p)
    d.update(inliers=n,ratio=ratio)
    if n<8 or ratio<.65:return reject('INLIER_RATIO')
    scale=float(np.hypot(*a[:,0]));d['scale']=scale
    if not .92<=scale<=1.08:return reject('SCALE')
    pp,qq=p[use],q[use];pc=pp.mean(0);qc=qq.mean(0)
    sp=np.linalg.svd(pp-pc,compute_uv=False)/np.sqrt(n)
    d['spread_cm']=sp.tolist()
    if sp[0]<3 or sp[1]<.45:return reject('SPREAD')
    u,s,vt=np.linalg.svd((pp-pc).T@(qq-qc));R=vt.T@u.T
    if np.linalg.det(R)<0:vt[-1]*=-1;R=vt.T@u.T
    t=qc-R@pc;err=np.linalg.norm(pp@R.T+t-qq,axis=1)
    med=float(np.median(err));p90=float(np.percentile(err,90))
    d.update(residual_cm=med,p90_cm=p90)
    if med>.55 or p90>1.0:return reject('RESIDUAL')
    delta=-R.T@t;theta=math.atan2(R[1,0],R[0,0])
    d.update(delta_cm=float(np.linalg.norm(delta)),angle_deg=math.degrees(theta))
    if np.linalg.norm(delta)>60*dt+.8 or abs(math.degrees(theta))>120*dt+2:return reject('MOTION_LIMIT')
    d['gate']='OK'
    return R,delta,theta,use,med,p90,ratio

# Parameters are experimental, not validated on the physical car.
RECOVERY_S=.50
RECOVERY_CM=6.0  # below half the approximate 17 cm repeating dash period
RECOVERY_DEG=12.
KEY_CM=.85
KEY_DEG=1.8
NOISE_CM=.18
NOISE_DEG=.35
MAX_POINTS=160
RENEW_INLIERS=28
RENEW_RATIO=.55
HISTORY_S=.5
HISTORY_SIZE=5

class DoChuyenDong:
    def __init__(self):self.reset()
    def reset(self):
        self.key=None;self.prev=None;self.pts=None;self.stamp=None;self.started=False;self.broken=False
        self.pose=np.zeros(2);self.yaw=0.;self.distance=0.;self.steps=0;self.last_stamp=None;self.overlay=[]
        self.anchor=None;self.last_good=None;self.pending=None;self.fail_since=None;self.diagnostics=[]
        self.history=deque(maxlen=HISTORY_SIZE);self.key_count=0;self.new_points=0;self.landmark_points=0;self.switch_reason="";self.fresh=[]
        self.result={'state':'WAIT','reason':'Cho diem mat duong','steps':0}
    def invalidate(self,reason):
        # External stale stream / tab / invalid input: cannot establish continuity.
        if self.started:self.broken=True
        self.pending=None;self.overlay=[];self.prev=None;self.pts=None;self.stamp=None
        self.result={'state':'LOST' if self.broken else 'WAIT','reason':reason,'steps':self.steps,'diagnostics':list(self.diagnostics)}
        return self.result
    def _detect(self,gray,region,paint,tracked=None):
        # Ground paint support. Prioritize corners of each observed component
        # (dash or continuous marking), not its ordinal number / inferred identity.
        binary=((paint>0)&region).astype(np.uint8)*255
        support=cv2.dilate(binary,np.ones((9,9),np.uint8))
        allowed=(region&(support>0)).astype(np.uint8)*255
        keep=[];cells={};self.fresh=[];self.landmark_points=0
        def add(pt,source):
            x,y=np.rint(pt).astype(int)
            if not (2<=x<gray.shape[1]-2 and 2<=y<gray.shape[0]-2 and allowed[y,x]):return False
            cell=(x//32,y//24)
            if cells.get(cell,0)>=10:return False
            cells[cell]=cells.get(cell,0)+1;keep.append(np.asarray(pt,np.float32));cv2.circle(allowed,(x,y),4,0,-1)
            if source!='old':self.fresh.append((float(pt[0]),float(pt[1])))
            if source=='landmark':self.landmark_points+=1
            return True
        if tracked is not None:
            for pt in np.asarray(tracked).reshape(-1,2):add(pt,'old')
        # Replenish from actual contours every accepted frame. Detect textured
        # corners, never add synthetic points on blank pixels or bridge a gap.
        contours,_=cv2.findContours(binary,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        contours=sorted((c for c in contours if cv2.contourArea(c)>=5),key=cv2.contourArea,reverse=True)[:24]
        for c in contours:
            if len(keep)>=MAX_POINTS-16:break
            x,y,w,h=cv2.boundingRect(c);x0=max(0,x-4);y0=max(0,y-4);x1=min(gray.shape[1],x+w+4);y1=min(gray.shape[0],y+h+4)
            if x1-x0<5 or y1-y0<5:continue
            local=np.zeros((y1-y0,x1-x0),np.uint8)
            cv2.drawContours(local,[c-np.array([[[x0,y0]]],np.int32)],-1,255,2)
            local=cv2.dilate(local,np.ones((5,5),np.uint8));local=cv2.bitwise_and(local,allowed[y0:y1,x0:x1])
            pts=cv2.goodFeaturesToTrack(gray[y0:y1,x0:x1],8,.012,4,mask=local,blockSize=5)
            if pts is not None:
                for pt in pts.reshape(-1,2):add(pt+[x0,y0],'landmark')
        if len(keep)<MAX_POINTS:
            pts=cv2.goodFeaturesToTrack(gray,MAX_POINTS,.012,4,mask=allowed,blockSize=5)
            if pts is not None:
                for pt in pts.reshape(-1,2):
                    if len(keep)>=MAX_POINTS:break
                    add(pt,'new')
        self.new_points=len(self.fresh)
        return np.asarray(keep[:MAX_POINTS],np.float32).reshape(-1,1,2) if keep else None
    def _remember(self,ref):
        if not self.history or ref['stamp']-self.history[-1]['stamp']>=.11:self.history.append(ref)
        while self.history and ref['stamp']-self.history[0]['stamp']>HISTORY_S:self.history.popleft()
    def _promote(self,ref,reason):
        self.anchor=ref;self.key_count+=1;self.switch_reason=reason
    def _ref(self,gray,pts,stamp,pose,yaw,distance):
        return dict(gray=gray,pts=pts,stamp=stamp,pose=pose.copy(),yaw=yaw,distance=distance)
    def _try(self,ref,gray,region,paint,H,cfg,stamp):
        diag={};self.diagnostics.append(diag)
        if ref is None or ref['pts'] is None or len(ref['pts'])<8:
            diag['gate']='REFERENCE_LT8';return None,'Thieu diem moc'
        dt=stamp-ref['stamp'];diag.update(ref_age_ms=round(dt*1000,1),ref_points=len(ref['pts']));params=dict(winSize=(21,21),maxLevel=3,criteria=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,30,.01))
        nxt,st,e=cv2.calcOpticalFlowPyrLK(ref['gray'],gray,ref['pts'],None,**params)
        if nxt is None or st is None or e is None:diag['gate']='LK_NONE';return None,'Mat optical flow'
        # Do not feed invalid coordinates into the reverse pass.
        p=ref['pts'].reshape(-1,2);q=nxt.reshape(-1,2)
        idx=np.flatnonzero((st.ravel()==1)&(e.ravel()<25)&np.isfinite(q).all(1))
        diag['lk']=len(idx)
        if len(idx)<8:diag['gate']='LK_LT8';return None,'Thieu diem LK'
        p,q=p[idx],q[idx]
        back,st2,_=cv2.calcOpticalFlowPyrLK(gray,ref['gray'],q.reshape(-1,1,2),None,**params)
        if back is None or st2 is None:diag['gate']='FB_NONE';return None,'Mat kiem tra nguoc'
        good=(st2.ravel()==1)&(np.linalg.norm(back.reshape(-1,2)-p,axis=1)<.85)
        p,q=p[good],q[good];diag['fb']=len(p);h,w=gray.shape
        pix=np.rint(q).astype(int);within=(pix[:,0]>=0)&(pix[:,0]<w)&(pix[:,1]>=0)&(pix[:,1]<h)
        p,q,pix=p[within],q[within],pix[within]
        support=cv2.dilate((paint>0).astype(np.uint8),np.ones((13,13),np.uint8))
        good=region[pix[:,1],pix[:,0]]&(support[pix[:,1],pix[:,0]]>0)
        p,q=p[good],q[good];diag['paint_support']=len(p)
        P,a=chieu(p,H,cfg);Q,b=chieu(q,H,cfg);good=a&b;p,q,P,Q=p[good],q[good],P[good],Q[good]
        fit=_fit(P,Q,min(dt,.7),diag)
        if fit is None:return None,f'SE2 {diag.get("gate")} ({len(P)} diem)'
        R,delta,theta,use,med,p90,ratio=fit
        c,s=math.cos(ref['yaw']),math.sin(ref['yaw']);pose=ref['pose']+np.array([[c,s],[-s,c]])@delta;yaw=ref['yaw']+theta
        P,Q=P[use],Q[use];n=cfg['near_cm'];d=cfg['depth_cm'];half=cfg['width_cm']/2
        extrap=bool(np.any(abs(P[:,0])>half)|np.any(abs(Q[:,0])>half)|np.any(P[:,1]<n)|np.any(Q[:,1]<n)|np.any(P[:,1]>n+d)|np.any(Q[:,1]>n+d))
        return dict(pose=pose,yaw=yaw,delta=delta,theta=theta,inliers=int(use.sum()),matches=len(use),ref_points=len(ref['pts']),ratio=ratio,residual_cm=med,p90_cm=p90,extrap=extrap,p=p[use],q=q[use]),''
    def _fail(self,stamp,reason):
        self.pending=None;self.overlay=[]
        if self.fail_since is None:self.fail_since=stamp
        if self.last_good is None or stamp-self.last_good['stamp']>RECOVERY_S:
            return self.invalidate('Het cua so khoi phuc: '+reason)
        self.result={'state':'RECOVERING','reason':reason,'steps':self.steps,'gap_s':stamp-self.last_good['stamp'],'diagnostics':list(self.diagnostics)}
        return self.result
    def _consistent(self,v,ref,stamp,strict=False):
        dt=stamp-ref['stamp'];d=float(np.linalg.norm(v['pose']-ref['pose']));a=abs(math.degrees(v['yaw']-ref['yaw']))
        # Upper bounds assume slow manual testing, not a calibrated velocity sensor.
        if d>min(RECOVERY_CM,60*dt+.8) or a>min(RECOVERY_DEG,120*dt+2):return False
        if strict and (v['inliers']<10 or v['ratio']<.75 or v['residual_cm']>.40):return False
        return True
    def update(self,frame,paint,roi,cfg,stamp):
        stamp=float(stamp);key=json.dumps(cfg,sort_keys=True)
        if self.key is not None and self.key!=key:self.reset()
        self.key=key
        if not np.isfinite(stamp):return self.invalidate('Thoi gian khong hop le')
        if self.broken:return self.result
        if self.last_stamp is not None and stamp<=self.last_stamp:return self.result
        if frame.shape[:2]!=tuple(cfg['size'][::-1]) or paint.shape!=frame.shape[:2] or roi.shape!=paint.shape:return self.invalidate('Sai kich thuoc anh')
        if self.last_stamp is not None and stamp-self.last_stamp<.07:return self.result
        self.last_stamp=stamp;self.diagnostics=[]
        H,core,ext=_geometry(key);region=ext&(roi>0);gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        if not self.started:
            pts=self._detect(gray,region,paint)
            if pts is None or len(pts)<8:return self.invalidate('Chua du 8 diem vach')
            self.anchor=self._ref(gray,pts,stamp,self.pose,self.yaw,0.);self.last_good=self.anchor
            self._remember(self.anchor);self.key_count=1
            self.prev=gray;self.pts=pts;self.stamp=stamp;self.started=True
            self.result={'state':'READY','reason':'Da khoa moc; bat dau tu 0','steps':0,'x_cm':0.,'z_cm':0.,'distance_cm':0.,'yaw_deg':0.,'measurement_stamp':stamp}
            return self.result
        if stamp-self.last_good['stamp']>RECOVERY_S:return self.invalidate('Gian doan qua 500 ms; dat lai moc')
        recovering=self.fail_since is not None
        # Try anchor for low drift. Before an actual gap, a verified match
        # from the latest frame is ordinary continuity, not recovery.
        refs=[self.anchor,self.last_good]+list(reversed(self.history))
        tried=set();v=None;reason='Thieu moc chung';ref=None;candidate=None
        for r in refs:
            if r is None or id(r) in tried:continue
            tried.add(id(r))
            if r is not self.anchor and stamp-r['stamp']>HISTORY_S:continue
            test,why=self._try(r,gray,region,paint,H,cfg,stamp)
            if test is None:reason=why;continue
            strict=recovering or (r is not self.anchor and r is not self.last_good)
            if not self._consistent(test,self.last_good,stamp,strict):
                self.diagnostics[-1]['gate']='CONTINUITY';reason='Buoc nhay / khop yeu';continue
            if candidate is None:candidate=(r,test)
            weak=test['inliers']<RENEW_INLIERS or test['inliers']<RENEW_RATIO*test['ref_points']
            if not weak or r is self.last_good:ref,v=r,test;break
        if v is None and candidate is not None:ref,v=candidate
        if v is None:return self._fail(stamp,reason)
        recovered=False
        if recovering:
            if self.pending is None:
                self.pending=(v,stamp);self.overlay=[]
                self.result={'state':'RECOVERING','reason':'Da khop moc cu; cho xac nhan frame tiep','steps':self.steps,'gap_s':stamp-self.last_good['stamp'],'diagnostics':list(self.diagnostics)}
                return self.result
            pv,ps=self.pending
            if not self._consistent(v,dict(pose=pv['pose'],yaw=pv['yaw'],stamp=ps),stamp,True):return self._fail(stamp,'Hai frame khoi phuc khong nhat quan')
            self.pending=None;self.fail_since=None;recovered=True
        # Keyframe-relative pose prevents summing tiny jitter on every accepted frame.
        # Tiny motion is not discarded each step: the anchor stays, so slow motion can accumulate.
        d=float(np.linalg.norm(v['delta']));a=abs(math.degrees(v['theta']))
        if d<NOISE_CM and a<NOISE_DEG and ref is self.anchor:
            pose=ref['pose'].copy();yaw=ref['yaw'];distance=ref['distance'];stationary=True
        else:
            pose=v['pose'];yaw=v['yaw'];distance=ref['distance']+d;stationary=False
        pts=self._detect(gray,region,paint,v['q'])
        if pts is None or len(pts)<8:return self._fail(stamp,'Thieu diem cho buoc tiep')
        self.pose=pose;self.yaw=yaw;self.distance=distance;self.steps+=1
        self.prev=gray;self.pts=pts;self.stamp=stamp
        # Keep an unsnapped pose on the latest reference: prevents losing
        # sub-threshold slow movement when switching keyframes. The displayed
        # stationary pose still uses the stable anchor.
        self.last_good=self._ref(gray,pts,stamp,v['pose'],v['yaw'],ref['distance']+d if not stationary else ref['distance'])
        self._remember(self.last_good)
        weak=v['inliers']<RENEW_INLIERS or v['inliers']<RENEW_RATIO*v['ref_points']
        if recovered or ref is not self.anchor or d>=KEY_CM or a>=KEY_DEG or weak:
            # Promote only after actual geometric match. If stationary, do not
            # integrate tiny jitter into the committed distance.
            if stationary:self.last_good=self._ref(gray,pts,stamp,pose,yaw,distance)
            self._promote(self.last_good,'Khoi phuc' if recovered else 'Diem cu giam' if weak else 'Truot moc')
        self.overlay=list(zip(v['p'].tolist(),v['q'].tolist()))
        self.result={k:v[k] for k in ('inliers','matches','ratio','residual_cm','p90_cm','extrap')}
        self.result.update(state='OK',reason='Khoi phuc moc cu' if recovered else 'Uoc luong',steps=self.steps,x_cm=float(pose[0]),z_cm=float(pose[1]),distance_cm=distance,yaw_deg=math.degrees(yaw),delta_cm=float(v['delta'][1]),dt_s=stamp-ref['stamp'],stationary=stationary,recovered=recovered,keyframes=self.key_count,points_next=len(pts),points_new=self.new_points,landmark_points=self.landmark_points,history=len(self.history),switch_reason=self.switch_reason,diagnostics=list(self.diagnostics),measurement_stamp=stamp)
        return self.result
    def draw(self,frame):
        out=frame.copy()
        for p,q in self.overlay:
            a=tuple(np.rint(p).astype(int));b=tuple(np.rint(q).astype(int));cv2.line(out,a,b,(80,210,255),1);cv2.circle(out,b,2,(80,235,80),-1)
        if self.result['state']=='OK':
            for q in self.fresh:cv2.circle(out,tuple(np.rint(q).astype(int)),2,(255,180,55),-1)
        if self.result['state']=='READY' and self.pts is not None:
            for q in self.pts.reshape(-1,2):cv2.circle(out,tuple(np.rint(q).astype(int)),2,(80,235,80),-1)
        return out
