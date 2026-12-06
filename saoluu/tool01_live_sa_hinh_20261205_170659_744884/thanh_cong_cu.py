"""Five entry points for Tool 1."""
import tkinter as tk
from tkinter import messagebox

from .giao_dien import ve_bieu_tuong
from . import xem_lan_live_v3
from .giao_dien_moi import GoiY, NEN, TRANG, XANH
from .mo_phong_man_hinh import ScreenSimulation
from .video_mo_phong import VideoMoPhong


class VideoWindow:
    """Keep video playback and its diagnostic selection separate from live view."""

    trang = 'bev'

    def __init__(self, app):
        self.app = app
        self._root = tk.Toplevel(app._root)
        self._root.title('ADAS · Thêm video test')
        self._root.geometry('960x620')
        self._root.minsize(560, 390)
        self.man_hinh = tk.Frame(self._root, bg=NEN)
        self.man_hinh.pack(expand=True, fill='both')
        self._bev_filtered = False
        self._cv_mode = 'nhan_dien'
        self.player = VideoMoPhong(self)
        self.player.add_controls(before=self.man_hinh)
        self._root.protocol('WM_DELETE_WINDOW', self.close)

    @property
    def cac_vung(self):
        return self.app.cac_vung

    @property
    def _cv_white(self):
        return self.app._cv_white

    @property
    def _body_cfg(self):
        return self.app._body_cfg

    def open(self):
        self.player.open()
        if self.player.capture is None:
            self.close()

    def chon_trang(self, _mode):
        # Called by the player's own “Đóng video” button.
        self.close()

    def close(self):
        self.player.close()
        self.app._video_window = None
        self.app._group_buttons['video'].configure(bg=NEN)
        self._root.destroy()


class Toolbar:
    def __init__(self, app):
        self.app = app
        self.menus = {}
        parent = app.nut_trang['camera'].master
        for button in app.nut_trang.values():
            button.pack_forget()
        app._video_window = None
        app._group_buttons = {}
        items = (
            ('input', 'camera', 'Ảnh đầu vào', self.open_input),
            ('process', 'roi', 'Xử lý ảnh', self.processing_menu),
            ('lane', 'loc', 'Nhận diện làn', self.lane_menu),
            ('video', 'video', 'Thêm video test', self.open_video),
            ('screen', 'mo_phong', 'Thử camera quay màn hình', self.open_screen),
        )
        for key, icon, label, command in items:
            if key == 'process':
                app._group_buttons[key] = self.make_processing_button(parent, label)
                continue
            button = tk.Canvas(parent, width=48, height=48, bg=NEN, bd=0,
                               highlightthickness=0, cursor='hand2', takefocus=1)
            button.pack(side='left', padx=2, pady=3)
            if icon == 'video':
                style = {'fill': TRANG, 'width': 2}
                button.create_rectangle(9, 12, 39, 36, outline=TRANG, width=2)
                button.create_line(24, 18, 24, 30, **style)
                button.create_line(18, 24, 30, 24, **style)
            else:
                ve_bieu_tuong(button, icon)
            for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
                button.bind(event, lambda _, callback=command: callback())
            GoiY(button, label)
            app._group_buttons[key] = button
        app._simulation_button = app._group_buttons['screen']
        app._group_buttons['input'].configure(bg=XANH)

    def select(self, group):
        for key in ('input', 'process', 'lane'):
            self.app._group_buttons[key].configure(bg=XANH if key == group else NEN)

    def menu(self, group, options):
        button = self.app._group_buttons[group]
        menu = self.menus.get(group)
        if menu is None:
            menu = tk.Menu(button, tearoff=False)
            for label, callback in options:
                menu.add_command(label=label, command=callback)
            self.menus[group] = menu
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def open_input(self):
        self.app.chon_trang('camera')
        self.select('input')

    def show_roi(self):
        self.app.chon_trang('roi')
        self.app._mo = True
        self.app._dong_bo_doc()
        self.select('process')

    def show_live(self, group, mode):
        app = self.app
        app.chon_trang('bev')
        if app.trang != 'bev':
            return
        app._mo = True
        if mode == 'bev':
            app._metric_select('bev')
        else:
            app._cv_select(mode)
        self.select(group)

    def make_processing_button(self, parent, label):
        from PIL import Image, ImageTk
        from .giao_dien import THU_MUC_BIEU_TUONG

        button = tk.Menubutton(parent, width=48, height=48, bg=NEN, fg=TRANG,
                               activebackground=XANH, activeforeground=TRANG,
                               bd=0, highlightthickness=0, cursor='hand2',
                               takefocus=1, indicatoron=False, relief='flat')
        try:
            with Image.open(THU_MUC_BIEU_TUONG / 'roi.png') as source:
                image = source.convert('RGBA')
                image.thumbnail((30, 30), Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            from PIL import ImageDraw
            image = Image.new('RGBA', (30, 30))
            draw = ImageDraw.Draw(image)
            for x, y, dx, dy in ((3, 3, 1, 1), (26, 3, -1, 1),
                                 (3, 26, 1, -1), (26, 26, -1, -1)):
                draw.line((x + 7 * dx, y, x, y, x, y + 7 * dy), fill=TRANG, width=2)
            draw.line((8, 15, 22, 15), fill=TRANG, width=2)
        button.anh_bieu_tuong = ImageTk.PhotoImage(image, master=button)
        button.configure(image=button.anh_bieu_tuong)
        menu = tk.Menu(button, tearoff=False)
        for title, callback in self.processing_menu():
            menu.add_command(label=title, command=callback)
        button.configure(menu=menu)
        def open_from_keyboard(_):
            button.event_generate('<<Invoke>>')
            return 'break'

        button.bind('<Return>', open_from_keyboard)
        button.pack(side='left', padx=2, pady=3)
        GoiY(button, label)
        return button

    def processing_menu(self):
        options = [
            (title, lambda mode=mode: self.show_live('process', mode))
            for mode, title in xem_lan_live_v3.MODES.items()
            if mode not in ('live_v3_lane', 'live_v3_dynamic')
        ]
        options.extend((
            ('Điều chỉnh ngưỡng / mask thân xe', lambda: xem_lan_live_v3.settings(self)),
            ('Chỉnh vùng quan sát (ROI)', self.show_roi),
            ('Phối cảnh BEV — Murtaza', lambda: self.show_live('process', 'murtaza_bev')),
        ))
        toggle_filter = getattr(self.app, 'toggle_murtaza_filter', None)
        if callable(toggle_filter):
            options.append(('Lọc biên Murtaza', toggle_filter))
        return options

    def lane_menu(self):
        self.menu('lane', [
            ('Nhận diện làn', lambda: self.show_live('lane', 'live_v3_lane')),
            ('ROI động theo biên', lambda: self.show_live('lane', 'live_v3_dynamic')),
            ('ROI động theo biên', lambda: self.show_live('lane', 'roi_dong')),
            ('Giám sát biên sa hình', lambda: self.show_live('lane', 'bien')),
            ('Nhận diện làn cong', lambda: self.show_live('lane', 'lan_cong')),
            ('LKA V6 · PWM ảo', lambda: self.show_live('lane', 'lka')),
        ])

    def open_video(self):
        app = self.app
        if app._video_window is not None:
            app._video_window._root.lift()
            return
        app._video_window = VideoWindow(app)
        app._group_buttons['video'].configure(bg=XANH)
        app._video_window.open()

    def open_screen(self):
        app = self.app
        if app._simulation is not None and not app._simulation.closed:
            app._simulation.win.lift()
            return
        if app._recorder is not None and not app._recorder.closed.is_set():
            messagebox.showinfo('Thử camera quay màn hình', 'Hãy dừng ghi dữ liệu trước.',
                                parent=app._root)
            return
        app._simulation = ScreenSimulation(app, observation_only=True)
        app._simulation_button.configure(bg=XANH)
