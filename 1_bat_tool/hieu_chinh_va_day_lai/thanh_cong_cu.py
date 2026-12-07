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
            if key in ('process', 'lane'):
                app._group_buttons[key] = self.make_live_menu_button(parent, icon, label, command())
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



    def make_live_menu_button(self, parent, icon, label, options):
        from PIL import Image, ImageTk
        from .giao_dien import THU_MUC_BIEU_TUONG

        button = tk.Menubutton(parent, width=48, height=48, bg=NEN, fg=TRANG,
                               activebackground=XANH, activeforeground=TRANG,
                               bd=0, highlightthickness=0, cursor='hand2',
                               takefocus=1, indicatoron=False, relief='flat')
        try:
            with Image.open(THU_MUC_BIEU_TUONG / (icon + '.png')) as source:
                image = source.convert('RGBA')
                image.thumbnail((30, 30), Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            from PIL import ImageDraw
            image = Image.new('RGBA', (30, 30))
            draw = ImageDraw.Draw(image)
            if icon == 'loc':
                draw.line((11, 4, 4, 26), fill=TRANG, width=2)
                draw.line((19, 4, 26, 26), fill=TRANG, width=2)
                for y in (5, 12, 19):
                    draw.line((15, y, 15, y + 4), fill=TRANG, width=2)
            else:
                for x, y, dx, dy in ((3, 3, 1, 1), (26, 3, -1, 1),
                                     (3, 26, 1, -1), (26, 26, -1, -1)):
                    draw.line((x + 7 * dx, y, x, y, x, y + 7 * dy), fill=TRANG, width=2)
                draw.line((8, 15, 22, 15), fill=TRANG, width=2)
        button.anh_bieu_tuong = ImageTk.PhotoImage(image, master=button)
        button.configure(image=button.anh_bieu_tuong)
        menu = tk.Menu(button, tearoff=False)
        for title, callback in options:
            if callback is None:
                menu.add_separator()
            else:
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
            if mode not in xem_lan_live_v3.LANE_MODES
        ]
        options.extend((
            ('', None),
            ('Điều chỉnh ngưỡng / mask thân xe', lambda: xem_lan_live_v3.settings(self)),
            ('Hiệu chỉnh BEV centimet', lambda: self.calibrate_bev()),
            ('BEV centimet', lambda: self.metric_bev()),
        ))
        return options

    def calibrate_bev(self):
        self.show_live('process', 'bev')
        self.app._metric_select('cal')

    def metric_bev(self):
        self.show_live('process', 'bev')
        self.app._metric_select('cm')

    def lane_menu(self):
        return [
            (title, lambda mode=mode: self.show_live('lane', mode))
            for mode, title in xem_lan_live_v3.MODES.items()
            if mode in xem_lan_live_v3.LANE_MODES and mode != 'live_v3_lka'
        ]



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
