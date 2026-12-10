import threading
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from queue import Queue, Empty

from PIL import Image, ImageTk
from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh
from adas_core.device_manager import manager

from hieu_chinh_va_day_lai.hieu_chinh.vung_quan_sat import (
    doc_cau_hinh, luu_cau_hinh, cat_vung, hop_le,
)

from hieu_chinh_va_day_lai.hieu_chinh.hieu_chinh_phoi_canh import tao_anh_bev

NEN = '#212121'
KHUNG = '#111111'
CHU = '#ECECEC'
PHU = '#B4B4B4'
LUC = '#22C55E'
DO = '#EF4444'
FONT = 'Segoe UI'
XANH = '#2563EB'
NUT = '#303030'


def tinh_khung_anh(rong_khung, cao_khung, rong_goc, cao_goc, che_do='vua', phong=1.0):
    """Tính hình chữ nhật hiển thị, có thể vượt khung khi phóng to."""
    if che_do == 'day':
        rong, cao = rong_khung, cao_khung
    else:
        ty_le = 1.0 if che_do == 'goc' else min(rong_khung / rong_goc, cao_khung / cao_goc)
        rong, cao = rong_goc * ty_le, cao_goc * ty_le
    rong = max(1, round(rong * phong))
    cao = max(1, round(cao * phong))
    return (rong_khung-rong)//2, (cao_khung-cao)//2, rong, cao


def toa_do_anh(x, y, khung, kich_thuoc):
    """Chuyển tọa độ con trỏ trên cửa sổ thành tọa độ pixel ảnh gốc."""
    trai, tren, rong, cao = khung
    rong_goc, cao_goc = kich_thuoc
    if rong <= 0 or cao <= 0 or not (trai <= x < trai + rong and tren <= y < tren + cao):
        return None
    return ((x - trai) * rong_goc // rong, (y - tren) * cao_goc // cao)


class GoiY:
    """Tên công cụ chỉ xuất hiện khi rê chuột."""
    def __init__(self, nut, chu):
        self.nut, self.chu = nut, chu
        self.lich = self.cua_so = None
        nut.bind('<Enter>', self.cho, add='+')
        for su_kien in ('<Leave>', '<ButtonPress>', '<Destroy>'):
            nut.bind(su_kien, self.an, add='+')

    def cho(self, _=None):
        self.an()
        self.lich = self.nut.after(300, self.hien)

    def hien(self):
        self.lich = None
        self.cua_so = cua_so = tk.Toplevel(self.nut)
        cua_so.overrideredirect(True)
        cua_so.attributes('-topmost', True)
        tk.Label(cua_so, text=self.chu, bg='#303030', fg=CHU,
                 font=(FONT, 9), padx=8, pady=5).pack()
        cua_so.update_idletasks()
        x = self.nut.winfo_rootx() + (self.nut.winfo_width()-cua_so.winfo_width())//2
        y = self.nut.winfo_rooty() + self.nut.winfo_height()+5
        x = max(0, min(x, self.nut.winfo_screenwidth()-cua_so.winfo_width()))
        cua_so.geometry(f'+{x}+{y}')

    def an(self, _=None):
        if self.lich is not None:
            self.nut.after_cancel(self.lich)
            self.lich = None
        if self.cua_so is not None:
            self.cua_so.destroy()
            self.cua_so = None


def ve_bieu_tuong_du_phong(c, ma):
    """Biểu tượng nét trắng, không cần tải ảnh hoặc font icon."""
    def duong(*xy):
        c.create_line(*xy, fill=CHU, width=1.8, capstyle='round', joinstyle='round')
    def hop(x0,y0,x1,y1):
        c.create_rectangle(x0,y0,x1,y1, outline=CHU,width=1.8)
    def tron(x0,y0,x1,y1):
        c.create_oval(x0,y0,x1,y1, outline=CHU,width=1.8)
    if ma == 'camera':
        hop(10,15,38,34); duong(16,15,19,10,29,10,32,15); tron(18,18,30,30)
    elif ma == 'roi':
        for x,y,dx,dy in [(11,11,1,1),(37,11,-1,1),(11,37,1,-1),(37,37,-1,-1)]:
            duong(x+8*dx,y,x,y,x,y+8*dy)
        duong(15,33,21,19,27,19,33,33,15,33)
    elif ma == 'bev':
        hop(12,10,36,38); duong(20,10,20,38); duong(28,10,28,38)
        duong(12,19,36,19); duong(12,29,36,29)
    elif ma == 'loc':
        duong(10,37,19,11,29,11,38,37); duong(24,12,24,17); duong(24,22,24,27); duong(24,32,24,37)
    elif ma == 'day_lai':
        tron(10,10,38,38); tron(20,20,28,28); duong(12,20,20,24); duong(28,24,36,20); duong(24,28,24,37)
    elif ma == 'yolo':
        for x,y,dx,dy in [(10,10,1,1),(38,10,-1,1),(10,38,1,-1),(38,38,-1,-1)]:
            duong(x+7*dx,y,x,y,x,y+7*dy)
        hop(18,18,30,30)
    elif ma == 'mo_phong':
        hop(10,12,38,32)
        duong(24,32,24,38); duong(17,38,31,38)
        duong(21,17,29,22,21,27,21,17)
    elif ma == 'vua':
        hop(10,12,38,36); hop(16,17,32,31)
    elif ma == 'day':
        hop(10,12,38,36); duong(14,16,21,16); duong(14,16,14,23); duong(34,32,27,32); duong(34,32,34,25)
    elif ma == 'goc':
        c.create_text(24,24,text='1:1',fill=CHU,font=(FONT,10,'bold'))
    elif ma in ('cong','tru'):
        tron(10,10,29,29); duong(26,26,37,37); duong(15,19,24,19)
        if ma=='cong': duong(19,15,19,24)
    elif ma == 'luu':
        hop(11,10,37,38); hop(17,10,31,21); hop(17,27,31,38)



THU_MUC_BIEU_TUONG = Path(__file__).resolve().parent / 'bieu_tuong'


def ve_bieu_tuong(c, ma):
    """Nạp PNG Tabler đã tải, giữ ảnh trong bộ nhớ Tkinter."""
    duong_dan = THU_MUC_BIEU_TUONG / (ma + '.png')
    try:
        with Image.open(duong_dan) as nguon:
            anh = nguon.convert('RGBA')
        anh.thumbnail((30, 30), Image.Resampling.LANCZOS)
        c.anh_bieu_tuong = ImageTk.PhotoImage(anh, master=c)
        c.create_image(24, 24, image=c.anh_bieu_tuong)
    except (OSError, ValueError):
        ve_bieu_tuong_du_phong(c, ma)


class GiaoDien:
    def __init__(self, cua_so):
        self.cua_so = cua_so
        cua_so.title('ADAS - Công cụ 01')
        cua_so.geometry('640x570')
        cua_so.minsize(490, 320)
        cua_so.configure(bg=NEN)
        self.dung = threading.Event()
        self.hang_anh = Queue(maxsize=1)
        self.hang_trang_thai = Queue()
        self.anh_goc = None
        self.anh_hien_thi = None
        self.anh_da_xu_ly = None
        self.khung_anh = None
        self.thoi_diem_anh = None
        self.con_tro = None
        self.ip = '--'
        self.cyd_ip = None
        self._devices = manager()
        self._device_revs = None
        self.loi = False
        self.ket_thuc = False
        self.che_do = 'vua'
        self.phong = 1.0
        self.nut_che_do = {}
        self.nut_trang = {}
        self.trang = 'camera'
        self.cac_vung, self.canh_bao_roi = doc_cau_hinh()
        self.che_do_roi = 'tong'
        self.diem_dang_keo = None
        self.nut_roi = {}
        self.ten_trang = {'camera':'Camera','roi':'Vùng quan sát (ROI)','bev':'Phối cảnh (BEV)','loc':'Đường đã lọc','yolo':'Nhận diện YOLO'}
        self.tao_thanh_cong_cu()
        self.tao_thanh_roi()

        # Chỉ một khung hình và thanh thông tin phía dưới.
        self.man_hinh = tk.Canvas(cua_so, bg=KHUNG, highlightthickness=0)
        self.vat_anh = self.man_hinh.create_image(0, 0, anchor='nw')
        self.vat_chu = self.man_hinh.create_text(0, 0, text='Đang tìm camera...',
                                                fill=PHU, font=(FONT, 11))
        self.man_hinh.bind('<Configure>', self.doi_kich_thuoc)
        self.man_hinh.bind('<Motion>', self.di_chuyen_con_tro)
        self.man_hinh.bind('<ButtonPress-1>', self.bat_dau_keo)
        self.man_hinh.bind('<B1-Motion>', self.keo_diem)
        self.man_hinh.bind('<ButtonRelease-1>', self.thoi_keo)
        self.man_hinh.bind('<Leave>', self.roi_con_tro)

        thanh = tk.Frame(cua_so, bg=NEN)
        thanh.pack(side='bottom', fill='x', padx=8, pady=(5, 6))
        self.thong_so = tk.Label(thanh, text='FPS: --  |  Độ phân giải: --',
                                 bg=NEN, fg=CHU, font=(FONT, 9), anchor='w')
        self.thong_so.pack(fill='x')
        self.pixel = tk.Label(thanh, text='Tọa độ: --  |  RGB: --',
                             bg=NEN, fg=PHU, font=(FONT, 9), anchor='w')
        self.pixel.pack(fill='x')
        self.trang_thai = tk.Label(thanh, text='Đang tìm camera...', bg=NEN, fg=PHU,
                                    font=(FONT, 9), anchor='w', justify='left', wraplength=470)
        self.trang_thai.pack(fill='x')
        self.man_hinh.pack(fill='both', expand=True, padx=6, pady=(4, 0))
        self.man_hinh.bind('<MouseWheel>', self.cuon_chuot)

        cua_so.protocol('WM_DELETE_WINDOW', self.dong)
        cua_so.bind('<Escape>', lambda _: self.dong())
        cua_so.after(33, self.cap_nhat)
        cua_so.after(100, self.bat_dau)

    def tao_thanh_cong_cu(self):
        tk.Label(self.cua_so, text='ADAS', font=(FONT, 16, 'bold'),
                 bg='#303030', fg=CHU, pady=7).pack(side='top', fill='x')
        tk.Frame(self.cua_so,bg=KHUNG,height=2).pack(side='top',fill='x')
        thanh = tk.Frame(self.cua_so, bg='#303030')
        thanh.pack(side='top', fill='x')
        def tao_nut(ma, ten, lenh, ben='left'):
            nut = tk.Canvas(thanh, width=48, height=48, bg='#303030',
                            highlightthickness=0, bd=0, cursor='hand2', takefocus=1)
            nut.pack(side=ben, padx=2, pady=3)
            ve_bieu_tuong(nut, ma)
            nut.bind('<ButtonRelease-1>', lambda _: lenh())
            nut.bind('<Return>', lambda _: lenh())
            nut.bind('<space>', lambda _: lenh())
            nut.bind('<Enter>', lambda _: nut.configure(bg='#454545') if nut.cget('bg') != XANH else None)
            nut.bind('<Leave>', lambda _: self.to_mau_nut())
            GoiY(nut, ten)
            return nut
        for ma, ten in self.ten_trang.items():
            self.nut_trang[ma] = tao_nut(ma, ten, lambda m=ma: self.chon_trang(m))
        # Các thao tác ảnh nhỏ gọn ở phía phải, không có nút chữ.
        self.nut_luu = tao_nut('luu', 'Lưu ảnh / Lưu cấu hình ROI', self.luu_anh, 'right')
        for ma, ten in [('goc','Kích thước gốc 1:1'),('day','Lấp đầy khung'),('vua','Vừa khung')]:
            self.nut_che_do[ma] = tao_nut(ma, ten, lambda m=ma: self.chon_che_do(m), 'right')
        self.to_mau_nut()

    def tao_thanh_roi(self):
        self.thanh_roi = tk.Frame(self.cua_so, bg=NUT)
        for ma, icon, ten in [('tong','camera','Chỉnh ROI tổng'),
                               ('lan','roi','Chỉnh ROI làn'),
                               ('xem','loc','Xem ảnh đã cắt')]:
            nut = tk.Canvas(self.thanh_roi, width=48, height=48, bg=NUT,
                            highlightthickness=0, cursor='hand2', takefocus=1)
            nut.pack(side='left', padx=2, pady=3)
            ve_bieu_tuong(nut, icon)
            for su_kien in ('<ButtonRelease-1>', '<Return>', '<space>'):
                nut.bind(su_kien, lambda _, m=ma: self.chon_roi(m))
            nut.bind('<Enter>', lambda _, n=nut: n.configure(bg='#454545') if n.cget('bg') != XANH else None)
            nut.bind('<Leave>', lambda _: self.to_mau_nut())
            GoiY(nut, ten)
            self.nut_roi[ma] = nut

    def chon_roi(self, ma):
        self.che_do_roi = ma
        self.diem_dang_keo = None
        for k, nut in self.nut_roi.items():
            nut.configure(bg=XANH if k == ma else NUT)
        self.ve_anh()

    def ve_duong_roi(self):
        self.man_hinh.delete('roi')
        if self.trang != 'roi' or self.che_do_roi == 'xem' or not self.khung_anh:
            return
        x,y,w,h = self.khung_anh
        danh_sach = ['tong'] if self.che_do_roi == 'tong' else ['tong','lan']
        for ma in danh_sach:
            diem = [(x+px*w, y+py*h) for px,py in self.cac_vung[ma]]
            mau = LUC if ma == 'tong' else '#60A5FA'
            toa_do = [v for p in diem for v in p]
            self.man_hinh.create_polygon(*toa_do, outline=mau, fill='', width=2,
                                         dash=(6,4), tags='roi')
            if ma == self.che_do_roi:
                for px,py in diem:
                    self.man_hinh.create_oval(px-5,py-5,px+5,py+5,fill=mau,
                                               outline=CHU,width=1,tags='roi')

    def bat_dau_keo(self, event):
        if self.trang != 'roi' or self.che_do_roi == 'xem' or not self.khung_anh or self.anh_goc is None:
            return
        x,y,w,h = self.khung_anh
        khoang = [(event.x-x-px*w)**2+(event.y-y-py*h)**2 for px,py in self.cac_vung[self.che_do_roi]]
        i = min(range(4), key=khoang.__getitem__)
        if khoang[i] <= 15**2:
            self.diem_dang_keo = i

    def keo_diem(self, event):
        if self.diem_dang_keo is None or self.trang != 'roi' or not self.khung_anh:
            return
        x,y,w,h = self.khung_anh
        diem = list(self.cac_vung[self.che_do_roi])
        diem[self.diem_dang_keo] = (max(0,min(1,(event.x-x)/w)),max(0,min(1,(event.y-y)/h)))
        if hop_le(diem):
            self.cac_vung[self.che_do_roi] = diem
            self.ve_anh()
        self.di_chuyen_con_tro(event)

    def thoi_keo(self, _):
        self.diem_dang_keo = None

    def to_mau_nut(self):
        for ma, nut in self.nut_trang.items():
            nut.configure(bg=XANH if ma == self.trang else '#303030')
        for ma, nut in self.nut_che_do.items():
            nut.configure(bg=XANH if self.trang in ('camera','bev') and ma == self.che_do else NUT)
        for ma, nut in self.nut_roi.items():
            nut.configure(bg=XANH if ma == self.che_do_roi else NUT)

    def chon_trang(self, ma):
        if ma == 'bev' and self.canh_bao_roi:
            messagebox.showwarning('Phối cảnh', 'Hãy lưu ROI hợp lệ trước khi xem BEV.', parent=self.cua_so)
            return
        self.trang = ma
        self.diem_dang_keo = None
        self.man_hinh.delete('roi')
        self.to_mau_nut()
        if ma == 'roi':
            self.thanh_roi.pack(side='top', fill='x', before=self.man_hinh)
            self.chon_roi(self.che_do_roi)
            if self.anh_goc is None:
                self.man_hinh.itemconfigure(self.vat_chu, text='Đang chờ hình ảnh camera...')
            return
        self.thanh_roi.pack_forget()
        if ma not in ('camera','bev'):
            self.man_hinh.itemconfigure(self.vat_anh, image='')
            self.man_hinh.itemconfigure(self.vat_chu, text=self.ten_trang[ma]+' — Chưa triển khai')
            self.pixel.configure(text='Tọa độ: --  |  RGB: --')
        elif self.anh_goc is not None:
            self.ve_anh()
        else:
            self.man_hinh.itemconfigure(self.vat_chu, text=self.trang_thai.cget('text'))

    def chon_che_do(self, che_do):
        if self.trang not in ('camera','bev'):
            return
        self.che_do = che_do
        self.phong = 1.0
        self.to_mau_nut()
        self.ve_anh()

    def doi_muc_phong(self, he_so):
        if self.trang not in ('camera','bev'):
            return
        self.phong = max(0.25, min(4.0, self.phong * he_so))
        self.ve_anh()

    def cuon_chuot(self, event):
        if event.delta:
            self.doi_muc_phong(1.25 if event.delta > 0 else 1/1.25)

    def luu_anh(self):
        if self.trang == 'roi':
            if self.anh_goc is None:
                messagebox.showinfo('ROI', 'Chưa có hình ảnh camera.', parent=self.cua_so)
                return
            try:
                luu_cau_hinh(self.cac_vung, self.anh_goc.size)
                self.canh_bao_roi = ''
                messagebox.showinfo('ROI', 'Đã lưu cấu hình ROI.', parent=self.cua_so)
            except (OSError, ValueError) as loi:
                messagebox.showerror('Lỗi lưu ROI', str(loi), parent=self.cua_so)
            return
        if self.trang not in ('camera','bev'):
            return
        if self.anh_goc is None:
            messagebox.showinfo('Lưu ảnh', 'Chưa có hình ảnh camera.', parent=self.cua_so)
            return
        # Chụp một bản sao trước khi hộp thoại mở; giữ đúng độ phân giải nguồn.
        if self.trang == 'bev' and self.anh_da_xu_ly is None:
            return
        anh = (self.anh_da_xu_ly if self.trang == 'bev' else self.anh_goc).copy()
        duong_dan = filedialog.asksaveasfilename(parent=self.cua_so,
            title='Lưu ảnh phối cảnh' if self.trang == 'bev' else 'Lưu ảnh camera', defaultextension='.png',
            initialfile=time.strftime(('bev_' if self.trang == 'bev' else 'camera_')+'%Y%m%d_%H%M%S.png'),
            filetypes=[('Ảnh PNG', '*.png'), ('Ảnh JPEG', '*.jpg')])
        if duong_dan:
            try:
                anh.save(duong_dan)
            except (OSError, ValueError) as loi:
                messagebox.showerror('Lỗi lưu ảnh', str(loi), parent=self.cua_so)

    def bat_dau(self):
        if self.dung.is_set():
            return
        def capture_loop():
            while not self.dung.is_set():
                thu_nhan_hinh_anh(self.dung, self.hang_anh, self.hang_trang_thai)
                self.dung.wait(1.0)
        self.luong = threading.Thread(target=capture_loop, daemon=True)
        self.luong.start()

    def doi_kich_thuoc(self, event):
        self.man_hinh.coords(self.vat_chu, event.width / 2, event.height / 2)
        self.trang_thai.configure(wraplength=max(200, event.width - 12))
        self.ve_anh()

    def ve_anh(self):
        if self.trang not in ('camera','roi','bev') or self.anh_goc is None:
            return
        anh_nguon = self.anh_goc
        if self.trang == 'roi' and self.che_do_roi in ('lan','xem'):
            anh_nguon = cat_vung(self.anh_goc, self.cac_vung,
                                 'tong' if self.che_do_roi == 'lan' else 'lan')
        if self.trang == 'bev':
            try:
                anh_nguon = tao_anh_bev(self.anh_goc, self.cac_vung)
            except (ValueError, OSError) as loi:
                self.anh_da_xu_ly = None
                self.man_hinh.itemconfigure(self.vat_anh, image='')
                self.man_hinh.itemconfigure(self.vat_chu, text=f'Lỗi phối cảnh: {loi}')
                self.cap_nhat_pixel()
                return
        self.anh_da_xu_ly = anh_nguon
        rong_khung = max(1, self.man_hinh.winfo_width())
        cao_khung = max(1, self.man_hinh.winfo_height())
        rong_goc, cao_goc = self.anh_goc.size
        trai, tren, rong, cao = tinh_khung_anh(
            rong_khung, cao_khung, rong_goc, cao_goc,
            self.che_do if self.trang in ('camera','bev') else 'vua',
            self.phong if self.trang in ('camera','bev') else 1.0)
        # Chỉ dựng phần nhìn thấy khi zoom để tránh cấp phát ảnh quá lớn.
        x0, y0 = max(0, -trai), max(0, -tren)
        x1, y1 = min(rong, rong_khung - trai), min(cao, cao_khung - tren)
        if x1 <= x0 or y1 <= y0:
            return
        vung = (x0 * rong_goc / rong, y0 * cao_goc / cao,
                x1 * rong_goc / rong, y1 * cao_goc / cao)
        anh = anh_nguon.resize((x1-x0, y1-y0), Image.Resampling.BILINEAR, box=vung)
        self.anh_hien_thi = ImageTk.PhotoImage(anh)
        self.khung_anh = (trai, tren, rong, cao)
        self.man_hinh.coords(self.vat_anh, trai+x0, tren+y0)
        self.man_hinh.itemconfigure(self.vat_anh, image=self.anh_hien_thi)
        self.man_hinh.itemconfigure(self.vat_chu, text='')
        self.ve_duong_roi()
        self.cap_nhat_pixel()

    def di_chuyen_con_tro(self, event):
        self.con_tro = (event.x, event.y)
        self.cap_nhat_pixel()

    def roi_con_tro(self, _):
        self.con_tro = None
        self.cap_nhat_pixel()

    def cap_nhat_pixel(self):
        if self.trang in ('camera','roi','bev') and self.anh_da_xu_ly is not None and self.con_tro and self.khung_anh:
            diem = toa_do_anh(*self.con_tro, self.khung_anh, self.anh_da_xu_ly.size)
            if diem is not None:
                r, g, b = self.anh_da_xu_ly.getpixel(diem)
                self.pixel.configure(text=f'(x={diem[0]}, y={diem[1]})  |  R:{r}  G:{g}  B:{b}')
                return
        self.pixel.configure(text='Tọa độ: --  |  RGB: --')

    def xoa_anh(self, chu):
        self.anh_goc = None
        self.anh_hien_thi = None
        self.anh_da_xu_ly = None
        self.khung_anh = None
        self.thoi_diem_anh = None
        self.man_hinh.itemconfigure(self.vat_anh, image='')
        self.man_hinh.delete('roi')
        self.diem_dang_keo = None
        if self.trang in ('camera','roi','bev'):
            self.man_hinh.itemconfigure(self.vat_chu, text=chu)
        self.thong_so.configure(text='FPS: --  |  Độ phân giải: --')
        self.cap_nhat_pixel()

    def cap_nhat(self):
        while True:
            try:
                loai, du_lieu = self.hang_trang_thai.get_nowait()
            except Empty:
                break
            if loai == 'ip':
                self.ip = du_lieu
            elif loai == 'cyd_ip':
                pass  # Authoritative CYD endpoint is the manager snapshot below.
            elif loai == 'camera_invalid':
                self.xoa_anh('Đang kết nối lại camera...')
            elif loai == 'loi':
                self.loi = True
                # TOOL01_CAMERA_STREAM_STATUS
                self.trang_thai.configure(text=f'Lỗi: {du_lieu}', fg=DO)
            elif loai == 'ket_thuc':
                self.ket_thuc = False
                self.xoa_anh('Mất kết nối — đang tự tìm lại camera')
            else:
                if self.loi:
                    continue
                self.trang_thai.configure(text=du_lieu, fg=PHU)
                if self.trang == 'camera':
                    self.man_hinh.itemconfigure(self.vat_chu, text=du_lieu)
        snap = self._devices.snapshot()
        revs = (snap['camera_rev'], snap['cyd_rev'], snap['epoch'])
        if revs != self._device_revs:
            self._device_revs = revs
            self.xoa_anh('Chờ ảnh mới sau khi đổi kết nối...')
        self.cyd_ip = snap['cyd']
        self.ip = snap['camera'] or '--'
        if not self.ket_thuc and snap['camera']:
            try:
                anh, fps, moc = self.hang_anh.get_nowait()
            except Empty:
                if self.thoi_diem_anh is not None and time.monotonic() - self.thoi_diem_anh > 2:
                    self.xoa_anh('Đang chờ khung hình mới...')
                    self.trang_thai.configure(text='Luồng hình ảnh gián đoạn', fg=PHU)
            else:
                if moc < snap["changed_at"]:
                    self.cua_so.after(33, self.cap_nhat)
                    return
                self.loi = False
                self.anh_goc = anh
                self.thoi_diem_anh = moc
                rong, cao = anh.size
                self.ve_anh()
                self._camera_fps = fps
                self.thong_so.configure(text=f'FPS nhận: {fps:.1f}  |  Độ phân giải gốc: {rong} × {cao}')
                self.trang_thai.configure(text=f'Đang kết nối  |  IP: {self.ip}', fg=LUC)
        self.cua_so.after(33, self.cap_nhat)

    def dong(self):
        self.dung.set()
        self.cua_so.destroy()


if __name__ == '__main__':
    cua_so = tk.Tk()
    GiaoDien(cua_so)
    cua_so.mainloop()
