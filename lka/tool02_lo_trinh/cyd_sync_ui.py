"""Tool 03 feature controls through the existing local ADAS Core."""
import http.client
import json
import threading
import time
from pathlib import Path
from tkinter import messagebox

from . import gauge

try:
    from adas_core.client import IPC_ERRORS, command, subscribe
    from adas_core.feed import Feed
    from adas_core.settings import can_sync_feature
except ImportError:
    Feed = None
    subscribe = None

FEATURES = ('ldw', 'lka', 'aeb', 'fcw')


# TOOL03_CYD_LAMP_NOTICE
def _lamp_notice(data):
    settings = data.get('settings') or {}
    if settings.get('ecu_online') is not True or settings.get('lamp_valid') is not True:
        return ''
    return {
        'L': 'Xe đang rẽ trái',
        'R': 'Xe đang rẽ phải',
        'H': 'Hazard · Xe gặp sự cố',
    }.get(settings.get('lamp_mode'), '')


# TOOL03_CYD_LAMP_AUDIO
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


class CydSync:
    def __init__(self):
        self.feed = Feed(('lane', 'bev')) if Feed is not None else None
        self.busy = None
        self.message = ''

    @property
    def data(self):
        return self.feed.data if self.feed is not None else {}

    def start_camera(self, stop, frames, messages, direct):
        subscribe(stop, frames, messages, direct)

    def caption(self, key):
        data = self.data
        value = data.get('settings', {}).get(key)
        if self.busy == key or (data.get('pending') or {}).get('feature') == key:
            return 'Chờ ACK'
        if self.feed is not None and not can_sync_feature(data.get('settings', {}), key):
            return 'Chưa đồng bộ F103'
        if type(value) is not bool:
            return 'Chưa đồng bộ'
        return 'Bật' if value else 'Tắt'

    def can_switch(self, key):
        data = self.data
        settings = data.get('settings', {})
        value = settings.get(key)
        return (self.feed is not None and self.busy is None and not data.get('pending')
                and not settings.get('pending')
                and can_sync_feature(settings, key)
                and settings.get('ready') is True and type(value) is bool
                and not (key == 'lka' and not value and data.get('screen')))

    def toggle(self, key, parent):
        if not self.can_switch(key):
            return
        snapshot = self.data['settings']
        desired = not snapshot[key]
        if key == 'lka' and desired and not messagebox.askyesno(
                'LKA sa hình', 'Đã nhả nút TIẾN và xe mô hình đang trong vùng thử trống?',
                parent=parent):
            return
        self.busy = key
        self.message = ''

        def send():
            try:
                command('/feature', feature=key, value=desired,
                        boot=snapshot.get('boot'), revision=snapshot.get('revision'))
            except IPC_ERRORS as error:
                self.message = str(error)
            finally:
                self.busy = None

        threading.Thread(target=send, daemon=True).start()

    def lane_image(self, mode):
        if self.feed is None or self.data.get('screen'):
            return None
        lane = self.feed.data.get('images', {}).get('lane', {})
        if mode == 'LKA':
            pair = self.feed.image('bev', .30)
            if not pair:
                return None
            meta, image = pair
            obs = lane.get('observation', {}) if lane.get('stamp') == meta.get('stamp') else {}
            offset, curve = obs.get('offset'), meta.get('curve')
            deviation = f'{-offset:+.1%}' if offset is not None else '—'
            turn = f'{curve:+.1f} px' if curve is not None else '—'
            reply = self.data.get('ack') or {}
            t_ack = reply.get('trim')
            enabled = self.data.get('settings', {}).get('lka')
            if enabled is not True:
                lka_state = 'OFF' if enabled is False else 'MẤT ĐỒNG BỘ'
            elif not self.data.get('armed'):
                lka_state = 'DISARMED'
            elif reply.get('blocked') is True:
                lka_state = 'BLOCKED'
            elif reply.get('active') is True and reply.get('valid') is True:
                lka_state = 'ACTIVE'
            elif reply.get('enabled') is True and reply.get('valid') is True:
                lka_state = 'READY'
            else:
                lka_state = 'CHỜ ACK / LÀN'
            trim_txt = f'Trim {t_ack:+d}' if isinstance(t_ack, int) else 'Trim —'
            label = f'LKA · {lka_state} · Murtaza BEV · Cong {turn} · Lệch tâm {deviation} · {trim_txt}'
        else:
            pair = self.feed.image('lane', .30)
            if not pair:
                return None
            meta, image = pair
            side = meta.get('observation', {}).get('ldw')
            enabled = self.data.get('settings', {}).get('ldw')
            label = 'LDW · ' + ({'LEFT':'Lệch trái','RIGHT':'Lệch phải','OK':'Trong làn'}.get(side, 'Chưa đủ dữ liệu')
                                if enabled else self.caption('ldw'))
            image = gauge.draw(image, side if enabled else None)
        return {'lane_view': label}, image

    def describe(self):
        _lamp_audio_tick(self, self.data)
        signal = _lamp_notice(self.data)
        detail = self._describe_without_lamp_notice()
        return ' · '.join(part for part in (signal, detail) if part)

    def _describe_without_lamp_notice(self):
        if self.feed is None:
            return 'Đồng bộ CYD: cần ADAS Core'
        data = self.data
        reply = data.get('ack') or {}
        if data.get('armed') and reply.get('active') is True and reply.get('valid') is True and not reply.get('blocked'):
            left, right = reply.get('cyd_cmd_left'), reply.get('cyd_cmd_right')
            trim = reply.get('trim')
            if all(type(value) is int for value in (left, right, trim)):
                return f'CYD ACK · Trim {trim:+d} · PWM yêu cầu trái/phải {left}/{right}'
            return 'CYD ACK · LKA đang hỗ trợ'
        enabled = data.get('settings', {}).get('lka')
        result = (data.get('last_request') or {}).get('result')
        if self.message or data.get('trim_error') or data.get('cyd_error'):
            return self.message or data.get('trim_error') or data['cyd_error']
        if enabled:
            if not data.get('armed'):
                return 'LKA DISARMED · ' + (data.get('lka_arm_note') or 'Chưa cấp quyền')
            if reply.get('blocked') is True:
                return 'LKA BLOCKED · Nhả TIẾN và kiểm tra điều kiện an toàn'
            if reply.get('enabled') is True and reply.get('valid') is True:
                return 'LKA READY · CYD ACK · Chờ TIẾN'
            requested = (data.get('network') or {}).get('trim_requested') or {}
            if requested and not requested.get('valid'):
                return 'LKA · Dữ liệu chưa hợp lệ · kiểm tra làn / tuổi frame / cấu hình'
            return 'LKA · Chờ ACK Assist'
        return result or ''

    def close(self):
        if self.feed is not None:
            self.feed.close()

# TOOL03_AEB_F103_ACK

# ADAS_FEATURE_SYNC_V1
