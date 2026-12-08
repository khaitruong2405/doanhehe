"""Connect Tool 01 and Tool 02 to the existing ADAS Core camera."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Unexpected source near {old.splitlines()[0]!r}')
    return source.replace(old, new, 1)


def tool01(source):
    if ('target=receive_shared' in source or
            'from adas_core.client import subscribe as thu_nhan_hinh_anh' in source):
        return source
    return replace_once(
        source,
        'from hieu_chinh_va_day_lai.hinh_anh.thu_nhan_hinh_anh import thu_nhan_hinh_anh',
        'from adas_core.client import subscribe as thu_nhan_hinh_anh',
    )


def tool02(source):
    if 'from adas_core.feed import Feed' in source and 'VideoCapture(0)' not in source:
        return source
    if 'VideoCapture(0)' not in source:
        raise ValueError('Unrecognized Tool 02 camera source')
    source = replace_once(source, 'from .yolo_worker import YoloWorker',
                          'from adas_core.feed import Feed\nfrom .yolo_worker import YoloWorker')
    source = replace_once(source, '''try:
    import cv2
except ImportError:
    cv2 = None
''', '')
    source = source.replace('        self._cam_cap = None\n', '        self._camera_feed = None\n', 1)
    start = source.index('    def _stop_camera(self):')
    end = source.index('    def tick(self):', start)
    source = source[:start] + '''    def _stop_camera(self):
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

''' + source[end:]
    source = replace_once(source, '''        if self._cam_cap is not None:
            ok, frame = self._cam_cap.read()
            if ok and frame is not None:
                self.sample = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        self.raw = self.sample
''', '''        if self._camera_feed is None:
            self.raw = self.sample
        else:
            frame = self._camera_feed.image('raw')
            self.raw = frame[1] if frame else None
            if self.raw is None and self.last_input is not None:
                self.last_input = None
                self.sample_version += 1
''')
    source = replace_once(source, '        self.render()\n        self.job = self.after(65, self.tick)',
                          '''        self.render()
        if self._camera_feed is not None:
            if self.raw is None:
                detail = (self._camera_feed.data.get('camera_error') or self._camera_feed.error
                          or 'Đang chờ ảnh từ ADAS Core')
                self.canvas.itemconfigure(self.message_item, text='Đang chờ CAM3')
                self.status.configure(text=detail)
        self.job = self.after(65, self.tick)''')
    return source.replace("'Camera trực tiếp', self.toggle_camera", "'Camera CAM3', self.toggle_camera")


def apply(project):
    tools = project/'1_bat_tool'
    for required in ('adas_core/service.py', 'adas_core/client.py', 'adas_core/feed.py',
                     '01_HIEU_CHINH_VA_DAY_LAI.bat', '02_NHAN_DIEN_YOLO.bat'):
        if not (tools/required).is_file():
            raise ValueError(f'Missing 1_bat_tool/{required}')
    updates = {}
    for name, transform in (
        ('hieu_chinh_va_day_lai/giao_dien.py', tool01),
        ('hieu_chinh_va_day_lai/yolo/yolo_panel.py', tool02),
    ):
        path = tools/name
        original = path.read_bytes()
        encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
        text = transform(original.decode(encoding).replace('\r\n', '\n'))
        ast.parse(text, filename=str(path))
        if b'\r\n' in original:
            text = text.replace('\n', '\r\n')
        data = text.encode(encoding)
        if data != original:
            updates[path] = data
    if not updates:
        print('Tool 01 and Tool 02 already use ADAS Core.')
        return
    backup = project/'saoluu'/datetime.now().strftime('Camera_Tool_01_02_%Y%m%d_%H%M%S_%f')
    changed = []
    for path in updates:
        saved = backup/path.relative_to(project)
        saved.parent.mkdir(parents=True, exist_ok=True)
        copy2(path, saved)
    try:
        for path, data in updates.items():
            temporary = path.with_suffix('.camera_update.tmp')
            try:
                temporary.write_bytes(data)
                temporary.replace(path)
                changed.append(path)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError:
        for path in changed:
            copy2(backup/path.relative_to(project), path)
        raise
    print(f'Tool 01 and Tool 02 updated. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (ValueError, OSError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
