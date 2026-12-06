"""Embedded calibration panel. No additional window; raw frame frozen for precise clicks."""
import tkinter as tk
from PIL import ImageTk, Image
from .bev_theo_cm import tao_cau_hinh, luu

class BangHieuChinh:
    def __init__(self, app, raw, path):
        self.app=app;self.raw=raw.copy();self.path=path;self.points=[];self.geo=None;self.photo=None
        self.frame=tk.Frame(app._root,bg='#202020');self.frame.place(in_=app.man_hinh,relwidth=1,relheight=1);self.frame.lift()
        top=tk.Frame(self.frame,bg='#303030');top.pack(fill='x')
        tk.Label(top,text='Metric BEV — 4 mốc trên mặt đường',bg='#303030',fg='white').pack(side='left',padx=6)
        tk.Button(top,text='Đóng',command=app._metric_close).pack(side='right')
        fields=tk.Frame(self.frame,bg='#202020');fields.pack(fill='x')
        self.vars=[]
        for label in ('Rộng (cm)','Dài (cm)','Từ đầu xe đến cạnh gần (cm)'):
            tk.Label(fields,text=label,bg='#202020',fg='white',font=('Segoe UI',9)).pack(side='left',padx=3)
            v=tk.StringVar();self.vars.append(v);tk.Entry(fields,textvariable=v,width=6).pack(side='left')
        buttons=tk.Frame(self.frame,bg='#202020');buttons.pack(fill='x')
        tk.Button(buttons,text='Xóa điểm',command=self.reset).pack(side='left',padx=3)
        tk.Button(buttons,text='Lưu hiệu chỉnh',command=self.save).pack(side='left',padx=3)
        self.status=tk.Label(self.frame,text='Chọn: xa trái → xa phải → gần phải → gần trái',bg='#202020',fg='#facc15',wraplength=560,justify='left');self.status.pack(fill='x')
        self.canvas=tk.Canvas(self.frame,bg='#121212',highlightthickness=0);self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw());self.canvas.bind('<Button-1>',self.click)
    def draw(self):
        c=self.canvas;w,h=self.raw.size;scale=min(max(1,c.winfo_width())/w,max(1,c.winfo_height())/h);rw,rh=max(1,round(w*scale)),max(1,round(h*scale));x=(c.winfo_width()-rw)/2;y=(c.winfo_height()-rh)/2
        self.geo=(x,y,rw,rh);self.photo=ImageTk.PhotoImage(self.raw.resize((rw,rh),Image.Resampling.BILINEAR));c.delete('all');c.create_image(x,y,image=self.photo,anchor='nw')
        pts=[(x+px*rw/w,y+py*rh/h) for px,py in self.points]
        if len(pts)>1:c.create_line(*[v for p in pts for v in p],fill='#60a5fa',width=2)
        if len(pts)==4:c.create_line(*pts[-1],*pts[0],fill='#60a5fa',width=2)
        for i,(a,b) in enumerate(pts,1):c.create_oval(a-4,b-4,a+4,b+4,fill='#60a5fa',outline='white');c.create_text(a+12,b-8,text=str(i),fill='white')
    def click(self,e):
        if self.geo is None or len(self.points)>=4:return
        x,y,rw,rh=self.geo;w,h=self.raw.size
        if x<=e.x<x+rw and y<=e.y<y+rh:
            self.points.append((min(w-1,(e.x-x)*w/rw),min(h-1,(e.y-y)*h/rh)));self.draw()
            self.status.configure(text=['Chọn: xa trái → xa phải → gần phải → gần trái','2. Xa phải','3. Gần phải','4. Gần trái','Đo và nhập 3 kích thước rồi lưu.'][len(self.points)])
    def reset(self):self.points=[];self.draw();self.status.configure(text='Chọn: xa trái → xa phải → gần phải → gần trái')
    def save(self):
        try:
            vals=[float(v.get().strip().replace(',','.')) for v in self.vars];cfg=tao_cau_hinh(self.points,self.raw.size,*vals);luu(self.path,cfg)
        except Exception as e:self.status.configure(text=f'Lỗi: {e}');return
        self.app._metric_cfg=cfg;self.app._metric_memory.reset();self.app._cv_key=None;self.app._metric_enabled=True;self.app._metric_close();self.app._dong_bo_doc();self.app.ve_anh()
    def destroy(self):self.frame.destroy()
