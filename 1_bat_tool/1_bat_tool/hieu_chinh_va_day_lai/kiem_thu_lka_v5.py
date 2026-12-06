from .hinh_anh.dieu_khien_lka_v5 import LKA,gate_telemetry,GOI_Y_MASK
from .hinh_anh.lan_metric_v4 import mask_than

def lane(x=0,state='FULL',bend='STRAIGHT',risk='PREVIEW_ONLY'):
    return {'state':state,'path_cm':[[x,float(z)] for z in range(8,61,2)],'mask_confirmed':True,'curve':{'huong':bend},'envelope':{'state':risk}}

def run():
    n=0
    def check(ok):
        nonlocal n
        assert ok;n+=1
    def settle(a):
        c=LKA()
        for i in range(50):p=c.update(a,1+i*.05)
        return p
    p=settle(lane());check(p['left']==p['right']==-31);check(p['estimated_speed_cm_s']==16.67)
    p=settle(lane(9,bend='RIGHT'));check(p['left']<p['right']<0)
    p=settle(lane(-9,bend='LEFT'));check(p['right']<p['left']<0)
    for state in ['LEFT_ONLY','RIGHT_ONLY']:
        p=settle(lane(3,state));check(-31<=p['left']<0 and -31<=p['right']<0 and p['reason']=='VIRTUAL_ONE')
    c=LKA();a=lane();p=c.update(a,1);check(p['left']==-4 and p['right']==-4);p2=c.update(a,1);check(p==p2)
    p=c.update(a,1.05);check(abs(p['left']-p2['left'])<=4)
    for reason,changes in [('NO_PATH',{'state':'LOST'}),('BODY_MASK_NOT_CONFIRMED',{'mask_confirmed':False}),('FOOTPRINT_RISK',{'envelope':{'state':'RISK'}}),('CURVATURE_UNKNOWN',{'curve':{'huong':'UNKNOWN'}}),('INVALID_PATH',{'path_cm':[[0,float('nan')]]*8}),('NEAR_PATH_UNOBSERVED',{'path_cm':[[0,z] for z in range(30,61,2)]})]:
        c=LKA();c.update(a,1);p=c.update({**a,**changes},1.05);check(p['left']==p['right']==0 and p['reason']==reason and not p['enabled_hardware'])
    c=LKA();c.update(a,1);p=c.update(a,1.05,.16);check(p['reason']=='STALE' and p['left']==p['right']==0)
    c=LKA();c.update(a,1);p=c.update(a,.99);check(p['reason']=='TIME_REVERSED')
    c=LKA();c.update(a,1);p=c.update(a,2);check(p['left']==-4 and p['right']==-4)
    check(gate_telemetry({},None,None)=='NO_FRESH_CYD');check(gate_telemetry({},dict(ecu_online=True,radar_clear=False),.1)=='RADAR_INVALID');safe=dict(ecu_online=True,radar_clear=False,radar_left_cm=60,radar_right_cm=65,radar_center_cm=43);check(gate_telemetry({},{**safe,'control_mode':'MANUAL'},.1)=='MANUAL_PRIORITY');check(gate_telemetry({},{**safe,'control_mode':'AUTO'},.1)=='NOT_ARMED');check(gate_telemetry({},{**safe,'radar_center_cm':10},.1)=='RADAR_NEAR_15CM');check(gate_telemetry({},{**safe,'radar_center_cm':999},.1)=='RADAR_INVALID')
    mask=mask_than((320,240),GOI_Y_MASK);check(mask[239,160]==0 and mask[100,160]==255 and (mask==0).mean()<.35)
    print('PASS:',n);return n
if __name__=='__main__':run()
