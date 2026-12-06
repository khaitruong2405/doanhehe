"""Add read-only LKA diagnostics to the current ADAS Core."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARK = '# LKA_SESSION_DIAGNOSTICS_V1'


def change(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Ma nguon khac ban da kiem tra: {old.splitlines()[0].strip()}')
    return source.replace(old, new, 1)


def settings_patch(s):
    s = change(s, '        self.arm = False\n\n    def finish', '''        self.arm = False
        self.arm_note = 'Core chưa kích hoạt phiên LKA'

    def disarm(self, reason):
        if self.arm:
            self.arm_note = reason
        self.arm = False

    def finish''')
    s = change(s, '    def invalidate(self):\n        self.data', '    def invalidate(self, reason="Mất đồng bộ CYD"):\n        self.data')
    s = change(s, '        self.stamp = 0.\n        self.arm = False\n        if self.pending:',
               '        self.stamp = 0.\n        self.disarm(reason)\n        if self.pending:')
    s = change(s, "            self.arm = False\n        elif not old['lka']", "            self.disarm('Phiên CYD thay đổi, LKA tắt hoặc trạng thái CYD quá hạn')\n        elif not old['lka']")
    s = change(s, "            self.arm = False\n        self.data = status", "            self.disarm('Mã phiên LKA thay đổi')\n        self.data = status")
    return change(s, "                self.arm = p['value'] and status.get('ecu_online') is True",
                  """                self.arm = p['value'] and status.get('ecu_online') is True
                self.arm_note = 'Đã nhận đúng ACK bật LKA' if self.arm else 'Đã nhận ACK tắt LKA'""")


def service_patch(s):
    s = change(s, '        self.settings = Settings()', "        self.settings = Settings()\n        self.lka_last_poll_error = ''")
    s = change(s, '                                self.settings.invalidate()',
               "                                self.settings.invalidate('Địa chỉ CYD thay đổi')")
    s = change(s, "            try:\n                settings = exchange(host, PATH)\n                telemetry = exchange(host, '/api/car/status')",
               """            endpoint = PATH
            try:
                settings = exchange(host, endpoint)
                endpoint = '/api/car/status'
                telemetry = exchange(host, endpoint)""")
    s = change(s, '                    self.settings.invalidate()\n                    self.telemetry = {}',
               """                    self.lka_last_poll_error = f'{endpoint}: {error}'
                    self.settings.invalidate(f'Mất dữ liệu CYD tại {self.lka_last_poll_error}')
                    self.telemetry = {}""")
    for old, new in (
        ('                        self.settings.arm = False\n                config_checked', "                        self.settings.disarm('Cấu hình Murtaza thay đổi')\n                config_checked"),
        ("                    self.settings.arm = False\n                self.telemetry,", "                    self.settings.disarm('Lệnh tiến khác 0 hoặc không có lúc kích hoạt')\n                self.telemetry,"),
        ("                self.settings.arm = False\n            test = self.screen", "                self.settings.disarm('Khung CAM3 quá hạn hoặc chưa có ảnh')\n            test = self.screen"),
        ("                    self.settings.arm = False\n                    self.trim_error = str(error)", "                    self.settings.disarm(f'Lỗi phản hồi hiệu chỉnh từ CYD: {error}')\n                    self.trim_error = str(error)"),
        ("                self.settings.arm = False\n                self.screen = value", "                self.settings.disarm('Đổi chế độ camera')\n                self.screen = value"),
    ):
        s = change(s, old, new)
    return change(s, '                        armed=self.settings.arm and connected, screen=self.screen,',
                  '''                        armed=self.settings.arm and connected, screen=self.screen,
                        lka_arm_note=self.settings.arm_note,
                        lka_last_poll_error=self.lka_last_poll_error,''')
    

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
    print(f'LKA diagnostics installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (ValueError, OSError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
