"""Chi quan sat ung vien mat duong toi; khong xac nhan an toan, khong dieu khien.
Vung anh tham chieu chua duoc hieu chinh theo kich thuoc xe hay khoang cach.
"""
import cv2
import numpy as np


def giam_sat(frame, region, nguong_toi=75):
    if frame.ndim!=3 or frame.shape[2]!=3 or frame.dtype!=np.uint8:
        raise ValueError('Anh BGR uint8 khong hop le')
    h,w=frame.shape[:2]
    if h<60 or w<80 or region.shape!=(h,w):
        raise ValueError('Kich thuoc/ROI khong hop le')
    light=cv2.cvtColor(frame,cv2.COLOR_BGR2HLS)[:,:,1]
    light=cv2.medianBlur(light,5)
    # Lien ket cac khoang toi nho qua vach son, khong noi khoang nen rong.
    k=max(3,int(round(w*.032))|1)
    dark=(light<=nguong_toi).astype(np.uint8)*255
    dark=cv2.morphologyEx(dark,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k)))
    dark=cv2.bitwise_and(dark,region)
    # Broad bright areas are evidence of non-dark surface, not confirmed road departure.
    bright=((light>=min(250,nguong_toi+22))&(region>0)).astype(np.uint8)*255
    bright=cv2.morphologyEx(bright,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k)))
    n,labels,stats,_=cv2.connectedComponentsWithStats(dark,connectivity=8)
    # Keep the largest candidate touching the lower central field of view.
    yy=slice(int(.88*h),int(.98*h)); xx=slice(int(.25*w),int(.75*w))
    hist=np.bincount(labels[yy,xx].ravel(),minlength=n);hist[0]=0
    idx=int(np.argmax(hist)); candidate=(labels==idx).astype(np.uint8)*255 if idx else np.zeros_like(dark)
    zones={'gan_trai':(.24,.83,.50,.97),'gan_phai':(.50,.83,.76,.97),'phia_truoc':(.34,.64,.66,.82)}
    metrics={}; overlay=frame.copy(); mask=np.zeros_like(frame); mask[candidate>0]=(55,100,40); mask[bright>0]=(35,110,225)
    blend=cv2.addWeighted(frame,.65,mask,.35,0); overlay[(candidate>0)|(bright>0)]=blend[(candidate>0)|(bright>0)]
    states=[]
    for name,(a,b,c,d) in zones.items():
        x0,y0,x1,y1=int(a*w),int(b*h),int(c*w),int(d*h); sl=np.s_[y0:y1,x0:x1]
        coverage=float(np.mean(region[sl]>0)); dark_ratio=float(np.mean(candidate[sl]>0)); bright_ratio=float(np.mean(bright[sl]>0))
        # No positive authorization: these are visual evidence labels only.
        if coverage<.95: state='UNKNOWN'
        elif bright_ratio>=.30 and dark_ratio<.70: state='RISK'
        elif dark_ratio>=.80 and bright_ratio<.15: state='DARK_CANDIDATE'
        else: state='UNKNOWN'
        metrics[name]={'toi':round(dark_ratio,3),'sang':round(bright_ratio,3),'roi':round(coverage,3),'state':state};states.append(state)
        color={'RISK':(0,80,255),'UNKNOWN':(0,210,255),'DARK_CANDIDATE':(140,180,120)}[state]
        cv2.rectangle(overlay,(x0,y0),(x1-1,y1-1),color,1)
        cv2.putText(overlay,{'gan_trai':'L','gan_phai':'R','phia_truoc':'F'}[name],(x0+2,y0+10),cv2.FONT_HERSHEY_SIMPLEX,.34,color,1,cv2.LINE_AA)
    state='RISK' if 'RISK' in states else ('UNKNOWN' if 'UNKNOWN' in states else 'DARK_CANDIDATE')
    # Mask view: black=unclassified, muted green=dark candidate, orange=large bright region.
    return overlay,mask,{'trang_thai':state,'vung':metrics,'cho_phep_dieu_khien':False,'da_hieu_chinh_kich_thuoc':False}
