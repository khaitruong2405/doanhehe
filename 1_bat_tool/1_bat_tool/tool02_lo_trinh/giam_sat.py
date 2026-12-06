"""Tool 02: read-only camera/ADAS viewer. No motor or configuration writes."""
import json
import threading
import time
from pathlib import Path
from queue import Queue, Empty
import tkinter as tk
import cv2
import numpy as np
from PIL import Image, ImageTk
from .voice_bridge import VoiceBridge
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh
from hieu_chinh_va_day_lai.hinh_anh.ghi_cyd import _read
from hieu_chinh_va_day_lai.hinh_anh.bev_theo_cm import doc, ma_tran
from hieu_chinh_va_day_lai.hinh_anh.lan_cong_v6 import analyze, BoundaryTracker
from hieu_chinh_va_day_lai.giao_dien import GoiY
from hieu_chinh_va_day_lai.giao_dien_moi import GiaoDienMoi

CONFIG = Path(__file__).resolve().parents[1] / 'cau_hinh'
BG = '#202020'
BAR = '#a6a6a6'


def load_config():
    return (json.loads((CONFIG/'cau_hinh_vung_quan_sat.json').read_text(encoding='utf-8-sig')),
            doc(CONFIG/'cau_hinh_bev_cm.json'),
            json.loads((CONFIG/'cau_hinh_mask_than_xe.json').read_text(encoding='utf-8-sig')))


def describe(mode, observation, status):
    if mode == 'camera':
        return 'Camera trực tiếp'
    if mode in ('LKA', 'LWD'):
        if not observation or observation.get('tracking_confirmed') is not True:
            return f'{mode} | Không đủ bằng chứng nhận diện làn'
        if mode == 'LKA':
            state = {'FULL':'Hai biên', 'LEFT_ONLY':'Chỉ biên trái', 'RIGHT_ONLY':'Chỉ biên phải'}
            return 'LKA | Quan sát làn: ' + state.get(observation.get('state'), 'Không xác định') + ' | Không can thiệp lái'
        return 'LWD | Quan sát biên làn | Cảnh báo lệch làn chưa được hiệu chỉnh'
    if not status or status.get('ecu_online') is not True:
        return f'{mode} | Chưa có dữ liệu F103 mới'
    if mode == 'ABE':
        return 'ABE | ' + ('F103/CYD báo AEB STOP' if status.get('auto_stop_reason') == 'AEB_STOP' else 'Không có thông báo AEB STOP từ CYD')
    distance = status.get('distance_cm')
    if isinstance(distance, (int,float)) and 2 <= distance <= 400:
        return f'FCW | Khoảng cách trước: {distance:g} cm | Chỉ giám sát'
    return 'FCW | Chưa có khoảng cách trước hợp lệ'


class Viewer:
    def __init__(self, root, start_capture=True):
        self.root=root;self._root=root;self._max=False;self._normal_geometry=None;self._minimizing=False;self.stop_event=threading.Event()
        self.frames=Queue(1);self.messages=Queue();self.analysis_queue=Queue(1)
        self.mode='camera';self.frame=None;self.photo=None;self.stamp=0.;self.fps=0.
        self.observation=None;self.overlay=None;self.result_stamp=0.;self.status=None;self.status_stamp=0.;self.cyd_ip=None;self.voice_bridge=VoiceBridge();self.error=''
        root.title('CAMERA ADAS');root.geometry('1000x680');root.minsize(640,420);root.configure(bg=BG)
        self.make_title()
        tk.Frame(root,height=3,bg='#303030').pack(fill='x')
        toolbar=tk.Frame(root,bg=BAR);toolbar.pack(fill='x')
        self.groups=[]
        for name,icon,modes in [('Camera','camera',()),('Làn đường','lane',('LKA','LWD')),('Giám sát','monitor',('ABE','FCW'))]:
            box=tk.Frame(toolbar,bg=BAR);box.pack(side='left')
            button=tk.Canvas(box,width=48,height=36,bg=BAR,highlightthickness=0,cursor='hand2',takefocus=1);button.pack(side='left',padx=3,pady=2)
            self.draw_icon(button,icon);GoiY(button,name)
            submenu=tk.Frame(box,bg=BAR)
            for mode in modes:
                b=tk.Button(submenu,text=mode,command=lambda m=mode:self.select(m),bg=BAR,fg='#111111',relief='flat',font=('Segoe UI',10,'bold'),padx=10)
                b.pack(side='left');GoiY(b,mode)
            if modes:
                button.bind('<Enter>',lambda e,s=submenu:s.pack(side='left'),add='+')
                button.bind('<Button-1>',lambda e,s=submenu:s.pack(side='left'))
                button.bind('<Return>',lambda e,s=submenu:s.pack(side='left'))
                box.bind('<Leave>',lambda e,b=box,s=submenu:root.after(150,lambda:self.hide_menu(b,s)))
            else:
                button.bind('<Button-1>',lambda e:self.select('camera'));button.bind('<Return>',lambda e:self.select('camera'))
            self.groups.append((button,submenu))
        self.mode_label=tk.Label(toolbar,text='CAMERA',bg=BAR,fg='#242424',font=('Segoe UI',9,'bold'));self.mode_label.pack(side='right',padx=12)
        self.canvas=tk.Canvas(root,bg=BG,highlightthickness=0);self.canvas.pack(fill='both',expand=True)
        self.image_item=self.canvas.create_image(0,0,anchor='nw')
        self.notice=self.canvas.create_text(0,0,text='Đang tìm camera…',fill='#d0d0d0',font=('Segoe UI',11))
        self.info=tk.Label(root,text='Tool 02 chỉ xem',bg=BG,fg='#d0d0d0',anchor='w',padx=10,pady=6);self.info.pack(fill='x')
        self.canvas.bind('<Configure>',lambda e:self.render())
        root.protocol('WM_DELETE_WINDOW',self.close)
        if start_capture:
            threading.Thread(target=thu_nhan_hinh_anh,args=(self.stop_event,self.frames,self.messages),daemon=True).start()
            threading.Thread(target=self.perception,daemon=True).start()
            threading.Thread(target=self.telemetry,daemon=True).start()
        root.after(50,self.tick)

    # Reuse existing tested window dragging/resizing/taskbar behaviour.
    _taskbar=GiaoDienMoi._taskbar
    _minimize=GiaoDienMoi._minimize
    _map=GiaoDienMoi._map
    _restore_chrome=GiaoDienMoi._restore_chrome
    _workarea=GiaoDienMoi._workarea
    _toggle_max=GiaoDienMoi._toggle_max
    _drag_start=GiaoDienMoi._drag_start
    _drag_move=GiaoDienMoi._drag_move
    _tao_vien_resize=GiaoDienMoi._tao_vien_resize
    _resize_start=GiaoDienMoi._resize_start
    _resize_move=GiaoDienMoi._resize_move

    def make_title(self):
        root=self.root
        root.overrideredirect(True)
        self._title=tk.Frame(root,bg='#eee8ef',height=32)
        self._title.pack(fill='x');self._title.pack_propagate(False)
        label=tk.Label(self._title,text='CAMERA ADAS',bg='#eee8ef',fg='#171717',font=('Segoe UI',10,'bold'))
        label.place(relx=.5,rely=.5,anchor='center')
        for widget in (self._title,label):
            widget.bind('<ButtonPress-1>',self._drag_start);widget.bind('<B1-Motion>',self._drag_move)
            widget.bind('<Double-Button-1>',lambda e:self._toggle_max())
        for i,(symbol,action) in enumerate((('×',self.close),('□',self._toggle_max),('−',self._minimize))):
            button=tk.Canvas(self._title,width=42,height=30,bg='#eee8ef',highlightthickness=0,cursor='hand2')
            button.place(relx=1,x=-42*i,anchor='ne')
            button.create_text(21,15,text=symbol,fill='#202020',font=('Segoe UI',13))
            button.bind('<Button-1>',lambda e,fn=action:fn())
            if i==1:self._max_button=button
        root.bind('<Map>',self._map,add='+')
        root.bind('<Alt-F4>',lambda e:self.close())
        root.after_idle(self._taskbar)
        root.after_idle(self._tao_vien_resize)

    def hide_menu(self,box,submenu):
        if not self.stop_event.is_set():
            x,y=self.root.winfo_pointerxy()
            if not (box.winfo_rootx()<=x<box.winfo_rootx()+box.winfo_width() and box.winfo_rooty()<=y<box.winfo_rooty()+box.winfo_height()):submenu.pack_forget()

    @staticmethod
    def draw_icon(c,kind):
        color='#414141'
        if kind=='camera':
            c.create_rectangle(8,10,39,29,outline=color,width=2);c.create_rectangle(13,6,23,10,outline=color);c.create_oval(17,12,31,26,outline=color,width=2)
        elif kind=='lane':
            c.create_polygon(14,5,34,5,40,31,8,31,fill='',outline=color,width=2)
            for y in (7,17,27):c.create_line(24,y,24,y+5,fill=color,width=2)
        else:
            c.create_rectangle(8,5,39,26,outline=color,width=2);c.create_line(24,26,24,31,fill=color,width=2);c.create_line(15,32,33,32,fill=color,width=2);c.create_line(12,20,18,13,24,19,31,10,35,15,fill=color)

    def select(self,mode):
        self.mode=mode;self.mode_label.configure(text=mode.upper());self.render()

    def perception(self):
        tracker=BoundaryTracker();key=None
        while not self.stop_event.is_set():
            try:raw,fps,stamp=self.analysis_queue.get(timeout=.2)
            except Empty:continue
            try:
                newkey=tuple((CONFIG/n).stat().st_mtime_ns for n in ('cau_hinh_vung_quan_sat.json','cau_hinh_bev_cm.json','cau_hinh_mask_than_xe.json'))
                if newkey!=key:roi,cfg,body=load_config();tracker.reset();key=newkey
                frame=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2BGR)
                _,a=analyze(frame,roi,cfg,body,0.,140,tracker,stamp)
                q=np.asarray(a.get('path_cm',[]),np.float32).reshape(-1,2)
                if len(q):
                    uv=cv2.perspectiveTransform(q[None],np.linalg.inv(ma_tran(cfg,(320,240))))[0]
                    cv2.polylines(frame,[np.rint(uv).astype(np.int32)],False,(0,230,255),2)
                self.observation=a;self.overlay=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB));self.result_stamp=stamp;self.error=''
            except Exception as exc:
                tracker.reset();self.observation=None;self.overlay=None;self.error='Hiệu chỉnh ở Tool 01: '+str(exc)

    def telemetry(self):
        while not self.stop_event.is_set():
            if self.cyd_ip:
                try:self.status=_read(self.cyd_ip);self.status_stamp=time.monotonic()
                except Exception:self.status=None
                if self.frame is not None:
                    self.voice_bridge.publish(self.cyd_ip,self.stamp,self.result_stamp,self.observation)
            self.stop_event.wait(.5)

    def tick(self):
        if self.stop_event.is_set():return
        try:
            while True:
                kind,value=self.messages.get_nowait()
                if kind=='cyd_ip':self.cyd_ip=value
                elif kind=='loi':self.error=str(value)
                elif kind=='trang_thai' and self.frame is None:self.error=str(value)
        except Empty:pass
        try:
            self.frame,self.fps,self.stamp=self.frames.get_nowait();self.error=''
            try:self.analysis_queue.get_nowait()
            except Empty:pass
            self.analysis_queue.put_nowait((self.frame,self.fps,self.stamp))
        except Empty:pass
        self.render();self.root.after(80,self.tick)

    def render(self):
        w=max(1,self.canvas.winfo_width());h=max(1,self.canvas.winfo_height());now=time.monotonic()
        fresh=self.frame is not None and 0<=now-self.stamp<=.5
        a=self.observation if fresh and 0<=now-self.result_stamp<=.3 else None
        status=self.status if 0<=now-self.status_stamp<=1.5 else None
        picture=self.overlay if self.mode in ('LKA','LWD') and a is not None else self.frame
        if picture is not None:
            picture=picture.copy();picture.thumbnail((w,h));self.photo=ImageTk.PhotoImage(picture)
            self.canvas.itemconfigure(self.image_item,image=self.photo);self.canvas.coords(self.image_item,(w-picture.width)//2,(h-picture.height)//2)
        self.canvas.coords(self.notice,w//2,h//2)
        self.canvas.itemconfigure(self.notice,text='' if fresh else 'Chờ ảnh camera mới…')
        detail=describe(self.mode,a,status)
        self.info.configure(text=f'{detail}  |  {self.fps:.0f} FPS'+('  |  '+self.error if self.error else ''))

    def close(self):
        self.stop_event.set();self.root.destroy()


def main():
    cv2.setNumThreads(1);root=tk.Tk();Viewer(root);root.mainloop()


if __name__=='__main__':main()
