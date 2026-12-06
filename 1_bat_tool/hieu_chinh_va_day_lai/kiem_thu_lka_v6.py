"""Deterministic geometry and virtual command regression tests, no motor I/O."""
import math
import numpy as np
import cv2
from .hinh_anh.lan_cong_v6 import trace,select,curve,arc,pixel,clean
from .hinh_anh.dieu_khien_lka_v6 import LKA
from .hinh_anh.buoc_chuyen_dong_v6 import BuocCucBo
from .hinh_anh.bev_theo_cm import tao_cau_hinh

def lane(x=0,state='FULL'):
    return {'state':state,'path_cm':[[x,float(z)] for z in range(8,61,2)],'mask_confirmed':True,'curve':{'huong':'STRAIGHT'},'envelope':{'state':'PREVIEW_ONLY'}}
def lost():return {**lane(),'state':'LOST','path_cm':[],'envelope':{'state':'UNKNOWN'}}
def step(a,b,d=(0,1),theta=0):return {'valid':True,'stamp':b,'from_stamp':a,'delta_cm':list(d),'theta_rad':theta}

def run():
    n=0
    def check(ok):
        nonlocal n
        assert ok, f'Test {n+1} failed';n+=1
    cv2.setNumThreads(1)
    for sign in [-1,1]:
        m=np.zeros((240,320),np.uint8);z=np.linspace(8,22,15);q=np.c_[z*0,z];th=np.linspace(0,np.pi/2,45)[1:];q=np.vstack((q,np.c_[sign*30*(1-np.cos(th)),22+30*np.sin(th)]));t=np.gradient(q,axis=0);t/=np.linalg.norm(t,axis=1)[:,None];normal=np.c_[t[:,1],-t[:,0]]
        for side in [-1,1]:
            b=q+13.5*side*normal;cv2.polylines(m,[np.array([pixel(p) for p in b],np.int32)],False,255,5)
        s=select(trace(m));check(s is not None);check(s[2]=='FULL');check(curve(s[0])['huong']==('LEFT' if sign<0 else 'RIGHT'));check(arc(s[0])[-1]>45);check(abs(s[0][-1,0])>25)
    for state in ['FULL','LEFT_ONLY','RIGHT_ONLY']:
        c=LKA()
        for i in range(25):p=c.update(lane(0,state),1+i*.05)
        check(p['left']==p['right']<0 and not p['enabled_hardware']);check(p['reason']==('VIRTUAL_TWO' if state=='FULL' else 'VIRTUAL_ONE'))
    for x in [-5,5]:
        c=LKA()
        for i in range(25):p=c.update(lane(x),1+i*.05)
        check(p['right']<p['left'] if x<0 else p['left']<p['right'])
    c=LKA();p=c.update(lane(),1.);check(p['left']<0)
    p=c.update(lost(),1.1,step=step(1.,1.1));check(p['reason']=='VIRTUAL_MEMORY' and p['left']<0);check(abs(p['control_path_cm'][0][1]-7)<.01)
    p=c.update(lost(),1.2,step=step(1.1,1.2));check(p['reason']=='VIRTUAL_MEMORY')
    p=c.update(lost(),1.3,step=step(1.2,1.3));check(p['reason']=='VIRTUAL_MEMORY')
    p=c.update(lost(),1.4,step=step(1.3,1.4));check(p['left']==0)
    for st in [None,step(.9,1.1),step(1.,1.1,(0,5)),step(1.,1.1,theta=.2)]:
        c=LKA();c.update(lane(),1.);p=c.update(lost(),1.1,step=st);check(p['left']==0 and not p['enabled_hardware'])
    c=LKA();c.update(lane(),1.);check(c.update(lost(),1.1,.16,step=step(1.,1.1))['reason']=='STALE')
    c=LKA();check(c.update({**lane(),'mask_confirmed':False},1.)['reason']=='BODY_MASK_NOT_CONFIRMED')
    c=LKA();check(c.update({**lane(),'envelope':{'state':'RISK'}},1.)['reason']=='FOOTPRINT_RISK')
    check(clean([[0,5],[0,60]]) is None)
    # Ground-plane translation by 3 px = 1 cm in the affine calibration.
    cfg=tao_cau_hinh([[100,60],[220,60],[220,180],[100,180]],(320,240),40,40,20)
    g=np.zeros((240,320),np.uint8)
    for x in (115,145,175,205):
        for y in (75,100,125,150):cv2.rectangle(g,(x,y),(x+5,y+9),255,-1)
    im=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR);g2=cv2.warpAffine(g,np.float32([[1,0,0],[0,1,3]]),(320,240));im2=cv2.cvtColor(g2,cv2.COLOR_GRAY2BGR);roi=np.full_like(g,255)
    b=BuocCucBo();b.update(im,g,roi,cfg,1.,match=False);r=b.update(im2,g2,roi,cfg,1.1);check(r['valid']);check(abs(r['delta_cm'][1]-1)<.12)
    r=b.update(im2,g2,roi,cfg,2.);check(not r['valid'])
    print('V6 PASS:',n);return n
if __name__=='__main__':run()
