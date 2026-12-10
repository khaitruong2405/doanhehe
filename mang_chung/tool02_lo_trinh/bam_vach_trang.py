"""Tool 02: follow the current lane on the real model road, no taught route.
Only a new AUTO selection on CYD can authorize motion. Radar stays in firmware.
"""
from adas_core.paths import LDW_CONFIG
from pathlib import Path
from queue import Queue, Empty, Full
import threading, time, json, math
import tkinter as tk
from PIL import Image, ImageTk
import cv2
import numpy as np
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh
from .cyd import CYD, load_pairing_key
from hieu_chinh_va_day_lai.hinh_anh.bev_theo_cm import doc
from hieu_chinh_va_day_lai.hinh_anh.lan_cong_v6 import analyze as analyze_metric, BoundaryTracker
from hieu_chinh_va_day_lai.hinh_anh.dieu_khien_lka_v6 import LKA


PROJECT=Path(__file__).resolve().parents[2]
CFG=PROJECT/'data_chay'/'cau_hinh'
MAX_AGE=.15
CAP=25
GOOD={'VIRTUAL_ONE','VIRTUAL_TWO'}
MOTION={'AUTO_WAIT_GUIDANCE','AUTO_COMMAND_FRESH'}

def follow_white(frame, tracker=None):
    if tracker is None:
        tracker = {}

    h, w = frame.shape[:2]
    overlay = frame.copy()
    now = time.monotonic()
    center = w / 2.0

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]

    # Adaptive brightness and local contrast.
    road = value[int(h * .35):int(h * .95)]
    threshold = float(np.clip(
        np.percentile(road, 65) + 12, 95, 175
    ))

    background = cv2.GaussianBlur(value, (31, 31), 0)
    contrast = (
        value.astype(np.float32)
        - background.astype(np.float32)
    )

    white = (
        (saturation <= 110)
        & (value >= threshold)
        & (
            (contrast >= 6)
            | (value >= max(150, threshold + 25))
        )
    )

    mask = white.astype(np.uint8) * 255
    mask = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE,
        np.ones((3, 3), np.uint8)
    )

    step = max(3, round(.035 * h))
    dt = now - tracker.get("time", 0.0)

    history_valid = (
        0 < dt < .20
        and "near" in tracker
    )

    anchor = center
    if history_valid:
        anchor = .7 * center + .3 * tracker["near"]

    paths = []
    best = None

    def score(path):
        points, gap, cost = path
        return len(points) - cost

    # Track candidate stripes from bottom to top.
    for y in range(
        round(.93 * h),
        round(.29 * h),
        -step
    ):
        row = np.pad(
            mask[y] > 0, (1, 1)
        ).astype(np.int8)

        edges = np.flatnonzero(np.diff(row))
        runs = []

        for a, b in zip(edges[::2], edges[1::2]):
            width = b - a

            max_width = w * (
                .22 if y > .65 * h else .14
            )

            if not 2 <= width <= max_width:
                continue

            if a == 0 or b == w:
                continue

            x = (a + b - 1) / 2.0
            runs.append(x)

        candidates = []

        for points, gap, cost in paths:
            last_x, last_y = points[-1]
            predicted = last_x

            if len(points) >= 2:
                px, py = points[-2]
                dy = last_y - py

                if dy != 0:
                    slope = (last_x - px) / dy

                    predicted += float(np.clip(
                        slope * (y - last_y),
                        -.20 * w, .20 * w
                    ))

            limit = w * (
                .12 + .035 * min(gap, 3)
            )

            for x in runs:
                distance = abs(x - predicted)

                if distance > limit:
                    continue

                extra = (
                    distance / w
                    + .35 * abs(x - last_x) / w
                )

                candidates.append((
                    points + [(x, y)],
                    0,
                    cost + extra
                ))

            # Bridge short spatial gaps only.
            if gap < 4:
                candidates.append((
                    points, gap + 1, cost + .6
                ))

        # Allow the first visible point to be
        # above the bottom of the image.
        if y >= .70 * h:
            for x in runs:
                if abs(x - anchor) <= .38 * w:
                    cost = (
                        3 * abs(x - anchor) / w
                        + 3 * (.93 * h - y) / h
                    )
                    candidates.append((
                        [(x, y)], 0, cost
                    ))

        paths = sorted(
            candidates, key=score, reverse=True
        )[:10]

        for path in paths:
            points = path[0]

            valid = (
                len(points) >= 5
                and points[0][1] >= .70 * h
                and points[0][1] - points[-1][1]
                    >= .20 * h
            )

            if valid:
                if best is None or score(path) > score(best):
                    best = path

    # Never reuse an old path to drive blind.
    if best is None:
        tracker.clear()
        return overlay, (0, 0), "LOST", "NO_WHITE_TRACK"

    q = np.asarray(best[0], dtype=np.float32)

    near = float(np.median(q[:3, 0]))
    far = float(np.median(q[-3:, 0]))

    error = (
        .60 * (near - center)
        + .40 * (far - center)
    ) / center

    heading = (far - near) / center

    rate = 0.0

    if history_valid:
        rate = float(np.clip(
            (error - tracker["error"]) / max(dt, .02),
            -2.0, 2.0
        ))

        rate = (
            .65 * tracker.get("rate", 0.0)
            + .35 * rate
        )

    # PD with lookahead heading.
    turn = float(np.clip(
        1.25 * error + .65 * heading + .07 * rate,
        -.78, .78
    ))

    if history_valid:
        turn = .75 * turn + .25 * tracker["turn"]

    tracker.update({
        "near": near,
        "error": error,
        "rate": rate,
        "turn": turn,
        "time": now
    })

    base = 25 if abs(turn) < .18 else 22

    left = -round(base * (1 + min(0., turn)))
    right = -round(base * (1 - max(0., turn)))

    # Negative PWM = forward.
    left = int(np.clip(left, -25, 0))
    right = int(np.clip(right, -25, 0))

    cv2.polylines(
        overlay,
        [np.round(q).astype(np.int32)],
        False, (0, 255, 0), 2
    )

    cv2.line(
        overlay,
        (w // 2, round(.93 * h)),
        (w // 2, round(.29 * h)),
        (255, 120, 0), 1
    )

    cv2.circle(
        overlay,
        (round(far), round(float(np.median(q[-3:, 1])))),
        4, (0, 255, 255), -1
    )

    cv2.putText(
        overlay,
        f"ERR:{error:.2f} TURN:{turn:.2f}",
        (8, 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        .45, (0, 255, 0), 1
    )

    return overlay, (left, right), "TRACK", "WHITE_V2"


def slew(old,target):
    if target==(0,0):return target
    return tuple(int(a+max(-5,min(5,b-a))) for a,b in zip(old,target))

def put_latest(q,value):
    try:q.get_nowait()
    except Empty:pass
    try:q.put_nowait(value)
    except Full:pass

class Session:
    """Explicit new MANUAL -> AUTO epoch; no motion on startup already in AUTO."""
    def __init__(self):self.manual_epoch=None;self.active=None;self.blocked=None
    def stop(self,epoch):
        self.blocked=epoch;self.active=None;self.manual_epoch=None
    def decide(self,s):
        ep=s['auto_epoch']
        if s.get('ecu_online') is not True or s.get('command_valid') is not True:
            self.stop(ep);return 'FAULT'
        req,mode=s.get('requested_mode'),s.get('control_mode')
        if req==mode=='MANUAL':
            self.active=None
            if (s.get('manual_left'),s.get('manual_right'))==(0,0):self.manual_epoch=ep
            else:self.manual_epoch=None
            return 'MANUAL'
        if req!= 'AUTO' or mode!='AUTO' or s.get('motion_state') not in MOTION or s.get('auto_stop_reason')!='NONE':
            self.stop(ep);return 'FAULT'
        if self.active==ep:return 'AUTO'
        if self.manual_epoch is not None and ep!=self.manual_epoch and ep!=self.blocked:
            self.active=ep;return 'AUTO'
        return 'WAIT_NEW_AUTO'

class App:
    def __init__(self,root):
        self.root=root;self.shutdown=threading.Event();self.stop_request=threading.Event()
        self.capture=Queue(1);self.messages=Queue();self.views=Queue(1);self.report=Queue(1)
        self.latest=(0.,(0,0),'NO_FRAME',0);self.ip=None;self.transport=None
        load_pairing_key(PROJECT/'mang_chung') # validate without printing
        root.title('ADAS - TOOL 02 - BAM VACH TRANG');root.geometry('1050x640');root.configure(bg='#242424')
        top=tk.Frame(root,bg='#303030');top.pack(fill='x')
        tk.Label(top,text='TOOL 02 | BAM MOT VACH TRANG | AUTO tu CYD',bg='#303030',fg='white',font=('Segoe UI',12,'bold')).pack(side='left',padx=10,pady=8)
        tk.Button(top,text='STOP',command=self.stop,bg='#a62828',fg='white',font=('Segoe UI',11,'bold'),padx=20).pack(side='right',padx=8)
        self.state=tk.Label(root,text='Dang tim camera va CYD...',bg='#242424',fg='#facc15',anchor='w',font=('Segoe UI',11));self.state.pack(fill='x',padx=8,pady=4)
        self.perc=tk.Label(root,text='Camera: chua co anh',bg='#242424',fg='#d1d5db',anchor='w');self.perc.pack(fill='x',padx=8)
        self.canvas=tk.Canvas(root,bg='#151515',highlightthickness=0);self.canvas.pack(expand=True,fill='both',padx=8,pady=8)
        self.photo=None;self.last_view=None
        self.canvas.bind('<Configure>',lambda e:self.draw())
        root.protocol('WM_DELETE_WINDOW',self.close);root.bind('<Escape>',lambda e:self.stop())
        threading.Thread(target=thu_nhan_hinh_anh,args=(self.shutdown,self.capture,self.messages),daemon=True).start()
        threading.Thread(target=self.perception,daemon=True).start();root.after(40,self.tick)
    def perception(self):
        good=0
        tracker=BoundaryTracker()
        controller=LKA()
        config_key=None
        config_dir=LDW_CONFIG
        metric=None;body=None;roi=None
        while not self.shutdown.is_set():
            try:raw,fps,stamp=self.capture.get(timeout=.1)
            except Empty:continue
            try:
                frame=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2BGR)
                key=tuple((config_dir/name).stat().st_mtime_ns for name in ('cau_hinh_bev_cm.json','cau_hinh_mask_than_xe.json','cau_hinh_vung_quan_sat.json'))
                if key!=config_key:
                    metric=doc(config_dir/'cau_hinh_bev_cm.json')
                    body=json.loads((config_dir/'cau_hinh_mask_than_xe.json').read_text(encoding='utf-8-sig'))
                    roi=json.loads((config_dir/'cau_hinh_vung_quan_sat.json').read_text(encoding='utf-8-sig'))
                    tracker.reset();controller.reset();config_key=key
                overlay,observation=analyze_metric(frame,roi,metric,body,0.,140,tracker,stamp)
                command=controller.update(observation,stamp,time.monotonic()-stamp)
                p=(max(-CAP,min(0,command['left'])),max(-CAP,min(0,command['right'])))
                state=observation['state'];reason=command['reason']
                cv2.putText(overlay,f"{state} {reason}",(5,15),cv2.FONT_HERSHEY_SIMPLEX,.35,(0,255,255),1)
                good=good+1 if p!=(0,0) else 0
                if good<2:p=(0,0)
                self.latest=(stamp,p,reason,good)
                put_latest(self.views,(raw,Image.fromarray(cv2.cvtColor(overlay,cv2.COLOR_BGR2RGB)),fps,state,reason,p))
            except Exception as exc:
                good=0;tracker.reset();controller.reset();self.latest=(stamp,(0,0),'CV_ERROR: '+str(exc),0)
    def network(self,ip):
        c=CYD(ip,root=PROJECT/'mang_chung');session=Session();epoch=None;last=(0,0);synced=False;was_active=False;lost_since=None
        def say(msg):put_latest(self.report,msg)
        def disable():
            nonlocal last,was_active
            last=(0,0)
            if epoch is not None:
                c.send(False,epoch,(0,0))
            was_active=False
        try:
            while not self.shutdown.is_set():
                t=time.monotonic()
                try:
                    status_start=time.monotonic();s=c.status();status_ms=(time.monotonic()-status_start)*1000;epoch=s['auto_epoch']
                    if self.stop_request.is_set():
                        self.stop_request.clear();session.stop(epoch);disable();say('STOP | chon MANUAL roi AUTO de thu lai');continue
                    mode=session.decide(s)
                    if mode=='MANUAL':
                        if not synced or was_active: disable();synced=True
                        last=(0,0);lost_since=None;say('MANUAL | Nhan AUTO tren CYD | PWM 0/0')
                    elif mode=='AUTO' and synced:
                        stamp,target,reason,_=self.latest
                        fresh=0<=time.monotonic()-stamp<=MAX_AGE
                        if not fresh:target=(0,0);reason='STALE_FRAME'
                        if target==(0,0):
                            if lost_since is None:lost_since=time.monotonic()
                            # Hold zero during brief observation gaps; latch stop after 0.6 s.
                            if time.monotonic()-lost_since>=.6:
                                session.stop(epoch);disable();say('STOP | '+reason+' | MANUAL -> AUTO de thu lai');continue
                        else:lost_since=None
                        last=slew(last,target)
                        if self.shutdown.is_set() or self.stop_request.is_set():continue
                        if time.monotonic()-stamp>MAX_AGE:last=(0,0)
                        was_active=True;send_start=time.monotonic();c.send(True,epoch,last);send_ms=(time.monotonic()-send_start)*1000
                        say(f'AUTO | {reason} | PWM CYD: {last[0]}/{last[1]} | status {status_ms:.0f} ms / send {send_ms:.0f} ms')
                    else:
                        if was_active:disable()
                        last=(0,0);lost_since=None
                        say('STOP/CHO AUTO MOI | '+str(s.get('motion_state'))+' | '+str(s.get('auto_stop_reason')))
                except Exception as exc:
                    if epoch is not None:session.stop(epoch)
                    try:
                        if was_active:disable()
                    except Exception:pass
                    synced=False;last=(0,0);say('LOI CYD | '+str(exc)+' | watchdog; MANUAL -> AUTO')
                    self.shutdown.wait(.25)
                self.shutdown.wait(max(.015,.09-(time.monotonic()-t)))
        finally:
            if was_active:
                try:disable()
                except Exception:pass
    def stop(self):
        self.stop_request.set();self.state.configure(text='STOP yeu cau | PWM 0/0')
    def tick(self):
        if self.shutdown.is_set():return
        try:
            while True:
                kind,val=self.messages.get_nowait()
                if kind=='cyd_ip' and self.transport is None:
                    self.ip=val;self.transport=threading.Thread(target=self.network,args=(val,),daemon=True);self.transport.start()
                elif kind=='loi':self.perc.configure(text='Camera: '+str(val))
        except Empty:pass
        try:self.state.configure(text=self.report.get_nowait())
        except Empty:pass
        try:
            self.last_view=self.views.get_nowait();_,_,fps,state,reason,p=self.last_view
            self.perc.configure(text=f'Camera {fps:.1f} FPS | Lane {state} | {reason} | PWM tinh {p[0]}/{p[1]}');self.draw()
        except Empty:pass
        self.root.after(40,self.tick)
    def draw(self):
        if self.last_view is None:return
        raw,bev,*_=self.last_view;w=max(2,self.canvas.winfo_width());h=max(2,self.canvas.winfo_height());half=w//2
        img=Image.new('RGB',(w,h),(21,21,21))
        for i,pic in enumerate((raw,bev)):
            pic=pic.copy();pic.thumbnail((max(1,half-8),max(1,h-10)));img.paste(pic,(i*half+(half-pic.width)//2,(h-pic.height)//2))
        self.photo=ImageTk.PhotoImage(img);self.canvas.delete('all');self.canvas.create_image(0,0,anchor='nw',image=self.photo)
        self.canvas.create_text(8,8,text='CAMERA GOC',anchor='nw',fill='white');self.canvas.create_text(half+8,8,text='BEV | TAM LAN',anchor='nw',fill='white')
    def close(self):
        self.shutdown.set()
        if self.transport:self.transport.join(timeout=1.8)
        self.root.destroy()

def main():
    from tkinter import messagebox
    cv2.setNumThreads(1);root=tk.Tk()
    try:App(root)
    except Exception as e:messagebox.showerror('Tool 02',str(e),parent=root);root.destroy();return
    root.mainloop()
if __name__=='__main__':main()
