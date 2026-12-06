import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from configure_wifi import generate


class WiFiConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.settings = self.root / 'settings.json'
        self.header = self.root / 'generated' / 'adas_wifi_config.h'

    def write_settings(self, ssid='ADAS_CAM', password='test-only-123'):
        self.settings.write_text(json.dumps({
            'hotspot_ssid': ssid, 'hotspot_password': password,
        }), encoding='utf-8')

    def test_credentials_with_quotes_backslashes_and_unicode_roundtrip(self):
        ssid = 'ADAS đèn 🚗'
        password = 'test"\\x42-123'
        self.write_settings(ssid, password)
        generate(self.settings, self.header)
        literals = re.findall(r'= "(.*?)";', self.header.read_text(encoding='ascii'))
        decoded = [bytes(int(value, 8) for value in re.findall(r'\\([0-7]{3})', literal))
                   .decode('utf-8') for literal in literals]
        self.assertEqual(decoded, [ssid, password])

    def test_invalid_settings_do_not_replace_working_credentials(self):
        self.write_settings()
        generate(self.settings, self.header)
        before = self.header.read_bytes()
        for ssid, password in [('x' * 33, 'test-only-123'), ('ADAS', 'short'),
                               ('ADAS', 'password\n123'), ('bad\0ssid', 'test-only-123')]:
            with self.subTest(ssid=ssid):
                self.write_settings(ssid, password)
                with self.assertRaises(ValueError):
                    generate(self.settings, self.header)
                self.assertEqual(self.header.read_bytes(), before)

    def test_missing_configuration_fails_without_fallback_password(self):
        with self.assertRaises(ValueError):
            generate(self.settings, self.header)
        self.assertFalse(self.header.exists())

    def test_unchanged_config_does_not_force_recompile_but_change_updates(self):
        self.write_settings()
        generate(self.settings, self.header)
        modified = self.header.stat().st_mtime_ns
        generate(self.settings, self.header)
        self.assertEqual(self.header.stat().st_mtime_ns, modified)
        self.write_settings(password='different-test-123')
        old = self.header.read_bytes()
        generate(self.settings, self.header)
        self.assertNotEqual(old, self.header.read_bytes())


if __name__ == '__main__':
    unittest.main()

