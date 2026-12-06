"""Metric BEV observation only. x right, z forward from front bumper, centimetres.
Calibrate using a measured ground rectangle, aligned and centred relative to vehicle.
No motion command, no unregistered path replay.
"""
import json, math, time
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np

TI_LE=3.0
KICH_THUOC=(320,240)

def tao_cau_hinh(points,size,width,depth,near):
    w,h=map(int,size); p=np.asarray(points,np.float64)
    if p.shape!=(4,2) or not np.isfinite(p).all() or w<2 or h<2:raise ValueError('Cần 4 điểm ảnh hợp lệ.')
    if not (np.all(p>=0) and np.all(p<=[w-1,h-1])):raise ValueError('Điểm nằm ngoài ảnh.')
    width,depth,near=map(float,(width,depth,near))
    if not (5<=width<=100 and 8<=depth<=100 and 0<=near<=70 and near+depth<=79):raise ValueError('Kiểm tra kích thước và khoảng cách (cm).')
    if not (p[0,0]<p[1,0] and p[3,0]<p[2,0] and max(p[:2,1])<min(p[2:,1])):raise ValueError('Thứ tự: xa trái, xa phải, gần phải, gần trái.')
    if not cv2.isContourConvex(p.astype(np.float32)) or abs(cv2.contourArea(p.astype(np.float32)))<.018*w*h:raise ValueError('Hình hiệu chỉnh quá nhỏ hoặc không lồi.')
    dst=np.float32([[-width/2,near+depth],[width/2,near+depth],[width/2,near],[-width/2,near]])
    H=cv2.getPerspectiveTransform(p.astype(np.float32),dst)
    d=np.c_[p,np.ones(4)]@H[2]
    if not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-10 or min(abs(d))<1e-7 or not (np.all(d>0) or np.all(d<0)):raise ValueError('Ma trận phối cảnh không hợp lệ.')
    return {'version':1,'size':[w,h],'points':p.tolist(),'width_cm':width,'depth_cm':depth,'near_cm':near}

def ma_tran(cfg,size):
    if list(size)!=cfg['size']:raise ValueError('Độ phân giải thay đổi — hiệu chỉnh lại Metric BEV.')
    c=tao_cau_hinh(cfg['points'],size,cfg['width_cm'],cfg['depth_cm'],cfg['near_cm']);w,d,n=c['width_cm'],c['depth_cm'],c['near_cm']
    return cv2.getPerspectiveTransform(np.float32(c['points']),np.float32([[-w/2,n+d],[w/2,n+d],[w/2,n],[-w/2,n]]))

def luu(path,cfg):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True); t=p.with_suffix('.tmp');t.write_text(json.dumps(cfg,indent=2),encoding='utf-8');t.replace(p)

def doc(path):
    c=json.loads(Path(path).read_text(encoding='utf-8'));return tao_cau_hinh(c['points'],c['size'],c['width_cm'],c['depth_cm'],c['near_cm'])

def chieu(points,H,cfg):
    p=np.asarray(points,np.float64).reshape(-1,2);hp=np.c_[p,np.ones(len(p))]@H.T
    ref=np.mean(cfg['points'],axis=0); den=(H@np.r_[ref,1])[2]
    valid=(hp[:,2]*np.sign(den)>max(1e-7,abs(den)*.20)); q=np.full((len(p),2),np.nan);q[valid]=hp[valid,:2]/hp[valid,2,None]
    # Four markers calibrate a homography, not a crop. Reject sky, off-image and display bounds.
    w,h=cfg['size'];inside=(p[:,0]>=0)&(p[:,0]<=w-1)&(p[:,1]>=0)&(p[:,1]<=h-1)
    ok=inside&np.isfinite(q).all(axis=1)&(q[:,1]>=0)&(q[:,1]<=239/TI_LE)&(abs(q[:,0])<=159.5/TI_LE)
    return q,ok

@lru_cache(maxsize=4)
def _ban_do_chieu(cfg_json):
    cfg=json.loads(cfg_json);w,h=cfg['size'];H=ma_tran(cfg,(w,h))
    T=np.array([[TI_LE,0,159.5],[0,-TI_LE,239],[0,0,1]],float)
    inv=np.linalg.inv(T@H); yy,xx=np.indices((240,320),dtype=np.float64)
    q=np.stack((xx,yy,np.ones_like(xx)),axis=-1)@inv.T
    good=np.abs(q[:,:,2])>1e-9
    uv=np.full(q[:,:,:2].shape,-1.,dtype=np.float64);uv[good]=q[good,:2]/q[good,2,None]
    ref=(H@np.r_[np.mean(cfg['points'],axis=0),1])[2]
    den=uv[:,:,0]*H[2,0]+uv[:,:,1]*H[2,1]+H[2,2]
    good&=(den*np.sign(ref)>max(1e-7,abs(ref)*.20)) & (uv[:,:,0]>=0)&(uv[:,:,0]<=w-1)&(uv[:,:,1]>=0)&(uv[:,:,1]<=h-1)
    uv[~good]=-1
    return H,uv[:,:,0].astype(np.float32),uv[:,:,1].astype(np.float32),good

def pixel(p):return tuple(np.rint([159.5+p[0]*TI_LE,239-p[1]*TI_LE]).astype(int))

def huong_cua(centers):
    """Observed midpoint chain only. Candidate preview, not steering or exact bend start."""
    q=np.asarray(centers,float).reshape(-1,2)
    unknown={'huong':'UNKNOWN','khoang_cm':None,'goc_deg':None}
    if len(q)<6:return unknown
    q=q[np.argsort(q[:,1])];z=q[:,1];x=q[:,0]
    if np.ptp(z)<16:return unknown
    # fit in metric coordinates within supported range only, require enough data in both halves
    if np.count_nonzero(z<=z[0]+.45*np.ptp(z))<3 or np.count_nonzero(z>=z[-1]-.45*np.ptp(z))<3:return unknown
    if np.max(np.diff(z))>9:return unknown
    zz=z-z[0];coef=np.polyfit(zz,x,2)
    if np.median(abs(x-np.polyval(coef,zz)))>1.8:return unknown
    angle=np.rad2deg(np.arctan(2*coef[0]*zz+coef[1]));delta=float(angle[-1]-angle[0]);
    if abs(delta)<12:return {'huong':'STRAIGHT','khoang_cm':None,'goc_deg':round(delta,1)}
    # First observed sample with >=12 degrees tangent change relative to nearest observed tangent.
    indices=np.flatnonzero(abs(angle-angle[0])>=12)
    return {'huong':'RIGHT' if delta>0 else 'LEFT','khoang_cm':round(float(z[indices[0]]),1),'goc_deg':round(delta,1)}

def phan_tich_metric(frame,mask,info,cfg):
    h,w=frame.shape[:2];ma_tran(cfg,(w,h)) if list((w,h))!=cfg['size'] else None
    H,mx,my,valid=_ban_do_chieu(json.dumps(cfg,sort_keys=True))
    out=cv2.remap(frame,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    m=cv2.remap(mask,mx,my,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)
    out[~valid]=0;m[~valid]=0
    yy=(239-np.arange(240))/TI_LE
    # Mark measured longitudinal interval; outside it, distance is extrapolated, not verified.
    core=(yy>=cfg['near_cm'])&(yy<=cfg['near_cm']+cfg['depth_cm'])
    visible=yy[np.any(valid,axis=1)]
    visible_cm=[round(float(visible.min()),1),round(float(visible.max()),1)] if len(visible) else None
    # Component must not touch invalid camera coverage or the output boundary.
    safe=cv2.erode(valid.astype(np.uint8),np.ones((5,5),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    centers=[];paths={};width_check={"nominal_cm":27.,"observed_median_cm":None,"valid_fraction":0.,"consistent":False}
    for side,key,col in [('L','bien_trai',(70,235,80)),('R','bien_phai',(255,145,35))]:
        raw=info.get(key,[]);q,ok=chieu([(x,y) for y,x in raw],H,cfg);q=q[ok];paths[side]=q
        for pt in q:cv2.circle(out,pixel(pt),2,col,-1)
    if info.get('trang_thai_lan')=='FULL':
        a=np.asarray(info.get('diem',[]),float).reshape(-1,3)
        if len(a):
            l,vl=chieu(a[:,[1,0]],H,cfg);r,vr=chieu(a[:,[2,0]],H,cfg)
            use=vl&vr&(np.linalg.norm(r-l,axis=1)>=8)&(np.linalg.norm(r-l,axis=1)<=80)
            ll,rr=l[use],r[use];mid=(ll+rr)/2
            centers=mid.tolist()
            # Check normal separation, not horizontal scanline width (biased on curves).
            if len(mid)>=6:
                order=np.argsort(mid[:,1]);mid=mid[order];dif=(rr-ll)[order]
                tangent=np.gradient(mid,axis=0);norm=np.linalg.norm(tangent,axis=1);good=norm>.1
                normal=np.abs(dif[good,0]*tangent[good,1]-dif[good,1]*tangent[good,0])/norm[good]
                if len(normal)>=6:
                    median=float(np.median(normal));fraction=float(np.mean((normal>=18.9)&(normal<=35.1)))
                    width_check.update(observed_median_cm=round(median,2),valid_fraction=round(fraction,3),consistent=bool(fraction>=.70))
    for p in centers:cv2.circle(out,pixel(p),2,(0,235,255),-1)
    # Mark individually observed dash candidates, never assume their ordinal identity.
    contours,_=cv2.findContours(m,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE);marks=[]
    for c in contours:
        if cv2.contourArea(c)<8:continue
        (u,v),(a,b),angle=cv2.minAreaRect(c);long=max(a,b)/TI_LE;short=min(a,b)/TI_LE
        if not(7<=long<=13 and .45<=short<=5.5 and long>=2*short):continue
        box=cv2.boxPoints(((u,v),(a,b),angle));z=(239-v)/TI_LE;x=(u-159.5)/TI_LE
        if min(box[:,0])<=1 or max(box[:,0])>=318 or min(box[:,1])<=1 or max(box[:,1])>=238:continue
        zz=(239-box[:,1])/TI_LE
        coords=c.reshape(-1,2)
        if not np.all(safe[coords[:,1],coords[:,0]]):continue
        extrap=bool(min(zz)<cfg['near_cm'] or max(zz)>cfg['near_cm']+cfg['depth_cm'] or np.max(abs((box[:,0]-159.5)/TI_LE))>cfg['width_cm']/2)
        # Accept only candidates close to a currently observed boundary; false positives still possible.
        ds=[(float(np.min(np.linalg.norm(q-[x,z],axis=1))),side) for side,q in paths.items() if len(q)]
        dist,side=min(ds) if ds else (float('inf'),'?')
        if dist>4:side='?' # independent candidate, not associated to ego lane
        marks.append((z,x,long,box,side,extrap))
    marks.sort(key=lambda a:a[0]);result=[]
    for i,(z,x,long,box,side,extrap) in enumerate(marks,1):
        col=(255,210,30) if side!='?' else (160,160,160)
        cv2.polylines(out,[np.rint(box).astype(np.int32)],True,col,1)
        label=f'V{i}{"*" if extrap else ""}{"?" if side=="?" else ""} {z:.0f}cm'
        u,v=pixel((x,z));tx=max(30,min(245,u+5));ty=max(10,min(229,v-3))
        cv2.putText(out,label,(tx,ty),cv2.FONT_HERSHEY_SIMPLEX,.32,(0,0,0),3,cv2.LINE_AA)
        cv2.putText(out,label,(tx,ty),cv2.FONT_HERSHEY_SIMPLEX,.32,col,1,cv2.LINE_AA)
        result.append({'id':f'V{i}','x_cm':round(x,1),'z_cm':round(z,1),'length_cm':round(long,1),'bien':side,'ngoai_suy':extrap})
    for zz in (cfg['near_cm'],cfg['near_cm']+cfg['depth_cm']):
        y=239-round(zz*TI_LE)
        if 0<=y<240:
            for x in range(0,320,12):cv2.line(out,(x,y),(min(319,x+5),y),(90,145,190),1)
    for z in range(10,80,10):
        y=239-int(z*TI_LE);cv2.line(out,(0,y),(10,y),(170,170,170),1);cv2.putText(out,str(z),(12,y+3),cv2.FONT_HERSHEY_SIMPLEX,.32,(200,200,200),1)
    cv2.line(out,(144,238),(176,238),(255,0,255),2)
    # 17 cm nominal centre spacing on straight sections; chord on curves can be shorter.
    spacings=[]
    for side in ('L','R'):
        pts=[v for v in result if v['bien']==side]
        for a,b in zip(pts,pts[1:]):
            delta=math.hypot(b['x_cm']-a['x_cm'],b['z_cm']-a['z_cm'])
            spacings.append({'bien':side,'tam_tam_cm':round(delta,1),'gan_17_cm':bool(14<=delta<=20)})
    bend=huong_cua(centers)
    if info.get('trang_thai_lan') in ('LEFT_ONLY','RIGHT_ONLY'):
        side='L' if info['trang_thai_lan']=='LEFT_ONLY' else 'R';bend=huong_cua(paths[side]);bend['khoang_cm']=None # biên không phải quỹ đạo xe
    bend['ngoai_suy_cua']=bend['khoang_cm'] is not None and (not cfg['near_cm']<=bend['khoang_cm']<=cfg['near_cm']+cfg['depth_cm'] or any(abs(p[0])>cfg['width_cm']/2 or not cfg['near_cm']<=p[1]<=cfg['near_cm']+cfg['depth_cm'] for p in centers))
    return out,{**bend,'vung_nhin_cm':visible_cm,'vach':result,'khoang_tam_vach':spacings,'path_cm':centers,'lane_width_check':width_check,'trang_thai_lan':info.get('trang_thai_lan','LOST')}

class BoNhoQuanSat:
    """Last observed path in OLD vehicle coordinates. Never transformed into current coordinates."""
    def __init__(self):self.path=[];self.stamp=None
    def reset(self):self.path=[];self.stamp=None
    def update(self,info,now):
        if info.get('trang_thai_lan')=='FULL' and len(info.get('path_cm',[]))>=6 and info.get('huong')!='UNKNOWN':
            self.path=[list(p) for p in info['path_cm']];self.stamp=now
        if self.stamp is None:return None
        age=now-self.stamp
        if age>.5 or age<0:self.reset();return None
        return {'age_ms':round(age*1000),'points':len(self.path),'registered':False}
