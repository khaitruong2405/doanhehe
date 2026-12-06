"""Calibrated *virtual* LKA. No transport, no motor actuation.
Ground coordinates: x right, z forward from front bumper. Vehicle reference
is an assumed geometric centre, NOT a measured instantaneous rotation centre.
"""
import math
import numpy as np

PWM_REF=31
SPEED_REF=50/3
TRACK_CM=13.5
CENTER_BEHIND_FRONT_CM=13.0  # assumption, not axle-centre measurement
MAX_AGE_S=.15
MAX_GAP_S=.25
SLEW_PER_S=80.0
# Suggested on the 20261201_200126 episode; must be checked on current camera.
GOI_Y_MASK={'size':[320,240],'polygon':[[0,1],[.065,.89],[.17,.85],[.26,.83],[.32,.77],[.38,.735],[.44,.72],[.48,.75],[.51,.81],[.65,.79],[.77,.83],[.89,.89],[.96,1]],'no_body':False}
THONG_SO={'distance_cm':50,'time_s':3,'pwm_ref':31,'speed_ref_cm_s':SPEED_REF,'track_cm':TRACK_CM,'vehicle_reference_behind_front_cm_assumed':CENTER_BEHIND_FRONT_CM,'update_hz_target':20,'max_age_s':MAX_AGE_S,'lookahead_front_cm':[15,30],'motor_output':False,'calibration':'ONE_POINT_STRAIGHT_ONLY'}

class LKA:
    def __init__(self):self.reset()
    def reset(self):self.last=None;self.last_valid=None;self.prev=None;self.output=None
    def update(self,a,stamp,age=0):
        out=dict(enabled_hardware=False,mode='DRY_RUN',left=0,right=0,reason='NO_PATH',target_cm=None,
                 estimated_speed_cm_s=None,lookahead_cm=None,curvature_inv_cm=None,virtual_direction=None,
                 calibrated_speed_ref_cm_s=SPEED_REF,calibration='ONE_POINT_STRAIGHT_ONLY',reference_assumed=True)
        def block(reason):
            self.reset();out['reason']=reason;return out
        if not math.isfinite(stamp) or not math.isfinite(age) or not 0<=age<=MAX_AGE_S:return block('STALE')
        if self.last is not None and stamp<self.last:return block('TIME_REVERSED')
        state=a.get('state')
        if state not in ('FULL','LEFT_ONLY','RIGHT_ONLY'):return block('NO_PATH')
        if a.get('mask_confirmed') is not True:return block('BODY_MASK_NOT_CONFIRMED')
        q=np.asarray(a.get('path_cm',[]),float)
        if q.ndim!=2 or q.shape[1]!=2 or len(q)<6 or not np.isfinite(q).all():return block('INVALID_PATH')
        if np.any(np.diff(q[:,1])<=0) or q[0,1]>20 or q[-1,1]<22 or q[-1,1]-q[0,1]<12 or np.max(np.diff(q[:,1]))>8:return block('NEAR_PATH_UNOBSERVED')
        if a.get('envelope',{}).get('state')=='RISK':return block('FOOTPRINT_RISK')
        curve=a.get('curve',{});direction=curve.get('huong')
        if direction not in ('STRAIGHT','LEFT','RIGHT'):return block('CURVATURE_UNKNOWN')
        # Use 1.3 s of nominal preview, shortened on a curve / partial lane.
        full=state=='FULL';factor=1.0 if full else .72
        if direction!='STRAIGHT':factor*=.78
        if a.get('envelope',{}).get('state')=='UNKNOWN':factor=min(factor,.70)
        speed=SPEED_REF*factor  # linear proxy only, not measured at other duties
        target_z=float(np.clip(speed*1.3,15,30))
        target_z=min(float(q[-1,1]),max(float(q[0,1]),target_z))
        target_x=float(np.interp(target_z,q[:,1],q[:,0]))
        z=target_z+CENTER_BEHIND_FRONT_CM
        k=2*target_x/(target_x**2+z**2)
        # curvature right-positive: left wheel faster. Do not reverse wheels.
        ratio=float(np.clip(k*TRACK_CM/2,-.85,.85))
        base=PWM_REF*factor
        mag=np.array([base*(1+ratio),base*(1-ratio)])
        if mag.max()>PWM_REF:mag*=PWM_REF/mag.max()
        if self.last==stamp and self.output is not None:return dict(self.output)
        if self.last is None or stamp-self.last>MAX_GAP_S:
            # New segment: no stale steering retained. Virtual ramp starts at zero.
            prev=np.zeros(2);dt=.05
        else:prev=self.prev;dt=stamp-self.last
        alpha=1-math.exp(-dt/.10)
        smooth=prev+np.clip(alpha*(mag-prev),-SLEW_PER_S*dt,SLEW_PER_S*dt)
        smooth=np.clip(smooth,0,PWM_REF)
        left,right=(-int(round(float(x))) for x in smooth)
        self.last=stamp;self.prev=smooth
        out.update(left=left,right=right,reason='VIRTUAL_TWO' if full else 'VIRTUAL_ONE',
                   target_cm=[round(target_x,2),round(target_z,2)],lookahead_cm=round(target_z,2),
                   estimated_speed_cm_s=round(SPEED_REF*float(smooth.mean())/PWM_REF,2),
                   curvature_inv_cm=round(k,5),virtual_direction='RIGHT' if left<right else 'LEFT' if left>right else 'STRAIGHT')
        self.output=dict(out);return out

def gate_telemetry(p,status,age):
    """Separate replay safety advisory. Never turns a virtual command into actuation."""
    if status is None or age is None or not 0<=age<=.35:return 'NO_FRESH_CYD'
    if status.get('ecu_online') is not True:return 'ECU_OFFLINE'
    # CYD radar_clear means no measured echo within range (401), NOT AEB permission.
    # STM32 treats 999 as invalid. Use conservative *advisory* 15 cm threshold.
    d=[status.get(k) for k in ('radar_left_cm','radar_right_cm','radar_center_cm')]
    if any(type(x) not in (int,float) or not math.isfinite(x) or not 2<=x<=401 for x in d):return 'RADAR_INVALID'
    if min(d)<=15:return 'RADAR_NEAR_15CM'
    if status.get('control_mode')=='MANUAL':return 'MANUAL_PRIORITY'
    return 'NOT_ARMED'  # unconditional no hardware authorization
