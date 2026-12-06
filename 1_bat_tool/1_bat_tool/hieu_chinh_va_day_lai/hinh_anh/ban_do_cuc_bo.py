"""Experimental pose registration of observed lane midpoints, no extrapolation or control."""
import math
import numpy as np
from collections import deque

class BanDoCucBo:
    def __init__(self):self.reset()
    def reset(self):self.points=deque(maxlen=500);self.last_stamp=None;self.last_steps=None
    def update(self,metric,vo,stamp,blind_cm=None):
        state=vo.get('state')
        if state not in ('READY','OK'):
            # Don't present unregistered points as current; discard if pose lost.
            if state=='LOST':self.reset()
            return {'state':'NO_POSE','points':0,'blind_points':0,'path_cm':[],'control_allowed':False}
        ts=vo.get('measurement_stamp',stamp if state=='READY' else -1)
        if stamp-ts>.15 or ts>stamp:return {'state':'STALE','points':0,'blind_points':0,'path_cm':[],'control_allowed':False}
        pos=np.array([vo['x_cm'],vo['z_cm']],float);yaw=math.radians(vo['yaw_deg']);c,s=math.cos(yaw),math.sin(yaw);R=np.array([[c,s],[-s,c]])
        while self.points and stamp-self.points[0][0]>5.:self.points.popleft()
        # Only register a new observation with pose measured for that exact frame.
        if abs(stamp-ts)<1e-6 and self.last_stamp!=stamp and metric.get('trang_thai_lan')=='FULL' and metric.get('lane_width_check',{}).get('consistent',False):
            pts=np.asarray(metric.get('path_cm',[]),float).reshape(-1,2)
            if len(pts)>=6:
                prev=None
                for p in pts:
                    if not np.isfinite(p).all() or not 0<=p[1]<=80:continue
                    q=R@p+pos
                    if prev is None or np.linalg.norm(q-prev)>=2:
                        self.points.append((stamp,q));prev=q
            self.last_stamp=stamp
        # Old points transformed into current vehicle coordinates (candidate history).
        q=np.asarray([R.T@(p-pos) for _,p in self.points],float).reshape(-1,2)
        q=q[(q[:,1]>=0)&(q[:,1]<=80)&(abs(q[:,0])<=55)]
        return {'state':'OBSERVED_HISTORY','points':len(q),'blind_points':int(np.sum(q[:,1]<blind_cm)) if blind_cm is not None else 0,'path_cm':q.tolist(),'control_allowed':False}
