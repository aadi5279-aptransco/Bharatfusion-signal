"""The extension and setup files: complete, no extra permissions, nothing loaded from the internet, CRLF .bat files."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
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
        port = re.search(r"'CHART_READER_PORT', '(\d+)'", (HOME / 'engine' / 'config.py').read_text(encoding='utf-8'))[1]
        self.assertIn(f"'http://127.0.0.1:{port}'", text)


class SetupFileTests(unittest.TestCase):
    def test_bat_files_use_windows_line_endings(self):
        for name in ('SETUP_CHART_READER.bat', 'START_CHART_READER.bat', 'STOP_CHART_READER.bat', 'RUN_FULL_TEST.bat',
                     'MAKE_PACKAGE.bat', 'tools/native_host.bat'):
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
        self.assertLess(text.index('check_pc.py'), text.index('stop_engine.py'))        # nothing is changed on an unfit PC
        self.assertLess(text.index('--find-links packages'), text.index('--use-feature=truststore'))     # own files first
        self.assertIn('check_install.py --quick', text)                   # a broken reader install is found and rebuilt
        self.assertIn('--no-deps --ignore-requires-python', text)
        req = (HOME / 'requirements.txt').read_text(encoding='utf-8')
        for pkg in ('rapidocr_onnxruntime', 'opencv-python', 'numpy'):
            self.assertIn(pkg, req)
        self.assertIn('tools/native_host.json', (HOME / '.gitignore').read_text(encoding='utf-8'))   # holds a PC path

    def test_every_package_is_listed_with_its_exact_version(self):
        """29 Dec 2026: on Python 3.13 and 3.14 pip refused one package, installed none, and the engine stopped with
        "No module named 'uvicorn'". The list is now installed as it is, so it has to be complete."""
        from importlib.metadata import PackageNotFoundError, requires
        from packaging.requirements import Requirement
        from tools import check_install as ci
        want = ci.wanted()
        lines = [l for l in (HOME / 'requirements.txt').read_text(encoding='utf-8').splitlines() if l and l[0] != '#']
        self.assertEqual(len(want), len(lines), 'a line without an exact version')
        plain = lambda n: re.sub(r'[-_.]+', '-', n).lower()
        have = {plain(n) for n in want}
        for name in want:
            try:
                needs = requires(name) or []
            except PackageNotFoundError:
                continue
            for r in map(Requirement, needs):
                if r.marker is None or r.marker.evaluate({'extra': ''}):
                    self.assertIn(plain(r.name), have, f'{name} needs {r.name}')

    def test_the_checks_name_what_is_wrong(self):
        from tools import check_install as ci, check_pc as pc
        for v in ((3, 11), (3, 12), (3, 13), (3, 14)):
            self.assertIsNone(pc.python_problem(v, 'win-amd64'))
        self.assertIn('Python 3.15 does not fit', pc.python_problem((3, 15), 'win-amd64'))
        self.assertIn('Python 3.10 does not fit', pc.python_problem((3, 10), 'win-amd64'))
        self.assertIn('64-bit', pc.python_problem((3, 11), 'win32'))
        self.assertEqual(pc.missing_files(), [])
        with tempfile.TemporaryDirectory() as tmp:
            deep = Path(tmp) / ('x' * 60) / ('y' * 60)
            deep.mkdir(parents=True)
            said = ' '.join(pc.problems(deep))
        self.assertIn('not complete', said)
        self.assertIn('too long', said)
        self.assertEqual(ci.package_problems({'no-such-package': '1.0'}), ['no-such-package 1.0 is not installed'])
        self.assertIn('no_such_module does not load', ci.load_problems(('no_such_module',))[0])

    def test_engine_says_when_the_setup_is_not_finished(self):
        code = ("import sys\nsys.modules['uvicorn'] = None\nfrom engine import main as m\n"
                "m.port_in_use = lambda *a: False\nsys.exit(m.main())")
        r = subprocess.run([sys.executable, '-c', code], cwd=HOME, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 3)
        self.assertIn('SETUP_CHART_READER.bat', r.stdout)
        self.assertNotIn('Traceback', r.stdout + r.stderr)

    def test_start_and_stop_never_use_a_proxy(self):
        """Found on 29 Dec 2026: with an office proxy set, the setup and Engine On asked the proxy for this PC's engine."""
        for name in ('native_host.py', 'stop_engine.py'):
            self.assertNotIn('urlopen(', (HOME / 'tools' / name).read_text(encoding='utf-8'), name)

        class Ping(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"app": "AI Chart Reader"}')

            def log_message(self, *args):
                pass
        server = HTTPServer(('127.0.0.1', 0), Ping)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            r = subprocess.run([sys.executable, '-c', f'from tools import native_host as n; print(n.ping({server.server_port}, 5))'],
                               cwd=HOME, env=dict(os.environ, HTTP_PROXY='http://127.0.0.1:9', http_proxy='http://127.0.0.1:9'),
                               capture_output=True, text=True, timeout=60)
        finally:
            server.shutdown()
            server.server_close()
        self.assertIn('AI Chart Reader', r.stdout, r.stderr)

    def test_the_package_for_another_pc_is_complete_and_private(self):
        from tools import make_package as mp
        from tools.check_pc import NEEDED
        inside = {p.relative_to(HOME).as_posix() for p in mp.files()}
        for name in (*NEEDED, 'SETUP_CHART_READER.bat', 'README.md', 'AI_Chart_Reader_User_Manual.pdf',
                     'AI_Chart_Reader_Install_Guide.pdf'):
            self.assertIn(name, inside)
        for name in inside:
            self.assertNotRegex(name, r'^data/|^out/|\.venv|native_host\.json|__pycache__|\.env|\.sqlite')
        a, b = Path('numpy-2.4.6-cp311-cp311-win_amd64.whl'), Path('opencv_python-5.1.0-cp37-abi3-win_amd64.whl')
        self.assertTrue(mp.fits(a, '3.11') and mp.fits(b, '3.14') and mp.fits(Path('six-1.17.0-py2.py3-none-any.whl'), '3.12'))
        self.assertFalse(mp.fits(a, '3.12') or mp.fits(Path('x-1-cp311-cp311-win32.whl'), '3.11'))

    def test_folder_stands_alone(self):
        for path in (HOME / 'engine').rglob('*.py'):
            text = path.read_text(encoding='utf-8')
            self.assertNotRegex(text, r'^\s*(from|import)\s+insights\b', path.name)   # nothing from the BharatSignal app
            self.assertNotRegex(text, re.escape('BharatSignal_Fusion_Insights'), path.name)


if __name__ == '__main__':
    unittest.main()
