"""Bộ ảnh trình bày YOLO trong Tool 1."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import unicodedata
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from adas_core.feed import Feed
from .yolo_worker import YoloWorker

BG = '#24272d'
BLUE = '#2563eb'
GROUPS = {'car': 'Ô tô', 'person': 'Người', 'sign': 'Biển báo'}
FOLDERS = {'car': 'oto', 'person': 'nguoi', 'sign': 'bien_bao'}
IMAGE_TYPES = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def label_info(label):
    name = ''.join(c for c in unicodedata.normalize('NFD', label.casefold())
                   if not unicodedata.combining(c)).replace('đ', 'd')
    if name in {'person', 'pedestrian'}:
        return 'person', 'Người', '#ffc96f'
    if name == 'car':
        return 'car', 'Ô tô', '#6be2a1'
    if 'sign' in name or 'bien ' in name or name.startswith(('cam ', 'gioi han')):
        title = 'Biển giới hạn tốc độ' if 'gioi han' in name or 'speed limit' in name else (
            'Biển dừng' if name == 'stop sign' else
            'Biển báo' if name == 'traffic sign' else label)
        return 'sign', title, '#87b9ff'
    return 'other', label, '#dcdde5'


class YoloPanel(tk.Frame):
    def __init__(self, parent, view, camera_frame):
        super().__init__(parent, bg=BG)
        self.view = view
        self.sample_dir = Path(__file__).resolve().parents[2] / 'data_chay' / 'anh_mau_yolo'
        self.worker = None
        self.active = False
        self.expanded = True
        self.group = 'car'
        self.paths = []
        self.index = 0
        self.sample = None
        self.raw = None
        self.last_input = None
        self.sample_version = 0
        self.show_boxes = True
        self.job = None
        self.last_render = None
        self.photo = None

        body = tk.Frame(self, bg='#14161a')
        body.pack(fill='both', expand=True)
        self.sidebar = tk.Frame(body, bg=BG, padx=8, pady=8)
        self.sidebar.pack(side='left', fill='y')
        tk.Label(self.sidebar, text='Nhận diện YOLO', bg=BG, fg='white').pack(anchor='w', pady=(0, 6))
        self.filters = {}
        for key, title in GROUPS.items():
            self.filters[key] = self._button(self.sidebar, title, lambda key=key: self.select(key))
            self.filters[key].pack(fill='x', pady=2)
        self._button(self.sidebar, 'Thêm ảnh…', self.add_images).pack(fill='x', pady=(10, 2))
        self.video_button = self._button(self.sidebar, '+ Thêm video', lambda: None)
        self.video_button.pack(fill='x', pady=2)
        self.video_button.configure(state='disabled')
        self._camera_feed = None
        self.camera_button = self._button(self.sidebar, 'Camera CAM3', self.toggle_camera)
        self.camera_button.pack(fill='x', pady=2)
        self.arrow = self._button(body, '‹', self.toggle_sidebar)
        self.arrow.pack(side='left')
        self.canvas = tk.Canvas(body, bg='#14161a', highlightthickness=0)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.image_item = self.canvas.create_image(0, 0, anchor='center')
        self.message_item = self.canvas.create_text(0, 0, fill='white', text='')
        self.canvas.bind('<Configure>', lambda _: self.render(force=True))

        self.gallery = tk.Frame(self, bg=BG)
        self._button(self.gallery, 'Ảnh trước', lambda: self.move(-1)).pack(side='left', padx=4)
        self.counter = tk.Label(self.gallery, bg=BG, fg='white')
        self.counter.pack(side='left', padx=4)
        self._button(self.gallery, 'Ảnh sau', lambda: self.move(1)).pack(side='left', padx=4)
        self.overlay_button = self._button(self.gallery, 'Ảnh gốc', self.toggle_boxes)
        self.overlay_button.pack(side='right', padx=4)
        self.status = tk.Label(self, bg=BG, fg='#8be3aa', anchor='w', padx=8)
        self.status.pack(side='bottom', fill='x')
        self.select('car')

    @staticmethod
    def _button(parent, title, command):
        return tk.Button(parent, text=title, command=command, bg='#383c45', fg='white',
                         activebackground=BLUE, activeforeground='white', relief='flat', padx=6, pady=4)

    def set_video_action(self, command):
        self.video_button.configure(command=command, state='normal')

    def show(self):
        self.place(in_=self.view, x=0, y=0, relwidth=1, relheight=1)
        self.lift()
        if not self.active:
            self.active = True
            if self.worker is None:
                model = Path(__file__).resolve().parents[2] / 'data_chay' / 'mo_hinh' / 'autonomous_vehicle.pt'
                self.worker = YoloWorker(model)
            self.tick()

    def hide(self):
        self._stop_camera()
        self.active = False
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        self.place_forget()

    def close(self):
        self.hide()
        if self.worker is not None:
            self.worker.stop()

    def toggle_sidebar(self):
        self.expanded = not self.expanded
        if self.expanded:
            self.sidebar.pack(side='left', fill='y', before=self.arrow)
        else:
            self.sidebar.pack_forget()
        self.arrow.configure(text='‹' if self.expanded else '›')

    def select(self, group):
        self._stop_camera()
        self.group = group
        for key, button in self.filters.items():
            button.configure(bg=BLUE if key == group else '#383c45')
        folder = self.sample_dir / FOLDERS[group]
        paths = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_TYPES),
                       key=lambda p: p.name.casefold()) if folder.is_dir() else []
        self.paths = []
        self.sample = self.raw = self.last_input = None
        self.sample_version += 1
        self.gallery.pack_forget()
        if paths:
            self.set_sample(paths, 0)
        self.render(force=True)

    def add_images(self):
        files = filedialog.askopenfilenames(parent=self, filetypes=[('Ảnh', '*.jpg *.jpeg *.png *.bmp *.webp')])
        if not files:
            return
        folder = self.sample_dir / FOLDERS[self.group]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for filename in files:
                source = Path(filename)
                if source.resolve().parent == folder.resolve():
                    continue
                target = folder / source.name
                number = 2
                while target.exists():
                    target = folder / f'{source.stem}_{number}{source.suffix}'
                    number += 1
                shutil.copy2(source, target)
        except OSError as error:
            messagebox.showerror('Thêm ảnh', str(error), parent=self)
        self.select(self.group)

    def set_sample(self, paths, index):
        path = paths[index]
        try:
            with Image.open(path) as image:
                image = ImageOps.exif_transpose(image).convert('RGB')
                image.thumbnail((1920, 1080))
        except (OSError, ValueError) as error:
            messagebox.showerror('Ảnh mẫu', f'Không đọc được {path.name}: {error}', parent=self)
            return
        self.paths, self.index, self.sample = paths, index, image
        self.sample_version += 1
        self.raw = image
        self.show_boxes = True
        self.overlay_button.configure(text='Ảnh gốc')
        self.counter.configure(text=f'{index + 1}/{len(paths)} · {path.name[:26]}')
        self.gallery.pack(side='bottom', fill='x', before=self.status)
        self.render(force=True)

    def move(self, delta):
        if len(self.paths) > 1:
            self.set_sample(self.paths, (self.index + delta) % len(self.paths))

    def toggle_boxes(self):
        self.show_boxes = not self.show_boxes
        self.overlay_button.configure(text='Ảnh gốc' if self.show_boxes else 'Kết quả YOLO')
        self.render(force=True)

    def _stop_camera(self):
        if self._camera_feed is not None:
            self._camera_feed.close()
            self._camera_feed = None
        self.camera_button.configure(text='Camera CAM3', bg='#383c45')

    def toggle_camera(self):
        if self._camera_feed is not None:
            self.select(self.group)
            return
        self._camera_feed = Feed(('raw',))
        self.paths = []
        self.sample = self.raw = self.last_input = None
        self.sample_version += 1
        self.gallery.pack_forget()
        self.camera_button.configure(text='Dừng CAM3', bg=BLUE)

    def tick(self):
        self.job = None
        if not self.active:
            return
        if self._camera_feed is None:
            self.raw = self.sample
        else:
            frame = self._camera_feed.image('raw')
            self.raw = frame[1] if frame else None
            if self.raw is None and self.last_input is not None:
                self.last_input = None
                self.sample_version += 1
        if self.raw is not None and self.raw is not self.last_input:
            self.last_input = self.raw
            source = self.sample_version
            self.worker.submit(np.asarray(self.raw.convert('RGB')), source=source)
        self.render()
        if self._camera_feed is not None:
            if self.raw is None:
                detail = (self._camera_feed.data.get('camera_error') or self._camera_feed.error
                          or 'Đang chờ ảnh từ ADAS Core')
                self.canvas.itemconfigure(self.message_item, text='Đang chờ CAM3')
                self.status.configure(text=detail)
        self.job = self.after(65, self.tick)

    def render(self, force=False):
        snapshot = self.worker.snapshot() if self.worker is not None else None
        source = self.sample_version
        result = snapshot[0] if snapshot else None
        error = snapshot[1] if snapshot else ''
        if result is not None and result[0] != source:
            result = None
        key = (id(self.raw) if result is None or not self.show_boxes else id(result),
               error, self.group, self.show_boxes)
        if key == self.last_render and not force:
            return
        self.last_render = key
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.canvas.coords(self.image_item, w // 2, h // 2)
        self.canvas.coords(self.message_item, w // 2, h // 2)
        if self.raw is None:
            self.canvas.itemconfigure(self.image_item, image='')
            self.canvas.itemconfigure(self.message_item, text=f'Chưa có ảnh {GROUPS[self.group].lower()}')
            self.status.configure(text=error or 'Chọn Thêm ảnh… để chuẩn bị bộ ảnh trình bày')
            return
        frame = Image.fromarray(result[1]) if result is not None and self.show_boxes else self.raw
        shown = ImageOps.contain(frame, (max(1, w), max(1, h)))
        count = 0
        if result is not None and self.show_boxes:
            draw = ImageDraw.Draw(shown)
            try:
                font = ImageFont.truetype('arial.ttf', 13)
            except OSError:
                font = ImageFont.load_default()
            sx, sy = shown.width / frame.width, shown.height / frame.height
            for detection in result[2]:
                group, label, color = label_info(str(detection['label']))
                if group != self.group:
                    continue
                x1, y1, x2, y2 = detection['xyxy']
                x1, x2, y1, y2 = x1*sx, x2*sx, y1*sy, y2*sy
                draw.rectangle((x1,y1,x2,y2), outline=color, width=2)
                text = f"{label} · {detection['conf']:.0%}"
                try:
                    bounds = draw.textbbox((0,0), text, font=font)
                except UnicodeError:
                    text = str(detection['label']).encode('ascii','replace').decode()
                    bounds = draw.textbbox((0,0), text, font=font)
                tw, th = bounds[2] + 8, bounds[3] + 5
                tx, ty = max(0, min(x1, shown.width-tw)), max(0, y1-th)
                draw.rectangle((tx,ty,tx+tw,ty+th), fill=color)
                draw.text((tx+4,ty+1), text, fill='#17201b', font=font)
                count += 1
        self.photo = ImageTk.PhotoImage(shown, master=self.canvas)
        self.canvas.itemconfigure(self.image_item, image=self.photo)
        self.canvas.itemconfigure(self.message_item, text='')
        if not self.show_boxes:
            status = 'Ảnh gốc'
        elif error:
            status = error[:120]
        elif result is None:
            status = 'Đang phân tích ảnh…'
        else:
            status = f'{result[4]} · {result[3]:.0f} ms · {count} đối tượng'
        self.status.configure(text=status)
