"""Replay only. Suggested mask is a hypothetical offline test, never saved live."""
import argparse,bisect,csv,json,time
from collections import Counter
from pathlib import Path
import cv2,numpy as np
from .hinh_anh.lan_metric_v4 import analyze
from .hinh_anh.dieu_khien_lka_v5 import LKA,THONG_SO,GOI_Y_MASK,gate_telemetry

def run(folder,output,suggest=False):
    folder=Path(folder).resolve();output=Path(output).resolve()
    if output==folder or folder in output.parents:raise ValueError('Use separate output folder')
    output.mkdir(parents=True,exist_ok=True)
    meta=json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    body=GOI_Y_MASK if suggest else meta.get('body_mask'); mode='HYPOTHETICAL_MASK' if suggest else 'RECORDED_MASK'
    control=LKA();states=Counter();reasons=Counter();gates=Counter();times=[];moves=Counter();cmp=Counter();before=Counter()
    tel=[];p=folder/'cyd_status.jsonl'
    if p.is_file():
        for line in p.read_text(encoding='utf-8').splitlines():
            r=json.loads(line)
            if isinstance(r.get('status'),dict):tel.append(r)
    tel.sort(key=lambda r:r['receive_s']); stamps=[r['receive_s'] for r in tel]
    cv2.setNumThreads(1)
    with (output/'ket_qua_lka_v5.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['frame','t_s','lane','bend','near_cm','virtual_left','virtual_right','reason','lookahead_cm','model_speed_cm_s','safety_advisory','human_left','human_right','cyd_receive_age_s','mask_mode','hardware_enabled'])
        for line in (folder/'frames.jsonl').read_text(encoding='utf-8').splitlines():
            r=json.loads(line);ip=(folder/r['image']).resolve()
            if folder not in ip.parents:raise ValueError('Invalid path')
            im=cv2.imdecode(np.frombuffer(ip.read_bytes(),np.uint8),1)
            if im is None:raise ValueError('Bad image '+str(ip))
            t=time.perf_counter();_,a=analyze(im,meta['roi'],meta['metric'],body,0.,int(r.get('white_threshold',140)))
            stamp=float(r['monotonic_receive_s']);v=control.update(a,stamp,0.)
            times.append((time.perf_counter()-t)*1000);states[a['state']]+=1;reasons[v['reason']]+=1
            before[(r.get('lka_v4') or {}).get('state','UNKNOWN')]+=1
            moves[a['state']]+=bool(v['left'] or v['right'])
            j=bisect.bisect_right(stamps,stamp)-1;age=stamp-stamps[j] if j>=0 else None
            status=tel[j]['status'] if age is not None and 0<=age<=.35 else None
            gate=gate_telemetry(v,status,age);gates[gate]+=1
            l=status.get('manual_left') if status else None;rr=status.get('manual_right') if status else None
            if l is not None and rr is not None and (l or rr) and (v['left'] or v['right']):
                cmp['pairs']+=1;cmp['same_sign']+=bool(np.sign(rr-l)==np.sign(v['right']-v['left']))
            w.writerow([r['index'],r['t_receive_s'],a['state'],a['curve']['huong'],a['near_visible_cm'],v['left'],v['right'],v['reason'],v['lookahead_cm'],v['estimated_speed_cm_s'],gate,l,rr,age if status else None,mode,False])
    report={'frames':sum(states.values()),'mask_mode':mode,'recorded_mask_present':meta.get('body_mask') is not None,'mask_not_live_confirmed':bool(suggest),'states':dict(states),'recorded_v4_states':dict(before),'virtual_reasons':dict(reasons),'nonzero_virtual_frames':sum(moves.values()),'nonzero_by_state':dict(moves),'cyd_samples':len(tel),'radar_clear_true_samples':sum(s['status'].get('radar_clear') is True for s in tel),'safety_advisory_counts':dict(gates),'direction_agreement_descriptive':dict(cmp),'median_compute_ms':float(np.median(times)),'p95_compute_ms':float(np.percentile(times,95)),'calibration':THONG_SO,'hardware_commands_sent':0,'ground_truth':'UNLABELLED','replay_age':'CAPTURE_TIME_ZERO_NOT_LIVE'}
    (output/'tong_hop_lka_v5.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8');return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('episode');p.add_argument('output');p.add_argument('--goi-y-mask',action='store_true');a=p.parse_args();print(json.dumps(run(a.episode,a.output,a.goi_y_mask),ensure_ascii=False,indent=2))
