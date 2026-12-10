"""Screen replay / bench test. No metric calibration, no safety overrides."""
import math, threading, time
from pathlib import Path
import cv2
import numpy as np
from tool02_lo_trinh.cyd import CYD, load_pairing_key


def analyze(rgb):
    """Conservative perspective-image lane estimate, independent of mat BEV."""
    h,w=rgb.shape[:2]; near=.88*(h-1); far=.62*(h-1)
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    edges=cv2.Canny(cv2.GaussianBlur(gray,(5,5),0),40,110)
    roi=np.zeros_like(gray)
    cv2.fillConvexPoly(roi,np.array([[.06*w,.96*h],[.36*w,.48*h],[.64*w,.48*h],[.94*w,.96*h]],np.int32),255)
    edges=cv2.bitwise_and(edges,roi)
    # Prefer thin bright lane paint over road texture and guardrails.
    light=cv2.cvtColor(rgb,cv2.COLOR_RGB2HLS)[:,:,1]
    white=cv2.dilate((light>=150).astype(np.uint8)*255,np.ones((5,5),np.uint8))
    support=cv2.bitwise_and(edges,white)
    lines=cv2.HoughLinesP(support,1,np.pi/180,12,minLineLength=max(10,h//12),maxLineGap=8)
    groups=[[],[]]
    if lines is not None:
        # OpenCV builds may return (N,1,4), (N,4), or a single (4,) segment.
        segments=np.asarray(lines)
        if segments.size and (segments.ndim not in (1,2,3) or segments.shape[-1]!=4):
            raise ValueError(f'HoughLinesP: unexpected shape {segments.shape}')
        for x1,y1,x2,y2 in segments.reshape(-1,4):
            dy=float(y2-y1); dx=float(x2-x1)
            if abs(dy)<7:continue
            slope=dx/dy
            if not .22<=abs(slope)<=3:continue
            xn=x1+slope*(near-y1); xf=x1+slope*(far-y1)
            side=0 if slope<0 else 1
            if side==0 and not (.03*w<xn<.52*w and .17*w<xf<.65*w):continue
            if side==1 and not (.48*w<xn<.97*w and .35*w<xf<.83*w):continue
            if max(y1,y2)<.66*h:continue
            groups[side].append((xn,xf,math.hypot(dx,dy)))
    def pick(g):
        if not g:return None
        # Choose a coherent cluster; weighted average of supporting segments.
        clusters=[[p for p in g if abs(p[0]-q[0])<.055*w and abs(p[1]-q[1])<.045*w] for q in g]
        best=max(clusters,key=lambda c:sum(p[2] for p in c))
        if sum(p[2] for p in best)<.14*h:return None
        return np.average(np.array(best)[:,:2],axis=0,weights=np.array(best)[:,2])
    l,r=map(pick,groups); overlay=rgb.copy(); pwm=(0,0); valid=False; steer=0.
    if l is not None and r is not None:
        nw=r[0]-l[0]; fw=r[1]-l[1]
        cn=(l[0]+r[0])/2; cf=(l[1]+r[1])/2
        valid=bool(.20*w<nw<.85*w and .07*w<fw<.65*nw+0.12*w and abs(cn-w/2)<.22*w and abs(cf-cn)<.22*w)
        if valid:
            steer=float(np.clip(2.4*(cn-w/2)/w+3.0*(cf-cn)/w,-1,1))
            # Negative = forward. Right correction -> left wheel faster.
            delta=round(7*steer);pwm=(-25 if delta>=0 else -25-delta,-25+delta if delta>=0 else -25)
            for a,color in ((l,(45,235,85)),(r,(45,235,85))):
                cv2.line(overlay,(round(a[0]),round(near)),(round(a[1]),round(far)),color,2)
            cv2.line(overlay,(round(cn),round(near)),(round(cf),round(far)),(255,220,30),2)
    cv2.putText(overlay,('LANE OK' if valid else 'LANE LOST')+f'  PWM {pwm[0]}/{pwm[1]}',(5,15),cv2.FONT_HERSHEY_SIMPLEX,.36,(50,240,80) if valid else (255,75,65),1,cv2.LINE_AA)
    return overlay,edges,valid,pwm,steer


def status_auto(s):
    return (s.get('ecu_online') is True and s.get('command_valid') is True and
            s.get('requested_mode')=='AUTO' and s.get('control_mode')=='AUTO' and
            s.get('motion_state') in ('AUTO_WAIT_GUIDANCE','AUTO_COMMAND_FRESH') and s.get('auto_stop_reason')=='NONE')


class Bench:
    """Explicit laptop START; reuse CYD AUTO transport, never bypass interlocks."""
    def __init__(self,ip,root,client=None,observation=None):
        self.client=client or CYD(ip,Path(root)/'mang_chung');self.stop_event=threading.Event()
        self.lock=threading.Lock();self.observation=observation;self.msg='Đang kiểm tra CYD';self.ack=(0,0)
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def update(self,stamp,pwm,valid):
        with self.lock:self.observation=(stamp,pwm,valid)
    def read(self):
        with self.lock:return self.msg,self.ack
    def report(self,msg,ack=(0,0)):
        with self.lock:self.msg=msg;self.ack=ack
    def fresh(self):
        with self.lock:o=self.observation
        if o is None or not o[2] or not 0<=time.monotonic()-o[0]<=.35:raise ValueError('Mất làn hoặc ảnh quá hạn')
        if any(type(x) is not int or not -25<=x<=0 for x in o[1]):raise ValueError('PWM không hợp lệ')
        return o[1]
    def stop(self):self.stop_event.set()
    def run(self):
        c=self.client;epoch=0;owned=False;reason='STOP';start_requested=False;expected_epoch=None
        try:
            s=c.status();epoch=s['auto_epoch']
            if s.get('ecu_online') is not True or s.get('command_valid') is not True:raise ValueError('ECU offline / lệnh không hợp lệ')
            if (s.get('manual_left'),s.get('manual_right'))!=(0,0):raise ValueError('Có lệnh điều khiển khác; không giành quyền')
            self.fresh()
            if self.stop_event.is_set():return
            # Authenticate zero PWM before requesting a new control session.
            c.send(False,epoch,(0,0));owned=True
            # Revoke previous AUTO session, including an already active AUTO.
            control_id=int(time.time()*1000)
            c.request('POST','/api/car/control',{'stop':1,'id':control_id})
            s=c.status()
            if not (s.get('ecu_online') is True and s.get('command_valid') is True and s.get('requested_mode')=='MANUAL' and s.get('control_mode')=='MANUAL' and (s.get('manual_left'),s.get('manual_right'))==(0,0)):
                raise ValueError('CYD chưa xác nhận STOP / có điều khiển khác')
            epoch=s['auto_epoch'];start_epoch=epoch;expected_epoch=(epoch+1)&0xffffffff
            if self.stop_event.is_set():return
            self.fresh()
            start_requested=True
            c.request('POST','/api/car/control',{'mode':1,'speed':0,'dir':0,'id':max(control_id+1,int(time.time()*1000))})
            deadline=time.monotonic()+1.5
            while not self.stop_event.is_set():
                s=c.status()
                if status_auto(s) and s['auto_epoch']==expected_epoch:
                    epoch=s['auto_epoch'];break
                if time.monotonic()>deadline:raise ValueError('CYD không xác nhận phiên mới')
                self.stop_event.wait(.04)
            else:return
            deadline=time.monotonic()+20;prev=(0,0)
            while not self.stop_event.is_set():
                if time.monotonic()>deadline:raise ValueError('Hết thời gian thử')
                t=time.monotonic();s=c.status()
                if self.stop_event.is_set():break
                if not status_auto(s) or s['auto_epoch']!=epoch:raise ValueError('CYD dừng / đổi mode: '+str(s.get('auto_stop_reason')))
                target=self.fresh()
                pwm=tuple(int(a+max(-5,min(5,b-a))) for a,b in zip(prev,target))
                if self.stop_event.is_set():break
                c.send(True,epoch,pwm);prev=pwm
                self.report('SIM TEST — CYD xác nhận lệnh, không phải PWM đo',pwm)
                self.stop_event.wait(max(.01,.10-(time.monotonic()-t)))
        except Exception as e:reason='STOP — '+str(e)
        finally:
            if owned:
                try:c.send(False,epoch,(0,0))
                except Exception:reason+=' | STOP lane chưa xác nhận; watchdog CYD'
                if start_requested:
                    try:
                        # Do not issue a mode change after another controller took over.
                        s=c.status()
                        if s.get('control_mode')=='AUTO' and s.get('auto_epoch')==expected_epoch:
                            c.request('POST','/api/car/control',{'stop':1,'id':int(time.time()*1000)})
                    except Exception:reason+=' | STOP mode chưa xác nhận; watchdog CYD'
            self.report(reason)


class YoloPreview:
    """Latest-frame worker; result displayed on its own source frame."""
    def __init__(self,model):
        self.model=str(model);self.lock=threading.Lock();self.pending=None;self.result=None
        self.msg='Đang tải YOLO';self.done=threading.Event();self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def submit(self,rgb,stamp):
        with self.lock:self.pending=(rgb.copy(),stamp)
    def latest(self):
        with self.lock:return self.result,self.msg
    def stop(self):self.done.set()
    def run(self):
        try:
            import torch
            from ultralytics import YOLO
            dev=0 if torch.cuda.is_available() else 'cpu';model=YOLO(self.model)
            while not self.done.is_set():
                with self.lock:p=self.pending;self.pending=None
                if p is None:self.done.wait(.03);continue
                rgb,stamp=p;t=time.monotonic();bgr=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR)
                r=model.predict(bgr,device=dev,conf=.30,verbose=False)[0]
                out=cv2.cvtColor(r.plot(),cv2.COLOR_BGR2RGB)
                with self.lock:self.result=(out,stamp);self.msg=f'YOLO {"GPU" if dev==0 else "CPU"} | {(time.monotonic()-t)*1000:.0f}ms | {len(r.boxes)} đối tượng'
        except Exception as e:
            with self.lock:self.msg='YOLO lỗi: '+str(e)
