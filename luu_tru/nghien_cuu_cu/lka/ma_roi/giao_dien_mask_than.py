"""Embedded fixed body-mask editor; coordinates normalised to raw camera."""
import json
import tkinter as tk
from PIL import ImageTk, Image
from .lan_metric_v4 import mask_than
from .dieu_khien_lka_v5 import GOI_Y_MASK

class BangMaskThan:
    def __init__(self,app,raw,path):
        self.app=app;self.raw=raw.copy();self.path=path;self.points=[];self.geo=None;self.photo=None
        self.frame=tk.Frame(app._root,bg='#202020');self.frame.place(in_=app.man_hinh,relwidth=1,relheight=1);self.frame.lift()
        top=tk.Frame(self.frame,bg='#303030');top.pack(fill='x')
        tk.Label(top,text='Mask thân xe — chọn quanh phần thân xe (3–16 điểm)',bg='#303030',fg='white').pack(side='left')
        tk.Button(top,text='Đóng',command=app._metric_close).pack(side='right')
        controls=tk.Frame(self.frame,bg='#202020');controls.pack(fill='x')
        tk.Button(controls,text='Xóa điểm',command=self.reset).pack(side='left')
        tk.Button(controls,text='Gợi ý mask',command=self.suggest).pack(side='left')
        tk.Button(controls,text='Lưu mask',command=lambda:self.save(False)).pack(side='left')
        tk.Button(controls,text='Không có thân xe trong ảnh',command=lambda:self.save(True)).pack(side='left')
        self.status=tk.Label(self.frame,text='Chọn theo vòng quanh thân xe; không che vạch đường.',bg='#202020',fg='#facc15');self.status.pack(fill='x')
        self.canvas=tk.Canvas(self.frame,bg='#121212',highlightthickness=0);self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw());self.canvas.bind('<Button-1>',self.click)
        if app._body_cfg is not None and app._body_cfg.get('size')==list(raw.size):self.points=[tuple(p) for p in app._body_cfg.get('polygon',[])]
    def draw(self):
        c=self.canvas;w,h=self.raw.size;scale=min(max(1,c.winfo_width())/w,max(1,c.winfo_height())/h)
        rw,rh=max(1,round(w*scale)),max(1,round(h*scale));x=(c.winfo_width()-rw)/2;y=(c.winfo_height()-rh)/2
        self.geo=x,y,rw,rh;self.photo=ImageTk.PhotoImage(self.raw.resize((rw,rh),Image.Resampling.BILINEAR))
        c.delete('all');c.create_image(x,y,image=self.photo,anchor='nw')
        pts=[(x+a*(rw-1),y+b*(rh-1)) for a,b in self.points]
        if len(pts)>=3:c.create_polygon(*[v for p in pts for v in p],outline='#facc15',fill='#ef4444',stipple='gray25',width=2)
        elif len(pts)==2:c.create_line(*pts[0],*pts[1],fill='#facc15',width=2)
        for a,b in pts:c.create_oval(a-3,b-3,a+3,b+3,fill='#facc15')
    def click(self,e):
        if self.geo is None or len(self.points)>=16:return
        x,y,w,h=self.geo
        if x<=e.x<x+w and y<=e.y<y+h:
            self.points.append((min(1,(e.x-x)/max(1,w-1)),min(1,(e.y-y)/max(1,h-1))));self.draw()
    def suggest(self):
        if list(self.raw.size)!=GOI_Y_MASK['size']:
            self.status.configure(text='Gợi ý chỉ dùng cho 320 × 240.');return
        self.points=[tuple(p) for p in GOI_Y_MASK['polygon']];self.draw()
        self.status.configure(text='Kiểm tra vùng đỏ có che hết thân xe, không che vạch. Xóa/chọn lại nếu sai, rồi Lưu mask.')
    def reset(self):self.points=[];self.draw()
    def save(self,no_body):
        try:
            cfg={'size':list(self.raw.size),'polygon':[] if no_body else self.points,'no_body':no_body}
            m=mask_than(self.raw.size,cfg)
            if not no_body and ((m==0).mean()<.0005 or (m==0).mean()>.35):raise ValueError('Vùng mask quá nhỏ hoặc quá lớn.')
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(cfg,indent=2),encoding='utf-8');tmp.replace(self.path)
        except Exception as exc:self.status.configure(text=str(exc));return
        self.app._lka_control.reset();self.app._body_cfg=cfg;self.app._cv_key=None;self.app._metric_close();self.app._dong_bo_doc();self.app.ve_anh()
    def destroy(self):self.frame.destroy()
