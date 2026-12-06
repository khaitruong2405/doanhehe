"""Metric lane prototype; image coordinates -> x right, z forward from front bumper.
All outputs are observation or virtual normalized PWM, never hardware commands.
"""
import math,json
import cv2
import numpy as np
from .bev_theo_cm import _ban_do_chieu, TI_LE, pixel
from .nhan_dien_lan_opencv import _vung_tong

WIDTH=27.; HALF=WIDTH/2; CAR_W=17.5; CAR_L=26.; TRACK=13.5

def mask_than(size, config):
    w,h=size; m=np.full((h,w),255,np.uint8)
    if config is None:return m
    if config.get('size')!=[w,h]:raise ValueError('Mask than xe sai do phan giai')
    p=np.asarray(config.get('polygon',[]),float)
    if p.size==0:
        if not config.get('no_body'):raise ValueError('Chua xac nhan mask')
        return m
    if p.ndim!=2 or p.shape[1]!=2 or len(p)<3 or not np.isfinite(p).all() or np.any(p<0) or np.any(p>1):
        raise ValueError('Mask than xe khong hop le')
    cv2.fillPoly(m,[np.rint(p*[w-1,h-1]).astype(np.int32)],0)
    return m

def _runs(row):
    c=np.diff(np.r_[False,row>0,False].astype(np.int8))
    return zip(np.flatnonzero(c==1),np.flatnonzero(c==-1))

def _tracks(mask):
    # sample approximately 2 cm apart; each candidate has a real white run.
    levels=[]; ends=[]
    for y in range(237,5,-6):
        z=(239-y)/TI_LE; xs=[]
        for a,b in _runs(mask[y]):
            if 1<=b-a<=16:xs.append((float((a+b-1)/2-159.5)/TI_LE,z))
        nodes=[]
        for x,z in xs:
            best=(1.,[(x,z)],0.)
            for prev in reversed(levels):
                if z-prev[0]>14:break
                for sc,path,sl in prev[1]:
                    px,pz=path[-1];dz=z-pz; dx=x-px
                    if abs(dx)>1.5+2.*dz:continue
                    slope=dx/dz
                    if len(path)>1 and abs(slope-sl)>.75+.075*dz:continue
                    score=sc+1.-.045*(dz-2)-.22*abs(slope-sl)
                    if score>best[0]:best=(score,path+[(x,z)],slope)
            nodes.append(best)
        levels.append((z,nodes));ends.extend(nodes)
    # Retain independent chains rather than many prefixes of one chain.
    tracks=[]
    for score,path,_ in sorted(ends,key=lambda p:p[0],reverse=True):
        q=np.array(path,float)
        if len(q)<5 or np.ptp(q[:,1])<10:continue
        if any(len(set(path)&set(t['points']))>.60*min(len(path),len(t['points'])) for t in tracks):continue
        # robust smooth polynomial on observed support only
        zz=q[:,1]; origin=zz[0]; xx=q[:,0]
        degree=2 if len(q)>=8 and np.ptp(zz)>=18 else 1
        c=np.polyfit(zz-origin,xx,degree)
        residual=np.abs(xx-np.polyval(c,zz-origin))
        good=residual<=2.2
        if good.sum()<5 or good.mean()<.75:continue
        q=q[good]; zz=q[:,1]; xx=q[:,0]
        if np.ptp(zz)<10:continue
        c=np.polyfit(zz-origin,xx,degree)
        if np.median(np.abs(xx-np.polyval(c,zz-origin)))>1.25:continue
        # restrict to sections with actual support, gaps at most 14 cm
        if np.max(np.diff(zz))>14.01:continue
        tracks.append(dict(points=[tuple(v) for v in q],q=q,c=c,origin=origin,
                           lo=float(zz[0]),hi=float(zz[-1]),score=float(score),
                           coverage=float(len(q)*2/(np.ptp(zz)+2))))
        if len(tracks)>=10:break
    return tracks

def _x(t,z):return np.polyval(t['c'],np.asarray(z)-t['origin'])
def _slope(t,z):return np.polyval(np.polyder(t['c']),np.asarray(z)-t['origin'])

def _offset(t,side):
    z=np.arange(t['lo'],t['hi']+.01,1.)
    x=_x(t,z); slope=_slope(t,z)
    # tangent (dx/dz,1); right unit normal (1,-dx/dz)/norm
    n=HALF/np.sqrt(1+slope*slope)*(1 if side=='L' else -1)
    q=np.c_[x+n,z-n*slope]
    return q[np.argsort(q[:,1])]

def _pair(tracks):
    best=None
    for l in tracks:
        for r in tracks:
            if l is r:continue
            lo=max(l['lo'],r['lo']);hi=min(l['hi'],r['hi'])
            if hi-lo<12:continue
            z=np.arange(lo,hi+.01,2.)
            xl,xr=_x(l,z),_x(r,z);sl,sr=_slope(l,z),_slope(r,z)
            normal=(xr-xl)/np.sqrt(1+((sl+sr)/2)**2)
            good=(normal>=22)&(normal<=32)&(abs(sl-sr)<.85)
            if np.mean(good)<.85 or np.any(xr<=xl):continue
            mid=(xl+xr)/2
            # lane containing vehicle centre at nearest measured section
            if abs(mid[0])>12:continue
            # prefer two distinct real observations and stable physical width
            score=l['score']+r['score']-.9*abs(np.median(normal)-WIDTH)-.6*abs(mid[0])-.15*lo
            if best is None or score>best[0]:
                best=(score,l,r,np.c_[mid[good],z[good]],float(np.median(normal)))
    return best

def _single(tracks):
    opts=[]
    for t in tracks:
        # Only assign a side when the closest observed segment has plausible
        # lateral position. At far range, side is inherently ambiguous.
        z=t['lo'];x=float(_x(t,z))
        if z>28 or not 6<=abs(x)<=22 or t['hi']-z<14:continue
        side='L' if x<0 else 'R';q=_offset(t,side)
        if abs(q[0,0])>10 or np.max(np.diff(q[:,1]))>8:continue
        score=t['score']-.7*abs(abs(x)-HALF)-.15*z
        opts.append((score,t,side,q))
    opts.sort(key=lambda a:a[0],reverse=True)
    if not opts:return None
    if len(opts)>1 and opts[0][2]!=opts[1][2] and opts[0][0]-opts[1][0]<3:return None
    return opts[0]

def _curve(path):
    q=np.asarray(path,float).reshape(-1,2)
    if len(q)<6 or np.ptp(q[:,1])<12:return dict(huong='UNKNOWN',khoang_cm=None,curvature=None,heading_deg=None)
    z=q[:,1];x=q[:,0];o=z[0];p=np.polyfit(z-o,x,2)
    if np.median(abs(x-np.polyval(p,z-o)))>2:return dict(huong='UNKNOWN',khoang_cm=None,curvature=None,heading_deg=None)
    s=np.polyval(np.polyder(p),z-o);heading=np.degrees(np.arctan(s))
    k=2*p[0]/(1+s*s)**1.5
    # Detection of curvature at sampled positions; not exact onset.
    ix=np.flatnonzero((abs(k)>.012)&(abs(heading-heading[0])>9))
    direction='RIGHT' if heading[-1]-heading[0]>9 else 'LEFT' if heading[-1]-heading[0]<-9 else 'STRAIGHT'
    return dict(huong=direction,khoang_cm=float(z[ix[0]]) if len(ix) and direction!='STRAIGHT' else None,
                curvature=float(np.median(k)),heading_deg=float(heading[0]))

def _envelope(path):
    # Geometric clearance of a centered rectangular vehicle on the observed
    # path. Not proof of safety: unseen/current body and obstacle not measured.
    q=np.asarray(path,float).reshape(-1,2)
    if len(q)<8:return {'state':'UNKNOWN','clearance_cm':None,'samples':0}
    z=q[:,1]; x=q[:,0]
    if np.any(np.diff(z)<=0):return {'state':'UNKNOWN','clearance_cm':None,'samples':0}
    # evaluate corners only where the whole footprint has observed support
    vals=[]
    for i in range(1,len(q)-1):
        p=q[i];t=q[i+1]-q[i-1];n=np.linalg.norm(t)
        if n<.1:continue
        t=t/n; right=np.array([t[1],-t[0]])
        corners=np.array([p+a*t*CAR_L/2+b*right*CAR_W/2 for a in (-1,1) for b in (-1,1)])
        if corners[:,1].min()<z[0] or corners[:,1].max()>z[-1]:continue
        for corner in corners:
            # nearest segment projection rather than nearest sampled point
            v=q[1:]-q[:-1];s=np.sum((corner-q[:-1])*v,axis=1)/np.maximum(np.sum(v*v,axis=1),1e-6)
            ds=np.linalg.norm(corner-(q[:-1]+np.clip(s,0,1)[:,None]*v),axis=1)
            vals.append(HALF-float(ds.min()))
    if not vals:return {'state':'UNKNOWN','clearance_cm':None,'samples':0}
    clearance=min(vals)
    return {'state':'RISK' if clearance<1.5 else 'PREVIEW_ONLY','clearance_cm':round(clearance,2),'samples':len(vals)}

def _dry(path,state,curve,env,mask_ready,age):
    # Virtual command only. No transport, no motor scaling, no real permit.
    out={'enabled_hardware':False,'mode':'DRY_RUN','left':0.,'right':0.,'reason':'NO_PATH'}
    if state not in ('FULL','LEFT_ONLY','RIGHT_ONLY'):return out
    if not mask_ready:out['reason']='BODY_MASK_NOT_CONFIRMED';return out
    if not 0<=age<=.15:out['reason']='STALE';return out
    q=np.asarray(path,float)
    if len(q)<6 or q[0,1]>20 or q[-1,1]<22:out['reason']='NEAR_PATH_UNOBSERVED';return out
    if env['state']=='RISK':out['reason']='FOOTPRINT_RISK';return out
    if curve['huong']=='UNKNOWN':out['reason']='CURVATURE_UNKNOWN';return out
    target_z=min(25.,q[-1,1]); target_x=float(np.interp(target_z,q[:,1],q[:,0]))
    # Front-referenced preview, not calibrated wheel-centre control.
    # Right-positive curvature -> left side faster.
    k=2*target_x/max(target_x**2+target_z**2,1.)
    base=18. if state=='FULL' else 10.
    if curve['huong']!='STRAIGHT':base*=.7
    if env['state']=='UNKNOWN':base*=.6
    left=base*(1+k*TRACK/2);right=base*(1-k*TRACK/2)
    out.update(left=round(float(np.clip(left,0,30)),2),right=round(float(np.clip(right,0,30)),2),
               reason='VIRTUAL_TWO' if state=='FULL' else 'VIRTUAL_ONE',
               target_cm=[round(target_x,2),round(target_z,2)])
    return out

def analyze(frame,roi,cfg,body=None,age=0.,white=140):
    h,w=frame.shape[:2]
    if list((w,h))!=cfg['size']:raise ValueError('Can hieu chinh lai Metric BEV')
    bodymask=mask_than((w,h),body)
    H,mx,my,valid=_ban_do_chieu(json.dumps(cfg,sort_keys=True))
    out=cv2.remap(frame,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    # Use whole camera geometry within ROI total. No fixed lane reference.
    region=cv2.bitwise_and(_vung_tong(h,w,roi),bodymask)
    valid=valid & (cv2.remap(region,mx,my,cv2.INTER_NEAREST)>0)
    out[~valid]=0
    gray=cv2.cvtColor(out,cv2.COLOR_BGR2GRAY)
    chroma=out.max(2).astype(np.int16)-out.min(2).astype(np.int16)
    # metric-scale ridges; reject broad bright regions and invalid image border.
    ridge=cv2.morphologyEx(gray,cv2.MORPH_TOPHAT,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(17,17)))
    candidate=((gray>=max(80,white-35))&(chroma<=85)&(ridge>=12)&valid).astype(np.uint8)*255
    candidate=cv2.morphologyEx(candidate,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    safe=cv2.erode(valid.astype(np.uint8),np.ones((3,3),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)>0
    candidate[~safe]=0
    # filter by physical transverse thickness and region area; preserve long curves
    n,lab,stats,_=cv2.connectedComponentsWithStats(candidate,8)
    dist=cv2.distanceTransform(candidate,cv2.DIST_L2,5);keep=np.zeros(n,np.uint8);marks=[]
    for i in range(1,n):
        xx,yy,bw,bh,area=stats[i];sel=(lab[yy:yy+bh,xx:xx+bw]==i)
        if area<9 or area>4500 or np.max(dist[yy:yy+bh,xx:xx+bw][sel])>9:continue
        keep[i]=255
        ys,xs=np.nonzero(sel);pts=np.c_[xs+xx,ys+yy].astype(np.float32)
        (u,v),(a,b),angle=cv2.minAreaRect(pts)
        long=max(a,b)/TI_LE;short=min(a,b)/TI_LE
        if 6.5<=long<=13.5 and .45<=short<=5 and long>=1.8*short:
            marks.append({'x_cm':round((u-159.5)/TI_LE,2),'z_cm':round((239-v)/TI_LE,2),'length_cm':round(long,2)})
    mask=keep[lab];tracks=_tracks(mask);pair=_pair(tracks);single=None
    q=np.empty((0,2));state='LOST';width=None;chosen=[]
    if pair:
        _,l,r,q,width=pair;state='FULL';chosen=[(l,'L'),(r,'R')]
    else:
        single=_single(tracks)
        if single:
            _,t,side,q=single;state='LEFT_ONLY' if side=='L' else 'RIGHT_ONLY';chosen=[(t,side)]
    # Keep inferred centre separate from observed boundaries.
    q=q[np.isfinite(q).all(axis=1)&(q[:,1]>=0)&(q[:,1]<=80)]
    q=q[np.argsort(q[:,1])]
    if len(q)>1:q=q[np.r_[True,np.diff(q[:,1])>.1]]
    curve=_curve(q);env=_envelope(q)
    if state!='FULL' and env['state']=='PREVIEW_ONLY':env['state']='UNKNOWN'
    pwm=_dry(q,state,curve,env,body is not None,age)
    for t,side in chosen:
        col=(70,235,80) if side=='L' else (255,145,35)
        for pt in t['q']:cv2.circle(out,pixel(pt),2,col,-1)
    for i,pt in enumerate(q):
        if i%2==0:cv2.circle(out,pixel(pt),2,(0,235,255),-1)
    marks.sort(key=lambda m:m['z_cm'])
    for i,m in enumerate(marks,1):
        m['id']=f'V{i}' # per-frame label, never global identity
        u,v=pixel([m['x_cm'],m['z_cm']]);cv2.circle(out,(u,v),3,(255,210,30),1)
        cv2.putText(out,f'V{i} {m["z_cm"]:.0f}',(min(267,max(0,u+4)),max(10,v)),cv2.FONT_HERSHEY_SIMPLEX,.32,(255,210,30),1,cv2.LINE_AA)
    for z in range(10,80,10):
        y=239-round(z*TI_LE);cv2.line(out,(0,y),(8,y),(170,170,170),1);cv2.putText(out,str(z),(10,y+3),0,.32,(200,200,200),1)
    cv2.line(out,(144,238),(176,238),(255,0,255),2)
    return out,{'state':state,'center_inferred':state!='FULL','path_cm':q.round(3).tolist(),'width_cm':width,
                'marks':marks,'tracks':len(tracks),'curve':curve,'envelope':env,'virtual_pwm':pwm,
                'mask_confirmed':body is not None,'near_visible_cm':float((239-np.flatnonzero(valid.any(1))[-1])/TI_LE) if valid.any() else None}

class MocVach:
    """IDs local to a pose-valid session. Do not relink identical dashes across a gap."""
    def __init__(self):self.reset()
    def reset(self):self.prev=[];self.last=None;self.seq=0
    def update(self,marks,pose,stamp):
        if pose.get('state') not in ('READY','OK') or abs(float(pose.get('measurement_stamp',-1))-stamp)>.001:
            self.prev=[];self.last=None;return []
        if self.last is not None and (stamp<=self.last or stamp-self.last>.20):self.prev=[]
        theta=math.radians(pose['yaw_deg']);c,s=math.cos(theta),math.sin(theta)
        R=np.array([[c,s],[-s,c]]);pos=np.array([pose['x_cm'],pose['z_cm']])
        old=list(self.prev);now=[];result=[]
        for m in marks:
            pt=R@np.array([m['x_cm'],m['z_cm']])+pos
            ds=sorted((float(np.linalg.norm(pt-q)),i) for i,(_,q) in enumerate(old))
            # Unique proximity, smaller than half the nominal spacing.
            if ds and ds[0][0]<3. and (len(ds)==1 or ds[1][0]-ds[0][0]>2.):
                _,i=ds[0];idx,_=old.pop(i)
            else:self.seq+=1;idx=self.seq
            now.append((idx,pt));result.append({**m,'track_id':idx})
        self.prev=now;self.last=stamp;return result
