"""Apply the YOLO extraction to the existing Tool 1 outside the archive."""
import ast
from datetime import datetime
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
MARKER = '# TACH_YOLO: YOLO has a separate launcher.'
METHOD = (
    '    def tao_thanh_cong_cu(self):\n'
    f'        {MARKER}\n'
    "        self.ten_trang.pop('yolo', None)\n"
    '        super().tao_thanh_cong_cu()\n\n'
)


def install(tool):
    package = tool / 'hieu_chinh_va_day_lai'
    source = package / 'giao_dien_roi_dong.py'
    for required in (tool / '01_HIEU_CHINH_VA_DAY_LAI.bat', source,
                     package / 'video_test.py', package / 'yolo' / 'yolo_panel.py'):
        if not required.is_file():
            raise ValueError(f'Thiếu file: {required}')

    original = source.read_bytes()
    text = original.decode('utf-8-sig')
    anchor = re.search(r'^class GiaoDienTichHop\(GiaoDienMoi\):\r?\n', text, re.MULTILINE)
    if anchor is None:
        raise ValueError('Chưa nhận ra lớp giao diện Tool 1.')
    if MARKER not in text:
        tree = ast.parse(text)
        app_class = next(node for node in tree.body
                         if isinstance(node, ast.ClassDef) and node.name == 'GiaoDienTichHop')
        if any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and
               node.name == 'tao_thanh_cong_cu' for node in app_class.body):
            raise ValueError('Tool 1 đã sửa riêng thanh công cụ. Cần đối chiếu file hiện tại.')
        ending = '\r\n' if '\r\n' in text else '\n'
        text = text[:anchor.end()] + METHOD.replace('\n', ending) + text[anchor.end():]
    compile(text, str(source), 'exec')

    targets = {
        package / 'xem_yolo.py': (HERE / 'xem_yolo.py').read_bytes(),
        tool / '02_NHAN_DIEN_YOLO.bat': (HERE / '02_NHAN_DIEN_YOLO.bat').read_bytes(),
        source: (b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b'')
                + text.encode('utf-8'),
    }
    backup = tool.parent / 'saoluu' / ('tach_yolo_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    changed = [(path, content) for path, content in targets.items()
               if not path.is_file() or path.read_bytes() != content]
    for path, _ in changed:
        if path.is_file():
            relative = path.relative_to(tool.parent)
            destination = backup / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)

    for path, content in changed:
        temp = path.with_name(path.name + '.tach_yolo.tmp')
        temp.write_bytes(content)
        temp.replace(path)
    print(f'Đã áp dụng tại: {tool}')
    if backup.is_dir():
        print(f'Bản sao lưu: {backup}')


if __name__ == '__main__':
    tool = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parent / '1_bat_tool'
    try:
        install(tool)
    except (OSError, ValueError, SyntaxError) as exc:
        raise SystemExit(str(exc))
