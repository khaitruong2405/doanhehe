"""CYD v3 AUTO transport. Only physical/Web CYD AUTO can start motion."""
import http.client, ipaddress, json, threading, time, re
from pathlib import Path
from .lo_trinh import Follower, descriptor, MAX_AGE, CLOSE_MATCH
from .lka_assist import blend_lka

ROOT=Path(__file__).resolve().parents[1]

def load_pairing_key(root=ROOT):
    try:
        token=json.loads((Path(root)/'config/gateway.local.json').read_text(encoding='utf-8-sig'))['token']
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError('Thiếu khóa CYD: kiểm tra config/gateway.local.json') from None
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-fA-F]{64}',token):
        raise ValueError('Khóa CYD sai định dạng trong config/gateway.local.json')
    return token

def manual_problem(s):
    if s.get('ecu_online') is not True:return 'ECU offline: kiểm tra STM32/UART'
    if s.get('requested_mode')!='MANUAL':return 'CYD requested_mode='+str(s.get('requested_mode'))+'; chọn MANUAL trên CYD'
    if s.get('control_mode')!='MANUAL':return 'CYD control_mode='+str(s.get('control_mode'))+'; chưa ở MANUAL thực tế'
    if s.get('command_valid') is not True:return 'CYD command_valid=false/thiếu; cần STOP từ Web CYD'
    if (s.get('manual_left'),s.get('manual_right'))!=(0,0):return 'CYD PWM MANUAL chưa về 0/0: '+str((s.get('manual_left'),s.get('manual_right')))
    return None

class CYD:
    def __init__(self,ip,root=None):
        a=ipaddress.IPv4Address(ip)
        if not any(a in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('IP CYD phải là mạng nội bộ')
        self.ip=str(a);self.seq=0;self.root=ROOT if root is None else Path(root);self._key=None
    def request(self,method,path,data=None):
        c=http.client.HTTPConnection(self.ip,80,timeout=.80)
        try:
            headers={'Content-Type':'application/json','Connection':'close'}
            if method=='POST' and path=='/api/server/lane':
                if self._key is None:self._key=load_pairing_key(self.root)
                headers['X-ADAS-Key']=self._key
            c.request(method,path,body=json.dumps(data) if data is not None else None,headers=headers)
            r=c.getresponse(); raw=r.read(16385)
            if r.status==403 and method=='POST':raise OSError('CYD HTTP 403: khóa pairing không khớp firmware đang nạp')
            if r.status!=200 or len(raw)>16384: raise OSError(f'CYD {method} {path}: HTTP {r.status}')
            obj=json.loads(raw)
            if not isinstance(obj,dict) or obj.get('ok') is not True: raise ValueError('CYD response lỗi')
            return obj
        finally:c.close()
    def status(self):
        s=self.request('GET','/api/car/status')
        if s.get('firmware_version')!='cyd-adas-v3.0-auto-web' or type(s.get('auto_epoch')) is not int:raise ValueError('Firmware CYD không đúng giao thức v3')
        return s
    def send(self,enabled,epoch,pwm):
        if self.seq>=4294967295:raise ValueError('Sequence hết dải')
        self.seq+=1
        l,r=pwm if enabled else (0,0)
        if any(type(x) is not int or not -50<=x<=0 for x in (l,r)):raise ValueError('PWM ngoài giao thức Teach & Repeat')
        q=self.request('POST','/api/server/lane',{'protocol':1,'enabled':enabled,'sequence':self.seq,'auto_epoch':epoch,'left':l,'right':r})
        stored=q.get('stored_sequence')
        if type(stored) is not int or not 0<=stored<=4294967295:raise ValueError('CYD sequence lỗi')
        sent=self.seq;self.seq=max(sent,stored)
        if q.get('accepted') is not True or q.get('stored_enabled') is not enabled or (q.get('stored_left'),q.get('stored_right'))!=(l,r) or (enabled and stored!=sent):
            reason = q.get('reason', 'MISSING_REASON')
            if q.get('accepted') is True:
                reason = 'ACK_MISMATCH'
            raise ValueError(
                f"CYD từ chối lệnh: {reason}; "
                f"seq={sent}/{stored}; epoch={epoch}; "
                f"PWM gửi={l}/{r}, lưu={q.get('stored_left')}/{q.get('stored_right')}"
            )

class Runner:
    def __init__(self,route,ip,frame,report,client=None,lka_enabled=None,lka_pwm=None):
        self.route=route;self.client=client or CYD(ip);self.frame=frame;self.report=report;self.lka_enabled=lka_enabled or (lambda: True);self.lka_pwm=lka_pwm or (lambda: None);self.stop_event=threading.Event();self.thread=threading.Thread(target=self.run,daemon=True);self.active=False;self.last_rgb=None
    def fresh(self):
        rgb,t=self.frame()
        if rgb is None or not 0<=time.monotonic()-t<=MAX_AGE:raise ValueError('Mất camera hoặc ảnh cũ')
        self.last_rgb=rgb
        return descriptor(rgb,self.route.polygon),t
    def run(self):
        c=self.client;epoch=0;attempted=False;reason='Đã STOP';f=Follower(self.route)
        try:
            s=c.status();epoch=s['auto_epoch']
            if s.get('ecu_online') is not True:raise ValueError('ECU offline')
            if s.get('command_valid') is not True:raise ValueError('CYD command_valid=false/thiếu; cần STOP từ CYD')
            d,_=self.fresh()
            phase0,score=self.route.locate(d)
            if s.get('requested_mode')=='AUTO' and s.get('control_mode')=='AUTO':
                self.active=True
                self.report(f'AUTO | Khớp mốc {phase0:.1f}s ({score:.2f})',0,phase0,(0,0),score)
            else:
                c.send(False,epoch,(0,0)) # sync sequence while stopped/manual; no mode change
                self.report(f'READY | Nhấn AUTO trên CYD (mốc {phase0:.1f}s)',0,phase0,(0,0),score)
            last_stamp=None;last_pwm=None;net_errs=0
            while not self.stop_event.is_set():
                tick=time.monotonic()
                try:
                    s=c.status()
                    net_errs=0
                except (TimeoutError, OSError):
                    net_errs+=1
                    if net_errs>=5:raise
                    self.stop_event.wait(.05);continue
                mode=s.get('control_mode');req=s.get('requested_mode');motion=s.get('motion_state');ep=s['auto_epoch']
                if s.get('ecu_online') is not True or s.get('command_valid') is not True:raise ValueError('ECU offline/lệnh không hợp lệ')
                if not self.active and req=='MANUAL' and mode=='MANUAL':
                    epoch=ep
                    self.stop_event.wait(.10);continue
                if req!='AUTO' or mode!='AUTO' or motion not in ('AUTO_WAIT_GUIDANCE','AUTO_COMMAND_FRESH') or s.get('auto_stop_reason')!='NONE':
                    self.active=False
                    self.report(f'CHỜ CYD AUTO ({mode}/{motion})',f.laps,f.phase,(0,0),f.score)
                    self.stop_event.wait(.10);continue
                if not self.active:
                    epoch=ep;self.active=True
                elif ep!=epoch:
                    epoch=ep
                d,stamp=self.fresh()
                if stamp!=last_stamp:
                    route_pwm=f.step(d,time.monotonic());last_stamp=stamp
                    target_pwm=route_pwm
                    if self.lka_enabled() and route_pwm!=(0,0):
                        v6=self.lka_pwm()
                        if isinstance(v6,dict):
                            curv=abs(v6.get('curvature') or 0.0)
                            sharp=(curv>=0.015) or bool(v6.get('risk'))
                            max_diff=6 if sharp else 3
                            diff=max(-max_diff,min(max_diff,(v6['left']-v6['right'])//2))
                            slow=2 if sharp else 0
                            base_l=min(0,route_pwm[0]+slow);base_r=min(0,route_pwm[1]+slow)
                            target_pwm=(max(-50,min(0,base_l+diff)),max(-50,min(0,base_r-diff)))
                    if last_pwm is None:
                        last_pwm=target_pwm
                    else:
                        dl=max(-3,min(3,target_pwm[0]-last_pwm[0]))
                        dr=max(-3,min(3,target_pwm[1]-last_pwm[1]))
                        last_pwm=(last_pwm[0]+dl,last_pwm[1]+dr)
                if self.stop_event.is_set():break
                # Do not send when GUI frame became stale while preparing the command.
                if time.monotonic()-stamp>MAX_AGE:raise ValueError('Ảnh quá hạn trước gửi PWM')
                attempted=True
                try:
                    c.send(True,epoch,last_pwm)
                    net_errs=0
                except ValueError:
                    self.stop_event.wait(.05);continue
                except (TimeoutError, OSError):
                    net_errs+=1
                    if net_errs>=5:raise
                    self.stop_event.wait(.05);continue
                self.report('AUTO | Teach & Repeat',f.laps,f.phase,last_pwm,f.score)
                self.stop_event.wait(max(.01,.05-(time.monotonic()-tick)))
        except Exception as e:reason='STOP | '+str(e)
        finally:
            if attempted or self.active:
                try:c.send(False,epoch,(0,0))
                except Exception:reason+=' | Không xác nhận STOP HTTP; watchdog CYD'
            self.active=False;self.report(reason, f.laps,f.phase,(0,0),None)
