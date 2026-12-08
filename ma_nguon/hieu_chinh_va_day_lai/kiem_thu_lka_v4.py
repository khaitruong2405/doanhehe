import cv2
import numpy as np
from .hinh_anh.bev_theo_cm import tao_cau_hinh,pixel
from .hinh_anh.lan_metric_v4 import analyze,mask_than,MocVach

def run():
    cfg=tao_cau_hinh([(129.5,104),(189.5,104),(189.5,194),(129.5,194)],(320,240),20,30,15)
    roi={'tong':[[0,0],[1,0],[1,1],[0,1]]}
    body={'size':[320,240],'polygon':[],'no_body':True}
    def synth(mode,bend):
        im=np.full((240,320,3),35,np.uint8)
        for side in [-1,1]:
            if (mode=='left' and side==1) or (mode=='right' and side==-1) or mode=='lost':continue
            for j in range(4):
                zz=np.arange(7+j*17,17+j*17,.3) if side==-1 else np.arange(5+j*17,22+j*17,.3)
                pts=np.array([pixel((side*13.5+bend*max(0,z-18)**2,z)) for z in zz],np.int32)
                cv2.polylines(im,[pts],False,(225,225,225),5)
        return im
    count=0
    for mode,expected in [('both','FULL'),('left','LEFT_ONLY'),('right','RIGHT_ONLY'),('lost','LOST')]:
        for bend,dr in [(0,'STRAIGHT'),(.008,'RIGHT'),(-.008,'LEFT')]:
            _,r=analyze(synth(mode,bend),roi,cfg,body)
            assert r['state']==expected,(mode,bend,r['state'])
            assert r['curve']['huong']==('UNKNOWN' if mode=='lost' else dr)
            p=r['virtual_pwm'];assert p['enabled_hardware'] is False
            assert (p['left']>0 and p['right']>0) if mode!='lost' else (p['left']==0 and p['right']==0)
            count+=1
    _,r=analyze(synth('both',0),roi,cfg,None)
    assert r['virtual_pwm']['reason']=='BODY_MASK_NOT_CONFIRMED';count+=1
    _,r=analyze(synth('both',0),roi,cfg,body,.4)
    assert r['virtual_pwm']['reason']=='STALE';count+=1
    poly={'size':[320,240],'polygon':[[.2,.9],[.8,.9],[.8,1],[.2,1]],'no_body':False}
    m=mask_than((320,240),poly);assert m[239,160]==0 and m[200,160]==255;count+=1
    t=MocVach();v={'state':'OK','measurement_stamp':1.,'x_cm':0,'z_cm':0,'yaw_deg':0}
    first=t.update([{'x_cm':-13.5,'z_cm':30}],v,1.)
    v.update(measurement_stamp=1.1,z_cm=2)
    second=t.update([{'x_cm':-13.5,'z_cm':28}],v,1.1)
    assert first[0]['track_id']==second[0]['track_id'];count+=1
    assert t.update([],{'state':'LOST'},1.2)==[];count+=1
    print('Synthetic checks PASS:',count)
    return count
if __name__=='__main__':run()
