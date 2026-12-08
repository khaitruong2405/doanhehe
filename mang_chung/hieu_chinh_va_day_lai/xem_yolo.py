"""Giao diện xem ảnh và video YOLO độc lập với Tool 1."""
import tkinter as tk

from .video_test import VideoTest
from fcw.yolo.yolo_panel import YoloPanel


class YoloWindow:
    trang = 'yolo'

    def __init__(self, root):
        self._root = root
        root.title('ADAS · Nhận diện YOLO')
        root.geometry('900x580')
        root.minsize(550, 320)
        self.man_hinh = tk.Frame(root, bg='#14161a')
        self.man_hinh.pack(fill='both', expand=True)
        self.video = None
        self.panel = YoloPanel(root, self.man_hinh, lambda: None)
        self.panel.set_video_action(self.open_video)
        self.panel.show()
        root.protocol('WM_DELETE_WINDOW', self.close)

    def open_video(self):
        if self.video is None:
            self.video = VideoTest(self)
        self.video.open()
        if self.video.capture is not None:
            self.panel.hide()
            self.video.lift()

    def chon_trang(self, mode):
        # VideoTest gọi phương thức này khi đóng video để trả về thư viện ảnh.
        if mode == self.trang:
            self.panel.show()

    def close(self):
        if self.video is not None:
            self.video.close()
        self.panel.close()
        self._root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    YoloWindow(root)
    root.mainloop()
