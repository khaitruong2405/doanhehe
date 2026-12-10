"""Tool 02 uses the existing Tool 01 camera/UI, with a compact route bar."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox
from queue import SimpleQueue,Empty
import numpy as np
import cv2
from hieu_chinh_va_day_lai.giao_dien_roi_dong import GiaoDienTichHop
from .lo_trinh import Route
from .cyd import Runner
ROOT=Path(__file__).resolve().parents[1]

class GiaoDienLoTrinh(GiaoDienTichHop):
    def __init__(self,root):
        self.route=None;self.runner=None;self.latest=(None,0.);self.reports=SimpleQueue();self.closing=False;self.last_stamp=None;self.lka_on=True
        super().__init__(root)
        root.title('ADAS - Tool 02')
        for w in self._title.winfo_children():
            if isinstance(w,tk.Label):w.configure(text='ADAS — TOOL 02')
        for key in ('roi','bev','day_lai'): self.nut_trang[key].pack_forget()
        for key in ('lka','lka5','nguong'): self._cv_buttons[key].pack_forget()
        self._cv_mode='lka';self.nut_luu.pack_forget()
        bar=tk.Frame(root,bg='#303030');bar.pack(side='bottom',fill='x',before=self.man_hinh,padx=6,pady=3)
        row=tk.Frame(bar,bg='#303030');row.pack(fill='x')
        def btn(label,cmd,color='#424242'):
            w=tk.Button(row,text=label,command=cmd,bg=color,fg='white',relief='flat',padx=8,pady=4,font=('Segoe UI',9));w.pack(side='left',padx=3,pady=3);return w
        self.choose_btn=btn('Chọn lộ trình',self.choose)
        self.ready_btn=btn('Sẵn sàng AUTO',self.ready,'#2563eb');self.ready_btn.configure(state='disabled')
        self.lka_btn=btn('LKA: ON',self.toggle_lka,'#15803d')
        btn('STOP',self.stop,'#a62828')
        self.route_label=tk.Label(bar,text='Chưa chọn lộ trình | AI OFF | LKA OFF',bg='#303030',fg='#f5f5f5',anchor='w',font=('Segoe UI',9));self.route_label.pack(fill='x',padx=5)
        self.status_label=tk.Label(bar,text='Chờ chọn phiên ep_...',bg='#303030',fg='#facc15',anchor='w',font=('Segoe UI',9));self.status_label.pack(fill='x',padx=5)
        self._root.bind('<Escape>',lambda e:self.stop(),add='+');self._root.after(40,self.tick_route)
    def busy(self):return self.runner is not None and self.runner.thread.is_alive()
    def choose(self):
        if self.busy():return
        folder=filedialog.askdirectory(parent=self._root,initialdir=Path(__file__).resolve().parents[2]/'data_chay'/'du_lieu_kiem_thu'/'quan_sat_cu',title='Chọn thư mục ep_... một vòng đã dạy')
        if not folder:return
        self.route=None;self.ready_btn.configure(state='disabled')
        try:
            r=Route(folder)
            # Route matching uses original RGB and the mask saved in the episode.
            # Current display ROI/BEV/mask are not inputs to the route matcher.
            self.route=r
        except Exception as e:messagebox.showerror('Lộ trình',str(e),parent=self._root);self.route_label.configure(text='Chưa có lộ trình hợp lệ');return
        self.route_label.configure(text=f'{r.folder.name} | {r.duration:.1f}s | {len(r.refs)} mốc ảnh | AI/LKA OFF')
        self.status_label.configure(text=f'Dừng đã ghi: {r.pause_s:.1f}s | Telemetry chậm: {r.slow_count} (cảnh báo) | Watchdog STOP: {r.watchdog_stops} | Đặt xe về mốc đầu')
        self.ready_btn.configure(state='normal')
    def _get_lka_v6_pwm(self):
        # 1) Ưu tiên lấy từ LKA V6 nếu có ít nhất 1 vạch ứng viên thực sự
        res=getattr(self,'_lka_result',None)
        if res and len(res)>=2 and isinstance(res[1],dict):
            d=res[1];pwm=d.get('virtual_pwm') or {}
            curve=d.get('curve') or {};env=d.get('envelope') or {}
            has_cand=bool(d.get('candidates') or d.get('vach') or d.get('tracks'))
            if has_cand and pwm.get('ok'):
                l,r=pwm.get('left'),pwm.get('right')
                if type(l) is int and type(r) is int and -50<=l<=0 and -50<=r<=0:
                    return {'left':l,'right':r,'curvature':curve.get('curvature'),'risk':env.get('state')=='RISK'}
            pts=d.get('path_cm')
            if has_cand and pts is not None and len(pts)>=4:
                # Lấy độ lệch ngang x_cm ở khoảng nhìn trước ~25cm
                xs=[float(p[0]) for p in pts if len(p)>=2]
                if xs:
                    x_err=float(np.clip(np.median(xs[:min(6,len(xs))])/10.0,-1.0,1.0))
                    diff=int(round(x_err*5))
                    return {'left':-20-diff,'right':-20+diff,'curvature':curve.get('curvature'),'risk':env.get('state')=='RISK'}
        # 2) Nếu đang ở tab vùng quét xanh (ROI động), lấy trực tiếp Lệch ảnh (px)
        cv_res=getattr(self,'_cv_result',None)
        if cv_res and len(cv_res)>=2 and isinstance(cv_res[1],dict):
            info=cv_res[1]
            lech=info.get('lech_px',info.get('lech'))
            if isinstance(lech,(int,float)) and np.isfinite(lech):
                diff=int(round(np.clip(float(lech)/40.0,-1.0,1.0)*5))
                return {'left':-20-diff,'right':-20+diff,'curvature':0.0,'risk':False}
        return None
    def toggle_lka(self):
        self.lka_on=not self.lka_on
        self.lka_btn.configure(text='LKA: ON' if self.lka_on else 'LKA: OFF',bg='#15803d' if self.lka_on else '#424242')
    def ready(self):
        if not self.route or self.busy():return
        if not self.cyd_ip:messagebox.showwarning('CYD','Chưa tìm thấy CYD.',parent=self._root);return
        try:self.runner=Runner(self.route,self.cyd_ip,lambda:self.latest,lambda *r:self.reports.put(r),lka_enabled=lambda:self.lka_on,lka_pwm=self._get_lka_v6_pwm)
        except Exception as e:messagebox.showerror('CYD',str(e),parent=self._root);return
        self.ready_btn.configure(state='disabled');self.choose_btn.configure(state='disabled');self.status_label.configure(text='Đang xác nhận mốc đầu và CYD MANUAL...');self.runner.thread.start()
    def tick_route(self):
        if self.closing:return
        raw=self.anh_goc;stamp=self.thoi_diem_anh
        if raw is None or stamp is None:self.latest=(None,0.);self.last_stamp=None
        elif stamp!=self.last_stamp:
            self.latest=(np.array(raw.convert('RGB'),copy=True),float(stamp));self.last_stamp=stamp
        try:
            while True:
                state,laps,phase,pwm,score=self.reports.get_nowait()
                sim='' if score is None else f' | Khớp ảnh: {score:.2f}'
                self.status_label.configure(text=f'{state} | Vòng: {laps} | {phase:.1f}s | PWM: {pwm[0]}/{pwm[1]}{sim}',fg='#4ade80' if state.startswith(('AUTO','READY')) else '#facc15')
        except Empty:pass
        if not self.busy():
            self.choose_btn.configure(state='normal');self.ready_btn.configure(state='normal' if self.route else 'disabled')
        self._root.after(40,self.tick_route)
    def stop(self):
        if self.runner:self.runner.stop_event.set()
        self.status_label.configure(text='STOP yêu cầu | dùng STOP trên CYD nếu xe chưa dừng')
    def dong(self):
        self.closing=True
        if self.runner:
            self.runner.stop_event.set();self.runner.thread.join(timeout=1.2)
        super().dong()

def main():
    cv2.setNumThreads(1);root=tk.Tk();GiaoDienLoTrinh(root);root.mainloop()
if __name__=='__main__':main()
