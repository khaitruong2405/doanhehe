"""Latest-only FCW HTTP transport; no Tk calls or motion commands."""
import threading
import time
from adas_core.tool_protocol import exchange,pairing_key
from adas_core.device_manager import manager
from .risk import fuse, radar_evidence

class FCWNetwork:
    def __init__(self):
        self.lock=threading.Condition()
        self.devices=manager()
        self.job=None
        self.result=(None,None,"NO ACK",0.,None,"UNKNOWN","WAIT_DATA")
        self.closed=False
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def submit(self,host,epoch,stamp,state):
        with self.lock:
            if not self.closed:
                snap=self.devices.snapshot()
                self.job=(host,epoch,stamp,state,snap["cyd_rev"],snap["camera_rev"],snap["epoch"])
                self.lock.notify()
    def snapshot(self):
        with self.lock:return self.result
    def clear(self,host,epoch):
        self.submit(host,epoch,0.,"CLEAR")
    def close(self,host,epoch):
        with self.lock:
            snap=self.devices.snapshot()
            self.job=(host,epoch,0.,"CLEAR",snap["cyd_rev"],snap["camera_rev"],snap["epoch"]) if host else None
            self.closed=True
            self.lock.notify()
        self.thread.join(timeout=1.6)
    def run(self):
        while True:
            with self.lock:
                self.lock.wait_for(lambda:self.closed or self.job is not None)
                if self.job is None:return
                host,epoch,stamp,vision,rev,cam_rev,net_epoch=self.job
                self.job=None
            snap=self.devices.snapshot()
            if not host or snap["cyd"] != host or (rev,cam_rev,net_epoch)!=(snap["cyd_rev"],snap["camera_rev"],snap["epoch"]):
                with self.lock:self.result=(epoch,None,"CYD OFFLINE",time.monotonic(),None,"UNKNOWN","WAIT_DATA")
                continue
            dist=None
            clear=False
            complete=False
            err=""
            lat=None
            if vision!="CLEAR":
                try:
                    started=time.monotonic()
                    data=exchange(host,"/api/car/status")
                    dist,clear,complete=radar_evidence(data,(time.monotonic()-started)*1000)
                except Exception as exc:
                    err="Radar: "+str(exc)
                    self.devices.invalidate("cyd",host,rev)
                    with self.lock:self.result=(epoch,None,err,time.monotonic(),None,"UNKNOWN","WAIT_DATA")
                    continue
                if not stamp or not 0<=time.monotonic()-stamp<=.6:vision="UNKNOWN"
                state,source=fuse(vision,dist,clear,complete)
            else:
                state,source="CLEAR","LOCAL_DISABLED"
            with self.lock:
                newer=self.job
                if newer is not None and (newer[1]!=epoch or newer[3]=="CLEAR"):
                    continue
            snap=self.devices.snapshot()
            if (rev,cam_rev,net_epoch)!=(snap["cyd_rev"],snap["camera_rev"],snap["epoch"]):
                continue
            try:
                start=time.monotonic()
                wire=state if state in ("WARNING","DANGER","SAFE") else "CLEAR"
                exchange(host,"/api/adas/fcw",{"state":wire,"active":wire in ("WARNING","DANGER")},pairing_key())
                lat=(time.monotonic()-start)*1000
            except Exception as exc:
                err=(err+" | " if err else "")+str(exc)
                self.devices.invalidate("cyd",host,rev)
                state,source="UNKNOWN","WAIT_DATA"
            with self.lock:self.result=(epoch,dist,err or "ACK",time.monotonic(),lat,state,source)
