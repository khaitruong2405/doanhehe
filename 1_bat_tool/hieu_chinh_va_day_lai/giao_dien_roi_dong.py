"""Tool 01: dùng cùng camera, ROI và giao diện dọc; OpenCV chỉ quan sát."""
import tkinter as tk
from tkinter import filedialog, messagebox
import time
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from . import xem_lan_live_v3
from .giao_dien_moi import GiaoDienMoi, GoiY, NEN, XANH, TRANG
from .hinh_anh.nhan_dien_lan_opencv import phan_tich, _vung_tong
from .hinh_anh.giam_sat_bien_sa_hinh import giam_sat
from .hinh_anh.roi_dong import tim_roi_dong
from .hinh_anh.bev_theo_cm import doc, phan_tich_metric, BoNhoQuanSat
from .hinh_anh.giao_dien_metric import BangHieuChinh
from .hinh_anh.do_chuyen_dong import DoChuyenDong
from .hinh_anh.ghi_du_lieu import GhiDuLieu
from .hinh_anh.ban_do_cuc_bo import BanDoCucBo
from .hinh_anh.lan_metric_v4 import analyze as phan_tich_lka, mask_than, MocVach
from .hinh_anh.giao_dien_mask_than import BangMaskThan
from .hinh_anh.dieu_khien_lka_v5 import LKA as LKA5
from .hinh_anh.dieu_khien_lka_v6 import LKA, THONG_SO
from .hinh_anh.lan_cong_v6 import analyze as phan_tich_lka6, BoundaryTracker
from .hinh_anh.nhan_dien_lan_cong import detect_curved_lane
from .hinh_anh.buoc_chuyen_dong_v6 import BuocCucBo
from .giao_dien import ve_bieu_tuong
from .yolo.yolo_panel import YoloPanel
from .video_test import VideoTest
from .hinh_anh.ldw_live import LiveLDW
# TOOL1_NAM_NHOM
from .thanh_cong_cu import Toolbar


class GiaoDienTichHop(GiaoDienMoi):
    def tao_thanh_cong_cu(self):
        # TACH_YOLO: YOLO has a separate launcher.
        self.ten_trang.pop('yolo', None)
        super().tao_thanh_cong_cu()

    def __init__(self, root):
        self._cv_ready = False
        self._bev_filtered = False
        self._cv_mode = 'roi_dong'
        self._roi_dong = False
        self._cv_source = None
        self._v6_config_key=None
        self._boundary_tracker=BoundaryTracker()
        self._cv_stamp = 0.0
        self._cv_key = None
        self._cv_result = None
        self._cv_error = ''
        self._cv_display = None
        self._cv_rendering = False
        self._cv_times = []
        self._cv_ms = 0.
        self._cv_tune = False
        self._metric_enabled=False
        self._vo_enabled=False
        self._vo=DoChuyenDong()
        self._map_observed=BanDoCucBo()
        self._moc_vach=MocVach()
        self._recorder=None
        self._metric_editor=None
        self._metric_path=Path(__file__).resolve().parents[1]/"cau_hinh"/"cau_hinh_bev_cm.json"
        self._metric_memory=BoNhoQuanSat()
        self._body_path=self._metric_path.with_name("cau_hinh_mask_than_xe.json")
        try:self._body_cfg=json.loads(self._body_path.read_text(encoding="utf-8"))
        except (OSError,ValueError):self._body_cfg=None
        self._lka_result=None
        self._yolo_panel = None
        self._video_test = None
        self._lka_control=LKA();self._lka5_control=LKA5();self._local_motion=BuocCucBo()
        try:self._metric_cfg=doc(self._metric_path)
        except (OSError,ValueError,KeyError,TypeError):self._metric_cfg=None
        super().__init__(root)
        c=tk.Canvas(self._panel,width=38,height=38,bg=NEN,highlightthickness=0,bd=0,cursor='hand2')
        c.pack(pady=2);c.bind('<Button-1>',lambda e:self.chon_roi('dong'));GoiY(c,'ROI động — theo biên quan sát');self._side['dong']=c
        self._cv_white = tk.IntVar(root, value=140)
        self._cv_dark = tk.IntVar(root, value=75)
        self._cv_panel = tk.Frame(root, bg=NEN, highlightbackground='#424242', highlightthickness=1, padx=3, pady=3)
        self._metric_panel=tk.Frame(root,bg=NEN,highlightbackground="#424242",highlightthickness=1,padx=3,pady=3)
        self._metric_buttons={}
        for k,label in [("bev","BEV gốc")]:
            c=tk.Canvas(self._metric_panel,width=38,height=38,bg=NEN,highlightthickness=0,bd=0,cursor="hand2");c.pack(pady=2);c.bind("<Button-1>",lambda e,k=k:self._metric_select(k));GoiY(c,label);self._metric_buttons[k]=c
        self._cv_buttons = {}
        for mode, label in [('roi_dong','ROI động — theo biên cong'),('nhan_dien','Nhận diện làn'),('lan_cong','Nhận diện làn cong'),('canny','Canny — phát hiện cạnh'),('mask','Lọc vạch trắng'),('bien','Giám sát biên sa hình'),('lka','LKA V6 — đường cong 2D, PWM ảo'),('nguong','Điều chỉnh ngưỡng')]:
            c = tk.Canvas(self._metric_panel, width=38, height=38, bg=NEN, highlightthickness=0, bd=0, cursor='hand2')
            c.pack(pady=2)
            c.bind('<Button-1>', lambda e,m=mode:self._cv_select(m))
            GoiY(c,label); self._cv_buttons[mode] = c
        video_button = tk.Button(self._metric_panel, text='+', command=self._open_test_video,
                                 bg=NEN, fg=TRANG, relief='flat', width=4)
        video_button.pack(pady=2)
        GoiY(video_button, 'Thêm video test')
        self._cv_settings = tk.Frame(root,bg=NEN,highlightbackground='#424242',highlightthickness=1,padx=8,pady=5)
        for label,var,lo,hi in [('Ngưỡng trắng',self._cv_white,90,210),('Ngưỡng tối',self._cv_dark,35,130)]:
            tk.Label(self._cv_settings,text=label,bg=NEN,fg=TRANG,font=('Segoe UI',9)).pack(anchor='w')
            tk.Scale(self._cv_settings,from_=lo,to=hi,orient='horizontal',variable=var,bg=NEN,fg=TRANG,highlightthickness=0,length=140,command=self._cv_threshold).pack()
        tk.Button(self._cv_settings,text='Mặc định',command=self._cv_reset,relief='flat',bg='#424242',fg=TRANG).pack(fill='x')
        tk.Button(self._cv_settings,text='Mask thân xe',command=self._open_body,relief='flat',bg='#424242',fg=TRANG).pack(fill='x',pady=3)
        self._cv_status = tk.Label(root,bg='#242424',fg='#facc15',anchor='w',justify='left',font=('Segoe UI',9),padx=6,pady=4)
        self._teach_panel=tk.Frame(root,bg=NEN,highlightbackground='#424242',highlightthickness=1,padx=3,pady=3)
        for action,label,fn in [('record','Ghi ảnh gốc và telemetry',self._start_record),('stop','Dừng và lưu dữ liệu',self._stop_record),('folder','Mở thư mục phiên',self._open_record)]:
            c=tk.Canvas(self._teach_panel,width=38,height=38,bg=NEN,highlightthickness=0,bd=0,cursor='hand2');c.pack(pady=2)
            if action=='record':c.create_oval(10,10,28,28,fill='#ef4444',outline=TRANG)
            elif action=='stop':c.create_rectangle(10,10,28,28,fill=TRANG,outline='')
            else:c.create_polygon(7,12,16,12,19,16,31,16,31,29,7,29,outline=TRANG,fill='',width=2)
            c.bind('<Button-1>',lambda e,f=fn:f());GoiY(c,label)
        self._live_ldw = LiveLDW()
        self._cv_ready = True
        self._dong_bo_doc()
        root.after(33,self._cv_tick)
        self._simulation = None
        self._toolbar = Toolbar(self)

    def _open_body(self):
        if self._recorder is not None and not self._recorder.closed.is_set():return
        raw=getattr(self,"anh_goc",None)
        if raw is None or time.monotonic()-float(self.thoi_diem_anh or 0)>.5:return
        self._metric_close();self._metric_editor=BangMaskThan(self,raw,self._body_path)

    def _metric_select(self,k):
        if k == 'bev':
            self._bev_filtered = False
            self._cv_tune = False
            self._cv_key = None
        if k=="reset_odo":
            if not self._vo_enabled:self._metric_select("odo");return
            self._vo.reset();self._map_observed.reset();self._moc_vach.reset();self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._cv_key=None;self.ve_anh();return
        self._vo.reset();self._map_observed.reset();self._vo_enabled=(k=="odo")
        if k=="cal":
            raw=getattr(self,"anh_goc",None)
            if raw is None or time.monotonic()-self._cv_stamp>.5:
                self._cv_status.configure(text="Chưa có ảnh camera mới để hiệu chỉnh.");self._cv_status.place(in_=self.man_hinh,relx=.5,rely=1,y=-4,anchor="s");return
            self._metric_close();self._metric_editor=BangHieuChinh(self,raw,self._metric_path);return
        self._metric_close();self._metric_enabled=(k in ("cm","odo"));self._metric_memory.reset();self._cv_key=None;self._dong_bo_doc();self.ve_anh()

    def _metric_close(self):
        if self._metric_editor is not None:self._metric_editor.destroy();self._metric_editor=None

    def _draw_metric(self):
        for k,c in self._metric_buttons.items():
            c.delete("all");c.configure(bg=XANH if (k=="odo" and self._vo_enabled) or (k=="cm" and self._metric_enabled and not self._vo_enabled) or (k=="bev" and not self._metric_enabled and not self._bev_filtered) else NEN)
            if k=="bev":c.create_polygon(13,8,25,8,32,30,6,30,outline=TRANG,fill="",width=2)
            elif k=="cm":
                c.create_rectangle(8,10,30,28,outline=TRANG,width=2)
                for x in (12,17,22,27):c.create_line(x,10,x,16 if x%2==0 else 19,fill=TRANG,width=1)
            elif k=="odo":
                c.create_line(7,27,15,19,23,23,31,10,fill=TRANG,width=2);c.create_line(25,10,31,10,31,16,fill=TRANG,width=2)
                for x,y in ((7,27),(15,19),(23,23)):c.create_oval(x-2,y-2,x+2,y+2,outline=TRANG,fill=NEN)
            elif k=="reset_odo":
                c.create_arc(8,8,30,30,start=45,extent=285,style="arc",outline=TRANG,width=2);c.create_line(9,8,9,16,17,16,fill=TRANG,width=2)
            else:
                c.create_rectangle(8,9,30,29,outline=TRANG,dash=(3,2),width=1)
                for x,y in ((8,9),(30,9),(30,29),(8,29)):c.create_rectangle(x-2,y-2,x+2,y+2,fill=TRANG)

    def _cv_reset(self):
        self._cv_white.set(140); self._cv_dark.set(75); self._cv_threshold()

    def _cv_threshold(self,*_):
        self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._cv_key=None
        if self._cv_ready and self._cv_active(): self.ve_anh()

    def _cv_select(self,mode):
        if mode=='nguong': self._cv_tune=not self._cv_tune
        else:
            if mode!=self._cv_mode:self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._vo.reset()
            self._cv_mode=mode; self._cv_tune=False
            if self.trang == 'bev':
                self._bev_filtered = True
                self._metric_enabled = False
        self._dong_bo_doc(); self.ve_anh()

    def _cv_draw(self):
        for k,c in self._cv_buttons.items():
            c.delete('all'); c.configure(bg=XANH if (k==self._cv_mode and (self.trang!='bev' or self._bev_filtered)) or (k=='nguong' and self._cv_tune) else NEN)
            opts=dict(fill=TRANG,width=2,capstyle='round',joinstyle='round')
            if k=='roi_dong': self._cv_icon_dong(c)
            elif k=='nhan_dien':
                c.create_line(8,29,15,9,**opts); c.create_line(30,29,23,9,**opts); c.create_line(19,12,19,27,dash=(3,3),**opts)
                for x,y in [(12,18),(10,24),(26,18),(28,24)]: c.create_oval(x-2,y-2,x+2,y+2,fill=TRANG,outline='')
            elif k=='canny': c.create_line(7,28,13,12,20,24,26,9,31,17,**opts)
            elif k=='mask': c.create_polygon(7,9,31,9,23,20,23,29,15,25,15,20,outline=TRANG,width=2,fill='')
            elif k=='lka':
                c.create_line(9,30,9,22,13,15,20,10,30,10,**opts);c.create_line(25,5,30,10,25,15,**opts)
            elif k=='lka5':
                c.create_oval(8,8,30,30,outline=TRANG,width=2);c.create_line(8,18,30,18,**opts);c.create_line(19,18,19,30,**opts)
            elif k=='bien': c.create_polygon(19,7,30,11,28,24,19,31,10,24,8,11,outline=TRANG,width=2,fill=''); c.create_line(19,13,19,21,**opts);c.create_oval(18,24,20,26,fill=TRANG,outline='')
            else:
                for y,x in [(11,14),(19,24),(27,17)]:
                    c.create_line(7,y,31,y,**opts);c.create_oval(x-3,y-3,x+3,y+3,outline=TRANG,width=2,fill=c.cget('bg'))

    @staticmethod
    def _cv_icon_dong(c):
        for pts in [(7,30,10,22,17,14,26,8),(19,30,22,24,27,19,32,17)]:
            c.create_line(*pts,fill=TRANG,width=2,smooth=True)
        c.create_line(7,30,19,30,fill=TRANG,width=1,dash=(2,2));c.create_line(26,8,32,17,fill=TRANG,width=1,dash=(2,2))

    def _draw_side(self):
        super()._draw_side()
        if 'dong' not in self._side:return
        c=self._side['dong'];c.delete('all');c.configure(bg=XANH if self._roi_dong else NEN);self._cv_icon_dong(c)
        if self._roi_dong:
            self._side['xem'].configure(bg=NEN)

    def _cv_active(self):
        return self.trang in ('loc','day_lai') or (self.trang=='roi' and self._roi_dong) or (self.trang=='bev' and (self._metric_enabled or self._bev_filtered))

    def chon_roi(self,ma):
        if not self._cv_ready:return super().chon_roi(ma)
        self._roi_dong=False
        if ma=='dong':
            super().chon_roi('xem') # non-editing base state; never edit/save calibration
            self._roi_dong=True
        else:super().chon_roi(ma)
        self._dong_bo_doc();self.ve_anh()

    def _dong_bo_doc(self):
        super()._dong_bo_doc()
        if not self._cv_ready: return
        self._cv_panel.place_forget();self._cv_settings.place_forget();self._cv_status.place_forget();self._metric_panel.place_forget();self._teach_panel.place_forget()
        if self.trang=='day_lai':
            self._arrow.delete('all');pts=(15,15,8,24,15,33) if self._mo else (8,15,15,24,8,33);self._arrow.create_line(*pts,fill=TRANG,width=2.5)
            if self._mo:self._teach_panel.place(in_=self.man_hinh,x=6,rely=.5,anchor='w');self._teach_panel.lift()
            self._arrow.place(in_=self.man_hinh,x=55 if self._mo else 2,rely=.5,anchor='w');tk.Misc.lift(self._arrow)
            self._cv_status.place(in_=self.man_hinh,relx=.5,rely=1,y=-4,anchor='s');self._cv_status.lift();return
        if self.trang=='bev':
            self._cv_draw();self._draw_metric();self._arrow.delete('all');pts=(15,15,8,24,15,33) if self._mo else (8,15,15,24,8,33);self._arrow.create_line(*pts,fill=TRANG,width=2.5)
            if self._mo and self._cv_tune:
                self._cv_settings.place(in_=self.man_hinh,x=12,rely=.5,anchor='w');self._cv_settings.lift()
            if self._metric_enabled or self._bev_filtered:self._cv_status.place(in_=self.man_hinh,relx=.5,rely=1,y=-4,anchor='s');self._cv_status.lift()
            if self._metric_editor is not None:self._metric_editor.frame.lift()
            return
        if self.trang=='roi' and self._roi_dong:
            self._cv_status.place(in_=self.man_hinh,relx=.5,rely=1,y=-4,anchor='s');self._cv_status.lift();return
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
        if self._metric_editor is not None:self._metric_editor.frame.lift()

    def chon_trang(self,ma):
        if self._cv_ready and ma!=getattr(self,'trang',None):
            if self.trang=='day_lai':self._stop_record()
            self._cv_tune=False;self._roi_dong=False;self._metric_close();self._metric_memory.reset();self._vo.reset();self._map_observed.reset();self._moc_vach.reset();self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._cv_key=None
        if ma == 'yolo':
            # Camera remains owned by Tool 1, including while browsing still images.
            result = super().chon_trang(ma)
            if self._yolo_panel is None:
                self._yolo_panel = YoloPanel(self._root, self.man_hinh,
                                             self._yolo_camera_frame)
            self._yolo_panel.set_video_action(self._open_test_video)
            self._yolo_panel.show()
            self._sync_test_video()
            return result
        if self._yolo_panel is not None:
            self._yolo_panel.hide()
        previous = self.trang
        result=super().chon_trang(ma)
        if self.trang == 'bev':
            if previous != 'bev':
                self._mo = True
                self._dong_bo_doc()
            self._sync_test_video(mode='loc')
        else:
            self._sync_test_video(mode=None)
        if self._cv_ready and self._cv_active(): self.ve_anh()
        return result

    def _cv_tick(self):
        if not self._cv_ready:return
        # Keep a strong reference: each delivered Pillow image is a new object in Tool 01.
        raw=getattr(self,'anh_goc',None)
        self._live_ldw.submit(raw,float(self.thoi_diem_anh or 0.),self.cyd_ip,
                              self.cac_vung,self._metric_cfg,self._body_cfg,self._cv_white.get())
        if raw is not self._cv_source:
            self._cv_source=raw;self._cv_stamp=float(self.thoi_diem_anh or 0.);self._cv_key=None
            if self._cv_active():self.ve_anh()
        elif self._cv_active() and (raw is None or time.monotonic()-self._cv_stamp>(.15 if self._lka_result is not None else .5)):
            self._cv_clear('Chờ ảnh mới — không xác định được làn / biên')
        self._root.after(33,self._cv_tick)

    def _cv_clear(self,reason):
        self._cv_display=None; self._cv_result=None; self._cv_key=None; self._lka_result=None
        self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset()
        self._metric_memory.reset()
        if self._vo_enabled or self.trang=="day_lai":self._map_observed.reset();self._vo.invalidate("Mất ảnh mới; đặt lại mốc đo")
        self.anh_da_xu_ly=None
        # Use the existing image/text canvas items. Do not delete unrelated overlays.
        if hasattr(self,'vat_anh'): self.man_hinh.itemconfigure(self.vat_anh,image='')
        if hasattr(self,'vat_chu'): self.man_hinh.itemconfigure(self.vat_chu,text=reason)
        self._cv_status.configure(text=reason,fg='#facc15')

    def ve_anh(self,*args,**kwargs):
        if not self._cv_ready or not self._cv_active() or self._cv_rendering:
            return super().ve_anh(*args,**kwargs)
        if self.trang == 'bev' and self._bev_filtered and self._cv_mode in xem_lan_live_v3.MODES:
            return xem_lan_live_v3.render(self, super().ve_anh, *args, **kwargs)
        raw=getattr(self,'anh_goc',None)
        if raw is not self._cv_source:
            self._cv_source=raw;self._cv_stamp=float(self.thoi_diem_anh or 0.);self._cv_key=None
        if raw is None or time.monotonic()-self._cv_stamp>.5:
            self._cv_clear('Chờ ảnh mới — không xác định được làn / biên');return
        try:
            # ROI is live config of the main GUI, not a separate file or default.
            roi=self.cac_vung
            teach=self.trang=='day_lai'
            metric=(self.trang=='bev' and self._metric_enabled) or (teach and self._metric_cfg is not None)
            if metric and self._metric_cfg is None:
                self._cv_clear('Chưa hiệu chỉnh Metric BEV — mở công cụ 4 mốc.');return
            vo=metric and (self._vo_enabled or teach)
            mode='teach' if teach else 'odo' if vo else 'metric' if metric else 'roi_dong' if self.trang=='roi' else self._cv_mode
            dynamic=mode in ('roi_dong','metric','teach')
            lka_mode=mode in ('lka','lka5')
            use_v6=mode!='lka5'
            track_pose=vo
            if lka_mode and self._metric_cfg is None:
                self._cv_clear('Chưa hiệu chỉnh Metric BEV.');return
            key=(id(raw),repr(roi),self._cv_white.get(),self._cv_dark.get(),dynamic,metric,repr(self._metric_cfg) if metric or lka_mode else None,vo,mode,repr(self._body_cfg))
            config_key=(repr(roi),repr(self._metric_cfg),repr(self._body_cfg),self._cv_white.get(),mode)
            if config_key!=self._v6_config_key:
                self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._vo.reset();self._boundary_tracker.reset();self._v6_config_key=config_key
            if self._cv_key!=key:
                start=time.perf_counter();frame=cv2.cvtColor(np.asarray(raw.convert('RGB')),cv2.COLOR_RGB2BGR)
                body=mask_than((frame.shape[1],frame.shape[0]),self._body_cfg)
                work=cv2.bitwise_and(frame,frame,mask=body)
                region=cv2.bitwise_and(_vung_tong(*frame.shape[:2],roi),body)
                lanes=phan_tich(work,roi,self._cv_white.get())
                lanes=(lanes[0],cv2.bitwise_and(lanes[1],body),cv2.bitwise_and(lanes[2],body),lanes[3])
                road=giam_sat(work,region,self._cv_dark.get())
                if track_pose:
                    self._vo_result=self._vo.update(work,lanes[2],region,self._metric_cfg,self._cv_stamp)
                    self._vo_view=self._vo.draw(frame) if self._vo.stamp==self._cv_stamp else frame.copy()
                if (lka_mode or teach) and self._metric_cfg is not None:
                    detect=phan_tich_lka6 if use_v6 else phan_tich_lka
                    self._lka_result=detect(frame,roi,self._metric_cfg,self._body_cfg,time.monotonic()-self._cv_stamp,self._cv_white.get(),**({'tracker':self._boundary_tracker,'stamp':self._cv_stamp} if use_v6 else {}))
                    a=self._lka_result[1];a['virtual_pwm_v4']=a['virtual_pwm']
                    age=time.monotonic()-self._cv_stamp
                    step=self._local_motion.for_lane(a,self._lka_control,work,lanes[2],region,self._metric_cfg,self._cv_stamp) if use_v6 else None
                    a['local_step']=step
                    age=time.monotonic()-self._cv_stamp
                    a['virtual_pwm']=self._lka_control.update(a,self._cv_stamp,age,step=step) if use_v6 else self._lka5_control.update(a,self._cv_stamp,age)
                    if a['virtual_pwm']['reason']=='VIRTUAL_MEMORY':
                        from .hinh_anh.bev_theo_cm import pixel
                        q=a['virtual_pwm']['control_path_cm']
                        cv2.polylines(self._lka_result[0],[np.array([pixel(p) for p in q],np.int32)],False,(255,0,255),2)
                else:self._lka_result=None;self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset()
                dong=tim_roi_dong(work,roi,lanes[1],lanes[2],self._cv_white.get()) if dynamic else None
                self._metric_result=phan_tich_metric(work,lanes[2],dong[1],self._metric_cfg) if metric and (not vo or teach) else None
                self._metric_cached_memory=self._metric_memory.update(self._metric_result[1],time.monotonic()) if metric and (not vo or teach) else None
                if teach:
                    v=self._vo_result if vo else {'state':'WAIT','reason':'Chua hieu chinh Metric BEV'}
                    m=self._metric_result[1] if metric else {}
                    v4=self._lka_result[1] if self._lka_result else {}
                    if v4:
                        v4['tracked_marks']=self._moc_vach.update(v4['marks'],v,self._cv_stamp)
                    self._registered=self._map_observed.update(m,v,self._cv_stamp,v4.get('near_visible_cm'))
                    if self._recorder is not None and not self._recorder.stop_event.is_set():
                        self._recorder.add(frame,self._cv_stamp,{'lane':dong[1],'metric':m,'odometry':v,'road':road[2],'registered':self._registered,'white_threshold':self._cv_white.get(),'dark_threshold':self._cv_dark.get(),'processing_ms':(time.perf_counter()-start)*1000,'lka_v6':self._lka_result[1] if self._lka_result else None})
                self._cv_result=(lanes,road,dong);self._cv_ms=(time.perf_counter()-start)*1000;self._cv_key=key
                now=time.monotonic();self._cv_times=[t for t in self._cv_times if now-t<1]+[now]
            lanes,road,dong=self._cv_result; overlay,canny,mask,info=lanes
            if lka_mode:arr=self._lka_result[0]
            elif teach:arr,info=dong
            elif vo: arr=self._vo_view
            elif metric: arr=self._metric_result[0];info=dong[1]
            elif dynamic: arr,info=dong
            elif mode in ('gray', 'blur'):
                arr=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2GRAY)
                if mode=='blur':arr=cv2.GaussianBlur(arr,(5,5),0)
            elif mode=='lan_cong':arr,_=detect_curved_lane(frame)
            else:arr={'nhan_dien':overlay,'canny':canny,'mask':mask,'bien':road[0]}[mode]
            self._cv_display=Image.fromarray(cv2.cvtColor(arr,cv2.COLOR_BGR2RGB) if arr.ndim==3 else arr).convert('RGB')
            state=road[2]['trang_thai'];msg={'RISK':'Cảnh báo: vùng nền sáng rộng','UNKNOWN':'Chưa đủ bằng chứng mặt đường','DARK_CANDIDATE':'Có ứng viên mặt đường tối — chưa xác nhận an toàn'}[state]
            lane=(f'{info["so_cap"]} cặp | Lệch ảnh: {info["lech_pixel"]} px' if info['hop_le_thu_nghiem'] else f'{info["so_cap"]} cặp | Không đủ bằng chứng làn')
            name={'gray':'Ảnh xám','blur':'Gaussian Blur','roi_dong':'ROI động','nhan_dien':'Nhận diện làn','lan_cong':'Nhận diện làn cong','canny':'Canny','mask':'Lọc vạch','bien':'Biên sa hình','metric':'BEV centimet','odo':'Đo chuyển động','teach':'Ghi dữ liệu','lka':'LKA V6 — PWM ảo','lka5':'LKA V5 — đối chiếu'}[mode]
            if dynamic:
                lane+=f' | Phủ dọc: {info["span_px"]} px'
                if info['hop_le_thu_nghiem'] and info['noi_suy_px']:lane+=' | Nét đứt: nội suy'
                st=info.get('trang_thai_lan','LOST')
                if st!='FULL':lane={'LEFT_ONLY':'Còn biên trái (ứng viên)','RIGHT_ONLY':'Còn biên phải (ứng viên)','UNPAIRED':'Hai biên chưa ghép được','LOST':'Mất làn'}[st]
                huong={'LEFT':'Cua trái','RIGHT':'Cua phải','STRAIGHT':'Chưa thấy cua rõ','UNKNOWN':'Chưa đủ bằng chứng'}[info.get('huong_xa','UNKNOWN')]
                if info.get('muc_bang_chung')=='ONE':huong+=' (1 biên)'
                lane+=f'\nHướng xa: {huong}'

            if self._lka_result is not None and time.monotonic()-self._cv_stamp>.15:
                self._lka_result[1]['virtual_pwm']=(self._lka_control if use_v6 else self._lka5_control).update(self._lka_result[1],self._cv_stamp,time.monotonic()-self._cv_stamp)
            if lka_mode:
                v4=self._lka_result[1];c=v4['curve'];pwm=v4['virtual_pwm'];e=v4['envelope']
                direction={'LEFT':'Cua trái','RIGHT':'Cua phải','STRAIGHT':'Chưa thấy cua rõ','UNKNOWN':'Chưa xác định'}[c['huong']]
                lane=f'{v4["state"]} | {direction} | {len(v4["marks"])} vạch ứng viên | {v4.get("source","V5")}'
                if c['khoang_cm'] is not None:lane+=f' | Dấu hiệu cua ~{c["khoang_cm"]:.0f} cm'
                if v4['width_cm'] is not None:lane+=f' | Rộng ~{v4["width_cm"]:.1f} cm'
                lane+=f'\nBao thân xe: {e["state"]} | PWM ảo L/R: {pwm["left"]}/{pwm["right"]} | {pwm["reason"]}'
                if pwm.get('lookahead_cm') is not None:lane+=f'\nNhìn trước: {pwm["lookahead_cm"]:.1f} cm | Tốc độ mô hình: {pwm["estimated_speed_cm_s"]:.1f} cm/s'
                if pwm.get('memory_age_s') is not None:lane+=f' | Quỹ đạo nhớ: {pwm["memory_age_s"]:.2f}s'
                if not v4['mask_confirmed']:lane+=' | Chưa xác nhận mask thân xe'
            elif teach:
                rec=self._recorder;v=self._vo_result if vo else {'state':'WAIT'}
                status='Chưa ghi' if rec is None else ('Lỗi ghi: '+rec.error if rec.error else f'{"Đã lưu" if rec.closed.is_set() else "Đang kết thúc" if rec.stop_event.is_set() else "REC"}: {rec.count} ảnh | Bỏ hàng đợi: {rec.dropped}')
                lane+=f'\n{status} | VO: {v["state"]} | Lịch sử vùng mù: {self._registered["blind_points"]} điểm'
                if v.get('reason') and v['state'] not in ('OK','READY'):lane+=' | '+v['reason']
                if self._lka_result:
                    a=self._lka_result[1];pwm=a['virtual_pwm']
                    lane+=f'\nLKA mới: {a["state"]} | PWM ảo {pwm["left"]}/{pwm["right"]} | {pwm["reason"]}'
            elif vo:
                v=self._vo_result;st=v["state"]
                if st=="OK":
                    lane=(f'Tiến theo trục gốc: {v["z_cm"]:.1f} cm | Ngang: {v["x_cm"]:+.1f} cm | Góc: {v["yaw_deg"]:+.1f}°\n'
                          f'Quãng đường cộng dồn: {v["distance_cm"]:.1f} cm | Điểm: {v["inliers"]}/{v["matches"]} | Dư lượng khớp: {v["residual_cm"]:.2f} cm')
                    if v["extrap"]:lane+=" | Có ngoại suy"
                    if v.get("stationary"):lane+=" | Dưới ngưỡng nhiễu"
                    if v.get("recovered"):lane+=" | Đã khớp lại mốc"
                    lane+=f'\nV3 | Mốc: {v.get("keyframes",0)} | Điểm kế: {v.get("points_next",0)} (+{v.get("points_new",0)}) | Mốc lưu: {v.get("history",0)}'
                    lane+=f' | Tuổi bước đo: {max(0,time.monotonic()-self._vo.stamp)*1000:.0f} ms'
                elif st=="READY":lane="Đã khóa mốc đo 0 cm; di chuyển xe chậm"
                elif st=="RECOVERING":lane=f'Đang khớp lại mốc cũ ({v.get("gap_s",0)*1000:.0f} ms) | {v.get("reason", "")}'
                elif st=="LOST":lane=f'Mất dấu — đặt lại mốc | {v.get("reason", "")}'
                else:lane="Chờ đủ điểm mặt đường để đặt mốc"
                lane+="\nƯớc lượng camera — chưa xác minh sai số thực tế"
            elif metric:
                m=self._metric_result[1];direction={'LEFT':'Trái','RIGHT':'Phải','STRAIGHT':'Chưa thấy cua rõ','UNKNOWN':'Chưa xác định'}[m['huong']]
                lane=f'{len(m["vach"])} vạch ứng viên | Hướng: {direction}'
                if m['vung_nhin_cm'] is not None:
                    lo,hi=m['vung_nhin_cm'];lane+=f' | Vùng nhìn: {lo:.0f}–{hi:.0f} cm'
                if m['vach']:lane+='\n'+ ' | '.join(f'{v["id"]}{"*" if v["ngoai_suy"] else ""}{"?" if v["bien"]=="?" else ""}: {v["z_cm"]:.0f} cm' for v in m['vach'][:4])
                if any(v['ngoai_suy'] for v in m['vach']):lane+=' | * ngoại suy'
                if any(v['bien']=="?" for v in m['vach']):lane+=' | ? chưa gắn biên'
                if m['khoang_tam_vach']:
                    n=sum(v['gan_17_cm'] for v in m['khoang_tam_vach']);lane+=f' | Mốc ~17 cm: {n}/{len(m["khoang_tam_vach"])}'
                if m['khoang_cm'] is not None:lane+=f' | Dấu hiệu cua tại ~{m["khoang_cm"]} cm'+(' (ngoại suy)' if m['ngoai_suy_cua'] else '')
                if m['trang_thai_lan'] in ('LEFT_ONLY','RIGHT_ONLY'):lane+=' (1 biên; chưa có tâm)'
                if m['trang_thai_lan']!='FULL' and self._metric_cached_memory:lane+='\nCó quỹ đạo cũ, chưa định vị lại — không dùng lái'
            self._cv_status.configure(text=f'{name} | {lane} | OpenCV: {self._cv_ms:.1f} ms\n{msg} | Chỉ quan sát',fg={'RISK':'#ff986d','UNKNOWN':'#facc15','DARK_CANDIDATE':'#e5e7eb'}[state])
            # Reuse exact camera display geometry, zoom and image items. Raw is restored immediately.
            self._cv_rendering=True;old_tab=self.trang;self.trang='camera';self.anh_goc=self._cv_display
            try: return super().ve_anh(*args,**kwargs)
            finally:self.anh_goc=raw;self.trang=old_tab;self._cv_rendering=False
        except Exception as e:
            if self.trang=='day_lai' and self._recorder is not None and raw is not None:
                self._recorder.add(cv2.cvtColor(np.asarray(raw.convert('RGB')),cv2.COLOR_RGB2BGR),self._cv_stamp,{'processing_error':str(e),'white_threshold':self._cv_white.get(),'dark_threshold':self._cv_dark.get()})
            self._cv_clear(f'Lỗi OpenCV: {e}')

    def _start_record(self):
        if self._recorder is not None and not self._recorder.closed.is_set():return
        if self.anh_goc is None or not self.thoi_diem_anh or time.monotonic()-self.thoi_diem_anh>.5:
            messagebox.showwarning('Ghi dữ liệu','Chưa có ảnh camera mới.',parent=self._root);return
        import uuid
        folder=Path(__file__).resolve().parents[1]/'du_lieu_kiem_thu'/('ep_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
        try:
            self._recorder=GhiDuLieu(folder,{'roi':self.cac_vung,'metric':self._metric_cfg,'vehicle_cm':{'length':26,'width':17.5,'track':13.5,'wheelbase':11.5,'camera_height':None,'camera_behind_front':20,'blind':None,'lane_width':27,'dash_length':10,'dash_gap':7},'body_mask':self._body_cfg,'lka_calibration':THONG_SO,'note':'Manual observation; CYD command telemetry only, not measured PWM. Camera height/blind unknown after relocation; camera behind front 20 cm user reported.'},cyd_ip=self.cyd_ip)
        except Exception as exc:messagebox.showerror('Ghi dữ liệu',str(exc),parent=self._root);return
        self._vo.reset();self._map_observed.reset();self._moc_vach.reset();self._lka_control.reset();self._lka5_control.reset();self._local_motion.reset();self._cv_key=None;self.ve_anh()

    def _stop_record(self):
        if self._recorder is not None:self._recorder.stop()

    def _open_record(self):
        from tkinter import messagebox
        import os
        folder=self._recorder.folder if self._recorder else Path(__file__).resolve().parents[1]/'du_lieu_kiem_thu'
        folder.mkdir(parents=True,exist_ok=True)
        if hasattr(os,'startfile'):os.startfile(str(folder))
        else:messagebox.showinfo('Thư mục',str(folder),parent=self._root)

    def _open_test_video(self):
        if self._video_test is None:
            self._video_test = VideoTest(self)
        self._video_test.open()
        self._sync_test_video(mode='loc' if self.trang == 'bev' else 'yolo')

    def _sync_test_video(self, mode='yolo'):
        if self._video_test is not None:
            self._video_test.select_mode(mode)
            if mode == 'yolo' and self._video_test.capture is not None:
                if self._yolo_panel is not None:
                    self._yolo_panel.hide()
                self._video_test.lift()



    def _yolo_camera_frame(self):
        stamp = float(self.thoi_diem_anh or 0)
        return self.anh_goc if time.monotonic() - stamp <= 1.5 else None

    def dong(self):
        if hasattr(self,"_live_ldw"):self._live_ldw.close()
        if getattr(self, '_video_window', None) is not None:
            self._video_window.close()
        if self._video_test is not None:self._video_test.close()
        if getattr(self,"_simulation",None) is not None:self._simulation.close()
        if self._yolo_panel is not None:self._yolo_panel.close()
        self._stop_record()
        if self._recorder is not None:self._recorder.thread.join(timeout=5.)
        super().dong()

    def cap_nhat_pixel(self,*args,**kwargs):
        if self._cv_ready and self._cv_active():
            old_tab=self.trang;self.trang='camera'
            try:return super().cap_nhat_pixel(*args,**kwargs)
            finally:self.trang=old_tab
        return super().cap_nhat_pixel(*args,**kwargs)

    def chon_che_do(self,*args,**kwargs):
        if self._cv_ready and self._cv_active():
            old_tab=self.trang;self.trang='camera'
            try:return super().chon_che_do(*args,**kwargs)
            finally:self.trang=old_tab;self.ve_anh();self._cv_update_tools()
        return super().chon_che_do(*args,**kwargs)

    def _cv_update_tools(self):
        # Preserve base toolbar's active tab after reusing display callbacks.
        fn=getattr(self,'to_mau_nut',None)
        if callable(fn):fn()

    def luu_anh(self,*args,**kwargs):
        if not self._cv_ready or not self._cv_active():return super().luu_anh(*args,**kwargs)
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
