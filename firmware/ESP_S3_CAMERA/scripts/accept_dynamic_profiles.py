"""Hardware acceptance: run only with vehicle stationary and all Tools closed."""
import argparse, http.client, json, statistics, sys, time
from io import BytesIO
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[3]/'mang_chung'), str(Path(__file__).resolve().parents[3])]
from tools.wifi_https_client import WiFiHTTPSClient
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import tach_anh_jpeg
from PIL import Image

def health(ip):
    c=http.client.HTTPConnection(ip,80,timeout=8)
    try:
        c.request('GET','/health'); r=c.getresponse()
        if r.status!=200: raise RuntimeError(f'health HTTP {r.status}')
        return json.loads(r.read())
    finally:c.close()

def measure(ip,expected,count):
    c=http.client.HTTPConnection(ip,81,timeout=8)
    arrivals=[]; buffer=bytearray()
    try:
        c.request('GET','/stream'); r=c.getresponse()
        if r.status!=200:raise RuntimeError(f'stream HTTP {r.status}')
        while len(arrivals)<count:
            chunk=r.read1(8192)
            if not chunk:raise RuntimeError('Stream ended')
            for jpeg in tach_anh_jpeg(buffer,chunk):
                with Image.open(BytesIO(jpeg)) as im:
                    im.load()
                    if im.size!=expected:raise RuntimeError(f'Actual JPEG {im.size}, expected {expected}')
                arrivals.append(time.monotonic())
        gaps=[(b-a)*1000 for a,b in zip(arrivals,arrivals[1:])]
        return {'frames':len(arrivals),'fps':(len(arrivals)-1)/(arrivals[-1]-arrivals[0]),
                'interval_p95_ms':sorted(gaps)[min(len(gaps)-1,int(.95*len(gaps)))]}
    finally:c.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--ip',required=True);p.add_argument('--cycles',type=int,default=20)
    p.add_argument('--frames',type=int,default=60);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.cycles<20 or a.frames<2:p.error('Need >=20 cycles and >=2 frames')
    if a.output.exists():raise FileExistsError(a.output)
    client=WiFiHTTPSClient('camera',a.ip); rows=[]
    try:
        if health(a.ip).get('streaming'):raise RuntimeError('Close active Tools/stream before acceptance')
        for cycle in range(a.cycles):
            for profile,size,q in [('LDW',(320,240),15),('FCW',(640,480),10),('LKA',(320,240),15)]:
                started=time.monotonic();state=client.request('POST','/api/camera/profile',{'profile':profile})
                if tuple(state.get(k) for k in ('width','height','quality'))!=(*size,q):raise RuntimeError(state)
                row={'cycle':cycle+1,'profile':profile,'switch_ms':1000*(time.monotonic()-started),'api':state}
                row.update(measure(a.ip,size,a.frames));row['health']=health(a.ip);rows.append(row)
                a.output.write_text(json.dumps({'completed':False,'samples':rows},indent=2),encoding='utf-8')
                print(cycle+1,profile,row['fps'],flush=True)
                time.sleep(.2)
    except Exception as exc:
        a.output.write_text(json.dumps({'completed':False,'error':str(exc),'samples':rows},indent=2),encoding='utf-8');raise
    a.output.write_text(json.dumps({'completed':True,'samples':rows,
        'note':'Wi-Fi disconnect/reconnect and power-cycle require separate observed runs; inference is benchmarked separately.'},indent=2),encoding='utf-8')
if __name__=='__main__':main()
