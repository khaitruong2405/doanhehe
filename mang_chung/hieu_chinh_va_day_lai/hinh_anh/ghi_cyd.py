"""Read-only CYD HTTP status telemetry; separate clocked samples, never POST."""
import http.client, ipaddress, json, time, threading
from pathlib import Path
FIELDS=('steering_requested','steering_effective','throttle_cmd','human_cmd','manual_left','manual_right','command_id','command_ts_ms','control_source','control_mode','command_valid','requested_mode','motion_state','auto_stop_reason','ecu_online','radar_clear','radar_left_cm','radar_right_cm','radar_center_cm','distance_cm','rx_frames','invalid_frames')

def _read(ip, timeout=.5):
    conn=http.client.HTTPConnection(ip,80,timeout=timeout)
    try:
        conn.request('GET','/api/car/status',headers={'Connection':'close'})
        r=conn.getresponse()
        if r.status!=200:raise OSError(f'HTTP {r.status}')
        payload=r.read(16385)
        if len(payload)>16384:raise ValueError('Status too large')
        d=json.loads(payload)
        if not isinstance(d,dict) or not d.get('ok'):raise ValueError('Invalid CYD status')
        return {k:d[k] for k in FIELDS if k in d and isinstance(d[k],(int,float,str,bool,type(None)))}
    finally:conn.close()

class GhiCYD:
    def __init__(self,folder,ip,stop_event,fetch=_read):
        self.folder=Path(folder);self.ip=str(ipaddress.IPv4Address(ip));self.stop_event=stop_event;self.fetch=fetch
        if not any(ipaddress.IPv4Address(self.ip) in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):raise ValueError('CYD IP must be local RFC1918')
        self.count=0;self.errors=0;self.error='';self.thread=threading.Thread(target=self._run,daemon=True,name='adas-cyd-readonly');self.thread.start()
    def _run(self):
        try:
            with (self.folder/'cyd_status.jsonl').open('w',encoding='utf-8') as f:
                while not self.stop_event.is_set():
                    t0=time.monotonic();row={'request_start_s':t0}
                    try:row['status']=self.fetch(self.ip);self.count+=1
                    except Exception as e:row['error']=str(e);self.errors+=1
                    row['receive_s']=time.monotonic();f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush();self.stop_event.wait(max(.01,.1-(time.monotonic()-t0)))
        except Exception as e:self.error=str(e)
