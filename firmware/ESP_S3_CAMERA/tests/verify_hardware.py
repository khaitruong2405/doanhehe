"""Manual hardware check through the existing web receiver; no second S3 stream."""
import argparse
import json
from pathlib import Path
import sys
import time
from urllib.request import ProxyHandler, build_opener

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT.parent / 'web'))
from web import jpeg_frames

OPENER = build_opener(ProxyHandler({}))


def get_json(url):
    with OPENER.open(url, timeout=6) as response:
        return json.loads(response.read(128 * 1024))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=20)
    parser.add_argument('--wait', type=int, default=60)
    args = parser.parse_args()
    base = 'http://127.0.0.1:8080'
    deadline = time.monotonic() + args.wait
    last_error = ''
    while True:
        state = get_json(base + '/api/status')
        if state['camera_online']:
            try:
                with OPENER.open(base + '/video.mjpg', timeout=6) as response:
                    jpeg = next(jpeg_frames(response))
                break
            except OSError as exc:
                last_error = str(exc)
        if time.monotonic() >= deadline:
            raise TimeoutError('Web has no live camera frame: ' + state.get('camera_error', '') + ' ' + last_error)
        time.sleep(2)
    camera = state['camera_url']
    health = get_json(camera + '/health')
    assert health['framework'] == 'ESP-IDF', health.get('firmware')
    assert health['camera_ready'] and health['psram_bytes'] == 8 * 1024 * 1024
    directory = PROJECT / 'build' / 'verification'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'live-camera.jpg').write_bytes(jpeg)
    samples = []
    started = time.monotonic()
    while True:
        state = get_json(base + '/api/status')
        samples.append({
            'elapsed_s': round(time.monotonic() - started, 3),
            'online': state['camera_online'], 'frames': state['frames'],
            'camera_fps': state['fps'], 'frame_age_s': state['frame_age_s'],
            'ai_phase': state['ai']['phase'], 'ai_fps': state['ai'].get('fps'),
            'ai_fresh': state['ai'].get('fresh'),
            'detections': len(state['ai'].get('detections', [])),
        })
        if time.monotonic() - started >= args.seconds:
            break
        time.sleep(1)
    received_fps = (samples[-1]['frames'] - samples[0]['frames']) / (
        samples[-1]['elapsed_s'] - samples[0]['elapsed_s'])
    result = {'health': health, 'health_after': get_json(camera + '/health'),
              'received_fps': round(received_fps, 2), 'samples': samples,
              'sample_jpeg_bytes': len(jpeg), 'all_online': all(s['online'] for s in samples)}
    (directory / 'hardware-check.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    # Never print web settings/password or the full status response.
    print(json.dumps({
        'firmware': health['firmware'], 'camera': camera, 'psram_bytes': health['psram_bytes'],
        'all_online': result['all_online'], 'received_fps': result['received_fps'],
        'last_sample': samples[-1], 'evidence': str(directory),
    }, ensure_ascii=False))
    assert result['all_online'] and received_fps > 0, 'Camera lost frames during verification'


if __name__ == '__main__':
    main()
