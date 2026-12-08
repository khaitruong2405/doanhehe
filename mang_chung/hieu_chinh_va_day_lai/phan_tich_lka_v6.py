"""Compare V5/V6 on same recorded frames; capture-time replay, no motor transport."""
import argparse,csv,json,time
from collections import Counter
from pathlib import Path
import cv2,numpy as np
from .hinh_anh.lan_metric_v4 import analyze as v5_detect,mask_than
from .hinh_anh.nhan_dien_lan_opencv import phan_tich,_vung_tong
from .hinh_anh.buoc_chuyen_dong_v6 import BuocCucBo
from .hinh_anh.lan_cong_v6 import analyze as v6_detect
from .hinh_anh.dieu_khien_lka_v5 import LKA as LKA5
from .hinh_anh.dieu_khien_lka_v6 import LKA as LKA6,THONG_SO

def run(folder,output):
    folder=Path(folder).resolve();output=Path(output).resolve()
    if output==folder or folder in output.parents:raise ValueError('Use separate output folder')
    output.mkdir(parents=True,exist_ok=True);meta=json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    c5,c6=LKA5(),LKA6();local=BuocCucBo();local_counts=Counter();count=[Counter(),Counter()];reason=[Counter(),Counter()];times=[[],[]];moves=[[],[]];source=Counter();recorded=Counter();rows=[];start=None
    cv2.setNumThreads(1)
    for line in (folder/'frames.jsonl').read_text(encoding='utf-8').splitlines():
        r=json.loads(line);ip=(folder/r['image']).resolve()
        if folder not in ip.parents:raise ValueError('Invalid path')
        im=cv2.imdecode(np.frombuffer(ip.read_bytes(),np.uint8),1)
        if im is None:raise ValueError('Bad image')
        stamp=float(r['monotonic_receive_s']);start=stamp if start is None else start;pose=r.get('odometry');white=int(r.get('white_threshold',140))
        args=(im,meta['roi'],meta['metric'],meta.get('body_mask'),0.,white)
        recorded[(r.get('lka_v4') or {}).get('state','UNKNOWN')]+=1;vals=[]
        for i,(det,ctl) in enumerate(((v5_detect,c5),(v6_detect,c6))):
            t=time.perf_counter();_,a=det(*args)
            if i:
                if a['state']=='FULL' or (a['state']=='LOST' and ctl.memory is not None):
                    body=mask_than((im.shape[1],im.shape[0]),meta.get('body_mask'));work=cv2.bitwise_and(im,im,mask=body);region=cv2.bitwise_and(_vung_tong(*im.shape[:2],meta['roi']),body);paint=cv2.bitwise_and(phan_tich(work,meta['roi'],white)[2],body)
                    step=local.for_lane(a,ctl,work,paint,region,meta['metric'],stamp)
                else:
                    if local.ref is not None:local.reset()
                    step={'valid':False,'reason':'NO_MEMORY_NEEDED','stamp':stamp}
                local_counts[step['reason']]+=1;p=ctl.update(a,stamp,0.,step=step)
            else:p=ctl.update(a,stamp,0.)
            times[i].append((time.perf_counter()-t)*1000)
            count[i][a['state']]+=1;reason[i][p['reason']]+=1;moves[i].append((stamp,bool(p['left'] or p['right'])))
            if i:source[a.get('source','UNKNOWN')]+=1
            vals.extend([a['state'],a.get('source','V5'),a['curve']['huong'],p['left'],p['right'],p['reason']])
        rows.append([r['index'],round(stamp-start,4),pose.get('state') if pose else None,step['reason'],*vals])
    with (output/'ket_qua_lka_v6.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['frame','time_s','recorded_pose','local_step']+[f'v{v}_{k}' for v in (5,6) for k in ('state','source','bend','left','right','reason')]);w.writerows(rows)
    def gaps(m):
        st=None;last=None;dur=[]
        for t,ok in m:
            if not ok and st is None:st=t
            if ok and st is not None:dur.append(t-st);st=None
            last=t
        if st is not None:dur.append(last-st)
        return {'count':len(dur),'longest_s':round(max(dur,default=0),3)}
    report={'frames':len(rows),'recorded_states':dict(recorded),'v6_source':dict(source),'local_step_reasons':dict(local_counts),'mask_confirmed':meta.get('body_mask') is not None,'calibration':THONG_SO,'hardware_commands_sent':0,'limits':'Unlabelled frames; replay recomputes local steps, age=0; time is compute only; no closed-loop motion or safety test.'}
    for i in range(2):report['v'+str(i+5)]={'states':dict(count[i]),'reasons':dict(reason[i]),'nonzero':sum(ok for _,ok in moves[i]),'gaps':gaps(moves[i]),'median_ms':round(float(np.median(times[i])),2),'p95_ms':round(float(np.percentile(times[i],95)),2)}
    (output/'tong_hop_lka_v6.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('episode');p.add_argument('output');a=p.parse_args();print(json.dumps(run(a.episode,a.output),ensure_ascii=False,indent=2))
