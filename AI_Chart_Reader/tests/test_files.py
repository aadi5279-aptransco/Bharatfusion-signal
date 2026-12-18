"""The extension and setup files: complete, no extra permissions, nothing loaded from the internet, CRLF .bat files."""
import json
import re
import unittest
from pathlib import Path

from engine import config

HOME = Path(__file__).resolve().parent.parent
EXT = HOME / 'extension'
ALLOWED_PERMISSIONS = {'activeTab', 'scripting', 'storage', 'nativeMessaging'}   # nativeMessaging: Engine On only


class ExtensionFileTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((EXT / 'manifest.json').read_text(encoding='utf-8'))

    def test_manifest_points_at_real_files(self):
        m = self.manifest
        self.assertEqual(m['manifest_version'], 3)
        self.assertEqual(m['version'], config.VERSION)
        files = [m['background']['service_worker'], m['action']['default_popup'], m['options_page'],
                 *m['icons'].values(), *m['action']['default_icon'].values()]
        for cs in m['content_scripts']:
            files += cs['js']
        for f in files:
            self.assertTrue((EXT / f).is_file(), f)

    def test_permissions_are_the_minimum(self):
        m = self.manifest
        self.assertEqual(set(m['permissions']), ALLOWED_PERMISSIONS)       # no cookies, tabs, history, webRequest, debugger
        self.assertEqual(m['host_permissions'], ['http://127.0.0.1/*', 'http://localhost/*'])
        self.assertEqual(m['optional_host_permissions'], ['<all_urls>'])  # only if the user asks for it
        for pattern in m['content_scripts'][0]['matches']:
            self.assertTrue(pattern.startswith('https://'), pattern)
        self.assertIn('https://*.tradingview.com/*', m['content_scripts'][0]['matches'])
        self.assertIn('https://kite.zerodha.com/*', m['content_scripts'][0]['matches'])

    def test_no_code_from_the_internet_and_no_html_injection(self):
        for path in EXT.rglob('*'):
            if path.suffix not in ('.js', '.html'):
                continue
            text = path.read_text(encoding='utf-8')
            self.assertNotRegex(text, r'<script[^>]+src=["\']https?:', path.name)
            self.assertNotRegex(text, r'\beval\(|new Function\(', path.name)
            self.assertNotIn('innerHTML', text, path.name)
            self.assertNotRegex(text, r'chrome\.cookies|document\.cookie|localStorage|\.value\b(?!s)', path.name) \
                if path.name in ('content.js', 'background.js') else None

    def test_content_script_never_clicks_or_types(self):
        text = (EXT / 'content.js').read_text(encoding='utf-8')
        self.assertNotRegex(text, r'\.click\(\)|dispatchEvent|\.submit\(|execCommand|\.focus\(\)')

    def test_engine_on_helper_is_tied_to_this_extension(self):
        from tools import native_host, register_native_host as reg
        self.assertIn('key', self.manifest)                               # fixed extension ID on every PC
        self.assertRegex(reg.extension_id(), r'^[a-p]{32}$')
        self.assertEqual(reg.host_manifest()['allowed_origins'], [f'chrome-extension://{reg.extension_id()}/'])
        self.assertIn(f"'{reg.NAME}'", (EXT / 'background.js').read_text(encoding='utf-8'))
        text = (HOME / 'tools' / 'native_host.py').read_text(encoding='utf-8')
        self.assertNotRegex(text, r'taskkill|os\.remove|shutil\.rmtree|unlink|requests\.|https://')  # start/status only
        self.assertEqual(set(native_host.handle({'cmd': 'x'})), {'ok', 'error'})

    def test_engine_port_matches_the_extension_default(self):
        text = (EXT / 'lib' / 'settings.js').read_text(encoding='utf-8')
        self.assertIn(f"'http://127.0.0.1:{config.PORT}'", text)


class SetupFileTests(unittest.TestCase):
    def test_bat_files_use_windows_line_endings(self):
        for name in ('SETUP_CHART_READER.bat', 'START_CHART_READER.bat', 'STOP_CHART_READER.bat', 'RUN_FULL_TEST.bat',
                     'tools/native_host.bat'):
            data = (HOME / name).read_bytes()
            self.assertEqual(data.count(b'\r\n'), data.count(b'\n'), name)
            data.decode('ascii')

    def test_setup_closes_engine_first_then_checks(self):
        text = (HOME / 'SETUP_CHART_READER.bat').read_text(encoding='ascii')
        self.assertLess(text.index('stop_engine.py'), text.index('venv --clear'))
        self.assertIn('requirements.txt', text)
        self.assertIn('unittest discover -s tests', text)
        self.assertIn(r'%CD%\extension', text)
        self.assertIn('engine.main', (HOME / 'START_CHART_READER.bat').read_text(encoding='ascii'))
        self.assertIn('stop_engine.py', (HOME / 'STOP_CHART_READER.bat').read_text(encoding='ascii'))
        self.assertLess(text.index('unittest discover'), text.index('register_native_host.py'))
        self.assertIn('rapidocr_onnxruntime', text)                       # a broken reader install is rebuilt
        req = (HOME / 'requirements.txt').read_text(encoding='utf-8')
        for pkg in ('rapidocr_onnxruntime', 'opencv-python', 'numpy'):
            self.assertIn(pkg, req)
        self.assertIn('tools/native_host.json', (HOME / '.gitignore').read_text(encoding='utf-8'))   # holds a PC path

    def test_folder_stands_alone(self):
        for path in (HOME / 'engine').rglob('*.py'):
            text = path.read_text(encoding='utf-8')
            self.assertNotRegex(text, r'^\s*(from|import)\s+insights\b', path.name)   # nothing from the BharatSignal app
            self.assertNotRegex(text, re.escape('BharatSignal_Fusion_Insights'), path.name)


if __name__ == '__main__':
    unittest.main()
