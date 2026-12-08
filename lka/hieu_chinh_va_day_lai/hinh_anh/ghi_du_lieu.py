"""Record raw decoded frames consumed by Tool 01 + diagnostics. No motor I/O."""
import json
import time
import threading
from pathlib import Path
from queue import Queue, Empty, Full
from copy import deepcopy
import cv2
import numpy as np


def _json_default(value):
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,np.ndarray):return value.tolist()
    raise TypeError(type(value).__name__)

class GhiDuLieu:
    def __init__(self,folder,metadata,cyd_ip=None):
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=False)
        (self.folder/'frames').mkdir()
        self.metadata=deepcopy(metadata);self.metadata.update(schema=1,source='decoded_camera_frames_consumed_by_gui',clock='laptop_monotonic_receive',motor_output=False)
        (self.folder/'metadata.json').write_text(json.dumps(self.metadata,indent=2,ensure_ascii=False,default=_json_default),encoding='utf-8')
        self.queue=Queue(maxsize=64);self.stop_event=threading.Event();self.closed=threading.Event();self.count=0;self.dropped=0;self.submitted=0;self.error='';self.last_stamp=None
        self.cyd=None
        self.cyd_note='No unique CYD discovered; no command telemetry'
        if cyd_ip:
            try:
                from .ghi_cyd import GhiCYD
                self.cyd=GhiCYD(self.folder,cyd_ip,self.stop_event);self.cyd_note='GET /api/car/status only; commands are not measured motor PWM'
            except ValueError as exc:self.cyd_note=str(exc)
        self.thread=threading.Thread(target=self._write,name='adas-recorder',daemon=True);self.thread.start()
    def add(self,frame,stamp,telemetry):
        if self.stop_event.is_set() or self.error:return
        if self.last_stamp is not None and stamp<=self.last_stamp:return
        self.last_stamp=stamp;idx=self.submitted;self.submitted+=1
        try:self.queue.put_nowait((idx,float(stamp),frame.copy(),deepcopy(telemetry)))
        except Full:self.dropped+=1
    def stop(self):self.stop_event.set()
    def _write(self):
        origin=None
        try:
            with (self.folder/'frames.jsonl').open('w',encoding='utf-8') as f:
                while not self.stop_event.is_set() or not self.queue.empty():
                    try:idx,stamp,frame,telemetry=self.queue.get(timeout=.1)
                    except Empty:continue
                    if origin is None:origin=stamp
                    name=f'frames/{idx:06d}.png'
                    ok,data=cv2.imencode('.png',frame,[cv2.IMWRITE_PNG_COMPRESSION,1])
                    if not ok:raise OSError('Khong the ma hoa PNG')
                    (self.folder/name).write_bytes(data.tobytes())
                    row={'index':idx,'t_receive_s':stamp-origin,'monotonic_receive_s':stamp,'image':name,**telemetry}
                    f.write(json.dumps(row,ensure_ascii=False,default=_json_default,allow_nan=False)+'\n');f.flush();self.count+=1
        except Exception as exc:self.error=str(exc);self.stop_event.set()
        finally:
            self.stop_event.set()
            if self.cyd:self.cyd.thread.join(timeout=2)
            try:(self.folder/'summary.json').write_text(json.dumps({'saved':self.count,'submitted':self.submitted,'queue_dropped':self.dropped,'unsaved':self.submitted-self.count,'error':self.error,'cyd_note':self.cyd_note,'cyd_samples':self.cyd.count if self.cyd else 0,'cyd_errors':self.cyd.errors if self.cyd else 0},indent=2),encoding='utf-8')
            finally:self.closed.set()
