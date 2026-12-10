"""Giao diện mở rộng Tool 01; giữ nguyên lớp xử lý ảnh, camera và ROI gốc."""
import tkinter as tk
from tkinter import messagebox
import sys
from .giao_dien import GiaoDien

NEN='#303030'; XANH='#2563eb'; TRANG='#f5f5f5'

class GoiY:
    def __init__(self, w, text):
        self.w=w; self.text=text; self.job=None; self.tip=None
        w.bind('<Enter>',self.enter,add='+'); w.bind('<Leave>',self.leave,add='+'); w.bind('<ButtonPress>',self.leave,add='+')
    def enter(self,e):
        self.job=self.w.after(450,self.show)
    def show(self):
        self.job=None
        if not self.w.winfo_ismapped(): return
        self.tip=tk.Toplevel(self.w); self.tip.overrideredirect(True)
        self.tip.geometry(f'+{self.w.winfo_rootx()+self.w.winfo_width()+5}+{self.w.winfo_rooty()+5}')
        tk.Label(self.tip,text=self.text,bg='#424242',fg=TRANG,padx=8,pady=5,font=('Segoe UI',9)).pack()
    def leave(self,e=None):
        if self.job is not None:
            self.w.after_cancel(self.job); self.job=None
        if self.tip is not None: self.tip.destroy(); self.tip=None

class GiaoDienMoi(GiaoDien):
    def __init__(self, root):
        self._ui_ready=False; self._mo=False; self._max=False; self._normal_geometry=None; self._minimizing=False
        super().__init__(root)
        self._root=root
        if not isinstance(getattr(self,'thanh_roi',None),tk.Widget) or not isinstance(getattr(self,'man_hinh',None),tk.Canvas) or not isinstance(getattr(self,'nut_roi',None),dict):
            raise RuntimeError('Phiên bản giao diện gốc không đúng cấu trúc Tool 01 ROI/BEV.')
        if not all(k in self.nut_roi for k in ('tong','lan','xem')):
            raise RuntimeError('Không tìm thấy đủ ba công cụ ROI gốc.')
        self._tao_tieu_de()
        self._tao_thanh_doc()
        self._ui_ready=True
        self._dong_bo_doc()
        root.update_idletasks()
        root.overrideredirect(True)
        root.bind('<Map>',self._map,add='+')
        root.bind('<Alt-F4>',lambda e:self._dong(),add='+')
        self._tao_vien_resize()
        root.after_idle(self._taskbar)

    def _tao_tieu_de(self):
        r=self._root
        # Ẩn đúng header cũ mang chữ ADAS, không đụng thanh công cụ chính.
        def is_header(w):
            if isinstance(w,tk.Label): return str(w.cget('text')).strip()=='ADAS'
            if isinstance(w,tk.Frame):
                ch=w.winfo_children(); return len(ch)==1 and isinstance(ch[0],tk.Label) and str(ch[0].cget('text')).strip()=='ADAS'
            return False
        old=next((w for w in r.pack_slaves() if is_header(w)),None)
        if old is None: raise RuntimeError('Không nhận ra thanh ADAS cũ; dừng để tránh đổi nhầm bố cục.')
        old.pack_forget(); r.title('ADAS')
        self._title=tk.Frame(r,bg='#eee8ef',height=31); self._title.pack_propagate(False)
        siblings=r.pack_slaves()
        if siblings: self._title.pack(side='top',fill='x',before=siblings[0])
        else: self._title.pack(side='top',fill='x')
        label=tk.Label(self._title,text='ADAS',bg='#eee8ef',fg='#171717',font=('Segoe UI',10,'bold'))
        label.place(relx=.5,rely=.5,anchor='center')
        self._title.bind('<ButtonPress-1>',self._drag_start); self._title.bind('<B1-Motion>',self._drag_move); self._title.bind('<Double-Button-1>',lambda e:self._toggle_max())
        label.bind('<ButtonPress-1>',self._drag_start); label.bind('<B1-Motion>',self._drag_move); label.bind('<Double-Button-1>',lambda e:self._toggle_max())
        for i,(icon,cmd,name) in enumerate((('close',self._dong,'Đóng'),('max',self._toggle_max,'Phóng to / Khôi phục'),('min',self._minimize,'Thu nhỏ'))):
            c=tk.Canvas(self._title,width=42,height=30,bg='#eee8ef',highlightthickness=0,bd=0,cursor='arrow')
            c.place(relx=1,x=-42*i,y=0,anchor='ne');
            if icon=='close': c.create_line(17,10,25,18,fill='#202020',width=1);c.create_line(25,10,17,18,fill='#202020',width=1)
            elif icon=='max': c.create_rectangle(17,10,25,18,outline='#202020'); self._max_button=c
            else: c.create_line(16,17,26,17,fill='#202020')
            c.bind('<Button-1>',lambda e,fn=cmd:fn()); c.bind('<Enter>',lambda e,w=c,ic=icon:w.configure(bg='#e81123' if ic=='close' else '#d8d3da')); c.bind('<Leave>',lambda e,w=c:w.configure(bg='#eee8ef'))

    def _dong(self):
        # Giữ cơ chế đóng/giải phóng stream của chương trình gốc.
        if callable(getattr(self,'dong',None)): self.dong()
        else: self._root.destroy()

    def _taskbar(self):
        if sys.platform!='win32': return
        try:
            import ctypes
            u=ctypes.windll.user32; h=int(self._root.wm_frame(),16)
            # WS_EX_APPWINDOW: giữ cửa sổ custom trong taskbar. Không can thiệp driver.
            style=u.GetWindowLongW(h,-20); u.SetWindowLongW(h,-20,(style|0x40000)&~0x80)
            u.SetWindowPos(h,0,0,0,0,0,0x0027)
        except Exception: pass

    def _minimize(self):
        self._minimizing=True
        self._root.overrideredirect(False)
        self._root.iconify()

    def _map(self,e):
        if e.widget is self._root and self._minimizing and self._root.state()=='normal':
            self._minimizing=False; self._root.after_idle(self._restore_chrome)

    def _restore_chrome(self):
        if self._root.state()=='normal': self._root.overrideredirect(True); self._taskbar()

    def _drag_start(self,e):
        self._drag=(e.x_root,e.y_root,self._root.winfo_x(),self._root.winfo_y())
    def _drag_move(self,e):
        if self._max or not hasattr(self,'_drag'): return
        a,b,x,y=self._drag; self._root.geometry(f'{x+e.x_root-a:+d}{y+e.y_root-b:+d}')
    def _workarea(self):
        if sys.platform=='win32':
            try:
                import ctypes
                from ctypes import wintypes
                class MONITORINFO(ctypes.Structure): _fields_=[('cbSize',wintypes.DWORD),('rcMonitor',wintypes.RECT),('rcWork',wintypes.RECT),('dwFlags',wintypes.DWORD)]
                u=ctypes.windll.user32; u.MonitorFromWindow.restype=wintypes.HMONITOR; u.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD]; h=u.MonitorFromWindow(int(self._root.wm_frame(),16),2)
                info=MONITORINFO(); info.cbSize=ctypes.sizeof(info)
                if u.GetMonitorInfoW(h,ctypes.byref(info)):
                    a=info.rcWork; return a.left,a.top,a.right-a.left,a.bottom-a.top
            except Exception: pass
        return 0,0,self._root.winfo_screenwidth(),self._root.winfo_screenheight()
    def _toggle_max(self):
        r=self._root
        if not self._max:
            self._normal_geometry=r.geometry(); x,y,w,h=self._workarea(); r.geometry(f'{w}x{h}{x:+d}{y:+d}'); self._max=True
        else:
            if self._normal_geometry: r.geometry(self._normal_geometry)
            self._max=False
        c=self._max_button;c.delete('all')
        if self._max: c.create_rectangle(19,8,26,15,outline='#202020'); c.create_rectangle(16,11,23,18,outline='#202020',fill='#eee8ef')
        else:c.create_rectangle(17,10,25,18,outline='#202020')

    def _tao_vien_resize(self):
        r=self._root
        for d,kwargs,cursor in [('e',dict(relx=1,rely=0,relheight=1,width=4,anchor='ne'),'sb_h_double_arrow'),('w',dict(x=0,y=0,relheight=1,width=4),'sb_h_double_arrow'),('s',dict(relx=0,rely=1,relwidth=1,height=4,anchor='sw'),'sb_v_double_arrow'),('se',dict(relx=1,rely=1,width=9,height=9,anchor='se'),'bottom_right_corner'),('sw',dict(relx=0,rely=1,width=9,height=9,anchor='sw'),'bottom_left_corner')]:
            w=tk.Frame(r,bg='#303030',cursor=cursor);w.place(**kwargs)
            w.bind('<ButtonPress-1>',lambda e,d=d:self._resize_start(e,d));w.bind('<B1-Motion>',self._resize_move)
    def _resize_start(self,e,d):
        r=self._root;self._res=(d,e.x_root,e.y_root,r.winfo_x(),r.winfo_y(),r.winfo_width(),r.winfo_height())
    def _resize_move(self,e):
        if self._max or not hasattr(self,'_res'):return
        d,a,b,x,y,w,h=self._res; dx=e.x_root-a;dy=e.y_root-b; mw,mh=self._root.minsize();nw=w;nh=h
        if 'e' in d:nw=max(mw,w+dx)
        if 'w' in d:nw=max(mw,w-dx);x+=w-nw
        if 's' in d:nh=max(mh,h+dy)
        self._root.geometry(f'{nw}x{nh}{x:+d}{y:+d}')

    def _tao_thanh_doc(self):
        r=self._root; old=self.thanh_roi;old.pack_forget();old.place_forget()
        # Reuse callbacks from the original class, not the repeated old icons.
        self._panel=tk.Frame(r,bg=NEN,highlightbackground='#424242',highlightthickness=1,padx=3,pady=3)
        self._side={}
        for k,name in [('tong','ROI tổng'),('lan','ROI làn'),('xem','Xem vùng đã cắt')]:
            c=tk.Canvas(self._panel,width=38,height=38,bg=NEN,highlightthickness=0,bd=0,cursor='hand2');c.pack(pady=2)
            c.bind('<Button-1>',lambda e,k=k:self.chon_roi(k));GoiY(c,name);self._side[k]=c
        self._arrow=tk.Canvas(r,width=23,height=48,bg='#242424',bd=0,highlightthickness=0,cursor='hand2');self._arrow.bind('<Button-1>',lambda e:self._toggle_side());GoiY(self._arrow,'Mở / thu gọn công cụ')
    def _draw_side(self):
        for k,c in self._side.items():
            c.delete('all');c.configure(bg=XANH if getattr(self,'che_do_roi','tong')==k else NEN)
            if k=='tong':
                c.create_rectangle(8,10,30,28,outline=TRANG,width=2)
                for x,y in [(8,10),(30,10),(8,28),(30,28)]:c.create_rectangle(x-2,y-2,x+2,y+2,fill=TRANG,outline=TRANG)
            elif k=='lan':
                c.create_polygon(14,9,24,9,31,29,7,29,outline=TRANG,width=2,fill='')
                for x,y in [(14,9),(24,9),(31,29),(7,29)]:c.create_oval(x-2,y-2,x+2,y+2,fill=TRANG,outline=TRANG)
            else:
                c.create_rectangle(7,9,31,29,outline=TRANG,width=2);c.create_polygon(12,25,16,18,20,23,25,15,29,25,fill=TRANG);c.create_line(8,30,30,8,fill=TRANG,width=2)
    def _toggle_side(self):
        self._mo=not self._mo;self._dong_bo_doc()
    def _dong_bo_doc(self):
        if not self._ui_ready:return
        self.thanh_roi.pack_forget(); self.thanh_roi.place_forget()
        self._panel.place_forget(); self._arrow.place_forget()
        if getattr(self,'trang',None)!='roi':return
        self._draw_side();self._arrow.delete('all')
        pts=(15,15,8,24,15,33) if self._mo else (8,15,15,24,8,33)
        self._arrow.create_line(*pts,fill=TRANG,width=2.5,joinstyle='round',capstyle='round')
        # Overlay left of preview: no resize or coordinate remap when opened.
        if self._mo:
            self._panel.place(in_=self.man_hinh,x=6,rely=.5,anchor='w');self._panel.lift();offset=55
        else:offset=2
        self._arrow.place(in_=self.man_hinh,x=offset,rely=.5,anchor='w');tk.Misc.lift(self._arrow)
    def chon_trang(self,ma):
        previous=getattr(self,'trang',None);result=super().chon_trang(ma)
        if self._ui_ready:
            if previous!=getattr(self,'trang',None):self._mo=False
            self._dong_bo_doc()
        return result
    def chon_roi(self,ma):
        result=super().chon_roi(ma)
        if self._ui_ready:self._dong_bo_doc()
        return result

def main():
    r=tk.Tk()
    try: GiaoDienMoi(r)
    except Exception as exc:
        r.overrideredirect(False)
        messagebox.showerror('ADAS',f'Không thể mở giao diện mới: {exc}\nCó thể dùng launcher dự phòng.',parent=r)
        r.destroy(); raise
    r.mainloop()

if __name__=='__main__':main()
