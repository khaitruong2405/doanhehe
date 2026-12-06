"""Offline replay of raw recorded frames. No network or hardware commands."""
import argparse, json, time
from pathlib import Path
from collections import Counter
import cv2
import numpy as np
from .hinh_anh.nhan_dien_lan_opencv import phan_tich,_vung_tong
from .hinh_anh.roi_dong import tim_roi_dong
from .hinh_anh.giam_sat_bien_sa_hinh import giam_sat
from .hinh_anh.bev_theo_cm import phan_tich_metric
from .hinh_anh.do_chuyen_dong import DoChuyenDong
from .hinh_anh.ban_do_cuc_bo import BanDoCucBo
from .hinh_anh.ghi_du_lieu import _json_default


def run(folder):
    folder=Path(folder);meta=json.loads((folder/'metadata.json').read_text(encoding='utf-8'));roi=meta['roi'];cfg=meta.get('metric');vo=DoChuyenDong();mapping=BanDoCucBo()
    counts=Counter();gates=Counter();times=[];last_stamp=None;gaps=0;frames=0;last_pose=None
    cv2.setNumThreads(1)
    with (folder/'frames.jsonl').open(encoding='utf-8') as source,(folder/'replay.jsonl').open('w',encoding='utf-8') as dest:
        for row in map(json.loads,source):
            image=(folder/row['image']).resolve()
            if folder.resolve() not in image.parents:raise ValueError('Image path outside episode')
            frame=cv2.imdecode(np.frombuffer(image.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
            if frame is None:raise ValueError('Invalid image: '+str(image))
            stamp=float(row['monotonic_receive_s']);white=int(row.get('white_threshold',140));dark=int(row.get('dark_threshold',75))
            if last_stamp is not None and stamp<=last_stamp:raise ValueError('Nonmonotonic timestamps')
            if last_stamp is not None and stamp-last_stamp>.15:gaps+=1
            last_stamp=stamp;t0=time.perf_counter()
            _,edge,mask,_=phan_tich(frame,roi,white);_,lane=tim_roi_dong(frame,roi,edge,mask,white)
            _,_,road=giam_sat(frame,_vung_tong(*frame.shape[:2],roi),dark)
            metric=phan_tich_metric(frame,mask,lane,cfg)[1] if cfg else {}
            pose=vo.update(frame,mask,_vung_tong(*frame.shape[:2],roi),cfg,stamp) if cfg else {'state':'WAIT'}
            path=mapping.update(metric,pose,stamp);ms=(time.perf_counter()-t0)*1000;times.append(ms);frames+=1
            counts['lane_'+lane['trang_thai_lan']]+=1;counts['vo_'+pose['state']]+=1;counts['road_'+road['trang_thai']]+=1
            # Count fresh fit attempts, not stale results copied to display frames.
            if vo.last_stamp==stamp:
                for d in pose.get('diagnostics',[]):gates[d.get('gate','UNKNOWN')]+=1
            if pose['state'] in ('READY','OK'):last_pose={k:pose.get(k) for k in ('x_cm','z_cm','yaw_deg','distance_cm')}
            dest.write(json.dumps({'index':row['index'],'t_receive_s':row['t_receive_s'],'lane':lane,'metric':metric,'odometry':pose,'registered':path,'road':road,'ms':ms},ensure_ascii=False,default=_json_default,allow_nan=False)+'\n')
    summary={'frames':frames,'states':dict(counts),'fit_attempt_gates':dict(gates),'receive_gaps_over_150ms':gaps,'processing_median_ms':float(np.median(times)) if times else None,'processing_p95_ms':float(np.percentile(times,95)) if times else None,'last_valid_pose_estimate':last_pose,'ground_truth_accuracy':'NOT_MEASURED','motor_output':False}
    (folder/'replay_summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8');return summary

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('episode');args=ap.parse_args();print(json.dumps(run(args.episode),indent=2,ensure_ascii=False))
