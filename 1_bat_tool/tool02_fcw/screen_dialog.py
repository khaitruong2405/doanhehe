"""Tool 2 live calibration window. No actuator, HTTP or second YOLO worker."""
import time
import tkinter as tk
import cv2
import numpy as np
from PIL import Image, ImageTk
from .screen import detect_screen, validate_points, rectify

class ScreenDialog:
    def __init__(self, app):
        self.app=app
        self.points=[list(p) for p in (app._screen_points or [])]
        self.drag=None;self.click_mode=False;self.geometry=None;self.job=None
        self.frame=None;self.closed=False
        self.win=tk.Toplevel(app);self.win.title("ADAS · Thử camera quay màn hình — FCW")
        self.win.geometry("1000x520");self.win.minsize(680,350);self.win.configure(bg="#242424")
        self.win.protocol("WM_DELETE_WINDOW",self.close)
        self.aspect=tk.StringVar(self.win,value=app._screen_aspect)
        self.view=tk.StringVar(self.win,value="Camera")
        self.msg=tk.StringVar(self.win,value="Chọn Tự nhận màn hình hoặc Chỉnh 4 điểm.")
        bar=tk.Frame(self.win,bg="#303030");bar.pack(fill="x",padx=4,pady=4)
        for label,cmd in (("Tự nhận màn hình",self.auto),("Chỉnh 4 điểm",self.manual),
                          ("Lưu cấu hình",self.save),("Reset phối cảnh",self.reset),("Đóng",self.close)):
            tk.Button(bar,text=label,command=cmd,bg="#424242",fg="white",activebackground="#2563eb",
                      activeforeground="white",relief="flat",padx=8,pady=5).pack(side="left",padx=3)
        tk.OptionMenu(bar,self.aspect,"16:9","4:3").pack(side="right",padx=5)
        controls=tk.Frame(self.win,bg="#303030");controls.pack(fill="x",padx=4,pady=2)
        for label in ("Camera","YOLO"):
            tk.Radiobutton(controls,text=label,variable=self.view,value=label,indicatoron=False,
                           bg="#424242",fg="white",selectcolor="#2563eb",activebackground="#2563eb",
                           activeforeground="white",padx=8,pady=4).pack(side="left",padx=2)
        tk.Label(self.win,text="LOCAL TEST — chỉ xử lý hình ảnh, không gửi cảnh báo CYD",
                 bg="#242424",fg="#facc15",anchor="w").pack(fill="x",padx=8)
        tk.Label(self.win,textvariable=self.msg,bg="#242424",fg="#facc15",anchor="w",
                 wraplength=850,justify="left").pack(side="bottom",fill="x",padx=8,pady=7)
        body=tk.Frame(self.win,bg="#242424");body.pack(fill="both",expand=True)
        self.canvases=[];self.photos=[None,None]
        for i,title in enumerate(("Ảnh gốc — TL → TR → BR → BL","Ảnh đã loại bỏ viền và sửa phối cảnh")):
            pane=tk.Frame(body,bg="#242424");pane.grid(row=0,column=i,sticky="nsew",padx=4)
            tk.Label(pane,text=title,bg="#242424",fg="white").pack(fill="x")
            c=tk.Canvas(pane,bg="#111111",highlightthickness=0);c.pack(fill="both",expand=True)
            self.canvases.append(c);body.columnconfigure(i,weight=1,uniform="preview")
        body.rowconfigure(0,weight=1)
        self.canvases[0].bind("<Button-1>",self.press)
        self.canvases[0].bind("<B1-Motion>",self.move)
        self.canvases[0].bind("<ButtonRelease-1>",lambda e:setattr(self,"drag",None))
        self.win.bind("<Escape>",lambda e:self.close())
        self.tick()

    def valid(self):
        try:validate_points(self.points);return True
        except (ValueError,TypeError):return False

    def draw(self,i,arr):
        c=self.canvases[i];c.delete("all")
        cw,ch=max(1,c.winfo_width()),max(1,c.winfo_height())
        if arr is None:
            c.create_text(cw/2,ch/2,text="Chờ ảnh / bốn góc hợp lệ",fill="#a3a3a3")
            return None
        h,w=arr.shape[:2];scale=min(cw/w,ch/h)
        dw,dh=max(1,round(w*scale)),max(1,round(h*scale));x,y=(cw-dw)/2,(ch-dh)/2
        self.photos[i]=ImageTk.PhotoImage(Image.fromarray(arr).resize((dw,dh),Image.Resampling.BILINEAR),master=c)
        c.create_image(x,y,anchor="nw",image=self.photos[i])
        return x,y,dw,dh

    def tick(self):
        if self.closed:return
        self.frame=self.app._screen_original if time.monotonic()-self.app._last_input_at<=.6 else None
        try:self.render()
        except (ValueError,cv2.error) as exc:self.msg.set(str(exc))
        self.job=self.win.after(67,self.tick)

    def render(self):
        self.geometry=self.draw(0,self.frame)
        if self.geometry is None:self.draw(1,None);return
        x,y,w,h=self.geometry;c=self.canvases[0]
        pts=[(x+a*(w-1),y+b*(h-1)) for a,b in self.points]
        if len(pts)>1:
            coords=[v for p in (pts+[pts[0]] if len(pts)==4 else pts) for v in p]
            c.create_line(*coords,fill="#4ade80" if self.valid() else "#facc15",width=2)
        for i,(a,b) in enumerate(pts):
            c.create_oval(a-6,b-6,a+6,b+6,fill="#4ade80",outline="white")
            c.create_text(a+11,b+12,text=str(i+1),fill="white")
        if not self.valid():self.draw(1,None);return
        out=rectify(self.frame,self.points,self.aspect.get())
        if self.view.get()=="YOLO":
            # Only use the existing worker output after the current geometry was saved.
            same=(self.points==self.app._screen_points and self.aspect.get()==self.app._screen_aspect)
            result=self.app._last_result
            if same and result is not None and result[0][0]==self.app._epoch and 0<=time.monotonic()-result[0][1]<=.6:
                out=result[1].copy()
                for d in result[2]:
                    x1,y1,x2,y2=d["xyxy"]
                    cv2.rectangle(out,(x1,y1),(x2,y2),(0,255,0),2)
                    cv2.putText(out,f"{d['label']} {d['conf']:.0%}",(x1,max(12,y1-4)),cv2.FONT_HERSHEY_SIMPLEX,.4,(0,255,0),1)
            else:
                cv2.putText(out,"SAVE / WAIT YOLO",(5,16),cv2.FONT_HERSHEY_SIMPLEX,.4,(255,220,0),1)
        self.draw(1,out)

    def auto(self):
        if self.frame is None:self.msg.set("Chưa có ảnh camera mới.");return
        q=detect_screen(self.frame)
        if q is None:self.msg.set("Không tìm được màn hình. Chọn Chỉnh 4 điểm.");return
        self.points=q;self.click_mode=False;self.drag=None
        self.msg.set("Đề xuất bốn góc — kéo để chỉnh rồi Lưu cấu hình.")

    def manual(self):
        self.points=[];self.drag=None;self.click_mode=True
        self.msg.set("Bấm lần lượt: trên trái, trên phải, dưới phải, dưới trái.")

    def pos(self,e):
        if self.geometry is None or self.frame is None:return None
        x,y,w,h=self.geometry
        return [max(0,min(1,(e.x-x)/max(1,w-1))),max(0,min(1,(e.y-y)/max(1,h-1)))]

    def press(self,e):
        p=self.pos(e)
        if p is None:return
        x,y,w,h=self.geometry
        if not (x<=e.x<x+w and y<=e.y<y+h):return
        if self.click_mode and len(self.points)<4:
            self.points.append(p)
            if len(self.points)==4:
                self.click_mode=False
                self.msg.set("Kéo từng góc để sửa rồi Lưu cấu hình." if self.valid() else "Bốn góc chưa hợp lệ. Kéo sửa hoặc chọn lại.")
        elif self.points:
            distances=[((p[0]-a)*w)**2+((p[1]-b)*h)**2 for a,b in self.points]
            i=int(np.argmin(distances))
            if distances[i]<25**2:self.drag=i

    def move(self,e):
        p=self.pos(e)
        if self.drag is not None and p is not None:self.points[self.drag]=p

    def save(self):
        if self.frame is None or not self.valid():self.msg.set("Cần ảnh mới và bốn góc hợp lệ.");return
        try:
            points=validate_points(self.points).tolist()
            self.app._apply_screen(points,self.aspect.get())
            self.points=[list(p) for p in points]
            self.msg.set("Đã lưu cấu hình FCW riêng. Chọn YOLO để xem nhận diện.")
        except (OSError,ValueError) as exc:self.msg.set(str(exc))

    def reset(self):
        if not self.app._reset_screen():return
        self.points=[]
        self.drag=None
        self.click_mode=False
        self.view.set("Camera")
        self.msg.set("Đã xóa phối cảnh FCW. Chọn Tự nhận màn hình hoặc Chỉnh 4 điểm.")
        self.render()

    def close(self):
        if self.closed:return
        self.closed=True
        if self.job is not None:self.win.after_cancel(self.job)
        self.app._screen_dialog=None
        self.win.destroy()
