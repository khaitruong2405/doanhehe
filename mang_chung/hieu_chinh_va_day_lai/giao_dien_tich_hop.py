"""Tool 01: dùng cùng camera, ROI và giao diện dọc; OpenCV chỉ quan sát."""
import tkinter as tk
from tkinter import filedialog, messagebox
import time
import cv2
import numpy as np
from PIL import Image
from .giao_dien_moi import GiaoDienMoi, GoiY, NEN, XANH, TRANG
from .hinh_anh.nhan_dien_lan_opencv import phan_tich, _vung_tong
from .hinh_anh.giam_sat_bien_sa_hinh import giam_sat


class GiaoDienTichHop(GiaoDienMoi):
    def __init__(self, root):
        self._cv_ready = False
        self._cv_mode = 'nhan_dien'
        self._cv_source = None
        self._cv_stamp = 0.0
        self._cv_key = None
        self._cv_result = None
        self._cv_error = ''
        self._cv_display = None
        self._cv_rendering = False
        self._cv_times = []
        self._cv_ms = 0.
        self._cv_tune = False
        super().__init__(root)
        self._cv_white = tk.IntVar(root, value=140)
        self._cv_dark = tk.IntVar(root, value=75)
        self._cv_panel = tk.Frame(root, bg=NEN, highlightbackground='#424242', highlightthickness=1, padx=3, pady=3)
        self._cv_buttons = {}
        for mode, label in [('nhan_dien','Nhận diện làn'),('canny','Canny — phát hiện cạnh'),('mask','Lọc vạch trắng'),('bien','Giám sát biên sa hình'),('nguong','Điều chỉnh ngưỡng')]:
            c = tk.Canvas(self._cv_panel, width=38, height=38, bg=NEN, highlightthickness=0, bd=0, cursor='hand2')
            c.pack(pady=2)
            c.bind('<Button-1>', lambda e,m=mode:self._cv_select(m))
            GoiY(c,label); self._cv_buttons[mode] = c
        self._cv_settings = tk.Frame(root,bg=NEN,highlightbackground='#424242',highlightthickness=1,padx=8,pady=5)
        for label,var,lo,hi in [('Ngưỡng trắng',self._cv_white,90,210),('Ngưỡng tối',self._cv_dark,35,130)]:
            tk.Label(self._cv_settings,text=label,bg=NEN,fg=TRANG,font=('Segoe UI',9)).pack(anchor='w')
            tk.Scale(self._cv_settings,from_=lo,to=hi,orient='horizontal',variable=var,bg=NEN,fg=TRANG,highlightthickness=0,length=140,command=self._cv_threshold).pack()
        tk.Button(self._cv_settings,text='Mặc định',command=self._cv_reset,relief='flat',bg='#424242',fg=TRANG).pack(fill='x')
        self._cv_status = tk.Label(root,bg='#242424',fg='#facc15',anchor='w',justify='left',font=('Segoe UI',9),padx=6,pady=4)
        self._cv_ready = True
        self._dong_bo_doc()
        root.after(33,self._cv_tick)

    def _cv_reset(self):
        self._cv_white.set(140); self._cv_dark.set(75); self._cv_threshold()

    def _cv_threshold(self,*_):
        self._cv_key=None
        if self._cv_ready and self.trang=='loc': self.ve_anh()

    def _cv_select(self,mode):
        if mode=='nguong': self._cv_tune=not self._cv_tune
        else: self._cv_mode=mode; self._cv_tune=False
        self._dong_bo_doc(); self.ve_anh()

    def _cv_draw(self):
        for k,c in self._cv_buttons.items():
            c.delete('all'); c.configure(bg=XANH if k==self._cv_mode or (k=='nguong' and self._cv_tune) else NEN)
            opts=dict(fill=TRANG,width=2,capstyle='round',joinstyle='round')
            if k=='nhan_dien':
                c.create_line(8,29,15,9,**opts); c.create_line(30,29,23,9,**opts); c.create_line(19,12,19,27,dash=(3,3),**opts)
                for x,y in [(12,18),(10,24),(26,18),(28,24)]: c.create_oval(x-2,y-2,x+2,y+2,fill=TRANG,outline='')
            elif k=='canny': c.create_line(7,28,13,12,20,24,26,9,31,17,**opts)
            elif k=='mask': c.create_polygon(7,9,31,9,23,20,23,29,15,25,15,20,outline=TRANG,width=2,fill='')
            elif k=='bien': c.create_polygon(19,7,30,11,28,24,19,31,10,24,8,11,outline=TRANG,width=2,fill=''); c.create_line(19,13,19,21,**opts);c.create_oval(18,24,20,26,fill=TRANG,outline='')
            else:
                for y,x in [(11,14),(19,24),(27,17)]:
                    c.create_line(7,y,31,y,**opts);c.create_oval(x-3,y-3,x+3,y+3,outline=TRANG,width=2,fill=c.cget('bg'))

    def _dong_bo_doc(self):
        super()._dong_bo_doc()
        if not self._cv_ready: return
        self._cv_panel.place_forget();self._cv_settings.place_forget();self._cv_status.place_forget()
        if self.trang!='loc':return
        self._cv_draw();self._arrow.delete('all')
        pts=(15,15,8,24,15,33) if self._mo else (8,15,15,24,8,33)
        self._arrow.create_line(*pts,fill=TRANG,width=2.5,joinstyle='round',capstyle='round')
        offset=2
        if self._mo:
            self._cv_panel.place(in_=self.man_hinh,x=6,rely=.5,anchor='w');self._cv_panel.lift();offset=55
            if self._cv_tune:
                self._cv_settings.place(in_=self.man_hinh,x=82,rely=.5,anchor='w');self._cv_settings.lift()
        self._arrow.place(in_=self.man_hinh,x=offset,rely=.5,anchor='w');tk.Misc.lift(self._arrow)
        self._cv_status.place(in_=self.man_hinh,relx=.5,rely=1,y=-4,anchor='s');self._cv_status.lift()

    def chon_trang(self,ma):
        if self._cv_ready and ma!=getattr(self,'trang',None):self._cv_tune=False
        result=super().chon_trang(ma)
        if self._cv_ready and self.trang=='loc': self.ve_anh()
        return result

    def _cv_tick(self):
        if not self._cv_ready:return
        # Keep a strong reference: each delivered Pillow image is a new object in Tool 01.
        raw=getattr(self,'anh_goc',None)
        if raw is not self._cv_source:
            self._cv_source=raw;self._cv_stamp=time.monotonic();self._cv_key=None
            if self.trang=='loc':self.ve_anh()
        elif self.trang=='loc' and (raw is None or time.monotonic()-self._cv_stamp>.5):
            self._cv_clear('Chờ ảnh mới — không xác định được làn / biên')
        self._root.after(33,self._cv_tick)

    def _cv_clear(self,reason):
        self._cv_display=None; self._cv_result=None; self._cv_key=None
        self.anh_da_xu_ly=None
        # Use the existing image/text canvas items. Do not delete unrelated overlays.
        if hasattr(self,'vat_anh'): self.man_hinh.itemconfigure(self.vat_anh,image='')
        if hasattr(self,'vat_chu'): self.man_hinh.itemconfigure(self.vat_chu,text=reason)
        self._cv_status.configure(text=reason,fg='#facc15')

    def ve_anh(self,*args,**kwargs):
        if not self._cv_ready or getattr(self,'trang',None)!='loc' or self._cv_rendering:
            return super().ve_anh(*args,**kwargs)
        raw=getattr(self,'anh_goc',None)
        if raw is not self._cv_source:
            self._cv_source=raw;self._cv_stamp=time.monotonic();self._cv_key=None
        if raw is None or time.monotonic()-self._cv_stamp>.5:
            self._cv_clear('Chờ ảnh mới — không xác định được làn / biên');return
        try:
            # ROI is live config of the main GUI, not a separate file or default.
            roi=self.cac_vung
            key=(id(raw),repr(roi),self._cv_white.get(),self._cv_dark.get())
            if self._cv_key!=key:
                start=time.perf_counter();frame=cv2.cvtColor(np.asarray(raw.convert('RGB')),cv2.COLOR_RGB2BGR)
                lanes=phan_tich(frame,roi,self._cv_white.get());road=giam_sat(frame,_vung_tong(*frame.shape[:2],roi),self._cv_dark.get())
                self._cv_result=(lanes,road);self._cv_ms=(time.perf_counter()-start)*1000;self._cv_key=key
                now=time.monotonic();self._cv_times=[t for t in self._cv_times if now-t<1]+[now]
            lanes,road=self._cv_result; overlay,canny,mask,info=lanes
            arr={'nhan_dien':overlay,'canny':canny,'mask':mask,'bien':road[0]}[self._cv_mode]
            self._cv_display=Image.fromarray(cv2.cvtColor(arr,cv2.COLOR_BGR2RGB) if arr.ndim==3 else arr).convert('RGB')
            state=road[2]['trang_thai'];msg={'RISK':'Cảnh báo: vùng nền sáng rộng','UNKNOWN':'Chưa đủ bằng chứng mặt đường','DARK_CANDIDATE':'Có ứng viên mặt đường tối — chưa xác nhận an toàn'}[state]
            lane=(f'{info["so_cap"]} cặp | Lệch ảnh: {info["lech_pixel"]} px' if info['hop_le_thu_nghiem'] else f'{info["so_cap"]} cặp | Không đủ bằng chứng làn')
            name={'nhan_dien':'Nhận diện làn','canny':'Canny','mask':'Lọc vạch','bien':'Biên sa hình'}[self._cv_mode]
            self._cv_status.configure(text=f'{name} | {lane} | OpenCV: {self._cv_ms:.1f} ms\n{msg} | Chỉ quan sát',fg={'RISK':'#ff986d','UNKNOWN':'#facc15','DARK_CANDIDATE':'#e5e7eb'}[state])
            # Reuse exact camera display geometry, zoom and image items. Raw is restored immediately.
            self._cv_rendering=True;self.trang='camera';self.anh_goc=self._cv_display
            try: return super().ve_anh(*args,**kwargs)
            finally:self.anh_goc=raw;self.trang='loc';self._cv_rendering=False
        except Exception as e:
            self._cv_clear(f'Lỗi OpenCV: {e}')

    def cap_nhat_pixel(self,*args,**kwargs):
        if self._cv_ready and self.trang=='loc':
            self.trang='camera'
            try:return super().cap_nhat_pixel(*args,**kwargs)
            finally:self.trang='loc'
        return super().cap_nhat_pixel(*args,**kwargs)

    def chon_che_do(self,*args,**kwargs):
        if self._cv_ready and self.trang=='loc':
            self.trang='camera'
            try:return super().chon_che_do(*args,**kwargs)
            finally:self.trang='loc';self.ve_anh();self._cv_update_tools()
        return super().chon_che_do(*args,**kwargs)

    def _cv_update_tools(self):
        # Preserve base toolbar's active tab after reusing display callbacks.
        fn=getattr(self,'to_mau_nut',None)
        if callable(fn):fn()

    def luu_anh(self,*args,**kwargs):
        if not self._cv_ready or self.trang!='loc':return super().luu_anh(*args,**kwargs)
        if self._cv_display is None or time.monotonic()-self._cv_stamp>.5:return
        path=filedialog.asksaveasfilename(parent=self._root,defaultextension='.png',filetypes=[('PNG','*.png')],initialfile=time.strftime('opencv_%Y%m%d_%H%M%S.png'))
        if path:self._cv_display.save(path)


def main():
    cv2.setNumThreads(1)
    root=tk.Tk()
    try:GiaoDienTichHop(root)
    except Exception as e:
        root.overrideredirect(False);messagebox.showerror('ADAS',f'Không thể mở bản tích hợp: {e}',parent=root);root.destroy();raise
    root.mainloop()

if __name__=='__main__':main()
