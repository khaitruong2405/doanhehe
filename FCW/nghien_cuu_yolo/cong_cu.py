    """Collect live camera snapshots and launch an offline YOLO training run."""

import argparse
import csv
from datetime import datetime
import json
from importlib.metadata import version
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / 'data_chay' / 'yolo_dataset'
DEFAULT_DATA = DATASET / 'dataset.yaml'
REFERENCE = ROOT / '1_bat_tool' / 'hieu_chinh_va_day_lai' / 'yolo' / 'Model' / 'autonomous_vehicle.pt'


def capture():
    import tkinter as tk
    from PIL import ImageTk
    from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh

    root = tk.Tk()
    root.title('YOLO · Thu ảnh mẫu từ camera')
    root.geometry('840x600')
    frames, messages = Queue(1), Queue()
    stop = threading.Event()
    session = DATASET / 'inbox' / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    frame = photo = None
    stamp = 0.
    count = 0

    def save():
        nonlocal count
        if frame is None:
            return
        if time.monotonic() - stamp > .5:
            status.configure(text="Chờ khung hình camera mới…")
            return
        session.mkdir(parents=True, exist_ok=True)
        path = session / f'anh_{count + 1:05}.jpg'
        try:
            frame.save(path, quality=95)
        except OSError as exc:
            status.configure(text=f'Lỗi khi lưu: {exc}')
            return
        count += 1
        status.configure(text=f'Đã lưu {count} ảnh · {session.name}')

    def tick():
        nonlocal frame, photo, stamp
        try:
            while True:
                kind, value = messages.get_nowait()
                if kind in ('loi', 'trang_thai'):
                    status.configure(text=str(value))
                elif kind == 'ket_thuc':
                    save_button.configure(state='disabled')
        except Empty:
            pass
        try:
            frame, _, stamp = frames.get_nowait()
        except Empty:
            root.after(45, tick)
            return
        display = frame.copy()
        display.thumbnail((max(1, image.winfo_width()), max(1, image.winfo_height())))
        photo = ImageTk.PhotoImage(display)
        image.configure(image=photo, text='')
        save_button.configure(state='normal')
        root.after(45, tick)

    def close():
        stop.set()
        root.destroy()

    bar = tk.Frame(root, padx=12, pady=8)
    bar.pack(fill='x')
    save_button = tk.Button(bar, text='Lưu ảnh mẫu', command=save, state='disabled')
    save_button.pack(side='left')
    status = tk.Label(bar, text='Đang tìm camera…', anchor='w')
    status.pack(side='left', padx=12)
    image = tk.Label(root, text='Chờ camera', bg='#182230', fg='white')
    image.pack(expand=True, fill='both')
    root.protocol('WM_DELETE_WINDOW', close)
    threading.Thread(target=thu_nhan_hinh_anh, args=(stop, frames, messages), daemon=True).start()
    root.after(45, tick)
    root.mainloop()


def create_dataset(config):
    config = config.resolve()
    config.parent.mkdir(parents=True, exist_ok=True)
    with config.open('x', encoding='utf-8') as file:
        file.write("""path: .
train: images/train
val: images/val
test: images/test
names:
  0: vat_can
""")
    for kind in ('images', 'labels'):
        for split in ('train', 'val', 'test'):
            (config.parent / kind / split).mkdir(parents=True, exist_ok=True)
    print(f'Đã tạo {config}. Sửa names theo các lớp bạn sẽ gán nhãn.')


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def train(args):
    import yaml
    from .du_lieu import check_dataset

    config, summary = check_dataset(args.data)
    model_path = Path(args.model).resolve()
    if not model_path.is_file() or model_path.suffix.lower() != '.pt':
        raise ValueError(f'Chọn file trọng số .pt có sẵn: {model_path}')

    from ultralytics import YOLO

    runs = DATASET / 'runs'
    run_name = datetime.now().strftime('adas_%Y%m%d_%H%M%S_%f')
    run = runs / run_name
    run.mkdir(parents=True)
    used_config = run / 'dataset_used.yaml'
    used_config.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding='utf-8')
    write_json(run / 'dataset_summary.json', summary)
    settings = {
        'pretrained_model': str(model_path), 'dataset': str(args.data.resolve()),
        'epochs': args.epochs, 'imgsz': args.imgsz, 'device': args.device or 'auto',
        'seed': args.seed, 'ultralytics': version('ultralytics'),
    }
    write_json(run / 'run_settings.json', settings)
    print(f'Kết quả phiên chạy: {run}', flush=True)

    model = YOLO(str(model_path))
    model.train(data=str(used_config), epochs=args.epochs, imgsz=args.imgsz,
                device=args.device, seed=args.seed, project=str(runs), name=run_name, exist_ok=True)
    best = Path(model.trainer.save_dir) / 'weights' / 'best.pt'
    if not best.is_file():
        raise ValueError(f'Không có best.pt sau khi huấn luyện: {run}')
    metrics = YOLO(str(best)).val(data=str(used_config), split='test', imgsz=args.imgsz,
                                  device=args.device, project=str(run), name='test')
    report = {
        **settings,
        'best_model': str(best), 'test_split': 'test',
        'precision': float(metrics.box.mp), 'recall': float(metrics.box.mr),
        'mAP50': float(metrics.box.map50), 'mAP50-95': float(metrics.box.map),
    }
    write_json(run / 'test_metrics.json', report)
    with (run / 'test_metrics.csv').open('w', newline='', encoding='utf-8-sig') as output:
        writer = csv.DictWriter(output, fieldnames=report.keys())
        writer.writeheader()
        writer.writerow(report)

    if not args.no_publish:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=runs, delete=False) as output:
                temporary = Path(output.name)
                output.write(best.relative_to(runs).as_posix())
            temporary.replace(runs / 'active_model.txt')
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f'Model và kết quả kiểm thử: {run}')


def menu():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title('ADAS · Công cụ 2 · Huấn luyện YOLO')
    root.geometry('850x570')
    root.minsize(680, 440)
    panel = ttk.Frame(root, padding=16)
    panel.pack(expand=True, fill='both')
    panel.columnconfigure(1, weight=1)
    panel.rowconfigure(5, weight=1)

    data = tk.StringVar(value=str(DEFAULT_DATA))
    model = tk.StringVar(value=str(REFERENCE) if REFERENCE.is_file() else '')
    epochs, size, device = (tk.StringVar(value=value) for value in ('40', '640', ''))
    publish = tk.BooleanVar(value=True)

    def choose(variable, pattern):
        path = filedialog.askopenfilename(filetypes=[pattern, ('Mọi tệp', '*')])
        if path:
            variable.set(path)

    for row, (label, variable, pattern) in enumerate((
        ('Cấu hình dữ liệu', data, ('YOLO YAML', '*.yaml *.yml')),
        ('Trọng số khởi tạo', model, ('YOLO weights', '*.pt')),
    )):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky='w', padx=(0, 10), pady=4)
        ttk.Entry(panel, textvariable=variable).grid(row=row, column=1, sticky='ew', pady=4)
        ttk.Button(panel, text='Chọn…', command=lambda v=variable, p=pattern: choose(v, p)).grid(
            row=row, column=2, padx=(8, 0))

    settings = ttk.Frame(panel)
    settings.grid(row=2, columnspan=3, sticky='w', pady=(10, 4))
    for label, variable in (('Epochs', epochs), ('Kích thước ảnh', size), ('Thiết bị (cpu / 0)', device)):
        ttk.Label(settings, text=label).pack(side='left')
        ttk.Entry(settings, width=7, textvariable=variable).pack(side='left', padx=(5, 15))
    ttk.Checkbutton(panel, text='Dùng best.pt trong Tool 3 sau khi đánh giá thành công',
                    variable=publish).grid(row=3, columnspan=3, sticky='w', pady=4)

    buttons_frame = ttk.Frame(panel)
    buttons_frame.grid(row=4, columnspan=3, sticky='w', pady=(8, 10))
    log = tk.Text(panel, wrap='word', height=14, state='disabled')
    log.grid(row=5, column=0, columnspan=2, sticky='nsew')
    scrollbar = ttk.Scrollbar(panel, command=log.yview)
    scrollbar.grid(row=5, column=2, sticky='nsw')
    log.configure(yscrollcommand=scrollbar.set)
    events = Queue()
    task = None

    def append(text):
        log.configure(state='normal')
        log.insert('end', text)
        log.see('end')
        log.configure(state='disabled')

    def read_output(process):
        with process.stdout:
            for line in process.stdout:
                events.put(line)
        events.put(process.wait())

    def pump():
        nonlocal task
        for _ in range(60):
            try:
                event = events.get_nowait()
            except Empty:
                break
            if isinstance(event, int):
                append('Hoàn thành.\n' if event == 0 else f'Kết thúc với lỗi (mã {event}).\n')
                task = None
                for button in buttons:
                    button.configure(state='normal')
            else:
                append(event)
        root.after(80, pump)

    def start(command):
        nonlocal task
        args = [command]
        if command != 'capture':
            if not data.get().strip():
                messagebox.showerror('Thiếu cấu hình', 'Chọn hoặc nhập đường dẫn tới file dataset.yaml.')
                return
            args.extend(('--data', data.get().strip()))
        if command == 'train':
            if not model.get().strip():
                messagebox.showerror('Thiếu trọng số', 'Chọn file trọng số khởi tạo .pt.')
                return
            args.extend(('--model', model.get().strip(), '--epochs', epochs.get(), '--imgsz', size.get()))
            if device.get().strip():
                args.extend(('--device', device.get().strip()))
            if not publish.get():
                args.append('--no-publish')
        try:
            task = subprocess.Popen([sys.executable, '-X', 'utf8', '-u', '-m', __spec__.name, *args],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding='utf-8', errors='replace')
        except OSError as exc:
            messagebox.showerror('Lỗi khi khởi chạy', str(exc))
            return
        for button in buttons:
            button.configure(state='disabled')
        append('\nĐang chạy…\n')
        threading.Thread(target=read_output, args=(task,), daemon=True).start()

    buttons = []
    for label, command in (('Thu ảnh', 'capture'), ('Tạo bộ dữ liệu mẫu', 'init'),
                           ('Kiểm tra dữ liệu', 'check'), ('Huấn luyện và đánh giá', 'train')):
        button = ttk.Button(buttons_frame, text=label, command=lambda c=command: start(c))
        button.pack(side='left', padx=(0, 7))
        buttons.append(button)

    def close():
        if task is not None:
            messagebox.showinfo('Thao tác đang chạy', 'Đóng cửa sổ thu ảnh hoặc đợi tác vụ hiện tại hoàn thành.')
            return
        root.destroy()

    root.protocol('WM_DELETE_WINDOW', close)
    root.after(80, pump)
    root.mainloop()


def positive_int(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError('Giá trị phải lớn hơn 0.')
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('menu', help='Mở giao diện Tool 2')
    sub.add_parser('capture', help='Thu ảnh trực tiếp từ camera')
    for command, help_text in (('init', 'Tạo cấu trúc bộ dữ liệu'), ('check', 'Kiểm tra ảnh và nhãn')):
        action = sub.add_parser(command, help=help_text)
        action.add_argument('--data', type=Path, default=DEFAULT_DATA)
    training = sub.add_parser('train', help='Huấn luyện và đánh giá trên tập test')
    training.add_argument('--data', type=Path, default=DEFAULT_DATA)
    training.add_argument('--model', required=True, help='Đường dẫn tới tệp .pt khởi tạo')
    training.add_argument('--epochs', type=positive_int, default=40)
    training.add_argument('--imgsz', type=positive_int, default=640)
    training.add_argument('--device', help='Ví dụ 0 hoặc cpu, mặc định do Ultralytics chọn')
    training.add_argument('--seed', type=int, default=0)
    training.add_argument('--no-publish', action='store_true', help='Chỉ lưu kết quả của phiên chạy')
    args = parser.parse_args()
    try:
        if args.command == 'menu':
            menu()
        elif args.command == 'capture':
            capture()
        elif args.command == 'init':
            create_dataset(args.data)
        elif args.command == 'check':
            from .du_lieu import check_dataset
            _, summary = check_dataset(args.data)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            for split, counts in summary.items():
                absent = [name for name, count in counts['boxes_by_class'].items() if count == 0]
                if absent:
                    print(f'{split}: chưa có bbox cho {", ".join(absent)}.')
        else:
            train(args)
    except FileExistsError as exc:
        parser.exit(1, f'Lỗi: File đã tồn tại, chọn đường dẫn mới. {exc.filename}\n')
    except ModuleNotFoundError as exc:
        parser.exit(1, f'Lỗi: Thiếu mô-đun {exc.name}. Xem HUONG_DAN_NHANH_2.md.\n')
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Lỗi: {exc}\n')


if __name__ == '__main__':
    main()
