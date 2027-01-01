"""START.bat (tools/start_app.py): one copy of the app, the page only when it answers, and the reason when it does not start."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT/'tools'))
import start_app as SA                                     # noqa: E402

APP = """
import sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
open(sys.argv[2], 'a').write('x')
time.sleep(1)
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'<title>%s</title>')
    def log_message(self, *a): pass
HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
"""


def free():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@unittest.skipUnless(sys.platform == 'win32', 'START.bat is for Windows')
class StartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root, self.port, self.said, self.shown, self.started = Path(self.tmp.name), free(), [], [], []
        real = SA.launch

        def launch(*a, **k):
            p = real(*a, **k)
            self.started.append(p)
            return p
        SA.launch = launch
        self.addCleanup(setattr, SA, 'launch', real)
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in self.started])

    def go(self, name='BharatSignal', code=None, seconds=20.):
        script = self.root/'app.py'
        script.write_text(code or APP % name, 'utf-8')
        return SA.start(self.port, self.root, [sys.executable, str(script), str(self.port), str(self.root/'count')], show=self.shown.append,
                        out=lambda *a, **k: self.said.append(' '.join(map(str, a))), seconds=seconds)

    def test_it_starts_opens_the_page_when_ready_and_never_twice(self):
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.go(), 0)                     # a second double-click later
        self.assertEqual((len(self.started), len(self.shown), (self.root/'count').read_text()), (1, 2, 'x'))
        self.assertIn('already running', ' '.join(self.said))

    def test_two_quick_double_clicks_start_one_app(self):
        got = []
        jobs = [threading.Thread(target=lambda: got.append(self.go())) for _ in range(2)]
        for j in jobs:
            j.start()
            time.sleep(.2)
        for j in jobs:
            j.join()
        self.assertEqual((got, len(self.started), (self.root/'count').read_text()), ([0, 0], 1, 'x'))

    def test_the_reason_is_shown_when_it_does_not_start(self):
        self.assertEqual(self.go(code="print('No module named flask')\nraise SystemExit(1)"), 1)
        self.assertEqual(self.shown, [])
        self.assertIn('No module named flask', '\n'.join(self.said))

    def test_another_program_on_the_port_is_not_taken_for_the_app(self):
        other = self.root/'other.py'
        other.write_text(APP % 'Something else', 'utf-8')
        p = subprocess.Popen([sys.executable, str(other), str(self.port), str(self.root/'other')])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        end = time.monotonic()+10
        while not SA.taken(self.port) and time.monotonic() < end:
            time.sleep(.1)
        self.assertEqual(self.go(seconds=2.), 1)
        self.assertEqual((self.started, self.shown), ([], []))

    def test_the_files(self):
        bat = (PROJECT/'START.bat').read_bytes()
        self.assertEqual(bat.count(b'\n'), bat.count(b'\r\n'))
        self.assertIn(b'tools\\start_app.py', bat)
        self.assertIn(b'app.py', (PROJECT/'START_OLD_SCANNER.bat').read_bytes())
        self.assertIn(b'START.bat', (PROJECT/'SETUP_ON_THIS_PC.bat').read_bytes())
        self.assertIn('BharatSignal', (PROJECT/'web'/'index.html').read_text('utf-8'))


if __name__ == '__main__':
    unittest.main()
