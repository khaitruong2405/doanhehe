"""Voice-only HTTP bridge. No PWM/mode requests. Called from network worker."""
import http.client
import json
import time
import uuid
from pathlib import Path


class VoiceBridge:
    def __init__(self):
        self.client_id=uuid.uuid4().hex
        self.sequence=0
        self.last=0.
        self.error=''
        self.key=None

    def publish(self,ip,frame_stamp,observation_stamp,observation,now=None):
        now=time.monotonic() if now is None else now
        if now-self.last<.45:return
        self.last=now
        online=frame_stamp>0 and 0<=now-frame_stamp<=.5
        fresh=online and observation is not None and 0<=now-observation_stamp<=.5
        known=bool(fresh and observation.get('tracking_confirmed') is True and observation.get('state') in ('FULL','LEFT_ONLY','RIGHT_ONLY'))
        direction=(observation.get('curve') or {}).get('huong') if known else None
        turn={'LEFT':-1,'RIGHT':1}.get(direction,0)
        self.sequence+=1
        payload={'protocol':1,'action':'observation','client_id':self.client_id,'sequence':self.sequence,'camera_online':online,'lane_known':known,'predicted_turn':turn,'observed_age_ms':round(max(0,now-observation_stamp)*1000) if fresh else 0}
        connection=None
        try:
            if self.key is None:
                root=Path(__file__).resolve().parents[2]/'mang_chung/config/gateway.local.json'
                self.key=json.loads(root.read_text(encoding='utf-8-sig'))['token']
            connection=http.client.HTTPConnection(ip,80,timeout=.4)
            connection.request('POST','/api/voice',json.dumps(payload),{'Content-Type':'application/json','X-ADAS-Key':self.key,'Connection':'close'})
            response=connection.getresponse();body=response.read(1024)
            if response.status!=200 or json.loads(body).get('ok') is not True:raise OSError(f'Voice API HTTP {response.status}')
            self.error=''
        except Exception as exc:
            self.error=str(exc)  # Voice transport errors never affect motor/control state.
        finally:
            if connection is not None:connection.close()
