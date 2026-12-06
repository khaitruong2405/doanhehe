import json
import queue
import threading
import tkinter as tk
from tkinter import messagebox

from wifi_manager import WiFiManager, CONFIG_FILE, save_target
from wifi_https_client import validate_wifi
from discover_devices import discover_devices

BG, PANEL, BORDER = '#212121', '#111111', '#424242'
TEXT, MUTED, BLUE = '#ECECEC', '#B4B4B4', '#2563EB'
GREEN, RED, YELLOW = '#22C55E', '#EF4444', '#F59E0B'
FONT = 'Segoe UI'


class WiFiTool:
    def __init__(self, root):
        self.root = root
        root.title('ADAS - TOOL 00 - Wi-Fi Manager')
        root.geometry('500x660')
        root.minsize(460, 650)
        root.configure(bg=BG)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.manager = WiFiManager()
        self.events = queue.Queue()
        self.busy = False
        self.syncing = False
        self.ssid = tk.StringVar()
        self.password = tk.StringVar()
        self.visible = False
        self.cards = {}
        self.build_ui()
        self.load_config()
        root.after(100, self.poll)
        root.after(300, self.scan)

    def label(self, parent, text, size=10, color=TEXT, bold=False, bg=BG):
        return tk.Label(parent, text=text, bg=bg, fg=color,
                        font=(FONT, size, 'bold' if bold else 'normal'))

    def button(self, parent, text, command, bg=BG):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=TEXT,
                         activebackground='#303030' if bg==BG else '#1D4ED8',
                         activeforeground=TEXT, disabledforeground='#888888',
                         relief='flat', bd=0, highlightthickness=1,
                         highlightbackground=BORDER, font=(FONT, 10, 'bold'),
                         cursor='hand2', pady=9)

    def divider(self, parent):
        tk.Frame(parent, bg=BORDER, height=1).pack(fill='x', pady=10)

    def icon(self, parent, kind, bg=PANEL):
        c = tk.Canvas(parent, width=30, height=30, bg=bg, highlightthickness=0)
        if kind == 'wifi':
            for off in (0, 5, 10):
                c.create_arc(2+off, 3+off, 28-off, 29-off, start=45, extent=90,
                             style='arc', outline='#60A5FA', width=2)
            c.create_oval(13,17,17,21, fill='#60A5FA', outline='#60A5FA')
        elif kind == 'laptop':
            c.create_rectangle(5,5,25,21, outline=TEXT, width=2)
            c.create_polygon(5,21,25,21,28,25,2,25,fill='',outline=TEXT,width=2)
        elif kind == 'camera':
            c.create_rectangle(3,8,27,25,outline=TEXT,width=2)
            c.create_rectangle(9,5,17,8,outline=TEXT,width=2)
            c.create_oval(10,11,20,21,outline=TEXT,width=2)
        else:
            c.create_rectangle(3,4,27,21,outline=TEXT,width=2)
            c.create_line(15,21,15,26,fill=TEXT,width=2)
            c.create_line(9,26,21,26,fill=TEXT,width=2)
        return c

    def entry_row(self, parent, title, var, password=False):
        self.label(parent, title).pack(anchor='w')
        frame = tk.Frame(parent, bg=BG, highlightbackground=BORDER, highlightthickness=1)
        frame.pack(fill='x', pady=(5,10))
        entry = tk.Entry(frame, textvariable=var, font=(FONT,12), bg=BG, fg=TEXT,
                         insertbackground=TEXT, relief='flat', bd=0,
                         disabledbackground=BG, disabledforeground=MUTED,
                         show='•' if password else '')
        entry.pack(side='left', fill='x', expand=True, padx=10, ipady=8)
        if password:
            self.show_btn = tk.Button(frame, text='Hiện', command=self.toggle, bg=BG,
                                      fg=MUTED, relief='flat', bd=0, cursor='hand2')
            self.show_btn.pack(side='right', padx=8)
        return entry

    def build_ui(self):
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill='both', expand=True, padx=18, pady=16)
        header = tk.Frame(main, bg=BG)
        header.pack(fill='x')
        self.icon(header, 'wifi', BG).pack(side='left', padx=(0,10))
        title = tk.Frame(header, bg=BG)
        title.pack(side='left')
        self.label(title, 'ADAS — TOOL 00', 17, bold=True).pack(anchor='w')
        self.label(title, 'Wi-Fi Configuration Manager', color=MUTED).pack(anchor='w')
        self.divider(main)
        self.ssid_entry = self.entry_row(main, 'Tên mạng Wi-Fi (SSID)', self.ssid)
        self.password_entry = self.entry_row(main, 'Mật khẩu Wi-Fi', self.password, True)
        row = tk.Frame(main, bg=BG)
        row.pack(fill='x')
        self.save_btn = self.button(row, 'LƯU CẤU HÌNH', self.save)
        self.save_btn.pack(side='left', fill='x', expand=True, padx=(0,5))
        self.scan_btn = self.button(row, 'QUÉT THIẾT BỊ', self.scan, BLUE)
        self.scan_btn.pack(side='left', fill='x', expand=True, padx=(5,0))
        self.divider(main)
        for key, name, kind in [('laptop','Laptop','laptop'),('camera','ESP32-S3 Camera','camera'),('cyd','ESP32-CYD','monitor')]:
            card = tk.Frame(main, bg=PANEL)
            card.pack(fill='x', pady=4)
            self.icon(card, kind).pack(side='left', padx=(12,10), pady=10)
            info = tk.Frame(card, bg=PANEL)
            info.pack(side='left', pady=8)
            self.label(info, name, 11, bold=True, bg=PANEL).pack(anchor='w')
            ip = self.label(info, 'IP: --', color=MUTED, bg=PANEL)
            ip.pack(anchor='w')
            state = self.label(card, 'WAITING', 9, YELLOW, bg=PANEL)
            state.pack(side='right', padx=12)
            self.cards[key] = ip, state
        self.sync_btn = self.button(main, 'ĐỒNG BỘ WI-FI', self.sync, BLUE)
        self.sync_btn.pack(fill='x', pady=(12,6))
        self.status = self.label(main, 'Đang khởi tạo...', color=MUTED)
        self.status.configure(wraplength=430, justify='left', anchor='w')
        self.status.pack(fill='x', pady=(4,0))

    def toggle(self):
        self.visible = not self.visible
        self.password_entry.configure(show='' if self.visible else '•')
        self.show_btn.configure(text='Ẩn' if self.visible else 'Hiện')

    def load_config(self):
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding='utf-8-sig'))
            self.ssid.set(data.get('hotspot_ssid',''))
            self.password.set(data.get('hotspot_password',''))
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        try:
            save_target(self.ssid.get(), self.password.get())
            self.status.configure(text='Đã lưu cấu hình. Chưa đổi mạng.', fg=GREEN)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Lỗi cấu hình', str(exc))

    def set_card(self, key, ip='--', state='WAITING', color=YELLOW):
        self.cards[key][0].configure(text=f'IP: {ip}')
        self.cards[key][1].configure(text=state, fg=color)

    def set_busy(self, active, syncing=False):
        self.busy, self.syncing = active, syncing
        state = 'disabled' if active else 'normal'
        for control in (self.ssid_entry, self.password_entry, self.save_btn, self.scan_btn, self.sync_btn):
            control.configure(state=state)
        self.scan_btn.configure(text='ĐANG QUÉT...' if active and not syncing else 'QUÉT THIẾT BỊ')
        self.sync_btn.configure(text='ĐANG ĐỒNG BỘ...' if syncing else 'ĐỒNG BỘ WI-FI')

    def launch(self, function, syncing=False):
        if self.busy:
            return
        self.set_busy(True, syncing)
        for key in self.cards:
            self.set_card(key, state='CHECKING')
        def worker():
            try:
                function()
            except Exception as exc:
                self.events.put(('error', str(exc)))
            finally:
                self.events.put(('done', None))
        threading.Thread(target=worker, daemon=True).start()

    def scan(self):
        def task():
            self.events.put(('progress','Đang tìm thiết bị trên mạng Wi-Fi...'))
            laptop = self.manager.laptop_status()
            devices = discover_devices(interface=self.manager.interface)
            if not self.manager._same_laptop(laptop, self.manager.laptop_status()):
                raise RuntimeError('Wi-Fi thay đổi trong lúc quét')
            self.events.put(('scan',(laptop,devices)))
        self.launch(task)

    def sync(self):
        if self.busy:
            return
        ssid, password = self.ssid.get(), self.password.get()
        try:
            validate_wifi(ssid,password)
        except ValueError as exc:
            messagebox.showerror('Lỗi cấu hình', str(exc))
            return
        if not messagebox.askyesno('Đồng bộ Wi-Fi', f'Chuyển cả ba thiết bị sang mạng {ssid}?\nKết nối Wi-Fi laptop sẽ gián đoạn trong quá trình chuyển.'):
            return
        def task():
            result = self.manager.sync(ssid,password, lambda msg:self.events.put(('progress',msg)))
            self.events.put(('sync',result))
        self.launch(task, syncing=True)

    def poll(self):
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == 'progress':
                self.status.configure(text=value, fg=YELLOW)
            elif event == 'scan':
                laptop, devices = value
                self.set_card('laptop',laptop['ip'],'ONLINE',GREEN)
                count = 1
                for key, kind in [('camera','esp32s3-cam'),('cyd','esp32-cyd')]:
                    matches = [d for d in devices if d['device']==kind]
                    if len(matches)==1:
                        self.set_card(key,matches[0]['ip'],'ONLINE',GREEN)
                        count += 1
                    else:
                        self.set_card(key,state='MULTIPLE' if matches else 'NOT FOUND',color=RED)
                self.status.configure(text=f'Đã phát hiện {count}/3 thiết bị (HTTP).', fg=GREEN if count==3 else YELLOW)
            elif event == 'sync':
                for key in self.cards:
                    self.set_card(key,value[key]['ip'],'ONLINE',GREEN)
                self.status.configure(text='Đồng bộ thành công 3/3. Hai ESP đã xác nhận lưu NVS.',fg=GREEN)
            elif event == 'error':
                for key in self.cards:
                    self.set_card(key,state='UNKNOWN')
                self.status.configure(text='Chưa hoàn tất. Quét lại để kiểm tra.',fg=RED)
                messagebox.showerror('Tool 00',value)
            elif event == 'done':
                self.set_busy(False)
        self.root.after(100,self.poll)

    def close(self):
        if self.syncing:
            messagebox.showinfo('Tool 00','Đang đồng bộ Wi-Fi, chưa thể đóng cửa sổ.')
        else:
            self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    WiFiTool(root)
    root.mainloop()
