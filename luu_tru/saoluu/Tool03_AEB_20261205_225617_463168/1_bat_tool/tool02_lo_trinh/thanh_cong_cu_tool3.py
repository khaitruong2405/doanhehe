# TOOL03_MENU_REFRESH_ON_OPEN
# TOOL03_MENU_FPS
# TOOL03_LANE_FIT
# TOOL03_CYD_SYNC
"""Compact icon toolbar for the integrated Tool 3 viewer."""
import tkinter as tk

from hieu_chinh_va_day_lai.giao_dien import GoiY, ve_bieu_tuong

BAR = '#303030'
CANVAS = '#111111'
TEXT = '#f5f5f5'
BLUE = '#2563eb'
HOVER = '#414141'
MODES = {'camera': 'Camera', 'LWD': 'LDW', 'LKA': 'LKA', 'FCW': 'FCW', 'ABE': 'AEB'}


class ThanhCongCu:
    def __init__(self, parent, viewer):
        self.viewer = viewer
        self.buttons = {}
        self.menus = {}
        self.mode_label = tk.Label(parent, text='Camera', bg=BAR, fg=TEXT, padx=10,
                                   font=('Segoe UI', 10))
        self.mode_label.pack(side='right')
        self.button(parent, 'camera', 'Camera', lambda: viewer.select('camera'))
        self.button(parent, 'lane', 'Làn đường · LDW / LKA', lambda: self.popup('lane'))
        self.button(parent, 'radar', 'Giám sát · FCW / AEB', lambda: self.popup('radar'))
        self.button(parent, 'settings', 'Thiết lập nhận diện và đo hiệu năng',
                    lambda: self.popup('settings'), side='right')
        self.button(parent, 'audio', 'Loa CYD · chỉ dùng khi thử LDW',
                    lambda: self.toggle(viewer.ldw_audio, viewer.reset_ldw), side='right')
        self.toggle_button(parent, 'yolo', 'YOLO',
                           lambda: self.toggle(viewer.yolo_enabled, viewer.switch_yolo))
        self.toggle_button(parent, 'opencv', 'OpenCV',
                           lambda: self.toggle(viewer.lane_enabled, viewer.switch_lane))
        for mode, label in (('goc', 'Kích thước gốc 1:1'), ('day', 'Lấp đầy khung'), ('vua', 'Vừa khung')):
            self.button(parent, mode, label, lambda mode=mode: self.set_fit(mode), side='right')
        for key, modes in (('lane', ('LWD', 'LKA')), ('radar', ('FCW', 'ABE'))):
            menu = self.new_menu(key)
            for mode in modes:
                menu.add_command(label=MODES[mode], command=lambda mode=mode: viewer.select(mode))
        self.sync_entries = {}
        for key, features in (('lane', ('ldw', 'lka')), ('radar', ('fcw', 'aeb'))):
            menu = self.menus[key]
            menu.add_separator()
            for feature in features:
                menu.add_command(label=feature.upper(), command=lambda f=feature: self.toggle_sync(f))
                self.sync_entries[feature] = menu, menu.index('end')
        settings = self.new_menu('settings')
        for rate in ('5', '10', '15', '20', '25', '30', 'Không giới hạn'):
            caption = f'YOLO tối đa: {rate} FPS' if rate.isdecimal() else 'YOLO: Không giới hạn'
            settings.add_radiobutton(label=caption, value=rate, variable=viewer.yolo_limit)
        settings.add_separator()
        settings.add_command(label='Đo 10 giây', command=viewer.start_measurement)
        self.measurement_index = settings.index('end')
        self.refresh()

    def set_fit(self, mode):
        self.viewer.set_fit(mode)
        self.refresh()

    def toggle_sync(self, feature):
        sync = self.viewer.sync
        if sync is not None:
            sync.toggle(feature, self.viewer.root)
        self.refresh_sync()

    def refresh_sync(self):
        sync = self.viewer.sync
        for feature, (menu, index) in self.sync_entries.items():
            status = sync.caption(feature) if sync is not None else 'Chưa đồng bộ'
            if feature == 'aeb' and status == 'Bật':
                status += ' · khóa tắt tại ECU'
            menu.entryconfigure(index, label=feature.upper() + ' · ' + status,
                                state='normal' if sync and sync.can_switch(feature) else 'disabled')

    def toggle_button(self, parent, key, label, action):
        widget = tk.Button(parent, text=label, command=action, bg=BAR, fg=TEXT,
                           relief='flat', cursor='hand2', padx=5)
        widget.pack(side='right', padx=2, pady=3)
        self.buttons[key] = widget

    def button(self, parent, key, label, action, side='left'):
        widget = tk.Canvas(parent, width=48, height=48, bg=BAR, highlightthickness=1,
                           highlightbackground=BAR, highlightcolor=BLUE, bd=0,
                           cursor='hand2', takefocus=1)
        widget.pack(side=side, padx=2, pady=3)
        if key in ('camera', 'lane', 'opencv', 'vua', 'day', 'goc'):
            ve_bieu_tuong(widget, {'camera': 'camera', 'lane': 'loc', 'opencv': 'roi'}.get(key, key))
        else:
            self.draw(widget, key)
        for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
            widget.bind(event, lambda _, action=action: action())
        widget.bind('<Enter>', lambda _: widget.configure(bg=HOVER)
                    if widget.cget('bg') != BLUE else None)
        widget.bind('<Leave>', lambda _: self.refresh())
        GoiY(widget, label)
        self.buttons[key] = widget

    @staticmethod
    def draw(widget, key):
        def line(*coords):
            widget.create_line(*coords, fill=TEXT, width=2, capstyle='round', joinstyle='round')

        if key == 'radar':
            widget.create_oval(11, 11, 37, 37, outline=TEXT, width=2)
            widget.create_arc(17, 17, 31, 31, start=25, extent=290, outline=TEXT, width=1, style='arc')
            line(24, 24, 32, 16)
            widget.create_oval(22, 22, 26, 26, fill=TEXT, outline='')
        elif key == 'yolo':
            for x, y, dx, dy in ((11, 11, 1, 1), (37, 11, -1, 1), (11, 37, 1, -1), (37, 37, -1, -1)):
                line(x + 7*dx, y, x, y, x, y + 7*dy)
            widget.create_rectangle(19, 19, 29, 29, outline=TEXT, width=2)
        elif key == 'audio':
            line(12, 20, 18, 20, 24, 14, 24, 34, 18, 28, 12, 28, 12, 20)
            for x1, y1, x2, y2 in ((19, 17, 34, 31), (15, 12, 40, 36)):
                widget.create_arc(x1, y1, x2, y2, start=-47, extent=94, outline=TEXT,
                                  width=2, style='arc')
        else:
            for y, x in ((14, 20), (24, 30), (34, 17)):
                line(12, y, x-3, y)
                line(x+3, y, 36, y)
                widget.create_oval(x-3, y-3, x+3, y+3, outline=TEXT, width=2)

    def new_menu(self, key):
        menu = tk.Menu(self.buttons[key], tearoff=False)
        self.menus[key] = menu
        return menu

    def popup(self, key):
        if key in ('lane', 'radar'):
            self.refresh_sync()
        button, menu = self.buttons[key], self.menus[key]
        root = button.winfo_toplevel()
        menu.update_idletasks()
        left, top = root.winfo_rootx(), root.winfo_rooty()
        right, bottom = left + root.winfo_width(), top + root.winfo_height()
        width, height = menu.winfo_reqwidth(), menu.winfo_reqheight()
        x = max(left, min(button.winfo_rootx(), right - width))
        y = button.winfo_rooty() + button.winfo_height()
        if y + height > bottom:
            y = max(top, min(y, bottom-height))
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def toggle(self, variable, command):
        variable.set(not variable.get())
        command()
        self.refresh()

    def measurement_label(self, label):
        self.menus['settings'].entryconfigure(self.measurement_index, label=label)

    def refresh(self):
        viewer = self.viewer
        self.mode_label.configure(text=MODES[viewer.mode])
        flags = {
            'camera': viewer.mode == 'camera',
            'lane': viewer.mode in ('LWD', 'LKA'),
            'radar': viewer.mode in ('FCW', 'ABE'),
            'opencv': viewer.lane_enabled.get(),
            'yolo': viewer.yolo_enabled.get(),
            'audio': viewer.ldw_audio.get(),
            'settings': viewer.measurement is not None,
            'vua': viewer.fit_mode == 'vua',
            'day': viewer.fit_mode == 'day',
            'goc': viewer.fit_mode == 'goc',
        }
        for key, label in (('opencv', 'OpenCV'), ('yolo', 'YOLO')):
            self.buttons[key].configure(text=f"{label} · " + ('Bật' if flags[key] else 'Tắt'))
        for key, active in flags.items():
            self.buttons[key].configure(bg=BLUE if active else BAR)
