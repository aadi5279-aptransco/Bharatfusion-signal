"""Chart coordinates (engine/coords.py, engine/enrich.py, engine/link.py): candles matched to the app's for their
times, manual calibration, level lines placed on the picture, and the calibration routes. Charts with KNOWN prices
(tests/chartgen.py); the app is a stand-in that answers like insights/chart_link.py."""
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta

import cv2
import numpy as np
from fastapi.testclient import TestClient

from chartgen import random_candles, render
from engine import config
from engine.app import create_app
from engine.coords import Map, app_symbol, app_timeframe, calibration_for, calibration_record, match
from engine.enrich import link_reading
from engine.link import AppLink
from engine.vision.reader import read_picture
EXT_HEADERS = {'X-Chart-Reader': '1', 'Origin': 'chrome-extension://abcdefghijklmnop'}

DAYS = ['2026-12-14', '2026-12-15', '2026-12-16']


def times(n):
    """Five-minute candle start times (IST, seconds) for n candles: 75 a day from 09:15, newest on 16 Dec."""
    out = []
    for d in DAYS:
        y, m, dd = map(int, d.split('-'))
        out += [int((datetime(y, m, dd, 9, 15, tzinfo=config.IST) + timedelta(minutes=5 * i)).timestamp()) for i in range(75)]
    return out[:n]


def app_rows(candles):
    ts = times(len(candles))
    return [dict(t=t, o=round(c['o'], 2), h=round(c['h'], 2), l=round(c['l'], 2), c=round(c['c'], 2), v=c['v'])
            for t, c in zip(ts, candles)]


class FakeLink:
    """Answers like the BharatSignal app's /api/v1/chart-link routes."""
    enabled, url = True, 'http://127.0.0.1:8765'

    def __init__(self, candles, levels=None, down=False):
        self.rows, self.levels_body, self.down, self.asked = candles, levels, down, []

    def candles(self, symbol, tf, count=300):
        self.asked.append(('candles', symbol, tf, count))
        if self.down:
            return None, 'The BharatSignal app is not reachable at http://127.0.0.1:8765: start it for candle dates and period levels.'
        return dict(ok=True, candles=self.rows[-count:], last_forming=True), None

    def levels(self, symbol, opening=15):
        self.asked.append(('levels', symbol, opening))
        return self.levels_body, None


PARSED = {'instrument': {'status': 'READ', 'kind': 'index', 'symbol': 'NIFTY', 'underlying': 'NIFTY'},
          'timeframe': {'code': '5m', 'minutes': 5, 'label': '5 minutes'}}


def levels_body(candles):
    d15 = [c for c, t in zip(candles, times(len(candles))) if datetime.fromtimestamp(t, config.IST).day == 15]
    pdh, pdl = max(c['h'] for c in d15), min(c['l'] for c in d15)
    lv = lambda k, v: dict(key=k, name=k, value=round(v, 2), basis='observed')
    return dict(ok=True, source='Dhan candles through BharatSignal (read-only)', as_of='2026-12-16T11:00:00+05:30',
                opening_minutes=15, groups=[
                    dict(id='previous_day', label='Previous day', status='READ', first='2026-12-15', last='2026-12-15',
                         levels=[lv('PDH', pdh), lv('PDL', pdl)]),
                    dict(id='previous_week', label='Previous week', status='READ', first='2026-12-07', last='2026-12-11',
                         levels=[lv('PWH', pdh + 5000)]),
                    dict(id='previous_quarter', label='Previous quarter', status='DATA INSUFFICIENT',
                         reason='The candles start inside the quarter.')])


class LinkableTests(unittest.TestCase):
    def test_what_can_be_linked(self):
        self.assertEqual(app_symbol(PARSED['instrument']), ('NIFTY', None))
        self.assertEqual(app_symbol({'status': 'READ', 'kind': 'equity', 'symbol': 'RELIANCE'})[0], 'RELIANCE')
        self.assertEqual(app_symbol({'status': 'READ', 'kind': 'commodity_future', 'symbol': 'CRUDEOIL25DECFUT',
                                     'underlying': 'CRUDEOIL'})[0], 'CRUDEOIL')
        self.assertIsNone(app_symbol({'status': 'READ', 'kind': 'option', 'symbol': 'NIFTY24500CE'})[0])
        self.assertIsNone(app_symbol({'status': 'DATA INSUFFICIENT'})[0])
        self.assertEqual(app_timeframe({'code': '1h'}), ('1h', None))
        self.assertIsNone(app_timeframe({'code': '2h', 'label': '2 hours'})[0])


class MatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=21)
        cls.data, cls.truth = render(cls.candles)
        cls.reading = read_picture(cls.data)

    def items(self):
        return [dict(c) for c in self.reading['candles']['items']]

    def scale(self):
        return Map.from_dict(self.reading['price_scale']['map'])

    def test_picture_candles_get_their_times(self):
        rows = app_rows(self.candles)
        m = match(self.items(), rows, self.scale(), self.reading['candles']['pitch_px'])
        self.assertEqual(m['status'], 'MATCHED', m['reason'])
        self.assertEqual(m['offset'], 0)
        self.assertLessEqual(m['miss_px'], 1.0)
        shown = self.truth['candles']
        last = m['slots'][-1]
        self.assertEqual(last['t'], rows[-1]['t'])
        by_x = {round(s['x']): s for s in m['slots']}
        for c in shown[-40:]:
            s = by_x.get(round(c['x']))
            if s:
                self.assertAlmostEqual(s['h'], c['h'], delta=0.01)
        refined = Map.from_dict(m['map'])
        self.assertAlmostEqual(abs(refined.b), self.truth['price_per_px'], delta=0.005 * self.truth['price_per_px'])

    def test_app_ahead_of_the_picture(self):
        rows = app_rows(self.candles + random_candles(3, start=self.candles[-1]['c'], seed=5))
        m = match(self.items(), rows, self.scale(), self.reading['candles']['pitch_px'])
        self.assertEqual((m['status'], m['offset']), ('MATCHED', 3))

    def test_other_symbol_is_not_matched(self):
        other = app_rows(random_candles(160, seed=99))
        m = match(self.items(), other, self.scale(), self.reading['candles']['pitch_px'])
        self.assertEqual(m['status'], 'NOT MATCHED')
        self.assertNotIn('slots', m)

    def test_two_equal_places_are_not_guessed(self):
        flat = [dict(t=i, o=100., h=101., l=99., c=100.5) for i in range(200)]
        items = [dict(i=i, x=10. + 10 * i, y={'h': 40., 'l': 60., 'top': 45., 'bottom': 50.}, dir='up') for i in range(30)]
        m = match(items, flat, Map('linear', 105., -0.1), 10.)
        self.assertEqual(m['status'], 'NOT MATCHED')

    def test_too_few_candles(self):
        m = match(self.items()[:5], app_rows(self.candles), self.scale(), 12.)
        self.assertIn('Too few', m['reason'])


class EnrichTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=21)
        cls.data, cls.truth = render(cls.candles)

    def test_levels_are_drawn_where_their_prices_are(self):
        r = read_picture(self.data)
        body = levels_body(self.candles)
        link = FakeLink(app_rows(self.candles), body)
        link_reading(r, PARSED, link)
        self.assertEqual(r['chart_link']['status'], 'LINKED')
        self.assertEqual(r['chart_map']['status'], 'MATCHED', r['chart_map']['reason'])
        self.assertTrue(any(c['what'].startswith("Picture candles match") and c['ok'] for c in r['cross_checks']))
        last = r['candles']['items'][-1]
        self.assertEqual(last['time'], times(160)[-1])
        self.assertAlmostEqual(last['app']['h'], round(self.candles[-1]['h'], 2))
        g = {x['id']: x for x in r['levels']['groups']}
        pdh = g['previous_day']['levels'][0]
        self.assertAlmostEqual(pdh['y'], self.truth['f'](pdh['value']), delta=1.5)
        self.assertTrue(pdh['visible'])
        first_16 = next(c for c, t in zip(r['candles']['items'], [x.get('time') for x in r['candles']['items']])
                        if t and datetime.fromtimestamp(t, config.IST).day == 16)
        self.assertEqual(pdh['x_from'], first_16['x'])                # yesterday's high is drawn across today
        pwh = g['previous_week']['levels'][0]
        self.assertFalse(pwh['visible'])                               # far above the chart
        self.assertEqual(g['previous_week']['draw_note'], 'starts before the first candle on the picture')
        self.assertEqual(g['previous_quarter']['status'], 'DATA INSUFFICIENT')
        # before today's open, yesterday's levels are drawn from yesterday's own first candle
        body2 = levels_body(self.candles)
        body2['groups'][0].update(first='2026-12-16', last='2026-12-16')
        r2 = read_picture(self.data)
        link_reading(r2, PARSED, FakeLink(app_rows(self.candles), body2))
        pd16 = {x['id']: x for x in r2['levels']['groups']}['previous_day']
        self.assertEqual(pd16['levels'][0]['x_from'], first_16['x'])
        self.assertIn('next session has not started', pd16['draw_note'])
        self.assertIn(('levels', 'NIFTY', 15), link.asked)

    def test_app_not_running(self):
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink([], None, down=True))
        self.assertEqual(r['chart_map']['status'], 'NOT MATCHED')
        self.assertIn('not reachable', r['chart_map']['reason'])
        self.assertTrue(all('time' not in c for c in r['candles']['items']))

    def test_option_chart_is_not_linked(self):
        r = read_picture(self.data)
        link_reading(r, {'instrument': {'status': 'READ', 'kind': 'option', 'symbol': 'NIFTY26DEC24500CE'},
                         'timeframe': {'code': '5m'}}, FakeLink([]))
        self.assertEqual(r['chart_link']['status'], 'NOT LINKED')
        self.assertEqual(r['levels']['status'], 'DATA INSUFFICIENT')
        self.assertNotIn('chart_map', r)

    def test_link_switched_off(self):
        r = read_picture(self.data)
        link_reading(r, PARSED, AppLink(enabled=False))
        self.assertEqual(r['chart_link']['status'], 'OFF')
        self.assertFalse(AppLink(url='http://192.168.1.9:8765').enabled)       # only this PC
        self.assertFalse(AppLink(url='https://127.0.0.1:8765').enabled)


class CalibrationTests(unittest.TestCase):
    def test_reads_a_chart_whose_labels_are_missing(self):
        candles = random_candles(160, seed=31)
        data, truth = render(candles, labels=False, tag=False, legend=False)
        bare = read_picture(data)
        self.assertEqual(bare['status'], 'DATA INSUFFICIENT')
        self.assertIn('calibrate this chart by hand', bare['reason'])
        rgb = cv2.cvtColor(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        (v1, y1), (v2, y2) = truth['ticks'][0], truth['ticks'][-1]
        x = truth['plot_w'] + 30
        rec = calibration_record([dict(x=x, y=y1, price=v1), dict(x=x, y=y2, price=v2)], rgb)
        self.assertTrue(rec['blank_edge'])
        r = read_picture(data, meta={'_calibration': rec})
        self.assertEqual(r['status'], 'READ', r.get('reason'))
        self.assertEqual(r['price_scale']['basis'], 'user-calibrated')
        self.assertAlmostEqual(r['price_scale']['price_per_px'], truth['price_per_px'], delta=0.02 * truth['price_per_px'])
        self.assertTrue(any('cannot be noticed' in w for w in r['warnings']))
        errs = []
        items = r['candles']['items']
        for c in truth['candles']:
            m = min(items, key=lambda d: abs(d['x'] - c['x']))
            if abs(m['x'] - c['x']) <= 2:
                errs.append(abs(m['h'] - c['h']) / truth['price_per_px'])
        self.assertGreaterEqual(len(errs), 0.9 * len(truth['candles']))
        self.assertLess(float(np.median(errs)), 1.5)

    def test_moved_scale_or_size_is_not_used(self):
        a, ta = render(random_candles(160, seed=41))
        b, _ = render(random_candles(160, seed=42))
        rgb = lambda d: cv2.cvtColor(cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        (v1, y1), (v2, y2) = ta['ticks'][0], ta['ticks'][-1]
        rec = calibration_record([dict(y=y1, price=v1), dict(y=y2, price=v2)], rgb(a))
        self.assertIsNotNone(calibration_for(rec, rgb(a))[0])
        self.assertIn('scale moved', calibration_for(rec, rgb(b))[3])
        small, _ = render(random_candles(160, seed=41), width=800)
        self.assertIn('size changed', calibration_for(rec, rgb(small))[3])

    def test_bad_points(self):
        rgb = np.zeros((400, 600, 3), np.uint8)
        for pts in ([dict(y=10, price=100)], [dict(y=10, price=100), dict(y=15, price=90)],
                    [dict(y=10, price=90), dict(y=200, price=100)], [dict(y=10, price=100), dict(y=900, price=90)]):
            with self.assertRaises(ValueError, msg=pts):
                calibration_record(pts, rgb)


class CalibrationRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = create_app(self.tmp.name, worker=False)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8777', client=('127.0.0.1', 50000))
        self.addCleanup(self.client.close)

    def capture(self, data):
        meta = {'page': {'host': 'in.tradingview.com', 'title': 'NIFTY 24,500 ▲ 0.2% Unnamed'}, 'texts': {'interval_text': '5'},
                'chart': {'region': {'w': 900, 'h': 500}}}
        r = self.client.post('/api/capture', headers=EXT_HEADERS, data={'meta': json.dumps(meta)},
                             files={'image': ('c.png', io.BytesIO(data), 'image/png')})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_save_read_and_clear(self):
        data, truth = render(random_candles(160, seed=51))
        saved = self.capture(data)
        key, fid = saved['chart_key'], saved['frame_id']
        (v1, y1), (v2, y2) = truth['ticks'][0], truth['ticks'][-1]
        body = {'chart_key': key, 'frame_id': fid, 'points': [dict(y=y1, price=v1), dict(y=y2, price=v2)]}
        own = {'X-Chart-Reader': '1', 'Origin': 'http://127.0.0.1:8777'}
        r = self.client.post('/api/calibration', headers=own, json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn('signature', r.json()['calibration'])
        got = self.client.get('/api/calibration', params={'chart_key': key}).json()
        self.assertEqual(got['calibration']['points'][0]['price'], v1)
        bad = self.client.post('/api/calibration', headers={'X-Chart-Reader': '1', 'Origin': 'https://evil.example'}, json=body)
        self.assertEqual(bad.status_code, 403)
        wrong = self.client.post('/api/calibration', headers=own, json=dict(body, frame_id=fid + 50))
        self.assertEqual(wrong.status_code, 404)
        r = self.client.post('/api/calibration/clear', headers=own, json={'chart_key': key})
        self.assertTrue(r.json()['cleared'])
        self.assertIsNone(self.client.get('/api/calibration', params={'chart_key': key}).json()['calibration'])
        # the captures page may post only the calibration and the Off switch
        self.assertEqual(self.client.post('/api/capture', headers=own, json={}).status_code, 403)


if __name__ == '__main__':
    unittest.main()


class WorkerAndLinkTests(unittest.TestCase):
    def test_worker_passes_the_calibration_and_links_the_reading(self):
        from engine.worker import ReadingWorker
        seen = {}

        class Store:
            def __init__(self):
                self.saved = {}

            def calibration(self, key):
                return {'points': 'saved for ' + key}

            def save_reading(self, frame_id, key, reading):
                self.saved[frame_id] = reading

        def read(data, parsed, meta):
            seen['meta'] = meta
            return read_picture(data)
        candles = random_candles(160, seed=21)
        data, _ = render(candles)
        store = Store()
        w = ReadingWorker(store, read=read, link=FakeLink(app_rows(candles), levels_body(candles)))
        try:
            w.submit(7, 'NIFTY|5m', data, PARSED, {'texts': {}})
            self.assertTrue(w.wait_idle(120))
        finally:
            w.stop()
        self.assertEqual(seen['meta']['_calibration'], {'points': 'saved for NIFTY|5m'})
        r = store.saved[7]
        self.assertEqual(r['chart_map']['status'], 'MATCHED')
        self.assertEqual(r['levels']['status'], 'READ')

    def test_link_reports_a_stopped_app_and_never_leaves_this_pc(self):
        link = AppLink(url='http://127.0.0.1:9', timeout=8)            # nothing listens on port 9 (Windows refuses in ~2 s)
        body, err = link.candles('NIFTY', '5m')
        self.assertIsNone(body)
        self.assertIn('not reachable', err)
        self.assertIsNotNone(link.state()['last_error'])
        for url in ('http://10.0.0.2:8765', 'http://example.com', 'file:///c:/x'):
            self.assertFalse(AppLink(url=url).enabled, url)
            self.assertIn('on this PC', AppLink(url=url).why_off)
