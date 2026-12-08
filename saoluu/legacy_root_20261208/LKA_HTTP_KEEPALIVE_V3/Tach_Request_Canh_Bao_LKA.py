"""Keep voice and LDW HTTP requests out of the LKA polling loop."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARK = '# LKA_VOICE_WORKER_V1'


def change(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Ma nguon khac ban da kiem tra: {old.splitlines()[0].strip()}')
    return source.replace(old, new, 1)


def service_patch(source):
    source = change(source, '        self.voice = VoiceBridge()',
                    '        self.voice = VoiceBridge()\n        self.voice_jobs = Queue(1)')
    source = change(source, 'self.perception, self.cyd, self.yolo_loop):',
                    'self.perception, self.cyd, self.voice_loop, self.yolo_loop):')
    source = change(source, '            self.send_guidance(host, token)\n            self.stop.wait(.10)',
                    '            self.send_guidance(host, token)\n'
                    '            if token:\n                latest(self.voice_jobs, (host, token))\n'
                    '            self.stop.wait(.10)')
    start = source.index('        if token:\n            if not test:\n                self.voice.publish', source.index('    def send_guidance'))
    end = source.index('    def yolo_loop', start)
    source = source[:start] + """    def voice_loop(self):
        while not self.stop.is_set():
            try:
                host, token = self.voice_jobs.get(timeout=.2)
            except Empty:
                continue
            snapshot = self.voice_snapshot(host)
            if snapshot is None:
                continue
            raw_stamp, lane, now, ldw_enabled = snapshot
            lane_stamp = lane.get('stamp', 0.)
            obs = lane.get('observation') if 0 <= now-lane_stamp <= LANE_TTL else None
            self.voice.publish(host, raw_stamp, lane_stamp, obs)
            if not ldw_enabled:
                continue
            # Recheck after observation HTTP, which may have blocked.
            snapshot = self.voice_snapshot(host)
            if snapshot is None or not snapshot[3]:
                continue
            _, lane, now, _ = snapshot
            age = now - lane.get('stamp', 0.)
            fresh = 0 <= age <= LANE_TTL
            obs = lane.get('observation', {})
            self.ldw_sequence += 1
            try:
                exchange(host, '/api/voice', dict(protocol=1, action='ldw',
                         client_id=self.ldw_client, sequence=self.ldw_sequence,
                         state=obs.get('ldw', 'LOST') if fresh else 'LOST',
                         observed_age_ms=round(age*1000) if fresh else 0), token)
            except ERRORS as error:
                with self.lock:
                    self.ldw_error = str(error)
            else:
                with self.lock:
                    self.ldw_error = ''

    def voice_snapshot(self, host):
        with self.lock:
            now = time.monotonic()
            if (self.stop.is_set() or self.screen or host != self.devices.get('cyd_ip')
                    or not 0 <= now-self.cyd_at <= .8):
                return None
            raw = self.images.get('raw', ({}, None))[0]
            lane = self.images.get('lane', ({}, None))[0]
            return raw.get('stamp', 0.), lane, now, self.settings.data.get('ldw') is True

""" + source[end:]
    return source


def apply(project):
    core = project/'1_bat_tool'/'adas_core'
    changes = []
    for name, patch in [('service.py', service_patch)]:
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
        print('Voice worker already installed.')
        return
    backup = project/'saoluu'/datetime.now().strftime('LKA_Voice_Worker_%Y%m%d_%H%M%S_%f')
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
    print(f'Voice worker installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (ValueError, OSError, SyntaxError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
