"""Cua so quan sat doc lap trong Tool 01; khong ghi cau hinh, khong dieu khien xe."""
from adas_core.paths import LDW_CONFIG
import argparse,json,threading,time,urllib.request
from pathlib import Path
import tkinter as tk
import cv2,numpy as np
from PIL import Image,ImageTk
from .hinh_anh.nhan_dien_lan_opencv import phan_tich

ROOT=Path(__file__).resolve().parent.parent

class Nguon:
    def __init__(self,url):
        self.url=url; self.stop=threading.Event(); self.lock=threading.Lock(); self.latest=None; self.seq=0; self.status='Dang ket noi'; self.fps=0.; self.worker=threading.Thread(target=self.run,daemon=True); self.worker.start()
    def run(self):
        while not self.stop.is_set():
            try:
                with urllib.request.urlopen(self.url,timeout=3) as response:
                    buf=bytearray(); start=time.monotonic(); n=0
                    while not self.stop.is_set():
                        data=response.read(4096)
                        if not data: raise OSError('Stream ended')
                        buf.extend(data)
                        while True:
                            a=buf.find(b'\xff\xd8'); b=buf.find(b'\xff\xd9',max(0,a+2)) if a>=0 else -1
                            if a<0:
                                del buf[:-1]; break
                            if b<0:
                                if a: del buf[:a]
                                break
                            raw=bytes(buf[a:b+2]); del buf[:b+2]
                            n+=1; now=time.monotonic()
                            with self.lock:
                                self.seq+=1; self.latest=(self.seq,now,raw); self.status='Da ket noi'
                                if now-start>=1: self.fps=n/(now-start); start=now; n=0
                        if len(buf)>2_000_000: buf.clear()
            except Exception as e:
                with self.lock: self.status='Mat ket noi: '+str(e)[:90]; self.latest=None; self.fps=0.
                self.stop.wait(.75)
    def read(self):
        with self.lock: return self.latest,self.status,self.fps

class GiaoDien:
    def __init__(self,r,args):
        self.r=r; self.args=args; self.source=None; self.frame=None; self.seq=-1; self.result=None; self.photos=[]; self.lat=0.; self.mode='canny'; self.roi={}; self.roi_note='ROI mặc định (thử nghiệm)'; self.last_stamp=None; self.n=0; self.t0=time.monotonic(); self.proc_fps=0.; self.dirty=True
        path=LDW_CONFIG/'cau_hinh_vung_quan_sat.json'
        if path.exists():
            try:
                d=json.loads(path.read_text(encoding='utf-8-sig'))
                if 'tong' not in d or 'lan' not in d: raise ValueError('Thieu tong/lan')
                phan_tich(np.zeros((240,320,3),np.uint8),d)
                self.roi=d; self.roi_note='ROI đã lưu (chỉ đọc)'
            except Exception: self.roi_note='ROI không đọc được; dùng mặc định thử nghiệm'
        r.title('ADAS - Công cụ 01 - Thử nghiệm OpenCV');r.geometry('1050x570');r.minsize(660,400);r.configure(bg='#171717');r.protocol('WM_DELETE_WINDOW',self.close);r.bind('<Escape>',lambda e:self.close())
        tk.Label(r,text='ADAS',font=('Segoe UI',15,'bold'),fg='white',bg='#303030').pack(fill='x',ipady=9)
        bar=tk.Frame(r,bg='#303030');bar.pack(fill='x');self.buttons={}
        for k,name in [('canny','Canny'),('mask','Lọc vạch'),('raw','Camera')]:
            b=tk.Button(bar,text=name,fg='white',bg='#303030',activebackground='#2563eb',activeforeground='white',relief='flat',font=('Segoe UI',10),command=lambda k=k:self.select(k));b.pack(side='left',padx=3,pady=4);self.buttons[k]=b
        self.select('canny')
        tk.Label(bar,text='Ngưỡng trắng',fg='white',bg='#303030').pack(side='left',padx=(16,2))
        self.threshold=tk.IntVar(value=140)
        tk.Scale(bar,from_=90,to=210,orient='horizontal',variable=self.threshold,command=lambda _:self.invalidate(),bg='#303030',fg='white',highlightthickness=0,length=145).pack(side='left')
        views=tk.Frame(r,bg='#111111');views.pack(fill='both',expand=True,padx=4,pady=4);views.columnconfigure((0,1),weight=1,uniform='v');views.rowconfigure(1,weight=1)
        tk.Label(views,text='Nhận diện làn',bg='#222222',fg='white').grid(row=0,column=0,sticky='ew');self.right=tk.Label(views,text='Canny',bg='#222222',fg='white');self.right.grid(row=0,column=1,sticky='ew')
        self.panels=[]
        for i in range(2):
            c=tk.Canvas(views,bg='#090909',highlightthickness=0);c.grid(row=1,column=i,sticky='nsew',padx=2);self.panels.append(c);c.bind('<Configure>',lambda e:self.render())
        self.status=tk.Label(r,anchor='w',justify='left',bg='#242424',fg='white',font=('Segoe UI',10));self.status.pack(fill='x',ipady=7)
        self.link=tk.Label(r,anchor='w',bg='#242424',fg='#a7f3d0',font=('Segoe UI',9));self.link.pack(fill='x',ipady=4)
        if args.anh:
            self.frame=cv2.imdecode(np.fromfile(args.anh,dtype=np.uint8),1)
            if self.frame is None: raise ValueError('Không đọc được ảnh')
        else: self.source=Nguon(args.url)
        self.tick()
    def invalidate(self):self.dirty=True
    def select(self,k):
        self.mode=k
        for a,b in self.buttons.items():b.configure(bg='#2563eb' if a==k else '#303030')
        if hasattr(self,'right'):self.right.configure(text={'canny':'Canny','mask':'Lọc vạch trắng','raw':'Camera gốc'}[k]);self.render()
    def render(self):
        if not hasattr(self,'panels') or self.result is None:return
        overlay,canny,mask,info=self.result
        arr=[overlay,{'canny':canny,'mask':mask,'raw':self.frame}[self.mode]]; photos=[]
        for c,a in zip(self.panels,arr):
            h,w=a.shape[:2];cw=max(1,c.winfo_width());ch=max(1,c.winfo_height());scale=min(cw/w,ch/h);nw=max(1,int(w*scale));nh=max(1,int(h*scale))
            im=Image.fromarray(cv2.cvtColor(a,cv2.COLOR_BGR2RGB) if a.ndim==3 else a).resize((nw,nh),Image.Resampling.BILINEAR);p=ImageTk.PhotoImage(im);photos.append(p);c.delete('all');c.create_image(cw//2,ch//2,image=p)
        self.photos=photos
    def tick(self):
        rec=0.;desc='Ảnh tĩnh';now=time.monotonic()
        if self.source:
            item,desc,rec=self.source.read()
            if item is None or now-item[1]>.5:
                self.frame=None;self.result=None
                for p in self.panels:p.delete('all');p.create_text(max(1,p.winfo_width())//2,max(1,p.winfo_height())//2,text='Chờ ảnh mới',fill='white')
            elif item[0]!=self.seq:
                self.seq,self.last_stamp,raw=item;self.frame=cv2.imdecode(np.frombuffer(raw,np.uint8),1);self.dirty=True
        if self.frame is not None and self.dirty:
            try:
                t=time.perf_counter();self.result=phan_tich(self.frame,self.roi,self.threshold.get());self.lat=(time.perf_counter()-t)*1000;self.n+=1;self.render()
            except Exception as e:
                self.result=None
                for p in self.panels:p.delete('all')
                desc='Lỗi xử lý: '+str(e)
            self.dirty=False
        if now-self.t0>=1:self.proc_fps=self.n/(now-self.t0);self.n=0;self.t0=now
        if self.result is not None:
            info=self.result[3];msg=('Có cặp vạch ứng viên | Lệch ảnh: '+str(info['lech_pixel'])+' px') if info['hop_le_thu_nghiem'] else 'Không đủ bằng chứng hai biên — không suy đoán';h,w=self.frame.shape[:2]
            perf=f' | Nhận: {rec:.1f} FPS | Xử lý: {self.proc_fps:.1f} FPS' if self.source else ''
            self.status.configure(text=f'{msg} | Số cặp: {info["so_cap"]}\n{w} × {h} | OpenCV: {self.lat:.1f} ms{perf}')
        else:self.status.configure(text='Không có dữ liệu làn hiện tại')
        self.link.configure(text=f'{desc} | {self.roi_note} | Chỉ quan sát, không điều khiển động cơ')
        self.r.after(20,self.tick)
    def close(self):
        if self.source:self.source.stop.set()
        self.r.destroy()

def main():
    p=argparse.ArgumentParser();p.add_argument('--url',default='http://192.168.1.62:81/stream');p.add_argument('--anh');a=p.parse_args();cv2.setNumThreads(1);r=tk.Tk();GiaoDien(r,a);r.mainloop()
if __name__=='__main__':main()
