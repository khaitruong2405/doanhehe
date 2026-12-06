"""Screen calibration and supervised bench simulation."""
import json
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox
import cv2
import numpy as np
from PIL import Image, ImageTk
from .mo_phong_dieu_khien import analyze, Bench, YoloPreview

CONFIG = Path(__file__).resolve().parents[2] / 'data_chay' / 'cau_hinh' / 'mo_phong_man_hinh.json'


def valid_quad(points):
    try:
        p = np.asarray(points, dtype=np.float32)
        if p.shape != (4, 2) or not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
            return False
        # Positive winding in image coordinates, starting at top left.
        e = np.roll(p, -1, axis=0) - p
        n = np.roll(e, -1, axis=0)
        cross = e[:, 0]*n[:, 1] - e[:, 1]*n[:, 0]
        return bool((cross > .001).all() and cv2.contourArea(p) >= .035
                    and p[0, 0] < p[1, 0] and p[3, 0] < p[2, 0]
                    and p[0, 1] < p[3, 1] and p[1, 1] < p[2, 1])
    except (ValueError, TypeError, cv2.error):
        return False


def warp_screen(rgb, points, aspect='16:9'):
    if not valid_quad(points):
        raise ValueError('Bốn góc chưa hợp lệ')
    h, w = rgb.shape[:2]
    ow, oh = (320, 180) if aspect == '16:9' else (320, 240)
    src = np.asarray(points, np.float32)*np.array([w-1,h-1],np.float32)
    dst = np.float32([[0,0],[ow-1,0],[ow-1,oh-1],[0,oh-1]])
    m = cv2.getPerspectiveTransform(src,dst)
    return cv2.warpPerspective(rgb,m,(ow,oh),flags=cv2.INTER_LINEAR)


def detect_screen(rgb):
    """Suggest one bright, large, convex screen outline; never auto-confirm."""
    h,w = rgb.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY),(5,5),0)
    masks = [cv2.Canny(gray,35,100)]
    for threshold in (35,55,80):
        masks.append(cv2.threshold(gray,threshold,255,cv2.THRESH_BINARY)[1])
    masks.append(cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1])
    kernel = np.ones((5,5),np.uint8)
    best = None
    for mask in masks:
        mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel,iterations=2)
        contours = cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[-2]
        for contour in sorted(contours,key=cv2.contourArea,reverse=True)[:15]:
            if cv2.contourArea(contour)<.10*w*h: continue
            hull=cv2.convexHull(contour)
            peri=cv2.arcLength(hull,True)
            for eps in (.015,.025,.04):
                q=cv2.approxPolyDP(hull,eps*peri,True).reshape(-1,2)
                if len(q)!=4: continue
                q=q[np.argsort(q[:,1])]
                top=q[:2][np.argsort(q[:2,0])]; bot=q[2:][np.argsort(q[2:,0])]
                q=np.array([top[0],top[1],bot[1],bot[0]],np.float32)
                if (q[:,0]<2).any() or (q[:,0]>w-3).any() or (q[:,1]<2).any() or (q[:,1]>h-3).any(): continue
                p=q/np.array([w-1,h-1],np.float32)
                if not valid_quad(p): continue
                area=cv2.contourArea(q)/(w*h)
                if not .12<=area<=.92: continue
                width=(np.linalg.norm(q[1]-q[0])+np.linalg.norm(q[2]-q[3]))/2
                height=(np.linalg.norm(q[3]-q[0])+np.linalg.norm(q[2]-q[1]))/2
                if not 1.05<=width/max(height,1)<=2.8: continue
                region=np.zeros_like(gray); cv2.fillConvexPoly(region,q.astype(np.int32),255)
                inside=cv2.erode(region,np.ones((9,9),np.uint8))
                outside=cv2.subtract(cv2.dilate(region,np.ones((13,13),np.uint8)),region)
                contrast=cv2.mean(gray,mask=inside)[0]-cv2.mean(gray,mask=outside)[0]
                if contrast<10: continue
                score=area*(1+min(contrast,130)/130)
                if best is None or score>best[0]: best=(score,p.tolist())
    return None if best is None else best[1]


class ScreenSimulation:
    # TOOL1_NAM_NHOM
    def __init__(self, app, observation_only=False):
        self.app=app; self.points=[]; self.resolution=None; self.frame=None; self.stamp=None
        self.bench=None; self.yolo=None; self.last_processed=None; self.last_key=None; self.stable=0; self.last_pwm=None
        self.drag=None; self.click_mode=False; self.geometry=None; self.job=None; self.closed=False
        self.win=tk.Toplevel(app._root); self.win.title('ADAS — MÔ PHỎNG / THỬ ĐỘNG CƠ TRÊN GIÁ KÊ')
        if observation_only:
            self.win.title('ADAS · Thử camera quay màn hình')
        self.observation_only = observation_only
        self.win.geometry('1000x520'); self.win.minsize(680,350); self.win.configure(bg='#242424')
        self.win.protocol('WM_DELETE_WINDOW',self.close)
        self.aspect=tk.StringVar(self.win,value='16:9')
        self.msg=tk.StringVar(self.win,value='Chờ camera. Chọn Tự nhận hoặc Chỉnh 4 điểm.')
        bar=tk.Frame(self.win,bg='#303030');bar.pack(side='top',fill='x',padx=4,pady=4)
        for label,cmd in [('Tự nhận màn hình',self.auto),('Chỉnh 4 điểm',self.manual),('Lưu cấu hình',self.save),('Đóng',self.close)]:
            tk.Button(bar,text=label,command=cmd,bg='#424242',fg='white',activebackground='#2563eb',activeforeground='white',relief='flat',padx=8,pady=5).pack(side='left',padx=3)
        tk.OptionMenu(bar,self.aspect,'16:9','4:3').pack(side='right',padx=5)
        self.view=tk.StringVar(self.win,value='Camera')
        self.motor_msg=tk.StringVar(self.win,value='Chờ chọn bốn góc màn hình' if observation_only else 'DRY-RUN | PWM 0/0')
        controls=tk.Frame(self.win,bg='#303030');controls.pack(fill='x',padx=4,pady=2)
        views = ('Camera', 'Canny', 'OpenCV') if observation_only else ('Camera', 'Canny', 'OpenCV', 'YOLO')
        for label in views:
            tk.Radiobutton(controls,text=label,variable=self.view,value=label,indicatoron=False,bg='#424242',fg='white',selectcolor='#2563eb',activebackground='#2563eb',activeforeground='white',padx=8,pady=4,command=self.render).pack(side='left',padx=2)
        if not observation_only:
            tk.Button(controls,text='START mô phỏng',command=self.arm,bg='#92400e',fg='white',padx=8).pack(side='left',padx=6)
            tk.Button(controls,text='STOP',command=self.stop_motor,bg='#b91c1c',fg='white',padx=12).pack(side='left',padx=2)
            tk.Label(self.win,text='Chỉ thử trên giá kê chắc chắn, bánh không chạm mặt đất. Radar, AEB và watchdog giữ nguyên.',bg='#242424',fg='#facc15',anchor='w').pack(fill='x',padx=8)
        tk.Label(self.win,textvariable=self.motor_msg,bg='#242424',fg='#facc15',anchor='w').pack(fill='x',padx=8)
        self.win.bind('<Escape>',lambda e:self.stop_motor())
        self.aspect.trace_add('write',lambda *a:self.stop_motor())
        tk.Label(self.win,textvariable=self.msg,bg='#242424',fg='#facc15',anchor='w',wraplength=850,justify='left').pack(side='bottom',fill='x',padx=8,pady=7)
        body=tk.Frame(self.win,bg='#242424');body.pack(fill='both',expand=True)
        self.canvases=[];self.photos=[None,None]
        for i,title in enumerate(('Ảnh gốc — TL → TR → BR → BL','Ảnh đã loại bỏ viền và sửa phối cảnh')):
            pane=tk.Frame(body,bg='#242424');pane.grid(row=0,column=i,sticky='nsew',padx=4)
            tk.Label(pane,text=title,bg='#242424',fg='white').pack(fill='x')
            canvas=tk.Canvas(pane,bg='#111111',highlightthickness=0);canvas.pack(fill='both',expand=True)
            self.canvases.append(canvas);body.columnconfigure(i,weight=1,uniform='preview')
        body.rowconfigure(0,weight=1)
        self.canvases[0].bind('<Button-1>',self.press)
        self.canvases[0].bind('<B1-Motion>',self.move)
        self.canvases[0].bind('<ButtonRelease-1>',self.release)
        try:
            data=json.loads(CONFIG.read_text(encoding='utf-8'))
            if valid_quad(data['points']) and data['aspect'] in ('16:9','4:3'):
                self.points=data['points']; self.aspect.set(data['aspect']); self.resolution=tuple(data['source_size'])
                self.msg.set('Đã đọc cấu hình mô phỏng. Kiểm tra lại bốn góc nếu camera đã di chuyển.')
        except (OSError,ValueError,KeyError,TypeError): pass
        self.tick()

    def live(self):
        raw=getattr(self.app,'anh_goc',None); stamp=getattr(self.app,'thoi_diem_anh',None)
        if raw is None or stamp is None or time.monotonic()-stamp>.5: return None
        return np.array(raw.convert('RGB'))

    def tick(self):
        if self.closed:return
        self.frame=self.live()
        if self.frame is not None:
            size=tuple(self.frame.shape[1::-1])
            if self.resolution is not None and size!=self.resolution:
                self.stop_motor();self.points=[];self.drag=None;self.click_mode=False;self.msg.set('Độ phân giải camera đổi. Chọn lại bốn góc.')
            self.resolution=size
        try:self.render()
        except Exception as exc:
            self.stop_motor();self.msg.set('Lỗi xử lý ảnh: '+str(exc))
        self.job=self.win.after(67,self.tick)

    def draw(self,i,arr):
        c=self.canvases[i];c.delete('all')
        if arr is None:
            c.create_text(max(1,c.winfo_width())/2,max(1,c.winfo_height())/2,text='Chờ ảnh / bốn góc hợp lệ',fill='#a3a3a3');return None
        h,w=arr.shape[:2]; cw,ch=max(1,c.winfo_width()),max(1,c.winfo_height())
        scale=min(cw/w,ch/h);dw,dh=max(1,round(w*scale)),max(1,round(h*scale));x,y=(cw-dw)/2,(ch-dh)/2
        self.photos[i]=ImageTk.PhotoImage(Image.fromarray(arr).resize((dw,dh),Image.Resampling.BILINEAR),master=c)
        c.create_image(x,y,anchor='nw',image=self.photos[i]);return x,y,dw,dh

    def render(self):
        self.geometry=self.draw(0,self.frame)
        if self.geometry is None:
            self.stable=0;self.last_processed=None;self.last_key=None;self.stop_motor();self.draw(1,None);return
        x,y,w,h=self.geometry;c=self.canvases[0]
        pts=[(x+a*(w-1),y+b*(h-1)) for a,b in self.points]
        if len(pts)>1:
            coords=[v for p in (pts+[pts[0]] if len(pts)==4 else pts) for v in p]
            c.create_line(*coords,fill='#4ade80' if valid_quad(self.points) else '#facc15',width=2)
        for i,(a,b) in enumerate(pts):
            c.create_oval(a-6,b-6,a+6,b+6,fill='#4ade80',outline='white');c.create_text(a+11,b+12,text=str(i+1),fill='white')
        if not valid_quad(self.points):
            self.stable=0;self.last_processed=None;self.last_key=None;self.stop_motor();self.draw(1,None);return
        stamp=float(getattr(self.app,'thoi_diem_anh',0) or 0)
        key=(stamp,tuple(tuple(p) for p in self.points),self.aspect.get())
        if key!=self.last_key:
            rgb=warp_screen(self.frame,self.points,self.aspect.get())
            overlay,edges,valid,pwm,steer=analyze(rgb)
            if self.observation_only:
                overlay[:23] = rgb[:23]
            if valid:
                self.stable=min(5,self.stable+1) if self.last_pwm is None or max(abs(a-b) for a,b in zip(pwm,self.last_pwm))<=5 else 1
            else:self.stable=0
            self.last_pwm=pwm;self.last_key=key;self.last_processed=(rgb,overlay,edges,valid,pwm,stamp)
            if self.bench is not None:self.bench.update(stamp,pwm,valid and self.stable>=3)
        rgb,overlay,edges,valid,pwm,stamp=self.last_processed
        mode=self.view.get();out=rgb;extra=''
        if mode=='Canny':out=cv2.cvtColor(edges,cv2.COLOR_GRAY2RGB)
        elif mode=='OpenCV':out=overlay
        elif mode=='YOLO':
            if self.yolo is None:self.yolo=YoloPreview(Path(__file__).resolve().parent/'yolo'/'Model'/'autonomous_vehicle.pt')
            if getattr(self,'yolo_stamp',None)!=stamp:self.yolo.submit(rgb,stamp);self.yolo_stamp=stamp
            result,extra=self.yolo.latest()
            if result is not None and 0<=time.monotonic()-result[1]<1.5:out=result[0]
        self.draw(1,out)
        status='DRY-RUN';ack=(0,0)
        if self.bench is not None:status,ack=self.bench.read()
        if self.observation_only:
            self.motor_msg.set('OpenCV · ' + ('Thấy hai biên làn' if valid else 'Chưa thấy đủ hai biên làn'))
            return
        self.motor_msg.set(f'{status} | Lane {"OK" if valid else "LOST"} | PWM tính: {pwm[0]}/{pwm[1]} | CYD ACK: {ack[0]}/{ack[1]} | {extra}')

    def arm(self):
        if self.observation_only:
            return
        if self.bench is not None and self.bench.thread.is_alive():return
        if self.last_processed is None or self.stable<3 or time.monotonic()-self.last_processed[-1]>.35:
            self.msg.set('Cần nhận diện ổn định hai biên làn trước khi START.');return
        ip=getattr(self.app,'cyd_ip',None)
        if not ip:self.msg.set('Chưa tìm thấy CYD. Kiểm tra mạng.');return
        if not messagebox.askyesno('Thử động cơ thật','Đã đóng Tool 02, kê chắc xe để cả 4 bánh không chạm đất, sẵn sàng ngắt nguồn động cơ, không có người điều khiển joystick hoặc Web CYD?\nThử tối đa 20 giây; radar và STOP giữ nguyên.',parent=self.win):return
        try:
            self.bench=Bench(ip,Path(__file__).resolve().parents[2],observation=(self.last_processed[-1],self.last_processed[-2],True));self.msg.set('START: Tool tự yêu cầu phiên CYD; không cần nhấn AUTO.')
        except Exception as exc:self.msg.set(str(exc))

    def stop_motor(self):
        if self.bench is not None:self.bench.stop()
        self.stable=0
        if self.last_processed is None:self.motor_msg.set('DRY-RUN / STOP — chưa có ảnh hợp lệ')


    def auto(self):
        self.stop_motor()
        if self.frame is None: self.msg.set('Chưa có ảnh camera mới.');return
        q=detect_screen(self.frame)
        if q is None: self.msg.set('Không tìm được màn hình đủ rõ. Chọn Chỉnh 4 điểm.');return
        self.points=q;self.click_mode=False;self.msg.set('Đề xuất bốn góc — kéo để chỉnh, kiểm tra ảnh rồi Lưu cấu hình.');self.render()

    def manual(self):
        self.stop_motor()
        self.points=[];self.drag=None;self.click_mode=True;self.msg.set('Bấm lần lượt: trên trái, trên phải, dưới phải, dưới trái.');self.render()

    def pos(self,event):
        if self.geometry is None or self.frame is None:return None
        x,y,w,h=self.geometry
        return [max(0,min(1,(event.x-x)/max(1,w-1))),max(0,min(1,(event.y-y)/max(1,h-1)))]

    def press(self,event):
        p=self.pos(event)
        if p is None:return
        x,y,w,h=self.geometry
        if not (x<=event.x<=x+w and y<=event.y<=y+h):return
        if self.click_mode and len(self.points)<4:
            self.points.append(p)
            if len(self.points)==4:
                self.click_mode=False;self.msg.set('Kéo từng góc để sửa, sau đó Lưu cấu hình.' if valid_quad(self.points) else 'Bốn góc chưa hợp lệ. Kéo sửa hoặc chọn lại.')
            self.render();return
        if self.points:
            distances=[((p[0]-a)*w)**2+((p[1]-b)*h)**2 for a,b in self.points]
            i=int(np.argmin(distances))
            if distances[i]<25**2:self.stop_motor();self.drag=i

    def move(self,event):
        p=self.pos(event)
        if self.drag is not None and p is not None:
            self.points[self.drag]=p;self.render()

    def release(self,event):self.drag=None

    def save(self):
        if self.frame is None or not valid_quad(self.points):self.msg.set('Cần ảnh mới và bốn góc hợp lệ trước khi lưu.');return
        try:
            CONFIG.parent.mkdir(parents=True,exist_ok=True)
            tmp=CONFIG.with_suffix('.tmp');tmp.write_text(json.dumps({'points':self.points,'source_size':list(self.resolution),'aspect':self.aspect.get()},indent=2),encoding='utf-8');tmp.replace(CONFIG)
            self.msg.set('Đã lưu cấu hình mô phỏng riêng. Không thay đổi ROI/BEV sa hình.')
        except OSError as exc:messagebox.showerror('Lỗi lưu',str(exc),parent=self.win)

    def close(self):
        if self.closed:return
        self.closed=True
        self.stop_motor()
        if self.yolo is not None:self.yolo.stop()
        if self.bench is not None:self.bench.thread.join(timeout=1.8)
        if self.job is not None:self.win.after_cancel(self.job)
        self.app._simulation=None;self.app._simulation_button.configure(bg='#303030')
        self.win.destroy()


def open_simulation(app):
    current=getattr(app,'_simulation',None)
    if current is not None and not current.closed:current.win.lift();return
    if getattr(app,'_recorder',None) is not None and not app._recorder.closed.is_set():
        messagebox.showinfo('Mô phỏng','Dừng ghi dữ liệu trước khi mở mô phỏng.',parent=app._root);return
    if app._yolo_on:app._toggle_yolo()
    if app._yolo is not None:app._yolo.stop();app._yolo=None
    app.chon_trang('camera')
    app._simulation=ScreenSimulation(app);app._simulation_button.configure(bg='#2563eb')
