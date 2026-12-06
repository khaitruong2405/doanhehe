"""Use one CYD status request per ADAS Core polling cycle."""
import argparse
import ast
from datetime import datetime
from pathlib import Path
from shutil import copy2

MARK = 'CYD_COMBINED_ADAS_POLL_V1'


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Unexpected source near {old.splitlines()[0].strip()}')
    return source.replace(old, new, 1)


def patch_web(source):
    if 'CYD_LKA_SESSION_V1' not in source:
        raise ValueError('Install the CYD LKA session update first.')
    return replace_once(source, 'adas_json(adas,adas_size,false);',
                        'adas_json(adas,adas_size,true);')


def patch_service(source):
    return replace_once(source, """            endpoint = PATH
            try:
                settings = exchange(host, endpoint)
                endpoint = '/api/car/status'
                telemetry = exchange(host, endpoint)
""", """            endpoint = '/api/car/status'
            try:
                telemetry = exchange(host, endpoint)
                embedded = telemetry.get('adas')
                if (isinstance(embedded, dict) and embedded.get('features_protocol') == 1
                        and embedded.get('protocol') == VERSION
                        and type(embedded.get('lka_generation')) is int
                        and type(embedded.get('boot')) is int
                        and type(embedded.get('revision')) is int):
                    settings = embedded
                else:
                    endpoint = PATH
                    settings = exchange(host, endpoint)
""")


def apply(root):
    patches = (
        ('firmware/ESP32_CYD/main/gateway_web.c', patch_web),
        ('firmware/ESP32_CYD/main/gateway_http.c',
         lambda source: replace_once(source, 'char adas_meta[256],speaker_meta[128];',
                                     'char adas_meta[384],speaker_meta[128];')),
        ('1_bat_tool/adas_core/service.py', patch_service),
    )
    updates = {}
    for name, transform in patches:
        path = root/name
        original = path.read_bytes()
        encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
        source = original.decode(encoding).replace('\r\n', '\n')
        if MARK in source:
            continue
        result = transform(source)
        if path.suffix == '.py':
            result += f'\n# {MARK}\n'
            ast.parse(result, filename=name)
        else:
            result += f'\n/* {MARK} */\n'
        if b'\r\n' in original:
            result = result.replace('\n', '\r\n')
        updates[path] = result.encode(encoding)
    if not updates:
        print('Combined CYD polling already installed.')
        return
    backup = root/'saoluu'/datetime.now().strftime('CYD_Combined_Poll_%Y%m%d_%H%M%S_%f')
    for path in updates:
        saved = backup/path.relative_to(root)
        saved.parent.mkdir(parents=True, exist_ok=True)
        copy2(path, saved)
    written = []
    try:
        for path, result in updates.items():
            temp = path.with_suffix('.combined_poll.tmp')
            try:
                temp.write_bytes(result)
                temp.replace(path)
                written.append(path)
            finally:
                temp.unlink(missing_ok=True)
    except OSError:
        for path in written:
            copy2(backup/path.relative_to(root), path)
        raise
    print(f'Combined CYD polling installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    try:
        apply(parser.parse_args().project.resolve())
    except (OSError, SyntaxError, ValueError) as error:
        parser.exit(1, f'Update stopped: {error}\n')
