"""Tool 01: calibration and teaching-data capture; no autonomous driving UI."""
import tkinter as tk
from lwd.giao_dien_roi_dong import GiaoDienTichHop


class TeachingUI(GiaoDienTichHop):
    def __init__(self,root):
        super().__init__(root)
        root.title('TOOL 01 — DẠY VÀ HIỆU CHỈNH')
        for child in self._title.winfo_children():
            if isinstance(child,tk.Label):child.configure(text='TOOL 01 — DẠY VÀ HIỆU CHỈNH')
        self.nut_trang['loc'].pack_forget()
        self._simulation_button.pack_forget();self._yolo_btn.place_forget();self._yolo_lbl.place_forget()
        for key in ('odo','reset_odo'):
            self._metric_buttons[key].pack_forget()
        self._side['dong'].pack_forget()
        bar=tk.Frame(root,bg='#a6a6a6');bar.pack(fill='x',before=self.man_hinh)
        tk.Label(bar,text='DẠY DỮ LIỆU',bg='#a6a6a6',fg='#171717',font=('Segoe UI',9,'bold')).pack(side='left',padx=10)
        for title,action in [('Ghi',self.record),('Dừng và lưu',self._stop_record),('Thư mục',self._open_record),('Mask thân xe',self._open_body)]:
            tk.Button(bar,text=title,command=action,bg='#bcbcbc',fg='#171717',relief='flat',padx=10).pack(side='left',padx=2,pady=3)
        self.record_status=tk.Label(bar,text='Chưa ghi',bg='#a6a6a6',fg='#171717');self.record_status.pack(side='right',padx=10)
        root.after(250,self.update_record_status)

    def record(self):
        self.chon_trang('day_lai');self._start_record()

    def update_record_status(self):
        rec=self._recorder
        text='Chưa ghi'
        if rec is not None:
            text=('Lỗi: '+rec.error) if rec.error else f'{"Đã lưu" if rec.closed.is_set() else "Đang lưu" if rec.stop_event.is_set() else "Đang ghi"}: {rec.count} ảnh'
        self.record_status.configure(text=text)
        self._root.after(250,self.update_record_status)


def main():
    import cv2
    cv2.setNumThreads(1);root=tk.Tk();TeachingUI(root);root.mainloop()


if __name__=='__main__':main()
