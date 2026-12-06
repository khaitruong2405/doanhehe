"""Generate private firmware Wi-Fi settings from the adjacent web project."""
import json
from pathlib import Path


def cpp_string(value):
    # UTF-8 bytes with fixed-width octal escapes are safe even beside digits.
    return '"' + ''.join('\\%03o' % byte for byte in value.encode('utf-8')) + '"'


def generate(settings_path, output_path):
    settings_path, output_path = Path(settings_path), Path(output_path)
    try:
        settings = json.loads(settings_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise ValueError('Cannot read config/wifi.bootstrap.json. Run tools/wifi_tool.py first.') from None
    if not isinstance(settings, dict):
        raise ValueError('Web settings must be a JSON object.')
    ssid = settings.get('hotspot_ssid')
    password = settings.get('hotspot_password')
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32 or '\0' in ssid:
        raise ValueError('Invalid hotspot SSID in web settings.')
    if (not isinstance(password, str) or not 8 <= len(password) <= 63
            or not password.isascii() or any(ord(c) < 32 or ord(c) > 126 for c in password)):
        raise ValueError('Hotspot password must contain 8-63 printable ASCII characters.')
    header = ('// Generated locally. Contains Wi-Fi credentials; do not share.\n'
              '#pragma once\n'
              f'static const char ADAS_WIFI_SSID[] = {cpp_string(ssid)};\n'
              f'static const char ADAS_WIFI_PASSWORD[] = {cpp_string(password)};\n')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not output_path.exists() or output_path.read_text(encoding='ascii') != header:
        temporary = output_path.with_suffix('.tmp')
        temporary.write_text(header, encoding='ascii')
        temporary.replace(output_path)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--settings', required=True)
    parser.add_argument('--output', required=True)
    arguments = parser.parse_args()
    try:
        generate(arguments.settings, arguments.output)
    except ValueError as exc:
        parser.exit(1, str(exc) + '\n')
    print('ADAS Wi-Fi configuration generated successfully.')

