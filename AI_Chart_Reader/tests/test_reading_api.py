"""The background reader and the reading routes, the Engine Off route, and the Engine On helper (native messaging)."""
import io
import json
import tempfile
import threading
import time
import unittest
import warnings

warnings.filterwarnings('ignore', category=DeprecationWarning)

from fastapi.testclient import TestClient  # noqa: E402

from chartgen import random_candles, render  # noqa: E402
from engine.app import create_app  # noqa: E402
from engine.store import Store  # noqa: E402
from engine.worker import ReadingWorker  # noqa: E402
from tools import native_host  # noqa: E402

EXT = {'X-Chart-Reader': '1', 'Origin': 'chrome-extension://abcdefghijklmnop'}


def meta(symbol='NIFTY', interval='5', reason='manual'):
    return {'source_id': 'abc123:7', 'reason': reason, 'capture_s': 5,
            'page': {'host': 'in.tradingview.com', 'path': '/chart/x/', 'query': {}, 'title': f'{symbol} 24,000'},
            'texts': {'symbol_text': symbol, 'interval_text': interval},
            'chart': {'library': 'TradingView', 'method': 'auto', 'region': {'x': 0, 'y': 0, 'w': 900, 'h': 500}}}


class ReadingApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.stops = []
        self.app = create_app(self.tmp.name, on_exit=lambda: self.stops.append(1))
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8777', client=('127.0.0.1', 50000))
        self.worker = self.app.state.worker

    def tearDown(self):
        self.worker.stop()
        self.client.close()
        self.tmp.cleanup()

    def send(self, picture, m=None):
        return self.client.post('/api/capture', headers=EXT, data={'meta': json.dumps(m or meta())},
                                files={'image': ('chart.png', picture, 'image/png')})

    def test_new_picture_is_read_in_the_background(self):
        data, truth = render(random_candles(120, seed=3))
        r = self.send(data).json()
        self.assertTrue(r['reading_queued'])
        self.assertTrue(self.worker.wait_idle(60))
        got = self.client.get(f"/api/frames/{r['frame_id']}/reading").json()['reading']
        self.assertEqual(got['status'], 'READ')
        self.assertEqual(got['frame_id'], r['frame_id'])
        self.assertAlmostEqual(got['current_price']['value'], round(truth['current'], 2), places=2)
        latest = self.client.get('/api/readings/latest', params={'chart_key': r['chart_key']}).json()['reading']
        self.assertEqual(latest['frame_id'], r['frame_id'])
        chart = self.client.get('/api/status').json()['charts'][0]
        self.assertEqual(chart['reading']['candles'], got['candles']['count'])
        self.assertEqual(chart['reading']['current_price'], got['current_price']['value'])

    def test_same_picture_is_not_read_twice(self):
        data, _ = render(random_candles(80, seed=4))
        self.send(data)
        self.assertTrue(self.worker.wait_idle(60))
        again = self.send(data, meta(reason='timer')).json()
        self.assertTrue(again['duplicate'])
        self.assertFalse(again['reading_queued'])
        self.assertEqual(self.client.get(f"/api/frames/{again['frame_id']}/reading").status_code, 404)

    def test_unreadable_picture_says_data_insufficient(self):
        from helpers import make_png
        r = self.send(make_png(400, 200)).json()
        self.assertTrue(self.worker.wait_idle(60))
        got = self.client.get(f"/api/frames/{r['frame_id']}/reading").json()['reading']
        self.assertEqual(got['status'], 'DATA INSUFFICIENT')
        self.assertTrue(got['reason'])

    def test_off_switch(self):
        self.assertEqual(self.client.post('/api/stop', headers=EXT, json={}).json()['status'], 'stopping')
        own_page = {'X-Chart-Reader': '1', 'Origin': 'http://127.0.0.1:8777'}
        self.assertEqual(self.client.post('/api/stop', headers=own_page, json={}).status_code, 200)
        self.assertEqual(len(self.stops), 2)
        for bad in ({'X-Chart-Reader': '1', 'Origin': 'https://evil.example'}, {'Origin': 'http://127.0.0.1:8777'},
                    {'X-Chart-Reader': '1', 'Origin': 'http://localhost:9999'}):
            self.assertEqual(self.client.post('/api/stop', headers=bad, json={}).status_code, 403, bad)
        self.assertEqual(len(self.stops), 2)
        # the engine's own page may only use the Off route, nothing else
        self.assertEqual(self.client.post('/api/heartbeat', headers=own_page,
                                          json={'source_id': 'a:1', 'state': 'paused'}).status_code, 403)

    def test_no_off_switch_without_a_stop_callback(self):
        app = create_app(self.tmp.name + '/b', worker=False)
        with TestClient(app, base_url='http://127.0.0.1:8777', client=('127.0.0.1', 50000)) as c:
            self.assertEqual(c.post('/api/stop', headers=EXT, json={}).status_code, 409)
            self.assertFalse(c.get('/api/ping').json()['reads_pictures'])


class WorkerTests(unittest.TestCase):
    def test_newer_picture_of_a_chart_replaces_one_still_waiting(self):
        tmp = tempfile.TemporaryDirectory()
        store = Store(tmp.name)
        gate = threading.Event()
        seen = []

        def slow_read(data, parsed, meta):
            gate.wait(5)
            seen.append(data)
            return {'status': 'READ', 'confidence': 50}

        w = ReadingWorker(store, read=slow_read)
        w.submit(1, 'A|5m', b'first', {}, {})
        time.sleep(0.2)                                   # 'first' is being read now
        w.submit(2, 'A|5m', b'second', {}, {})
        w.submit(3, 'A|5m', b'third', {}, {})             # replaces 'second'
        w.submit(4, 'B|5m', b'other chart', {}, {})
        gate.set()
        self.assertTrue(w.wait_idle(10))
        self.assertEqual(seen, [b'first', b'third', b'other chart'])
        self.assertEqual(w.state()['skipped_for_newer'], 1)
        w.stop()
        tmp.cleanup()

    def test_a_failing_read_is_recorded_not_fatal(self):
        tmp = tempfile.TemporaryDirectory()
        store = Store(tmp.name)
        w = ReadingWorker(store, read=lambda d, p, m: 1 / 0)
        w.submit(9, 'A|5m', b'x', {}, {})
        self.assertTrue(w.wait_idle(10))
        got = store.reading(9)
        self.assertEqual(got['status'], 'DATA INSUFFICIENT')
        self.assertIn('ZeroDivisionError', got['reason'])
        w.stop()
        tmp.cleanup()


class NativeHostTests(unittest.TestCase):
    def roundtrip(self, msg):
        raw = json.dumps(msg).encode()
        stdin = io.BytesIO(len(raw).to_bytes(4, 'little') + raw)
        out = io.BytesIO()
        native_host.send(out, native_host.handle(native_host.read_message(stdin)))
        body = out.getvalue()
        self.assertEqual(int.from_bytes(body[:4], 'little'), len(body) - 4)
        return json.loads(body[4:])

    def test_only_two_commands(self):
        self.assertEqual(self.roundtrip({'cmd': 'delete everything'})['ok'], False)
        self.assertEqual(self.roundtrip({'cmd': 'start', 'port': 80})['error'], 'Bad port.')
        self.assertEqual(self.roundtrip({'cmd': 'status', 'port': 'x'})['error'], 'Bad port.')
        self.assertIn(self.roundtrip({'cmd': 'status', 'port': 1})['ok'], (False,))

    def test_status_when_off(self):
        import socket
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            free = s.getsockname()[1]
        self.assertEqual(self.roundtrip({'cmd': 'status', 'port': free})['state'], 'off')

    def test_start_does_not_start_a_second_engine(self):
        original = native_host.ping
        native_host.ping = lambda port, timeout=1.0: {'app': 'AI Chart Reader', 'version': '0.2.0'}
        try:
            got = self.roundtrip({'cmd': 'start', 'port': 8777})
        finally:
            native_host.ping = original
        self.assertEqual((got['ok'], got['state']), (True, 'running'))

    def test_oversized_message_is_refused(self):
        stdin = io.BytesIO((10_000).to_bytes(4, 'little') + b'x' * 10_000)
        self.assertIsNone(native_host.read_message(stdin))



class EngineOffQuitsAtOnceTests(unittest.TestCase):
    """Fixed 19 Dec 2026: after Engine Off the engine kept running until the picture it was reading was done (11 s on a
    full-screen TradingView chart). A real engine process, a reading that would take a minute, then Off: it must end
    within seconds, and remove its exit token."""

    def test_off_during_a_reading(self):
        import os
        import socket
        import subprocess
        import sys
        import urllib.request
        import uuid
        from pathlib import Path
        home = Path(__file__).resolve().parents[1]
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        data = tempfile.TemporaryDirectory()
        slow = ('import sys, time\n'
                'import engine.vision.reader as r\n'
                'r.read_picture = lambda *a, **k: time.sleep(60) or {"status": "DATA INSUFFICIENT", "confidence": 0}\n'
                'from engine.main import main\n'
                'sys.exit(main())\n')
        env = dict(os.environ, CHART_READER_PORT=str(port), CHART_READER_DATA=data.name)
        proc = subprocess.Popen([sys.executable, '-c', slow], cwd=str(home), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f'http://127.0.0.1:{port}'

        def call(path, body=None, ctype='application/json'):
            headers = dict(EXT, **{'Content-Type': ctype}) if body is not None else {}
            req = urllib.request.Request(base + path, data=body, headers=headers, method='POST' if body is not None else 'GET')
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())
        try:
            end = time.time() + 30
            while time.time() < end:
                try:
                    call('/api/ping')
                    break
                except OSError:
                    time.sleep(0.3)
            picture, _ = render(random_candles(120, seed=3))
            b = uuid.uuid4().hex
            body = (f'--{b}\r\nContent-Disposition: form-data; name="meta"\r\n\r\n{json.dumps(meta())}\r\n--{b}\r\n'
                    f'Content-Disposition: form-data; name="image"; filename="c.png"\r\nContent-Type: image/png\r\n\r\n'
                    ).encode() + picture + f'\r\n--{b}--\r\n'.encode()
            self.assertTrue(call('/api/capture', body, f'multipart/form-data; boundary={b}')['reading_queued'])
            end = time.time() + 10
            while time.time() < end and not call('/api/status')['reader']['reading_now']:
                time.sleep(0.2)
            self.assertTrue(call('/api/status')['reader']['reading_now'])
            pressed = time.time()
            self.assertEqual(call('/api/stop', b'{}')['status'], 'stopping')
            proc.wait(timeout=20)
            self.assertLess(time.time() - pressed, 6, 'the engine waited for the reading after Engine Off')
            self.assertFalse((Path(data.name) / 'engine.token').exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            data.cleanup()


if __name__ == '__main__':
    unittest.main()
