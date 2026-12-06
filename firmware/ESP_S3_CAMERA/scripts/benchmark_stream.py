"""Measure the existing web buffer, never open a second S3 stream or save secrets."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import statistics
import threading
import time
import urllib.request

WEB='http://127.0.0.1:8080'
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path,timeout=4):
    with OPENER.open(path,timeout=timeout) as response:
        return json.load(response)


def percentile(values,p):
    if not values:return None
    values=sorted(values)
    return round(values[min(len(values)-1,int((len(values)-1)*p))],3)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--seconds',type=int,default=180)
    parser.add_argument('--label',required=True)
    parser.add_argument('--ai',choices=('off','on'),required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--expect-cpu',type=int,choices=(160,240))
    parser.add_argument('--expect-size',choices=('VGA','QVGA'))
    parser.add_argument('--expect-send-buffer',type=int,choices=(5760,16384))
    parser.add_argument('--warmup-seconds',type=int,default=30)
    args=parser.parse_args()
    if not 0<=args.warmup_seconds<=120:parser.error('warmup-seconds must be 0..120')
    args.output.mkdir(parents=True,exist_ok=True)
    if (args.output/f'{args.label}.json').exists():
        raise FileExistsError('Choose a new label; previous benchmark evidence is preserved.')
    deadline=time.monotonic()+90
    while True:
        state=get(WEB+'/api/status')
        if state.get('camera_online'):break
        if time.monotonic()>deadline:raise RuntimeError('Camera is not online')
        time.sleep(1)
    base=state['camera_url']
    health=get(base+'/health')
    if health.get('device')!='esp32s3-cam' or health.get('sensor')!='OV2640':
        raise RuntimeError('Not the expected S3 camera')
    if args.expect_cpu and health.get('cpu_mhz')!=args.expect_cpu:
        raise RuntimeError('Unexpected CPU firmware profile')
    if args.expect_send_buffer and health.get('tcp_send_buffer_bytes')!=args.expect_send_buffer:
        raise RuntimeError('Unexpected TCP send buffer firmware profile')
    if args.expect_size:
        expected=(640,480) if args.expect_size=='VGA' else (320,240)
        if (health.get('width'),health.get('height'))!=expected:
            raise RuntimeError('Unexpected camera resolution')
    req=urllib.request.Request(WEB+'/api/ai/enabled',json.dumps({'enabled':args.ai=='on'}).encode(),
        {'Content-Type':'application/json','Origin':'http://adas-camera.localhost:8080'},method='POST')
    with OPENER.open(req,timeout=10) as response:response.read()
    road_stop=threading.Event()
    def keep_road_active():
        while not road_stop.is_set():
            try:
                with OPENER.open(WEB+'/api/road/events',timeout=8) as response:
                    for line in response:
                        if road_stop.is_set():return
            except OSError:road_stop.wait(1)
    if args.ai=='on':
        threading.Thread(target=keep_road_active,daemon=True).start()
    # Warm-up, including CUDA worker load. No source/config changes during measurement.
    deadline=time.monotonic()+100
    while True:
        state=get(WEB+'/api/status')
        ready=state.get('camera_online') and (args.ai=='off' or (state['ai'].get('fresh') and state['ai'].get('road') is not None))
        if ready:break
        if time.monotonic()>deadline:raise RuntimeError('Warm-up timeout')
        time.sleep(1)
    time.sleep(args.warmup_seconds)
    samples,errors,arrivals,sizes,hashes=[],[],[],[],[]
    stop=threading.Event()
    started=time.monotonic()
    end=started+args.seconds
    def sample():
        while not stop.is_set():
            try:
                s=get(WEB+'/api/status');h=get(base+'/health')
                ai=s.get('ai',{})
                samples.append({'elapsed_s':round(time.monotonic()-started,3),
                    'camera':{k:s.get(k) for k in ('frames','fps','frame_age_s','camera_online','camera_error','jpeg_kb')},
                    'ai':{k:ai.get(k) for k in ('phase','fps','results_total','processing_ms','inference_ms','source_age_ms','fresh','road','jpeg_kb','road_jpeg_kb')},
                    'health':h})
                if len(samples)%30==0:
                    span=samples[-1]['elapsed_s']-samples[0]['elapsed_s']
                    print(json.dumps({'progress':args.label,'elapsed_s':round(span),
                        'camera_counter_fps':round((s['frames']-samples[0]['camera']['frames'])/span,2),
                        'ai_fps':ai.get('fps'),'capture_ms':h.get('capture_ms'),'send_ms':h.get('send_ms')},ensure_ascii=False),flush=True)
            except (OSError,ValueError) as exc:errors.append(str(exc))
            stop.wait(1)
    worker=threading.Thread(target=sample,daemon=True);worker.start()
    connections=0
    last_save=-30
    while time.monotonic()<end:
        try:
            with OPENER.open(WEB+'/video.mjpg',timeout=5) as response:
                connections+=1
                while time.monotonic()<end:
                    line=response.readline()
                    if not line:break
                    if not line.lower().startswith(b'content-length:'):continue
                    length=int(line.split(b':',1)[1]);response.readline()
                    image=response.read(length)
                    if len(image)!=length or not image.startswith(b'\xff\xd8') or not image.endswith(b'\xff\xd9'):
                        errors.append('Incomplete/invalid JPEG');break
                    now=time.monotonic();arrivals.append(now-started);sizes.append(length)
                    hashes.append(hashlib.sha256(image).hexdigest()[:16])
                    if now-started-last_save>=30:
                        (args.output/f'{args.label}-{int(now-started):03d}s.jpg').write_bytes(image)
                        last_save=now-started
        except (OSError,ValueError,socket.timeout) as exc:
            errors.append(str(exc));time.sleep(.2)
    elapsed=time.monotonic()-started
    stop.set();road_stop.set();worker.join(timeout=10)
    gaps=[(b-a)*1000 for a,b in zip(arrivals,arrivals[1:])]
    all_gaps=gaps+([arrivals[0]*1000,(elapsed-arrivals[-1])*1000] if arrivals else [elapsed*1000])
    healths=[s['health'] for s in samples]
    resets=any(b.get('uptime_ms',0)<a.get('uptime_ms',0) for a,b in zip(healths,healths[1:]))
    capture_errors=(healths[-1].get('capture_errors',0)-healths[0].get('capture_errors',0)) if healths else None
    internal=[h['internal_heap_bytes'] for h in healths if 'internal_heap_bytes' in h]
    fps=len(arrivals)/elapsed
    p95=percentile(gaps,.95)
    result={'label':args.label,'ai_mode':args.ai,'warmup_seconds':args.warmup_seconds,'seconds':round(elapsed,3),'received_frames':len(arrivals),
        'received_fps':round(fps,3),'interval_p95_ms':p95,'max_gap_ms':round(max(all_gaps),3),
        'mean_jpeg_bytes':round(statistics.mean(sizes)) if sizes else None,
        'connections':connections,'resets':resets,'capture_error_delta':capture_errors,
        'internal_heap_min_observed':min(internal) if internal else None,
        'repeated_jpeg_hashes':sum(a==b for a,b in zip(hashes,hashes[1:])),
        'errors':errors,'samples':samples,'arrival_seconds':arrivals,
        'note':'FPS counts received frames, never generated/repeated frames. Equal JPEG hashes can be a static scene.'}
    if len(samples)>1:
        span=samples[-1]['elapsed_s']-samples[0]['elapsed_s']
        result['web_counter_fps']=round((samples[-1]['camera']['frames']-samples[0]['camera']['frames'])/span,3)
        if args.ai=='on':
            result['ai_counter_fps']=round((samples[-1]['ai']['results_total']-samples[0]['ai']['results_total'])/span,3)
            result['ai_fresh_samples']=sum(s['ai']['fresh'] for s in samples)
            result['ai_samples']=len(samples)
    result['accepted']=fps>=25 and p95 is not None and p95<=100 and max(all_gaps)<=1000 and not resets and capture_errors==0 and not errors and (not internal or min(internal)>=32768)
    (args.output/f'{args.label}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('samples','arrival_seconds')},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
