"""Report the exact conditions that disarm LKA."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARK = '# LKA_SESSION_DIAGNOSTICS_V2'


def change(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Ma nguon khac ban da kiem tra: {old.splitlines()[0].strip()}')
    return source.replace(old, new, 1)


def settings_patch(source):
    source = change(source, "        self.arm_note = 'Core chưa kích hoạt phiên LKA'",
                    "        self.arm_note = 'Core chưa kích hoạt phiên LKA'\n        self.poll_gap_ms = None")
    old_start = source.index("        same_session = (old.get('boot')")
    old_end = source.index("        elif not old['lka']", old_start)
    old = source[old_start:old_end]
    if "self.disarm('Phiên CYD thay đổi, LKA tắt hoặc trạng thái CYD quá hạn')" not in old:
        raise ValueError('Can cai Chan_Doan_Phien_LKA.py truoc.')
    new = '''        gap = now - self.stamp if old else None
        self.poll_gap_ms = round(gap * 1000, 1) if gap is not None else None
        reasons = []
        if old.get('boot') is None:
            reasons.append('Chưa có phiên CYD trước')
        elif old['boot'] != status.get('boot'):
            reasons.append('Mã khởi động CYD thay đổi')
        if gap is not None and not 0 <= gap <= .8:
            reasons.append(f'Khoảng cách hai lần cập nhật {self.poll_gap_ms:g} ms, ngoài ngưỡng 800 ms')
        if old.get('ecu_online') is not True or status.get('ecu_online') is not True:
            reasons.append('F103 chưa online liên tục')
        if not status['lka']:
            reasons.append('CYD báo LKA tắt')
        if status.get('protocol') != VERSION:
            reasons.append('Giao thức LKA không phù hợp')
        if reasons:
            self.disarm(' · '.join(reasons))
'''
    return source[:old_start] + new + source[old_end:]


def service_patch(source):
    return change(source, '                        lka_arm_note=self.settings.arm_note,',
                  '                        lka_arm_note=self.settings.arm_note,\n'
                  '                        lka_poll_gap_ms=self.settings.poll_gap_ms,')


def apply(project):
    core = project/'1_bat_tool'/'adas_core'
    changes = []
    for name, patch in [('settings.py', settings_patch), ('service.py', service_patch)]:
        path = core/name
        raw = path.read_bytes()
        encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8'
        source = raw.decode(encoding).replace('\r\n', '\n')
        if MARK in source:
            continue
        output = patch(source) + f'\n{MARK}\n'
        ast.parse(output, filename=str(path))
        if b'\r\n' in raw:
            output = output.replace('\n', '\r\n')
        changes.append((path, output.encode(encoding)))
    if not changes:
        print('LKA diagnostics already installed.')
        return
    backup = project/'saoluu'/datetime.now().strftime('LKA_Diagnostics_%Y%m%d_%H%M%S_%f')
    backup.mkdir(parents=True)
    for path, _ in changes:
        copy2(path, backup/path.name)
    written = []
    try:
        for path, data in changes:
            tmp = path.with_suffix('.lka_diagnostics.tmp')
            try:
                tmp.write_bytes(data)
                tmp.replace(path)
                written.append(path)
            finally:
                tmp.unlink(missing_ok=True)
    except OSError:
        for path in written:
            copy2(backup/path.name, path)
        raise
    print(f'Detailed LKA diagnostics installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (ValueError, OSError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
