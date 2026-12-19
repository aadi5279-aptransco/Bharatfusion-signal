"""The engine's web service: only this PC, only the extension may send, pictures in, readings out."""
import json
import tempfile
import unittest
import warnings

warnings.filterwarnings('ignore', category=DeprecationWarning)
warnings.filterwarnings('ignore', message='.*httpx.*')

from fastapi.testclient import TestClient  # noqa: E402

from engine.app import create_app  # noqa: E402
from helpers import make_png  # noqa: E402

EXT = {'X-Chart-Reader': '1', 'Origin': 'chrome-extension://abcdefghijklmnop'}
META = {'source_id': 'abc123:7', 'reason': 'manual', 'capture_s': 5,
        'page': {'host': 'kite.zerodha.com', 'path': '/chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345', 'query': {}, 'title': 'Kite'},
        'texts': {'interval_text': '5m'},
        'chart': {'library': 'TradingView', 'method': 'auto', 'region': {'x': 0, 'y': 0, 'w': 800, 'h': 400}}}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.exits = []
        self.app = create_app(self.tmp.name, exit_token='secret-token', on_exit=lambda: self.exits.append(1))
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8777', client=('127.0.0.1', 50000))

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def send(self, meta=META, image=None, headers=EXT):
        return self.client.post('/api/capture', headers=headers,
                                files={'image': ('chart.png', image or make_png(800, 400), 'image/png')},
                                data={'meta': json.dumps(meta)})

    def test_capture_round_trip(self):
        r = self.send()
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body['parsed']['instrument']['kind'], 'option')
        self.assertEqual(body['parsed']['broker']['name'], 'Zerodha Kite')
        self.assertEqual(body['parsed']['timeframe']['code'], '5m')
        self.assertTrue(body['archived'])
        img = self.client.get(f"/api/frames/{body['frame_id']}/image")
        self.assertEqual((img.status_code, img.headers['content-type']), (200, 'image/png'))
        status = self.client.get('/api/status').json()
        self.assertEqual(status['sources'][0]['state'], 'capturing')
        self.assertEqual(status['charts'][0]['chart_key'], 'NIFTY26JAN24000CE|5m')
        self.assertEqual(len(self.client.get('/api/frames').json()['frames']), 1)

    def test_only_this_pc(self):
        other = TestClient(self.app, base_url='http://127.0.0.1:8777', client=('192.168.1.20', 50000))
        self.assertEqual(other.get('/api/ping').status_code, 403)
        rebinding = TestClient(self.app, base_url='http://evil.example:8777', client=('127.0.0.1', 50000))
        self.assertEqual(rebinding.get('/api/status').status_code, 403)
        self.assertEqual(self.client.get('/api/ping').json()['read_only'], True)

    def test_web_pages_cannot_send(self):
        self.assertEqual(self.send(headers={'Origin': 'chrome-extension://x'}).status_code, 403)      # no extension header
        self.assertEqual(self.send(headers={'X-Chart-Reader': '1', 'Origin': 'https://evil.example'}).status_code, 403)
        self.assertEqual(self.client.post('/api/heartbeat', json={'source_id': 'a:1', 'state': 'paused'},
                                          headers={'X-Chart-Reader': '1', 'Origin': 'http://127.0.0.1:8777'}).status_code, 403)

    def test_bad_requests(self):
        self.assertEqual(self.send(image=b'plain text, not a picture' * 4).status_code, 400)
        r = self.client.post('/api/capture', headers=EXT, data={'meta': 'not json'},
                             files={'image': ('c.png', make_png(800, 400), 'image/png')})
        self.assertEqual(r.status_code, 400)
        r = self.client.post('/api/capture', headers={**EXT, 'Content-Length': str(50_000_000)}, content=b'x')
        self.assertIn(r.status_code, (400, 413))
        big = self.client.post('/api/parse', headers=EXT, content=b'{"a":"' + b'x' * 80_000 + b'"}')
        self.assertEqual(big.status_code, 413)
        self.assertEqual(self.client.get('/api/frames/999/image').status_code, 404)
        self.assertEqual(self.client.put('/api/ping').status_code, 405)

    def test_parse_and_heartbeat(self):
        r = self.client.post('/api/parse', headers=EXT, json=META)
        self.assertEqual(r.json()['parsed']['instrument']['strike'], 24000.0)
        r = self.client.post('/api/heartbeat', headers=EXT, json={'source_id': 'abc123:9', 'state': 'needs-permission', 'note': 'click'})
        self.assertEqual(r.status_code, 200)
        r = self.client.post('/api/heartbeat', headers=EXT, json={'source_id': 'abc123:9', 'state': 'nonsense'})
        self.assertEqual(r.status_code, 400)
        states = {s['source_id']: s['state'] for s in self.client.get('/api/status').json()['sources']}
        self.assertEqual(states['abc123:9'], 'needs-permission')

    def test_viewer_page(self):
        r = self.client.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('AI Chart Reader', r.text)
        self.assertIn("default-src 'self'", r.headers['content-security-policy'])
        self.assertNotIn('innerHTML', r.text)          # page text from charts is only ever shown as text

    def test_exit_needs_the_token(self):
        h = {'X-Chart-Reader': '1'}
        self.assertEqual(self.client.post('/api/exit', headers={**h, 'X-Exit-Token': 'wrong'}, json={}).status_code, 403)
        self.assertEqual(self.exits, [])
        self.assertEqual(self.client.post('/api/exit', headers={**h, 'X-Exit-Token': 'secret-token'}, json={}).status_code, 200)
        self.assertEqual(self.exits, [1])


if __name__ == '__main__':
    unittest.main()
