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


AUDIO_MARKER = '# TOOL03_CYD_LAMP_AUDIO'
LAMP_AUDIO = '''# TOOL03_CYD_LAMP_AUDIO
def _speak_lamp(mode):
    import base64
    import io
    import subprocess
    import wave
    import winsound
    from pathlib import Path

    clip = {'L': 'turn_left', 'R': 'turn_right'}.get(mode)
    if clip:
        project = next((p for p in Path(__file__).resolve().parents if (p/'1_bat_tool').is_dir()), None)
        if project is not None:
            path = project/'firmware'/'ESP32_CYD'/'audio'/'voice'/(clip+'.pcm')
            if path.is_file():
                wav = io.BytesIO()
                with wave.open(wav, 'wb') as stream:
                    stream.setparams((1, 1, 24000, 0, 'NONE', 'not compressed'))
                    stream.writeframes(path.read_bytes())
                winsound.PlaySound(wav.getvalue(), winsound.SND_MEMORY)
                return

    phrase = {'L': 'Xe đang rẽ trái', 'R': 'Xe đang rẽ phải', 'H': 'Xe gặp sự cố'}[mode]
    command = (
        "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$v=$s.GetInstalledVoices() | Where-Object "
        "{$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'vi'} | Select-Object -First 1; "
        "if (!$v) { exit 2 }; $s.SelectVoice($v.VoiceInfo.Name); "
        "$s.SetOutputToDefaultAudioDevice(); "
        "$s.Speak('" + phrase + "'); $s.Dispose()"
    )
    encoded = base64.b64encode(command.encode('utf-16-le')).decode('ascii')
    try:
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
            creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=8,
        )
        if result.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    for pitch in {'L': (620,), 'R': (920,), 'H': (1050, 650, 1050)}[mode]:
        winsound.Beep(pitch, 180)


def _lamp_audio_tick(viewer, data):
    import sys
    import threading

    if sys.platform != 'win32':
        return
    settings = data.get('settings') or {}
    if settings.get('ecu_online') is not True or settings.get('lamp_valid') is not True:
        return
    mode = settings.get('lamp_mode')
    if mode not in ('O', 'L', 'R', 'H') or mode == getattr(viewer, '_lamp_audio_mode', None):
        return
    lock = getattr(viewer, '_lamp_audio_lock', None)
    if lock is None:
        lock = viewer._lamp_audio_lock = threading.Lock()
    with lock:
        viewer._lamp_audio_mode = mode
        viewer._lamp_audio_next = None if mode == 'O' else mode
        if getattr(viewer, '_lamp_audio_running', False) or mode == 'O':
            return
        viewer._lamp_audio_running = True

    def play():
        while True:
            with lock:
                pending = viewer._lamp_audio_next
                viewer._lamp_audio_next = None
                if pending is None:
                    viewer._lamp_audio_running = False
                    return
            try:
                _speak_lamp(pending)
            except (OSError, RuntimeError):
                import logging
                logging.exception('Tool 03 lamp audio failed')

    threading.Thread(target=play, name='tool03-lamp-audio', daemon=True).start()


'''


def update_audio(source, launcher):
    if AUDIO_MARKER in source:
        return source
    source = update(source, launcher)
    if source.count(LAMP_NOTICE) != 1:
        raise ValueError('Khong nhan ra ban thong bao xi-nhan hien tai.')
    source = source.replace(LAMP_NOTICE, LAMP_NOTICE + LAMP_AUDIO, 1)
    data = 'self.data' if launcher == 'tool02_lo_trinh.giam_sat' else 'data'
    anchor = f'        signal = _lamp_notice({data})'
    if source.count(anchor) != 1:
        raise ValueError('Khong tim thay diem cap nhat am bao.')
    updated = source.replace(anchor, f'        _lamp_audio_tick(self, {data})\n{anchor}', 1)
    ast.parse(updated)
    return updated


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
    updated = update_audio(source, active[0])
    if updated == source:
        print('Tool 03 lamp audio already installed.')
        return
    if b'\r\n' in original:
        updated = updated.replace('\n', '\r\n')
    backup = root/'saoluu'/datetime.now().strftime('Tool03_Xi_Nhan_Audio_%Y%m%d_%H%M%S_%f')/path.relative_to(root)
    backup.parent.mkdir(parents=True)
    copy2(path, backup)
    temporary = path.with_suffix('.lamp_notice.tmp')
    try:
        temporary.write_bytes(updated.encode(encoding))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'Tool 03 lamp audio installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
