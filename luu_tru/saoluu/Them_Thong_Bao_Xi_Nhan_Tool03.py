"""Show the current CYD lamp status on the existing Tool 03."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARKER = '# TOOL03_CYD_LAMP_NOTICE'
LAMP_NOTICE = '''def _lamp_notice(data):
    settings = data.get('settings') or {}
    if settings.get('ecu_online') is not True or settings.get('lamp_valid') is not True:
        return ''
    return {
        'L': 'Xe đang rẽ trái',
        'R': 'Xe đang rẽ phải',
        'H': 'Hazard · Xe gặp sự cố',
    }.get(settings.get('lamp_mode'), '')


'''


def update(source, launcher):
    if MARKER in source:
        return source
    if launcher == 'tool02_lo_trinh.giam_sat':
        target_class = 'CydSync'
        original = '    def describe(self):\n'
        wrapper = '''    def describe(self):
        signal = _lamp_notice(self.data)
        detail = self._describe_without_lamp_notice()
        return ' · '.join(part for part in (signal, detail) if part)

    def _describe_without_lamp_notice(self):
'''
    else:
        target_class = 'Operator'
        original = '    def describe(self, data):\n'
        wrapper = '''    def describe(self, data):
        signal = _lamp_notice(data)
        detail = self._describe_without_lamp_notice(data)
        return f'{signal}\\n{detail}' if signal else detail

    def _describe_without_lamp_notice(self, data):
'''
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == target_class:
            for method in node.body:
                if isinstance(method, ast.FunctionDef) and method.name == 'describe':
                    lines = source.splitlines(keepends=True)
                    if lines[method.lineno-1] == original and not node.decorator_list:
                        lines[method.lineno-1] = wrapper
                        lines[node.lineno-1:node.lineno-1] = [MARKER+'\n', LAMP_NOTICE]
                        result = ''.join(lines)
                        ast.parse(result)
                        return result
    raise ValueError('Khong tim thay ham hien thi trang thai Tool 03 phu hop.')


def apply(root):
    tools = root/'1_bat_tool'
    launcher = (tools/'03_GIAM_SAT_TICH_HOP.bat').read_text(encoding='utf-8-sig')
    targets = {
        'tool02_lo_trinh.giam_sat': 'tool02_lo_trinh/cyd_sync_ui.py',
        'adas_core.operation': 'adas_core/operation.py',
    }
    active = [module for module in targets if module in launcher]
    if len(active) != 1:
        raise ValueError('Khong nhan ra module trong file bat Tool 03.')
    path = tools/targets[active[0]]
    original = path.read_bytes()
    encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
    source = original.decode(encoding).replace('\r\n', '\n')
    updated = update(source, active[0])
    if updated == source:
        print('Tool 03 lamp notifications already installed.')
        return
    if b'\r\n' in original:
        updated = updated.replace('\n', '\r\n')
    backup = root/'saoluu'/datetime.now().strftime('Tool03_Xi_Nhan_%Y%m%d_%H%M%S_%f')/path.relative_to(root)
    backup.parent.mkdir(parents=True)
    copy2(path, backup)
    temporary = path.with_suffix('.lamp_notice.tmp')
    try:
        temporary.write_bytes(updated.encode(encoding))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'Tool 03 lamp notifications installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
