"""Teach & Repeat v1: recorded commands + local visual matching. No AI/LKA.
Time is a prior, not a measured pose; ambiguous/rejected observations stop.
"""
import bisect, json, math
from pathlib import Path
import cv2
import numpy as np

MAX_GAP=.45
# Offline import only: bounded timing uncertainty; live watchdog unchanged.
IMPORT_MAX_GAP=.65
MAX_AGE=1.50
MIN_MATCH=.58  # initial heuristic, not a calibrated safety metric
CLOSE_MATCH=.70

def read_rows(path):
    with path.open(encoding='utf-8-sig') as f:
        for line in f:
            if line.strip():
                d=json.loads(line)
                if not isinstance(d,dict): raise ValueError('JSONL không hợp lệ')
                yield d

def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def descriptor(rgb, polygon=None):
    if rgb.shape!=(240,320,3): raise ValueError('Camera cần đúng 320 x 240')
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    if polygon is not None:
        gray=gray.copy();cv2.fillPoly(gray,[polygon],0)
    a=cv2.resize(gray,(64,48),interpolation=cv2.INTER_AREA).astype(np.float32)
    # Fixed crop omits top border and lowest 15% (body/hood).
    a=a[5:40,3:61]; a-=a.mean(); n=float(np.linalg.norm(a))
    if n<100: raise ValueError('Ảnh quá ít tương phản')
    return (a/n).reshape(-1)

class Route:
    def __init__(self, folder):
        self.folder=Path(folder).resolve(); f=self.folder
        summary=read_json(f/'summary.json'); self.metadata=read_json(f/'metadata.json')
        if summary.get('error') or summary.get('queue_dropped',0) or summary.get('unsaved',0): raise ValueError('Phiên ghi lỗi/thiếu ảnh, hãy dạy lại')
        if self.metadata.get('clock')!='laptop_monotonic_receive': raise ValueError('Clock phiên không tương thích')
        frames=[]
        for r in read_rows(f/'frames.jsonl'):
            t=float(r['monotonic_receive_s']); p=(f/r['image']).resolve()
            if not math.isfinite(t) or (frames and t<=frames[-1][0]) or f not in p.parents or not p.is_file(): raise ValueError('Frame thiếu hoặc timestamp sai')
            frames.append((t,p))
        if len(frames)<10 or summary.get('saved')!=len(frames): raise ValueError('Phiên chưa ghi xong')
        cmd=[]; slow=[]; watchdog_stops=0; previous_receive=None
        for r in read_rows(f/'cyd_status.jsonl'):
            s=r.get('status') or {};t=float(r['receive_s']);q=float(r['request_start_s'])
            if not math.isfinite(t) or not math.isfinite(q) or not 0<=t-q<=IMPORT_MAX_GAP: raise ValueError('Telemetry CYD quá chậm hoặc sai clock (>650ms)')
            if previous_receive is not None and q<previous_receive: raise ValueError('Request CYD không đúng thứ tự')
            previous_receive=t
            if t-q>MAX_GAP:slow.append(len(cmd))
            # Receive timestamp is not actuator time; preserve recorded ordering.
            a,b=s.get('manual_left'),s.get('manual_right')
            valid=(s.get('control_mode')=='MANUAL' and s.get('command_valid') is True and s.get('ecu_online') is True and (s.get('control_source') in ('CYD_JOYSTICK','CYD_STOP') or (s.get('control_source')=='MANUAL_WATCHDOG_STOP' and (a,b)==(0,0))) and type(a) is int and type(b) is int and -50<=a<=0 and -50<=b<=0)
            if cmd and t<=cmd[-1][0]: raise ValueError('Timestamp CYD không tăng')
            cmd.append((t,(a,b) if valid else None))
            if valid and s.get('control_source')=='MANUAL_WATCHDOG_STOP':watchdog_stops+=1
        # A valid snapshot may capture a transition even after a slow HTTP request.
        # Keep its recorded receive timestamp/PWM; never invent missing commands.
        # Reject invalid data and excessive gaps within the driven interval below.
        self.slow_count=len(slow);self.watchdog_stops=watchdog_stops
        self.max_rtt_gap=max((b[0]-a[0] for a,b in zip(cmd,cmd[1:])),default=0.)
        moving=[i for i,(_,p) in enumerate(cmd) if p is not None and p!=(0,0)]
        if not moving: raise ValueError('Không có lệnh tiến MANUAL hợp lệ; kiểm tra CYD khi dạy')
        first,last=moving[0],moving[-1]
        if first==0 or last+1>=len(cmd) or cmd[first-1][1]!=(0,0) or cmd[last+1][1]!=(0,0): raise ValueError('Cần ghi lúc xe đứng yên trước và sau một vòng')
        seg=cmd[first:last+2]; start=seg[0][0];end=seg[-1][0]
        if end-start<3 or any(p is None for _,p in seg) or any(cmd[i][0]-cmd[i-1][0]>IMPORT_MAX_GAP for i in range(first,last+2)): raise ValueError('Mất telemetry hoặc có lệnh không hợp lệ trong vòng')
        if frames[0][0]>start or frames[-1][0]<end: raise ValueError('Ảnh không phủ toàn bộ vòng')
        self.duration=end-start;self.times=[t-start for t,_ in seg[:-1]];self.pwm=[p for _,p in seg[:-1]]
        self.pause_s=sum(b[0]-a[0] for a,b in zip(seg,seg[1:]) if a[1]==(0,0))
        self.polygon=None
        body=self.metadata.get('body_mask') or {}
        poly=body.get('polygon')
        if poly and not body.get('no_body'):
            arr=np.asarray(poly,dtype=float)
            if arr.ndim!=2 or arr.shape[1]!=2 or len(arr)<3 or not np.isfinite(arr).all(): raise ValueError('Mask thân xe sai')
            if arr.min()>=0 and arr.max()<=1: arr*=np.array([319,239])
            self.polygon=np.rint(arr).astype(np.int32)
        selected=[(t,p) for t,p in frames if start-.25<=t<=end+.25]
        if any(b[0]-a[0]>MAX_GAP for a,b in zip(selected,selected[1:])): raise ValueError('Ảnh bị gián đoạn trong vòng')
        ts=[];ds=[]
        # One reference every ~0.15 s; do not invent metric waypoints.
        for t,p in selected:
            if ts and t-start-ts[-1]<.15:continue
            im=cv2.imread(str(p));
            if im is None: raise ValueError('Không đọc được '+p.name)
            ds.append(descriptor(cv2.cvtColor(im,cv2.COLOR_BGR2RGB),self.polygon));ts.append(t-start)
        self.ref_t=np.array(ts); self.refs=np.stack(ds)
        self.start_i=int(np.argmin(abs(self.ref_t)))
        self.end_i=int(np.argmin(abs(self.ref_t-self.duration)))
        self.closure=float(self.refs[self.start_i]@self.refs[self.end_i])
    def pwm_at(self, phase):return self.pwm[max(0,bisect.bisect_right(self.times,phase)-1)]
    def locate(self, d):
        scores=self.refs@d
        j=int(np.argmax(scores))
        return float(self.ref_t[j]),float(scores[j])
    def match(self, d, center, window=.65):
        ii=np.flatnonzero(abs(self.ref_t-center)<=window)
        if not len(ii): raise ValueError('Không có mốc ảnh tương ứng')
        scores=self.refs[ii]@d
        # Small preference for temporal prior where repeated images are similar.
        j=int(np.argmax(scores-.08*abs(self.ref_t[ii]-center)))
        return float(self.ref_t[ii[j]]),float(scores[j])
    def start_match(self,d):return float(self.refs[self.start_i]@d)

class Follower:
    def __init__(self,route):self.route=route;self.phase=0.;self.laps=0;self.last=None;self.score=0.;self.last_frame=None;self.last_ref=None;self.still_since=None
    def step(self,d,now):
        if self.last is None:
            self.phase,self.score=self.route.locate(d)
            self.last=now;self.last_ref=d;self.still_since=now
            return self.route.pwm_at(self.phase)
        dt=now-self.last
        if dt<=0: return self.route.pwm_at(self.phase)
        if dt>MAX_GAP: dt=MAX_GAP
        self.last=now
        if float(self.last_ref@d)<.998: self.still_since=now;self.last_ref=d
        expected=min(self.route.duration,self.phase+dt)
        matched,self.score=self.route.match(d,expected)
        if self.score<MIN_MATCH:
            self.phase=expected
        else:
            adjust=float(np.clip(.35*(matched-expected),-.35*dt,.35*dt))
            self.phase=min(self.route.duration,self.phase+dt+adjust)
        if self.phase>=self.route.duration:
            self.laps+=1;self.phase=0.
        return self.route.pwm_at(self.phase)
