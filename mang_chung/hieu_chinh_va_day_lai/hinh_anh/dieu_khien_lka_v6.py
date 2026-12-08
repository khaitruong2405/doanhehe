"""Arc-length preview and bounded registered memory. DRY RUN only."""
import math
import numpy as np
from .lan_cong_v6 import arc, clean, curve, envelope
from .dieu_khien_lka_v5 import THONG_SO as V5, SPEED_REF, PWM_REF, TRACK_CM, CENTER_BEHIND_FRONT_CM, MAX_AGE_S, SLEW_PER_S
THONG_SO={**V5,'version':'V6','memory_max_s':.35,'memory_max_cm':6.,'memory_max_yaw_deg':12.,'path':'ordered_2d_arc_length','memory_motion':'LOCAL_SE2_CHAIN','motor_output':False}

def near_path(q):
    return q is not None and q[0,1]<=20 and arc(q)[-1]>=12 and np.max(q[:,1])>=18

class LKA:
    def __init__(self):self.reset()
    def reset(self):self.last=None;self.prev=None;self.output=None;self.memory=None
    def update(self,a,stamp,age=0,pose=None,step=None):
        out=dict(enabled_hardware=False,mode='DRY_RUN',left=0,right=0,reason='NO_PATH',target_cm=None,estimated_speed_cm_s=None,lookahead_cm=None,curvature_inv_cm=None,virtual_direction=None,reference_assumed=True,path_source=None,memory_age_s=None,control_path_cm=[])
        def block(reason):
            self.reset();out['reason']=reason;return out
        if not math.isfinite(stamp) or not math.isfinite(age) or not 0<=age<=MAX_AGE_S:return block('STALE')
        if self.last is not None and stamp<self.last:return block('TIME_REVERSED')
        if not a.get('mask_confirmed'):return block('BODY_MASK_NOT_CONFIRMED')
        if a.get('state') in ('LOST','UNPAIRED'):return block('NO_PATH')
        if a.get('tracking_confirmed') is False:return block('TRACK_NOT_CONFIRMED')
        if a.get('envelope',{}).get('state')=='RISK':return block('FOOTPRINT_RISK')
        if self.last==stamp and self.output is not None:return dict(self.output)
        # Local memory is propagated only through consecutive, geometrically
        # validated SE(2) steps. No global VO lock or guessed time/PWM motion.
        if self.memory is not None:
            mem=self.memory
            try:
                valid=(step and step.get('valid') is True and abs(float(step['stamp'])-stamp)<.001 and abs(float(step['from_stamp'])-mem['last'])<.001)
                if not valid:raise ValueError('gap')
                d=np.asarray(step['delta_cm'],float);theta=float(step['theta_rad']);dt=stamp-mem['last']
                if d.shape!=(2,) or not np.isfinite(d).all() or not math.isfinite(theta) or not 0<dt<=.22 or np.linalg.norm(d)>4 or abs(theta)>math.radians(8):raise ValueError('step')
                c,s=math.cos(theta),math.sin(theta);R=np.array([[c,-s],[s,c]])
                mem['q']=(mem['q']-d)@R.T;mem['last']=stamp;mem['travel']+=float(np.linalg.norm(d));mem['turn']+=abs(theta)
                if stamp-mem['stamp']>.35 or mem['travel']>6 or mem['turn']>math.radians(12):raise ValueError('expired')
            except (KeyError,TypeError,ValueError):self.memory=None
        state=a.get('state');q=None;source=a.get('source','CURRENT')
        if state in ('FULL','LEFT_ONLY','RIGHT_ONLY'):
            try:q=clean(a.get('path_cm',[]))
            except (ValueError,TypeError):return block('INVALID_PATH')
        fresh=near_path(q)
        if fresh:
            if state=='FULL':self.memory=dict(stamp=stamp,last=stamp,q=q.copy(),travel=0.,turn=0.)
            else:
                # Do not retain a conflicting earlier lane identity.
                self.memory=None
        if not fresh:
            if state!='LOST' or self.memory is None:return block('NO_PATH' if state=='LOST' else 'NEAR_PATH_UNOBSERVED')
            mem=self.memory;candidate=mem['q'];ix=np.flatnonzero(candidate[:,1]>=0)
            if not len(ix):return block('MEMORY_NO_SUPPORT')
            q=clean(candidate[ix[0]:]);
            if not near_path(q):return block('MEMORY_NO_SUPPORT')
            if envelope(q,'FULL')['state']=='RISK':return block('FOOTPRINT_RISK')
            source='REGISTERED_MEMORY';state='MEMORY';out['memory_age_s']=round(stamp-mem['stamp'],3)
        c=curve(q);direction=c['huong']
        if direction=='UNKNOWN':return block('CURVATURE_UNKNOWN')
        factor=1. if state=='FULL' else .72 if state!='MEMORY' else .5
        if direction!='STRAIGHT':factor*=.78
        if a.get('envelope',{}).get('state')!='PREVIEW_ONLY':factor=min(factor,.70)
        s=arc(q);preview=float(np.clip(SPEED_REF*factor*1.3,15,30));distance=max(0,preview-float(np.linalg.norm(q[0])))
        i=min(distance,s[-1]);target=np.array([np.interp(i,s,q[:,0]),np.interp(i,s,q[:,1])]);z=target[1]+CENTER_BEHIND_FRONT_CM
        if z<=5:return block('TARGET_BEHIND')
        k=2*target[0]/max(target[0]**2+z*z,1);ratio=float(np.clip(k*TRACK_CM/2,-.85,.85));mag=PWM_REF*factor*np.array([1+ratio,1-ratio]);mag*=min(1.,PWM_REF/max(mag))
        if self.last is None or stamp-self.last>.25:prev=np.zeros(2);dt=.05
        else:prev=self.prev;dt=stamp-self.last
        alpha=1-math.exp(-dt/.10);pwm=np.clip(prev+np.clip(alpha*(mag-prev),-SLEW_PER_S*dt,SLEW_PER_S*dt),0,PWM_REF)
        left,right=(-int(round(float(x))) for x in pwm);self.last=stamp;self.prev=pwm
        out.update(left=left,right=right,reason='VIRTUAL_MEMORY' if state=='MEMORY' else 'VIRTUAL_TWO' if state=='FULL' else 'VIRTUAL_ONE',target_cm=target.round(2).tolist(),lookahead_cm=round(preview,2),estimated_speed_cm_s=round(SPEED_REF*float(pwm.mean())/PWM_REF,2),curvature_inv_cm=round(float(k),5),virtual_direction='RIGHT' if left<right else 'LEFT' if left>right else 'STRAIGHT',path_source=source,control_path_cm=q.round(3).tolist())
        self.output=dict(out);return out
