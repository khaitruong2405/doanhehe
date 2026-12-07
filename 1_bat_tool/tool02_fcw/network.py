"""Latest-only FCW HTTP transport; no Tk calls or motion commands."""
import threading
import time
from adas_core.tool_protocol import exchange,pairing_key

class FCWNetwork:
    def __init__(self):
        self.lock=threading.Condition()
        self.job=None
        self.result=(None,None,"NO ACK",0.)
        self.closed=False
        self.host=None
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
            self.job=(host,epoch,0.,"CLEAR") if host else None
            self.closed=True
            self.lock.notify()
        self.thread.join(timeout=1.6)
    def run(self):
        while True:
            with self.lock:
                self.lock.wait_for(lambda:self.closed or self.job is not None)
                if self.job is None:return
                host,epoch,stamp,state=self.job
                self.job=None
            dist=None
            err=""
            lat=None
            if stamp and state!="CLEAR":
                try:
                    data=exchange(host,"/api/car/status")
                    d=data.get("distance_cm")
                    if data.get("ecu_online") is True and data.get("radar_clear") is False and type(d) in (int,float) and 2<=d<=400:dist=float(d)
                except Exception as exc:err="Radar: "+str(exc)
            if not stamp or time.monotonic()-stamp>.6:state="CLEAR"
            elif state=="WARNING" and dist is not None and dist<=45:state="DANGER"
            # Discard superseded work before sending; CLEAR has priority on mode switch.
            with self.lock:
                newer=self.job
                if newer is not None and (newer[1]!=epoch or newer[3]=="CLEAR"):
                    continue
            try:
                t=time.monotonic()
                exchange(host,"/api/adas/fcw",{"state":state,"active":state in ("WARNING","DANGER")},pairing_key())
                lat=(time.monotonic()-t)*1000
            except Exception as exc:err=str(exc)
            with self.lock:self.result=(epoch,dist,err or "ACK",time.monotonic(),lat,state)
