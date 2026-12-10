"""Local two-frame SE(2) for bounded preview memory, not global odometry.
A failed step breaks the memory chain; the next frame can seed a NEW local step.
"""
import json, math
import cv2
import numpy as np
from .do_chuyen_dong import DoChuyenDong,_geometry

class BuocCucBo:
    def __init__(self):self.reset()
    def reset(self):self.key=None;self.ref=None;self.helper=DoChuyenDong();self.last=None
    def update(self,frame,paint,roi,cfg,stamp,match=True):
        key=json.dumps(cfg,sort_keys=True)
        if self.key!=key:self.reset();self.key=key
        stamp=float(stamp)
        if not math.isfinite(stamp):self.reset();return {'valid':False,'reason':'INVALID_TIME'}
        if self.ref is not None and stamp==self.ref['stamp']:return self.last or {'valid':False,'reason':'DUPLICATE'}
        H,core,ext=_geometry(key);region=ext&(roi>0);gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        old=self.ref;self.helper.diagnostics=[];v=None;reason='NEW_ANCHOR'
        if match and old is not None and .015<=stamp-old['stamp']<=.22:
            v,reason=self.helper._try(old,gray,region,paint,H,cfg,stamp)
        pts=self.helper._detect(gray,region,paint,v['q'] if v is not None else None)
        self.ref=self.helper._ref(gray,pts,stamp,np.zeros(2),0.,0.) if pts is not None and len(pts)>=8 else None
        result={'valid':False,'reason':reason if match else 'SEED_CURRENT','stamp':stamp}
        if v is not None:
            d=np.asarray(v['delta'],float);theta=float(v['theta']);diag=self.helper.diagnostics[-1];spread=diag.get('spread_cm',[0,0])
            # Deliberately stricter than the long-trajectory VO. Avoid relinking periodic dashes.
            if v['inliers']>=12 and v['ratio']>=.75 and v['residual_cm']<=.4 and v['p90_cm']<=.8 and spread[0]>=4 and spread[1]>=1 and np.linalg.norm(d)<=4 and abs(theta)<=math.radians(8):
                result.update(valid=True,reason='LOCAL_SE2',from_stamp=old['stamp'],delta_cm=d.tolist(),theta_rad=theta,inliers=v['inliers'],residual_cm=v['residual_cm'])
            else:result['reason']='LOCAL_QUALITY_GATE'
        self.last=result;return result

    def for_lane(self,a,controller,frame,paint,roi,cfg,stamp):
        # Need optical flow only while bridging a missing observation.
        # A fresh full lane seeds the next frame without performing a match.
        if a.get('state')=='FULL' and a.get('mask_confirmed') and a.get('envelope',{}).get('state')!='RISK':
            return self.update(frame,paint,roi,cfg,stamp,match=False)
        if a.get('state')=='LOST' and controller.memory is not None:
            return self.update(frame,paint,roi,cfg,stamp,match=True)
        if self.ref is not None:self.reset()
        return {'valid':False,'reason':'NO_MEMORY_NEEDED','stamp':stamp}
