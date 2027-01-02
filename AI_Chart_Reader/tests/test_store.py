"""Keeping chart pictures: history rule, duplicates, live/no-signal state, clean-up by age and size."""
import struct
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from engine.config import IST
from engine.imageinfo import image_info
from engine.parse import analyse_meta
from engine.store import Store
from helpers import make_png

META = {'source_id': 'abc123:7', 'capture_s': 5,
        'page': {'host': 'in.tradingview.com', 'path': '/chart/', 'query': {}, 'title': 'NIFTY 24,000 ▲'},
        'texts': {'symbol_text': 'NIFTY', 'interval_text': '5'},
        'chart': {'library': 'TradingView', 'method': 'auto', 'region': {'x': 0, 'y': 0, 'w': 800, 'h': 400}}}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 17, 10, 0, 0, tzinfo=IST)

    def __call__(self):
        return self.now

    def tick(self, seconds):
        self.now += timedelta(seconds=seconds)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.store = Store(self.tmp.name, keep_days=7, max_mb=100, archive_every_s=60, clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, seed=0, **meta):
        m = dict(META, **meta)
        return self.store.save(make_png(800, 400, seed=seed), m, analyse_meta(m))

    def test_frames_with_the_same_picture(self):
        a, other, b, c = self.save(1), self.save(2), self.save(1), self.save(1)
        m = dict(META, texts={'symbol_text': 'BANKNIFTY', 'interval_text': '5'})       # the same bytes on another chart
        self.store.save(make_png(800, 400, seed=1), m, analyse_meta(m))
        self.assertEqual(self.store.same_picture(a['frame_id']), [c['frame_id'], b['frame_id']])
        self.assertEqual(self.store.same_picture(other['frame_id']), [])
        self.assertEqual(self.store.same_picture(None), [])

    def test_history_rule(self):
        first = self.save(1)
        self.assertEqual((first['archived'], first['why'], first['chart_key']), (True, 'first picture', 'NIFTY|5m'))
        same = self.save(1)
        self.assertEqual((same['archived'], same['duplicate']), (False, True))
        self.clock.tick(15)
        small = self.save(2, change_level='minor')
        self.assertEqual((small['archived'], small['why']), (False, 'newest picture only'))
        big = self.save(3, change_level='major')
        self.assertEqual((big['archived'], big['why']), (True, 'big change'))
        self.clock.tick(61)
        minute = self.save(4, change_level='minor')
        self.assertEqual((minute['archived'], minute['why']), (True, 'one-minute history'))
        moved = self.save(5, meta_changed=True)
        self.assertEqual((moved['archived'], moved['why']), (True, 'new instrument/timeframe'))
        manual = self.save(6, reason='manual')
        self.assertEqual(manual['why'], 'asked by hand')
        files = list((Path(self.tmp.name) / 'frames').rglob('*.png'))
        self.assertEqual(len(files), 5)

    def test_images_back(self):
        a = self.save(1)
        self.clock.tick(5)
        b = self.save(2, change_level='minor')
        self.assertEqual(self.store.image(a['frame_id'])[1], 'image/png')          # in history
        self.assertIsNotNone(self.store.image(b['frame_id']))                      # newest picture
        self.clock.tick(5)
        self.save(3, change_level='minor')
        self.assertIsNone(self.store.image(b['frame_id']))                         # replaced, never kept
        frame = self.store.frame(a['frame_id'])
        self.assertEqual(frame['parsed']['instrument']['symbol'], 'NIFTY')
        self.assertEqual(len(self.store.frames(10)), 3)
        self.assertEqual(len(self.store.frames(10, chart_key='nothing')), 0)

    def test_bad_pictures_are_refused(self):
        for data in (b'', b'not a picture at all, just words' * 3, make_png(50, 30)):
            with self.assertRaises(ValueError):
                self.store.save(data, META, analyse_meta(META))

    def test_live_only_while_the_browser_keeps_talking(self):
        self.save(1)
        src = self.store.status()['sources'][0]
        self.assertEqual((src['state'], src['live']), ('capturing', True))
        self.clock.tick(120)
        src = self.store.status()['sources'][0]
        self.assertEqual((src['state'], src['live']), ('no signal', False))       # never claims to be watching
        self.store.heartbeat({'source_id': 'abc123:7', 'state': 'paused', 'note': 'The chart tab is hidden.'})
        src = self.store.status()['sources'][0]
        self.assertEqual((src['state'], src['live'], src['note']), ('paused', False, 'The chart tab is hidden.'))

    def test_heartbeat_checks_its_input(self):
        with self.assertRaises(ValueError):
            self.store.heartbeat({'source_id': 'abc', 'state': 'dancing'})
        with self.assertRaises(ValueError):
            self.store.heartbeat({'source_id': '../../etc', 'state': 'paused'})

    def test_old_pictures_are_deleted(self):
        self.save(1)
        self.clock.tick(8 * 86400)
        self.save(2)
        self.store.prune()
        self.assertEqual(len(self.store.frames(10)), 1)
        self.assertEqual(len(list((Path(self.tmp.name) / 'frames').rglob('*.png'))), 1)

    def test_size_cap_removes_oldest_history(self):
        store = Store(Path(self.tmp.name) / 'small', max_mb=1, archive_every_s=0, clock=self.clock)
        store.max_bytes = 3000
        ids = []
        for seed in range(1, 6):
            m = dict(META, reason='manual')
            ids.append(store.save(make_png(800, 400, seed=seed), m, analyse_meta(m))['frame_id'])
            self.clock.tick(1)
        store.prune()
        self.assertIsNone(store.image(ids[0]))
        self.assertIsNotNone(store.image(ids[-1]))


class ImageInfoTests(unittest.TestCase):
    def test_png_jpeg_webp_sizes(self):
        self.assertEqual(image_info(make_png(321, 123)), ('png', 321, 123))
        jpeg = b'\xff\xd8\xff\xe0' + struct.pack('>H', 16) + b'JFIF\x00' + b'\x00' * 9 + \
            b'\xff\xc0' + struct.pack('>HBHH', 17, 8, 240, 640) + b'\x00' * 12
        self.assertEqual(image_info(jpeg), ('jpeg', 640, 240))
        webp = b'RIFF' + struct.pack('<I', 30) + b'WEBP' + b'VP8X' + struct.pack('<I', 10) + b'\x00' * 4 + \
            (799).to_bytes(3, 'little') + (399).to_bytes(3, 'little') + b'\x00' * 4
        self.assertEqual(image_info(webp), ('webp', 800, 400))
        with self.assertRaises(ValueError):
            image_info(b'GIF89a' + b'\x00' * 40)


if __name__ == '__main__':
    unittest.main()
