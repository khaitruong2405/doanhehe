"""Latest-only FCW HTTP transport; no Tk calls or motion commands."""
import threading
import time
from adas_core.tool_protocol import exchange,pairing_key
from .risk import fuse

class FCWNetwork:
    def __init__(self):
        self.lock=threading.Condition()
        self.job=None
        self.result=(None,None,"NO ACK",0.,None,"UNKNOWN","WAIT_DATA")
        self.closed=False
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def submit(self,host,epoch,stamp,state):
        with self.lock:
            if not self.closed:
                self.job=(host,epoch,stamp,state)
                self.lock.notify()
    def snapshot(self):
        with self.lock:return self.result
    def clear(self,host,epoch):
        self.submit(host,epoch,0.,"CLEAR")
    def close(self,host,epoch):
        with self.lock:
            self.job=(host,epoch,0.,"CLEAR") if host else self.job
            self.closed=True
            self.lock.notify()
        self.thread.join(timeout=1.6)
    def run(self):
        while True:
            with self.lock:
                self.lock.wait_for(lambda:self.closed or self.job is not None)
                if self.job is None:return
                host,epoch,stamp,vision=self.job
                self.job=None
            dist=None
            clear=False
            err=""
            lat=None
            if vision!="CLEAR":
                try:
                    data=exchange(host,"/api/car/status")
                    d=data.get("distance_cm")
                    if data.get("ecu_online") is True:
                        clear=data.get("radar_clear") is True
                        if data.get("radar_clear") is False and type(d) in (int,float) and 2<=d<=400:dist=float(d)
                except Exception as exc:err="Radar: "+str(exc)
                if not stamp or not 0<=time.monotonic()-stamp<=.6:vision="UNKNOWN"
                state,source=fuse(vision,dist,clear)
            else:
                state,source="CLEAR","LOCAL_DISABLED"
            with self.lock:
                newer=self.job
                if newer is not None and (newer[1]!=epoch or newer[3]=="CLEAR"):
                    continue
            try:
                start=time.monotonic()
                wire=state if state in ("WARNING","DANGER","SAFE") else "CLEAR"
                exchange(host,"/api/adas/fcw",{"state":wire,"active":wire in ("WARNING","DANGER")},pairing_key())
                lat=(time.monotonic()-start)*1000
            except Exception as exc:err=(err+" | " if err else "")+str(exc)
            with self.lock:self.result=(epoch,dist,err or "ACK",time.monotonic(),lat,state,source)
