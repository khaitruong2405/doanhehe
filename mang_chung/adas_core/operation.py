"""Operator console. Feature writes go exclusively to the local ADAS Core."""
import tkinter as tk
from tkinter import messagebox
import threading
import time
import uuid

from PIL import ImageDraw, ImageOps, ImageTk

from hieu_chinh_va_day_lai.giao_dien import GoiY, ve_bieu_tuong
from .client import IPC_ERRORS, command
from .feed import Feed

BG = '#111111'
BAR = '#303030'
FG = '#ececec'
BLUE = '#2563eb'


def as_text(value, suffix=''):
    if value is None:
        return '—'
    if isinstance(value, float):
        return f'{value:.2f}{suffix}'
    return f'{value}{suffix}'


def setting(data, key):
    value = data.get('settings', {}).get(key)
    return 'Bật' if value is True else 'Tắt' if value is False else 'Chưa xác nhận'


def distance(value):
    return as_text(value, ' cm') if type(value) is int and 2 <= value <= 400 else '—'


class Operator:
    def __init__(self, root):
        self.root = root
        self.feed = Feed(('raw', 'lane', 'yolo'))
        self.client = uuid.uuid4().hex
        self.yolo = True
        self.lease_at = 0.
        self.message = ''
        self.busy = False
        self.photo = None
        self.render_key = None
        root.title('ADAS · Tool 03')
        root.geometry('1080x760')
        root.minsize(700, 510)
        root.configure(bg=BG)
        header = tk.Frame(root, bg=BAR)
        header.pack(fill='x')
        self.tabs = {}
        for name, icon in (('Tổng quan','camera'), ('Làn đường','loc'),
                           ('Cảnh báo','video'), ('Kết nối','roi')):
            group = tk.Frame(header, bg=BAR)
            group.pack(side='left', padx=4)
            button = tk.Canvas(group, width=44, height=40, bg=BAR,
                               highlightthickness=0, takefocus=1, cursor='hand2')
            button.pack(side='left')
            ve_bieu_tuong(button, icon)
            for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
                button.bind(event, lambda _, page=name: self.select(page))
            label = tk.Label(group, text=name, bg=BAR, fg=FG, cursor='hand2')
            label.pack(side='left', padx=(0,8))
            label.bind('<ButtonRelease-1>', lambda _, page=name: self.select(page))
            GoiY(button, name)
            self.tabs[name] = button
        self.actions = tk.Frame(root, bg=BAR, pady=4)
        self.status = tk.Label(root, bg='#212121', fg=FG, justify='left', anchor='w',
                               padx=12, pady=8, font=('Segoe UI', 10))
        self.status.pack(side='bottom', fill='x')
        self.actions.pack(side='bottom', fill='x')
        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
        self.canvas.pack(expand=True, fill='both')
        self.item = self.canvas.create_image(0,0)
        self.notice = self.canvas.create_text(0,0,fill=FG, text='')
        self.buttons = {}
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.select('Tổng quan')
        self.tick()

    def select(self, page):
        self.page = page
        for name, button in self.tabs.items():
            button.configure(bg=BLUE if page == name else BAR)
        for widget in self.actions.winfo_children():
            widget.destroy()
        self.buttons.clear()
        features = {'Làn đường': ('ldw','lka'), 'Cảnh báo': ('fcw',)}.get(page, ())
        for key in features:
            button = tk.Button(self.actions, command=lambda key=key: self.toggle(key),
                               bg='#424242', fg=FG, width=15, relief='flat')
            button.pack(side='left', padx=5)
            self.buttons[key] = button
        if page == 'Cảnh báo':
            self.yolo_button = tk.Button(self.actions, command=self.toggle_yolo, width=14)
            self.yolo_button.pack(side='left', padx=5)

    def toggle_yolo(self):
        self.yolo = not self.yolo
        self.lease_at = 0.

    def toggle(self, key):
        s = self.feed.data.get('settings', {})
        if self.busy or self.feed.data.get('pending') or type(s.get(key)) is not bool:
            return
        desired = not s[key]
        if key == 'lka' and desired and not messagebox.askyesno(
                'LKA', 'Đã nhả TIẾN và đưa xe mô hình vào khu thử trống?', parent=self.root):
            return
        self.busy = True
        self.message = 'Đang gửi yêu cầu…'
        threading.Thread(target=self.send, args=(key, desired, s), daemon=True).start()

    def send(self, key, value, snapshot):
        try:
            command('/feature', feature=key, value=value,
                    boot=snapshot.get('boot'), revision=snapshot.get('revision'))
            self.message = ''
        except IPC_ERRORS as error:
            self.message = str(error)
        finally:
            self.busy = False

    def lease(self):
        try:
            command('/yolo', client=self.client, value=self.yolo)
        except IPC_ERRORS:
            pass

    def tick(self):
        now = time.monotonic()
        if now-self.lease_at > .75:
            self.lease_at = now
            threading.Thread(target=self.lease, daemon=True).start()
        data = self.feed.data
        s = data.get('settings', {})
        for key, button in self.buttons.items():
            confirmed = setting(data, key)
            waiting = (data.get('pending') or {}).get('feature') == key
            button.configure(text=f'{key.upper()} · '+('Chờ ACK' if waiting else confirmed),
                             state='normal' if s.get('protocol') == 2 and not self.busy and not data.get('pending')
                                    else 'disabled')
        if self.page == 'Cảnh báo':
            self.yolo_button.configure(text='YOLO · '+('Bật' if self.yolo else 'Tắt'))
        requested = {'Làn đường':'lane', 'Cảnh báo':'yolo' if self.yolo else 'raw'}.get(self.page,'raw')
        pair = self.feed.image(requested, .30 if requested == 'lane' else .8)
        if pair is None:
            pair = self.feed.image('raw')
        meta, image = pair if pair else ({}, None)
        self.render(meta, image, data)
        self.status.configure(text=self.describe(data))
        self.root.after(75, self.tick)

    def render(self, meta, image, data):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        key = (self.page, meta.get('stamp'), 'detections' in meta, 'observation' in meta, width, height)
        self.canvas.coords(self.item,width/2,height/2)
        self.canvas.coords(self.notice,width/2,height/2)
        self.canvas.itemconfigure(self.notice, text='' if image else
                                  data.get('camera_error') or self.feed.error or 'Chờ camera ESP32-S3')
        if self.render_key == key:
            return
        self.render_key = key
        if image is None:
            self.photo = None
            self.canvas.itemconfigure(self.item, image='')
            return
        if 'detections' in meta:
            image = image.copy()
            draw = ImageDraw.Draw(image)
            for detection in meta['detections']:
                box = detection['xyxy']
                draw.rectangle(box, outline='#56dda3', width=2)
                text = f"{detection['label']} {detection['conf']:.0%}"
                draw.text((box[0]+1,max(0,box[1]-12)), text.encode('ascii','replace').decode(), fill='white')
        self.photo = ImageTk.PhotoImage(ImageOps.contain(image, (max(1,width),max(1,height))))
        self.canvas.itemconfigure(self.item,image=self.photo)

    def describe(self, data):
        images = data.get('images', {})
        raw, lane, bev, yolo = (images.get(k,{}) for k in ('raw','lane','bev','yolo'))
        ec = data.get('cyd', {})
        web = ec.get('web', {})
        obs = lane.get('observation', {})
        ack = data.get('ack') or {}
        ecu = ec.get('ecu_online') is True
        aeb = web.get('aeb_active')
        alert = web.get('alert_id')
        source = 'Camera quay màn hình · thử nghiệm' if data.get('screen') else 'Camera Live'
        lights = '  |  '.join(f'{key.upper()} {setting(data,key)}' for key in ('ldw','lka','fcw','aeb'))
        usable_ldw = obs.get('ldw','—') if data.get('settings',{}).get('ldw') is True and not data.get('screen') else '—'
        conn = f"Camera {'có ảnh mới' if raw else 'chờ ảnh'}  |  CYD {'đã phản hồi' if ec else 'chờ phản hồi'}  |  F103 {'heartbeat hợp lệ' if ecu else 'chưa xác nhận'}"
        if self.page == 'Làn đường':
            offset = obs.get('offset')
            signed = f'{offset:+.1%}' if offset is not None else '—'
            side = 'Trái' if offset is not None and offset > .04 else 'Phải' if offset is not None and offset < -.04 else 'Trong ngưỡng' if offset is not None else '—'
            reason = ('Đang can thiệp' if ack.get('active') else 'CYD khóa hỗ trợ' if ack.get('blocked')
                      else 'Sẵn sàng' if ack.get('valid') else data.get('trim_error')
                      or ('Chưa kích hoạt phiên LKA' if not data.get('armed') else 'Chờ Curve và hai biên hợp lệ'))
            detail = (f"{lane.get('status') or data.get('lane_error') or 'Chờ kết quả làn'}  |  "
                      f"Biên trái {'thấy' if obs.get('left') else '—'}  |  Biên phải {'thấy' if obs.get('right') else '—'}  |  Lệch {signed} ({side})\n"
                      f"LDW {usable_ldw}  |  Curve {as_text(bev.get('curve'))}  |  "
                      f"Trim {as_text(ack.get('trim'))}  |  Hướng bù "
                      f"{'Phải' if ack.get('trim',0)>0 else 'Trái' if ack.get('trim',0)<0 else '—'}\n"
                      f"CYD ACK {'có' if ack else '—'}  |  PWM yêu cầu T/P {as_text(ack.get('cyd_cmd_left'))}/{as_text(ack.get('cyd_cmd_right'))}  |  "
                      f"Tốc độ chọn Web {as_text(web.get('speed_selected_pct'),'%')}  |  {reason}")
        elif self.page == 'Cảnh báo':
            fcw = data.get('fcw',{})
            d = [distance(ec.get(key)) if ecu else '—' for key in ('radar_left_cm','radar_center_cm','radar_right_cm')]
            detail = (f"HC-SR04 trước T/G/P {d[0]} / {d[1]} / {d[2]}  |  FCW "
                      f"{'đang cảnh báo' if alert == 5 else '—' if not ecu else 'không có cảnh báo mới'}\n"
                      f"AEB được bảo vệ · F103 chưa có ACK công tắc  |  Can thiệp {'Có' if aeb is True else 'Không báo can thiệp' if aeb is False and ecu else '—'}  |  "
                      f"Lý do {ec.get('auto_stop_reason') or '—'}  |  Mã cảnh báo {as_text(alert)}\n"
                      f"YOLO {yolo.get('device') or data.get('yolo_error') or '—'}  |  "
                      f"Đối tượng {len(yolo['detections']) if 'detections' in yolo else '—'}  |  "
                      f"Inference {as_text(yolo.get('ms'),' ms')}  |  F103 ACK chức năng —")
        elif self.page == 'Kết nối':
            detail = (f"Wi-Fi Camera {raw.get('ip') or '—'}  |  CYD {raw.get('cyd_ip') or '—'}  |  Web Control {'API phản hồi' if ec else '—'}\n"
                      f"UART nhận {as_text(ec.get('rx_frames'))}  |  Frame UART lỗi {as_text(ec.get('invalid_frames'))}  |  "
                      f"Độ trễ hai API CYD {as_text(data.get('cyd_ms'),' ms')}  |  Tuổi ảnh {as_text((time.monotonic()-raw['stamp'])*1000,' ms') if raw else 'quá hạn hoặc chưa có'}\n"
                      f"CYD ACK trim {'có' if ack else '—'}  |  ACK:F103 {'có' if ec.get('f103_heartbeat_ack') else '—'}  |  F103 ACK tính năng —  |  {data.get('cyd_error','')}")
        else:
            detail = (f"YOLO {yolo.get('device') or ('Chờ inference' if self.yolo else 'Tắt hiển thị')}  |  "
                      f"Mã cảnh báo {as_text(alert)}  |  Lý do dừng {ec.get('auto_stop_reason') or '—'}")
        pending = data.get('pending')
        last = data.get('last_request')
        msg = self.message or data.get('trim_error') or (f"{pending['feature'].upper()} · Đang chờ CYD ACK" if pending else
                               f"{last['feature'].upper()} · {last['result']}" if last else '')
        rates = (f"FPS JPEG {as_text(raw.get('fps'))}  |  JPEG khác nội dung {as_text(raw.get('distinct_fps'))}"
                 f"  |  FPS làn {as_text(lane.get('processing_fps'))}  |  FPS YOLO {as_text(yolo.get('processing_fps'))}")
        return f'{source}  |  {conn}\n{lights}\n{detail}\n{rates}'+ ('\n'+msg if msg else '')

    def close(self):
        self.feed.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    Operator(root)
    root.mainloop()


if __name__ == '__main__':
    main()
