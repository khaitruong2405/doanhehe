"""Offline replay; never sends network or motor commands. Existing raw images unchanged."""
import argparse, bisect, json, time, csv
from collections import Counter
from pathlib import Path
import cv2
import numpy as np
from .hinh_anh.lan_metric_v4 import analyze
from .hinh_anh.ghi_du_lieu import _json_default

def run(folder, step=1, video=False):
    folder=Path(folder).resolve(); meta=json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    cfg=meta.get('metric');roi=meta['roi'];body=meta.get('body_mask')
    if not cfg:raise ValueError('Episode missing Metric BEV calibration')
    telemetry=[];p=folder/'cyd_status.jsonl'
    if p.is_file():
        for line in p.read_text(encoding='utf-8').splitlines():
            r=json.loads(line)
            if 'status' in r:telemetry.append(r)
    telemetry.sort(key=lambda r:r['receive_s']); ts=[r['receive_s'] for r in telemetry]
    cnt=Counter();old=Counter();cmd=Counter();reasons=Counter();ms=[];valid_sync=0;writer=None
    cv2.setNumThreads(1)
    with (folder/'frames.jsonl').open(encoding='utf-8') as source, (folder/'replay_v4.jsonl').open('w',encoding='utf-8') as dest, (folder/'day_lai_v4.csv').open('w',encoding='utf-8',newline='') as f:
        table=csv.writer(f);table.writerow(['index','t_s','lane','direction','bend_cm','curve_inv_cm','near_cm','width_cm','clearance_cm','footprint','virtual_left','virtual_right','virtual_reason','human_left_cmd','human_right_cmd','cyd_age_s','ecu_online','radar_clear'])
        try:
            for i,line in enumerate(source):
                if i%step:continue
                row=json.loads(line); img=(folder/row['image']).resolve()
                if folder not in img.parents:raise ValueError('Image path outside episode')
                frame=cv2.imdecode(np.frombuffer(img.read_bytes(),np.uint8),1)
                if frame is None:raise ValueError('Invalid image '+str(img))
                stamp=float(row['monotonic_receive_s']);t=time.perf_counter()
                out,a=analyze(frame,roi,cfg,body,0.,int(row.get('white_threshold',140)))
                ms.append((time.perf_counter()-t)*1000);cnt[a['state']]+=1;old[row.get('lane',{}).get('trang_thai_lan','UNKNOWN')]+=1
                pv=a['virtual_pwm'];j=bisect.bisect_right(ts,stamp)-1
                age=stamp-ts[j] if j>=0 else None
                human=telemetry[j]['status'] if age is not None and age<=.35 else None
                # telemetry is polled on laptop, not time of motor actuation.
                if human:
                    valid_sync+=1
                    l=human.get('manual_left');r=human.get('manual_right')
                    if l is not None and r is not None:cmd['moving_command' if l or r else 'zero_command']+=1
                    # Independent conservative gate for replay; no attempt to infer actual AEB status.
                    if not human.get('ecu_online') or human.get('radar_clear') is not True:
                        pv.update(left=0.,right=0.,reason='REPLAY_ECU_OR_RADAR_NOT_CLEAR')
                else:
                    pv.update(left=0.,right=0.,reason='REPLAY_NO_FRESH_CYD')
                reasons[pv['reason']]+=1
                a['human_command']=human;a['cyd_receive_age_s']=age if human else None
                dest.write(json.dumps({'index':row['index'],'t_receive_s':row['t_receive_s'],**a},default=_json_default,allow_nan=False)+'\n')
                c=a['curve'];e=a['envelope'];h=human or {}
                table.writerow([row['index'],row['t_receive_s'],a['state'],c['huong'],c['khoang_cm'],c['curvature'],a['near_visible_cm'],a['width_cm'],e['clearance_cm'],e['state'],pv['left'],pv['right'],pv['reason'],h.get('manual_left'),h.get('manual_right'),age if human else None,h.get('ecu_online'),h.get('radar_clear')])
                if video:
                    if writer is None:
                        writer=cv2.VideoWriter(str(folder/'replay_v4.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),max(1.,15./step),(640,480))
                        if not writer.isOpened():raise OSError('Cannot create replay video')
                    image=cv2.resize(out,(640,480));cv2.putText(image,f'{a["state"]} {c["huong"]} | DRY RUN ONLY',(8,460),0,.6,(0,255,255),2);writer.write(image)
        finally:
            if writer:writer.release()
    report={'frames':sum(cnt.values()),'step':step,'new_states':dict(cnt),'recorded_old_states':dict(old),'cyd_samples':len(telemetry),'fresh_receive_pairs':valid_sync,'human_command_counts':dict(cmd),'virtual_reasons':dict(reasons),'median_ms':float(np.median(ms)) if ms else None,'p95_ms':float(np.percentile(ms,95)) if ms else None,'ground_truth':'UNLABELLED','motor_output':False,'pwm_calibration':'NOT_MEASURED','body_mask_confirmed':body is not None}
    (folder/'replay_v4_summary.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8');return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('episode');p.add_argument('--step',type=int,default=1);p.add_argument('--video',action='store_true');a=p.parse_args()
    if a.step<1:p.error('--step must be positive')
    print(json.dumps(run(a.episode,a.step,a.video),ensure_ascii=False,indent=2))
