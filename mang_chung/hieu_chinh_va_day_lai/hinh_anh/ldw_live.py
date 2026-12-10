"""Tool 01 live-only LDW. No PWM, signal, mode, camera ownership or offline-video input."""
import copy
import ctypes
import http.client
try:
    import winsound
except ImportError:
    winsound = None
import ipaddress
import json
import subprocess
import logging
import threading
import time
import uuid
from pathlib import Path
import numpy as np
from adas_core.device_manager import manager
import cv2
from .lan_metric_v4 import CAR_W, WIDTH
from .lan_cong_v6 import extract
from .bev_theo_cm import TI_LE, chieu
from .. import lan_dashcam
from .lan_metric_v4 import mask_than

LOG=logging.getLogger("tool1.ldw")
FRAME_TTL=.32
SEND_INTERVAL=.15
CONFIRM_FRAMES=3
CONFIRM_TIME=.12
NEAR_MAX_CM=6.
MARGIN_CM=1.5
WIDTH_TOLERANCE=.30
MAX_GAP=.25
ROOT=Path(__file__).resolve().parents[3]

def classify_pairs(pairs,H,cfg):
    """x=0 is calibrated vehicle centre; z=0 is bumper per metric BEV.
    Require several observed pairs near bumper, within calibration depth.
    No extrapolated lane centre, previous-frame path, or single-side inference.
    This is a near-front clearance warning, not a full swept-body guarantee.
    """
    if len(pairs)<3 or float(cfg["near_cm"])>NEAR_MAX_CM:
        return "LOST",None
    a=np.asarray(pairs,dtype=float)
    if a.ndim!=3 or a.shape[1:]!=(2,2) or not np.isfinite(a).all():
        return "LOST",None
    l,vl=chieu(a[:,0,:],H,cfg);r,vr=chieu(a[:,1,:],H,cfg)
    return classify_ground(l,r,vl&vr,cfg)

def classify_ground(l,r,valid,cfg):
    if cfg["near_cm"]>NEAR_MAX_CM:return "LOST",{"reason":"CALIBRATION_NEAR_TOO_FAR","near_cm":cfg["near_cm"]}
    if len(l)<3:return "LOST",{"reason":"INSUFFICIENT_NEAR_PAIRS"}
    z=(l[:,1]+r[:,1])/2
    valid=valid&(np.abs(l[:,1]-r[:,1])<=2.5)&(r[:,0]>l[:,0])
    valid &= (np.minimum(l[:,1],r[:,1])>=max(0.,cfg["near_cm"])-.1)
    valid &= (np.maximum(l[:,1],r[:,1])<=cfg["near_cm"]+cfg["depth_cm"])
    width=r[:,0]-l[:,0]
    valid &= (width>=WIDTH*(1-WIDTH_TOLERANCE))&(width<=WIDTH*(1+WIDTH_TOLERANCE))
    idx=np.flatnonzero(valid)
    if len(idx)<3:return "LOST",{"reason":"PAIR_GEOMETRY_REJECTED","valid_pairs":len(idx)}
    idx=idx[np.argsort(z[idx])]
    if z[idx[0]]>NEAR_MAX_CM:return "LOST",{"reason":"NEAR_EVIDENCE_TOO_FAR","near_cm":float(z[idx[0]])}
    # Two separate rows near the front; reject inconsistent lateral evidence.
    near=idx[z[idx]<=z[idx[0]]+5.]
    if len(near)<2 or np.ptp(z[near])<.5:return "LOST",{"reason":"INSUFFICIENT_NEAR_SPAN","near_cm":float(z[idx[0]])}
    left=-CAR_W/2-l[near,0];right=r[near,0]-CAR_W/2
    lc,rc=float(np.median(left)),float(np.median(right))
    diag={"left_clearance_cm":lc,"right_clearance_cm":rc,"near_cm":float(z[idx[0]]),"width_cm":float(np.median(width[near]))}
    if np.ptp(left)>3. or np.ptp(right)>3.:return "LOST",diag
    # Both observed near samples must agree; no ambiguous both-sides warning.
    if np.all(left<=MARGIN_CM) and np.all(right>MARGIN_CM):return "LEFT",diag
    if np.all(right<=MARGIN_CM) and np.all(left>MARGIN_CM):return "RIGHT",diag
    if np.all(left>MARGIN_CM) and np.all(right>MARGIN_CM):return "OK",diag
    return "LOST",diag

def observed_bev_pairs(mask,cfg):
    """Actual white-mask runs, paired in metric coordinates; no fitted/remembered line.
    Require unique near-ego pair and continuous observed rows; ambiguous rows stay unknown.
    """
    rows=[];previous=None;last_z=None
    lo=max(1.,float(cfg["near_cm"]));hi=float(cfg["near_cm"]+cfg["depth_cm"])
    for z in np.arange(lo,hi+.001,1.):
        y=round(239-z*TI_LE)
        if not 0<=y<mask.shape[0]:continue
        x=np.flatnonzero(mask[y]>0)
        if not len(x):continue
        runs=np.split(x,np.flatnonzero(np.diff(x)>1)+1)
        xx=[(float(np.median(run))-159.5)/TI_LE for run in runs
            if .15<=len(run)/TI_LE<=5.]
        candidates=[]
        for l in xx:
            for r in xx:
                width=r-l
                if not l<0<r or not WIDTH*(1-WIDTH_TOLERANCE)<=width<=WIDTH*(1+WIDTH_TOLERANCE):continue
                centre=(l+r)/2
                if abs(centre)>10.:continue
                if previous is not None:
                    gap=z-last_z
                    if gap>3.5 or max(abs(l-previous[0]),abs(r-previous[1]))>1.5+gap*.45:continue
                cost=abs(width-WIDTH)+.35*abs(centre)
                if previous is not None:cost+=abs(l-previous[0])+abs(r-previous[1])
                candidates.append((cost,l,r))
        candidates.sort()
        if not candidates:
            if previous is not None and z-last_z>3.5:break
            continue
        _,l,r=candidates[0]
        if len(candidates)>1 and candidates[1][0]-candidates[0][0]<1.5:continue
        rows.append(((l,z),(r,z)));previous=(l,r);last_z=z
    return np.asarray(rows,dtype=float).reshape(-1,2,2)

def analyze_frame(image,roi,cfg,body,white):
    if not cfg or body is None:return "LOST",{"reason":"CALIBRATION_REQUIRED"}
    if list(image.size)!=cfg["size"] or body.get("size")!=list(image.size):
        return "LOST",{"reason":"CALIBRATION_SIZE_MISMATCH"}
    frame=cv2.cvtColor(np.asarray(image.convert("RGB")),cv2.COLOR_RGB2BGR)
    _,mask,_,_=extract(frame,roi,cfg,body,white)
    pairs=observed_bev_pairs(mask,cfg)
    state, diag = classify_ground(pairs[:,0],pairs[:,1],np.ones(len(pairs),dtype=bool),cfg)
    diag = dict(diag or {})
    diag["observed_pairs"] = len(pairs)
    diag.setdefault("reason", "GEOMETRY_UNCONFIRMED" if state=="LOST" else "CONFIRMED_GEOMETRY")
    return state,diag

# Perspective ROI LDW for model track; image units, not physical clearance.
# A single visible boundary is evidence of a lane, not proof of departure.
ROI_CENTER_WARN = .10  # fraction of observed lane width; provisional track setting
ROI_WARN_X = .12  # fraction of image width from optical centre; tune on track
ROI_NEAR_FRACTION = .25  # evidence must reach lower quarter of calibrated ROI

def classify_roi_sides(left, right, roi_top, roi_bottom):
    """Each side: (observed x at last supported row, last supported y).
    No extrapolated point, no assumption about the missing side.
    OK means no confirmed warning, not verified safe clearance.
    """
    diag = {"observed_sides": int(left is not None)+int(right is not None),
            "left_x": None if left is None else float(left[0]),
            "right_x": None if right is None else float(right[0])}
    if left is None and right is None:
        return "LOST", dict(diag, reason="NO_LANE")
    near = roi_bottom - ROI_NEAR_FRACTION*(roi_bottom-roi_top)
    left_risk = left is not None and left[1]>=near and left[0]>=.5-ROI_WARN_X
    right_risk = right is not None and right[1]>=near and right[0]<=.5+ROI_WARN_X
    if left_risk and right_risk:
        return "LOST", dict(diag, reason="AMBIGUOUS_BOTH_SIDES")
    if left is not None and right is not None and abs(left[1]-right[1])<1e-6 and left[1]>=near:
        width=right[0]-left[0]
        if .105<=width<=.80:
            offset=(.5-(left[0]+right[0])/2)/width
            diag["offset_ratio"]=float(offset)
            if offset <= -ROI_CENTER_WARN:
                return "LEFT", dict(diag, reason="LANE_CENTER_OFFSET")
            if offset >= ROI_CENTER_WARN:
                return "RIGHT", dict(diag, reason="LANE_CENTER_OFFSET")
    if left_risk:
        return "LEFT", dict(diag, reason="LEFT_NEAR_CENTRE")
    if right_risk:
        return "RIGHT", dict(diag, reason="RIGHT_NEAR_CENTRE")
    return "OK", dict(diag, reason="ONE_SIDE_OBSERVED" if diag["observed_sides"]==1 else "TWO_SIDES_OBSERVED")

def analyze_roi_frame(image, roi, cfg, body, white):
    """Use the same perspective candidates as the existing LDW preview.
    Metric BEV is not a prerequisite; retain optional body mask and ROI.
    """
    frame = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    if body is not None and body.get("size") != list(image.size):
        return "LOST", {"reason":"BODY_MASK_SIZE_MISMATCH"}
    inputs = lan_dashcam.prepare(frame, .44, .74, roi=roi["lan"],
                                 body=mask_than(image.size,body), white_min=white)
    img, _, _, _, _, _, support = inputs
    h,w = img.shape[:2]
    lines = cv2.HoughLinesP(support,1,np.pi/180,9,
                           minLineLength=max(8,round(h*.025)),maxLineGap=max(4,round(h*.025)))
    top,bottom = min(p[1] for p in roi["lan"]),max(p[1] for p in roi["lan"])
    if lines is None:
        return classify_roi_sides(None,None,top,bottom)
    lefts,rights = lan_dashcam.candidates(np.asarray(lines).reshape(-1,4)/[w,h,w,h])
    pair = lan_dashcam.pick_pair(lefts,rights)
    def endpoint(fit):
        return (float(np.polyval(fit[1],fit[3])),float(fit[3]))
    if pair is not None:
        left,right,first,last=pair
        # Compare both fits at the same supported row, never extrapolate.
        return classify_roi_sides((float(np.polyval(left[1],last)),last),
                                  (float(np.polyval(right[1],last)),last),top,bottom)
    if bool(lefts) != bool(rights):
        fits = lefts or rights
        first = endpoint(fits[0])
        # Similar-strength competing boundaries: do not pick a warning arbitrarily.
        if any(f[0]>=.8*fits[0][0] and abs(endpoint(f)[0]-first[0])>.07 for f in fits[1:]):
            return "OK", {"reason":"ONE_SIDE_AMBIGUOUS","observed_sides":1}
        return classify_roi_sides(first if lefts else None,first if rights else None,top,bottom)
    if lefts or rights:
        return "LOST", {"reason":"AMBIGUOUS_LANE_GEOMETRY","observed_sides":2}
    return classify_roi_sides(None,None,top,bottom)

class Confirm:
    def __init__(self):self.reset()
    def reset(self):self.side=None;self.since=0.;self.count=0;self.last=None
    def update(self,side,stamp):
        if self.last is not None and (stamp<=self.last or stamp-self.last>MAX_GAP):self.reset()
        self.last=stamp
        if side not in ("LEFT","RIGHT"):
            self.side=None;self.count=0
            return side
        if self.side!=side:self.side=side;self.since=stamp;self.count=1
        else:self.count+=1
        return side if self.count>=CONFIRM_FRAMES and stamp-self.since>=CONFIRM_TIME else "PENDING"

class LiveLDW:
    """Latest-only analysis and separate latest-only HTTP sender; GUI never waits for network."""
    def __init__(self,analyze=analyze_roi_frame):
        self.analyze=analyze;self.cv=threading.Condition();self.closed=False
        self.devices=manager()
        self.job=None;self.result=None;self.ip=None;self.config_id=None;self.last_stamp=None
        self.generation=0;self.sequence=0;self.client=uuid.uuid4().hex;self.key=None
        self.error="";self.last_log=None
        self.process_times=[];self.infer_ms=None;self.http_ms=None;self.ack_at=None
        self.analysis_thread=threading.Thread(target=self._analysis,daemon=True,name="tool1-ldw-analysis")
        self.sender_thread=threading.Thread(target=self._sender,daemon=True,name="tool1-ldw-http")
        self.analysis_thread.start();self.sender_thread.start()
    def submit(self,image,stamp,ip,roi,cfg,body,white):
        now=time.monotonic()
        try:
            addr=ipaddress.IPv4Address(ip)
            ip=str(addr) if any(addr in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")) else None
        except (ValueError,TypeError):ip=None
        config_id=repr((roi,cfg,body,white))
        with self.cv:
            if self.closed:return
            if config_id!=self.config_id or ip!=self.ip:
                self.generation+=1;self.result=None;self.job=None;self.last_stamp=None
                self.config_id=config_id;self.ip=ip;self.cv.notify_all()
            if image is None or not 0<=now-stamp<=FRAME_TTL :
                if self.result is not None or self.job is not None or self.last_stamp is not None:
                    self.generation+=1;self.result=None;self.job=None;self.last_stamp=None;self.cv.notify_all()
                return
            if stamp==self.last_stamp:return
            self.last_stamp=stamp
            self.job=(self.generation,image,stamp,copy.deepcopy(roi),copy.deepcopy(cfg),copy.deepcopy(body),white)
            self.cv.notify_all()
    def _analysis(self):
        confirm=Confirm();previous=None
        while True:
            with self.cv:
                self.cv.wait_for(lambda:self.closed or self.job is not None)
                if self.closed:return
                gen,image,stamp,roi,cfg,body,white=self.job;self.job=None
            if gen!=previous:confirm.reset();previous=gen
            try:
                started=time.monotonic()
                side,diag=self.analyze(image,roi,cfg,body,white)
                finished=time.monotonic()
                with self.cv:
                    self.infer_ms=(finished-started)*1000
                    self.process_times=[t for t in self.process_times if finished-t<=2]+[finished]
            except Exception as exc:
                side,diag="LOST",{"reason":"ANALYSIS_ERROR"}
                if str(exc)!=self.error:LOG.warning("LDW analysis: %s",exc)
                self.error=str(exc)
            if not 0<=time.monotonic()-stamp<=FRAME_TTL:side="LOST";confirm.reset()
            state=confirm.update(side,stamp)
            with self.cv:
                if not self.closed and gen==self.generation:
                    self.result=(stamp,state,diag)
                    self.cv.notify_all()
    def _post(self,ip,state,stamp):
        if self.devices.snapshot()["cyd"] != ip:
            raise OSError("CYD endpoint not verified")
        if self.key is None:
            self.key=json.loads((ROOT/"mang_chung/config/gateway.local.json").read_text(encoding="utf-8-sig"))["token"]
        now=time.monotonic()
        age=round((now-stamp)*1000) if stamp else 0
        if not 0<=age<=round(FRAME_TTL*1000):
            state="LOST";age=0
        self.sequence+=1
        payload={"protocol":1,"action":"ldw","client_id":self.client,"sequence":self.sequence,
                 "state":state if state in ("LEFT","RIGHT","OK","LOST") else "LOST","observed_age_ms":age}
        body=json.dumps(payload)
        headers={"Content-Type":"application/json","X-ADAS-Key":self.key,"Connection":"keep-alive"}
        conn=getattr(self,"_conn",None)
        if conn is None or getattr(self,"_conn_ip",None)!=ip:
            if conn is not None:
                try:conn.close()
                except Exception:pass
            conn=http.client.HTTPConnection(ip,80,timeout=.50)
            self._conn=conn;self._conn_ip=ip
        try:
            conn.request("POST","/api/voice",body,headers)
            r=conn.getresponse();data=r.read(1024)
            if r.status!=200 or json.loads(data).get("ok") is not True:raise OSError("LDW HTTP "+str(r.status))
        except Exception:
            try:conn.close()
            except Exception:pass
            self._conn=None
            raise
    def _poll_lamp(self,ip,now):
        if self.devices.snapshot()["cyd"] != ip:return
        if now-getattr(self,"_last_lamp_poll",0.)<0.25:return
        self._last_lamp_poll=now
        try:
            c=http.client.HTTPConnection(ip,80,timeout=.30)
            try:
                c.request("GET","/api/car/adas",headers={"Connection":"close"})
                r=c.getresponse()
                if r.status==200:
                    d=json.loads(r.read(1024))
                    mode=d.get("lamp_mode","O")
                    prev=getattr(self,"_last_lamp_mode","O")
                    self._last_lamp_mode=mode
                    if mode in ("L","R") and mode!=prev:
                        clip=str(Path(__file__).resolve().parent/("re_trai.mp3" if mode=="L" else "re_phai.mp3"))
                        def _play_turn(p=clip):
                            try:
                                mci=ctypes.windll.winmm.mciSendStringW
                                mci("close turn_voice",None,0,0)
                                mci(f'open "{p}" type mpegvideo alias turn_voice',None,0,0)
                                mci("play turn_voice wait",None,0,0)
                                mci("close turn_voice",None,0,0)
                                for _ in range(3):
                                    winsound.Beep(800,120)
                                    time.sleep(0.08)
                            except Exception:pass
                        threading.Thread(target=_play_turn,daemon=True).start()
            finally:c.close()
        except Exception:pass

    def _sender(self):
        last_send=0.;last_key=None;last_frame=None
        while True:
            with self.cv:
                self.cv.wait(timeout=.035)
                closed,ip,result=self.closed,self.ip,self.result
                gen=self.generation
            now=time.monotonic()
            devices=self.devices.snapshot()
            if ip != devices["cyd"]:ip=None
            stamp,state,_=result if result else (0.,"LOST",None)
            if stamp < devices["changed_at"]:state="LOST";stamp=0.
            if closed or not 0<=now-stamp<=FRAME_TTL:state="LOST";stamp=0.
            if state=="PENDING":state="LOST"
            key=(ip,state)
            # Do not refresh a frozen frame; state changes are sent immediately.
            due=key!=last_key or (stamp!=last_frame and now-last_send>=SEND_INTERVAL)
            if not closed and state in ("LEFT","RIGHT") and now-getattr(self,"_last_voice",0.)>=2.8:
                self._last_voice=now
                clip=str(Path(__file__).resolve().parent/("lech_trai.mp3" if state=="LEFT" else "lech_phai.mp3"))
                def _play(p=clip):
                    try:
                        mci=ctypes.windll.winmm.mciSendStringW
                        mci("close ldw_voice",None,0,0)
                        mci(f'open "{p}" type mpegvideo alias ldw_voice',None,0,0)
                        mci("play ldw_voice wait",None,0,0)
                        mci("close ldw_voice",None,0,0)
                    except Exception:pass
                threading.Thread(target=_play,daemon=True).start()
            if ip and not closed:
                self._poll_lamp(ip,now)
            if ip and (due or closed):
                try:
                    started=time.monotonic()
                    with self.cv:
                        if gen != self.generation and not closed:continue
                    if self.devices.snapshot()["cyd_rev"] != devices["cyd_rev"]:continue
                    self._post(ip,state,stamp);self.error=""
                    self.ack_at=time.monotonic();self.http_ms=(self.ack_at-started)*1000
                    if key!=last_key:LOG.warning("LDW %s -> CYD %s",state,ip)
                    last_key=key;last_frame=stamp
                except Exception as exc:
                    if str(exc)!=self.error:LOG.warning("LDW transport: %s",exc)
                    self.error=str(exc)
                    self.devices.invalidate("cyd", ip, devices["cyd_rev"])
                    # Avoid retry storms; MCU expires old state independently.
                    last_key=key;last_frame=stamp
                last_send=time.monotonic()
            if closed:return
    def close(self):
        with self.cv:
            self.closed=True;self.job=None;self.result=None;self.cv.notify_all()
        self.sender_thread.join(timeout=.3)
        conn=getattr(self,"_conn",None)
        if conn is not None:
            try:conn.close()
            except Exception:pass
            self._conn=None
