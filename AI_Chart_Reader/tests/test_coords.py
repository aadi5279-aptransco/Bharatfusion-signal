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

    def __init__(self, candles, levels=None, down=False, drawings=None, mtf=None):
        self.rows, self.levels_body, self.down, self.asked = candles, levels, down, []
        self.drawings_body = drawings
        self.mtf_body = mtf

    def candles(self, symbol, tf, count=300):
        self.asked.append(('candles', symbol, tf, count))
        if self.down:
            return None, 'The BharatSignal app is not reachable at http://127.0.0.1:8765: start it for candle dates and period levels.'
        return dict(ok=True, candles=self.rows[-count:], last_forming=True), None

    def levels(self, symbol, opening=15):
        self.asked.append(('levels', symbol, opening))
        return self.levels_body, None

    def drawings(self, symbol, tf, count=400):
        self.asked.append(('drawings', symbol, tf, count))
        if self.drawings_body is None:
            return None, 'The BharatSignal app gave no drawings.'
        return self.drawings_body, None


    def mtf(self, symbol, tf):
        self.asked.append(('mtf', symbol, tf))
        return (self.mtf_body, None) if self.mtf_body else (None, 'no other timeframes')

    company_body = None

    def company(self, symbol):
        self.asked.append(('company', symbol))
        return (self.company_body, None) if self.company_body else (None, 'The BharatSignal app gave no company view.')


def company_body(preparing=False):
    """Like the app's /api/v1/chart-link/company answer (insights/combined.py)."""
    return dict(symbol='RELIANCE', name='Reliance Industries', built='2026-12-19T11:00:00+05:30', preparing=preparing,
                summary=[dict(label='COMPANY QUALITY', value='STRONG (78/100)'), dict(label='VALUATION', value='FAIRLY VALUED'),
                         dict(label='INVESTMENT DECISION', value='HOLD'), dict(label='TIME HORIZON', value='LONG-TERM (a year and more)')],
                investment=dict(decision='HOLD', horizon='LONG-TERM (a year and more)', rule='The company rating is HOLD.',
                                why=['Fundamentals: fair value.', 'Keep it if you hold it.'], entry_zone=[1200.0, 1240.0], stop_loss=1180.0,
                                conviction='MEDIUM'),
                trading=[dict(style='intraday', signal='NO TRADE', note='Fundamentals do not change a failed technical set-up.', watch_only=True),
                         dict(style='swing', signal='BUY (developing)', note=None, watch_only=True)],
                fundamental=dict(available=True), technical=dict(available=not preparing, reason='being prepared' if preparing else None),
                note='Research, not advice.')


def hours():
    """One-hour candle start times (IST seconds) on the three days of times(): 09:15, 10:15 ... 15:15."""
    out = []
    for d in DAYS:
        y, m, dd = map(int, d.split('-'))
        out += [int((datetime(y, m, dd, 9, 15, tzinfo=config.IST) + timedelta(hours=h)).timestamp()) for h in range(7)]
    return out


def mtf_body(rows, slope=5.0):
    hs = hours()
    base = rows[60]['l']
    hp = lambda k, price: dict(t=hs[k], at='', back=len(hs) - 1 - k, price=round(price, 2))
    q = dict(score=60, parts={}, note='')
    line = dict(p1=hp(2, base), p2=hp(9, base + 7 * slope), slope=slope)
    frame = dict(tf='1h', status='READ', structure=dict(trend=1, last=None), summary=['Structure on 1h: up-trend.'],
                 resistance=dict(low=rows[-5]['h'], high=rows[-5]['h'] + 2), support=None, alerts=[],
                 last_completed=hp(len(hs) - 1, rows[-1]['c']), times=hs,
                 drawings=[dict(type='trendline', layer='trendlines', name='Rising trendline (support)', status='INTACT',
                                start=line['p1'], end=line['p2'], boundaries=[line], quality=q, observation='o'),
                           dict(type='zone', layer='zones', name='Resistance zone', role='resistance', quality=q,
                                start=hp(1, rows[-5]['h']), end=hp(20, rows[-5]['h']),
                                boundaries=dict(low=rows[-5]['h'], high=rows[-5]['h'] + 2)),
                           dict(type='fibonacci', layer='fibonacci', name='Fibonacci: last leg up', quality=q, start=hp(3, base),
                                end=hp(15, base + 50), boundaries=dict(low=base, high=base + 50),
                                levels=[dict(label='61.8%', price=rows[100]['c'], kind='retracement'),
                                        dict(label='23.6%', price=rows[90]['c'], kind='retracement')])])
    own = dict(tf='5m', status='READ', structure=dict(trend=-1, last=None), summary=[], alerts=[])
    return dict(ok=True, tf='5m', frames=[own, frame], as_of='2026-12-16T15:30:00+05:30',
                alignment=dict(trends={'5m': -1, '1h': 1}, agree=False, text='Timeframes in step: 5m down, 1h up; mixed (1 up, 1 down).'))


def pt(rows, k, price):
    """A point as the app gives it: the last completed candle is rows[-2] (the last one is still forming)."""
    return dict(t=rows[k]['t'], at='', back=len(rows) - 2 - k, price=round(price, 2))


def drawings_body(rows, slope=0.5):
    q = dict(score=70, parts={'touches': 30}, note='rule score')
    line = lambda k1, k2, p: dict(p1=pt(rows, k1, p), p2=pt(rows, k2, p + slope * (k2 - k1)), slope=slope)
    base = dict(timeframe='5m', direction=-1, status='INTACT', confirmation='c', invalidation='i', target=None,
                quality=q, observation='o')
    z = rows[-10]
    return dict(ok=True, status='READ', tf='5m', atr=10.0, counts={'zones': 1, 'trendlines': 2, 'fibonacci': 1},
                last_completed=pt(rows, len(rows) - 2, rows[-2]['c']), guide=dict(summary=['Structure on 5m: up-trend.'],
                watch=[dict(side='above', level=z['h'], distance_pct=0.1, text='close above')], note='Not a buy or sell signal.'),
                drawings=[
                    dict(base, type='zone', layer='zones', name='Resistance zone', role='resistance', start=pt(rows, 120, z['l']),
                         end=pt(rows, len(rows) - 2, z['l']), boundaries=dict(low=z['l'], high=z['h']), breakout_level=z['h']),
                    dict(base, type='trendline', layer='trendlines', name='Rising trendline (support)',
                         start=pt(rows, 100, rows[100]['l']), end=pt(rows, 140, rows[100]['l'] + 40 * slope),
                         boundaries=[line(100, 140, rows[100]['l'])], breakout_level=0),
                    dict(base, type='trendline', layer='trendlines', name='Rising trendline (support)',
                         start=pt(rows, 0, rows[0]['l']), end=pt(rows, 40, rows[0]['l'] + 40 * slope),
                         boundaries=[line(0, 40, rows[0]['l'])], breakout_level=0),
                    dict(base, type='fibonacci', layer='fibonacci', name='Fibonacci: last leg up', start=pt(rows, 110, rows[110]['l']),
                         end=pt(rows, 150, rows[150]['h']), boundaries=dict(low=rows[110]['l'], high=rows[150]['h']),
                         levels=[dict(ratio=.618, label='61.8%', kind='retracement', price=rows[130]['c'])], breakout_level=0),
                    dict(base, type='harmonic', layer='harmonics', name='Bullish Gartley', start=pt(rows, 120, rows[120]['l']),
                         end=pt(rows, 150, rows[150]['h']), breakout_level=0,
                         boundaries=dict(points=[dict(pt(rows, k, rows[k]['c']), label=lab) for k, lab in
                                                 ((120, 'X'), (130, 'A'), (140, 'B'), (150, 'C'))],
                                         prz=dict(low=rows[145]['l'], high=rows[145]['h'])))],
                alerts=[dict(kind='BREAKOUT', dir=1, layer='zones', text='BREAKOUT: closed above the zone top.',
                             tested=dict(works=False, why='lost after costs on the earlier period'))])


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
        for code in ('2m', '10m', '45m', '75m', '2h', '12h'):                 # any minute or hour chart is linked
            self.assertEqual(app_timeframe({'code': code}), (code, None))
        self.assertIn('seconds', app_timeframe({'code': '30s', 'label': '30 seconds'})[1])
        self.assertIsNone(app_timeframe({'code': '2D', 'label': '2 days'})[0])
        self.assertIsNone(app_timeframe({'code': '13h'})[0])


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

    def test_picture_ahead_of_the_app(self):
        # Seen live on Dhan, 29 Dec 2026: the chart showed the 14:20 candle forming while the app's candles ended at 14:15.
        for newer in (1, 2):
            rows = app_rows(self.candles)[:-newer]
            m = match(self.items(), rows, self.scale(), self.reading['candles']['pitch_px'])
            self.assertEqual((m['status'], m['offset']), ('MATCHED', -newer), m['reason'])
            self.assertEqual(m['slots'][-1]['t'], rows[-1]['t'])          # the candle the app does not have gets no time

    def zoomed_out(self, n=225, step=3.493, reported=3.5):
        """A zoomed-out chart as the reader gives it: spacing a little off, and every fifth candle glued to its neighbour,
        so that one of its ends is wrong."""
        rows = app_rows(random_candles(n, seed=31))
        scale = Map('linear', max(r['h'] for r in rows)+50, -(max(r['h'] for r in rows)-min(r['l'] for r in rows)+100)/600)
        items = []
        for i, r in enumerate(rows):
            y = {k: scale.y(v) for k, v in (('h', r['h']), ('l', r['l']), ('top', max(r['o'], r['c'])), ('bottom', min(r['o'], r['c'])))}
            if i % 5 == 0 or i % 25 in (6, 7):
                y['l' if i % 2 else 'h'] += 20 if i % 2 else -20
            items.append(dict(i=i, x=20+step*i, y=y, dir='up' if r['c'] >= r['o'] else 'down'))
        return rows, scale, items, reported

    def test_zoomed_out_chart_keeps_its_times_far_back(self):
        rows, scale, items, pitch = self.zoomed_out()
        m = match(items, rows, scale, pitch)
        self.assertEqual((m['status'], m['offset']), ('MATCHED', 0), m['reason'])
        self.assertGreater(len(m['slots']), 0.9*len(items))
        for s in m['slots']:
            self.assertEqual(s['t'], rows[s['i']]['t'])

    def test_other_data_further_back_gets_no_times(self):
        rows, scale, items, pitch = self.zoomed_out()
        for name, app in (('a bar missing', rows[:100]+rows[101:]),
                          ('other prices', [dict(r, **{k: r[k]+40*abs(scale.b) for k in 'ohlc'}) for r in rows[:100]]+rows[100:])):
            with self.subTest(name):
                m = match(items, app, scale, pitch)
                self.assertEqual(m['status'], 'MATCHED', m['reason'])
                wrong = [s for s in m['slots'] if s['t'] != rows[s['i']]['t'] or s["i"] < 100]
                self.assertLessEqual(len(wrong), 3, 'candles of the other data were given times')

    def test_one_bad_candle_does_not_spoil_the_match(self):
        # Fixed 21 Dec 2026, seen live on TradingView: one candle cut at the picture's edge missed by 288 px and tilted the
        # fit for the other 157, which then all missed by 3.4 px, so no candle got its time.
        items = self.items()
        bad = dict(items[0], y=dict(items[0]['y'], h=items[0]['y']['h'] + 288, l=items[0]['y']['l'] + 300))
        m = match([bad] + items[1:], app_rows(self.candles), self.scale(), self.reading['candles']['pitch_px'])
        self.assertEqual(m['status'], 'MATCHED', m['reason'])
        self.assertEqual(m['offset'], 0)
        self.assertLessEqual(m['miss_px'], 1.0)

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


class DrawingPlacementTests(unittest.TestCase):
    """Drawings from the app put on the picture: lines keep their slope per candle, also from off the picture."""
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=21)
        cls.data, cls.truth = render(cls.candles)
        cls.rows = app_rows(cls.candles)

    def linked(self, rows=None):
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink(rows or self.rows, levels_body(self.candles), drawings=drawings_body(self.rows)))
        return r

    def test_lines_zones_and_fibonacci_land_on_their_prices(self):
        r = self.linked()
        self.assertEqual(r['chart_map']['status'], 'MATCHED')
        dr = r['drawings']
        self.assertEqual(dr['status'], 'READ')
        self.assertTrue(dr['placed_with'].startswith('matched candle times'))
        f, pitch = self.truth['f'], r['candles']['pitch_px']
        x_left, top, x_right, bottom = r['layout']['price_pane']
        by_t = {c['time']: c for c in r['candles']['items'] if c.get('time')}
        x_of = lambda k: by_t[self.rows[k]['t']]['x']
        zone, near, far, fib, harm = dr['items']
        self.assertAlmostEqual(zone['draw']['y1'], f(zone['boundaries']['high']), delta=1.5)
        self.assertAlmostEqual(zone['draw']['y2'], f(zone['boundaries']['low']), delta=1.5)
        self.assertAlmostEqual(zone['draw']['x1'], x_of(120), delta=0.6)
        seg = near['draw']['segments'][0]
        self.assertAlmostEqual(seg['x1'], x_of(100), delta=0.6)
        self.assertAlmostEqual(seg['y1'], f(self.rows[100]['l']), delta=1.5)
        right_price = self.rows[100]['l'] + 0.5 * (x_right - x_of(100)) / pitch
        self.assertAlmostEqual(seg['price_right'], right_price, delta=self.truth['price_per_px'])   # within a pixel
        self.assertAlmostEqual(seg['y2'], f(right_price), delta=1.5)
        self.assertEqual(seg['x2'], x_right)
        # a line that starts before the picture: cut at the left edge, at its price there
        s2 = far['draw']['segments'][0]
        x0 = x_of(140) - 140 * pitch
        self.assertLess(x0, x_left)
        self.assertEqual(s2['x1'], round(x_left, 1))
        self.assertAlmostEqual(s2['y1'], f(self.rows[0]['l'] + 0.5 * (x_left - x0) / pitch), delta=1.5)
        row = fib['draw']['rows'][0]
        self.assertAlmostEqual(row['y'], f(row['price']), delta=1.5)
        self.assertEqual([q['label'] for q in harm['draw']['points']], ['X', 'A', 'B', 'C'])
        for q, k in zip(harm['draw']['points'], (120, 130, 140, 150)):
            self.assertAlmostEqual(q['x'], x_of(k), delta=0.6)
            self.assertAlmostEqual(q['y'], f(self.rows[k]['c']), delta=1.5)
        self.assertAlmostEqual(harm['draw']['prz']['x1'], x_of(150), delta=0.6)        # the reversal zone from C on
        self.assertAlmostEqual(harm['draw']['prz']['y2'], f(self.rows[145]['l']), delta=1.5)
        self.assertEqual(dr['alerts'][0]['kind'], 'BREAKOUT')
        self.assertTrue(zone['visible'] and near['visible'])

    def test_not_matched_draws_only_by_price(self):
        other = app_rows(random_candles(160, seed=99))
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink(other, levels_body(self.candles), drawings=drawings_body(self.rows)))
        self.assertEqual(r['chart_map']['status'], 'NOT MATCHED')
        dr = r['drawings']
        self.assertTrue(dr['placed_with'].startswith('prices only'))
        zone, near = dr['items'][0], dr['items'][1]
        self.assertEqual(zone['draw']['x1'], r['layout']['price_pane'][0])
        self.assertIsNone(near['draw'])
        self.assertIn('need candle times', near['not_drawn'])

    def test_no_drawings_from_the_app(self):
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink(self.rows, levels_body(self.candles)))
        self.assertEqual((r['drawings']['status'], r['drawings']['source']), ('READ', 'picture'))   # Phase 9: drawn from the picture
        self.assertIn('no drawings', r['drawings']['app_reason'])
        self.assertEqual(r['levels']['status'], 'READ')                 # levels still come

    def test_summary_carries_the_guide(self):
        from engine.store import Store
        g = Store.summary(self.linked())['guide']
        self.assertEqual(g['status'], 'READ')
        self.assertEqual(g['summary'], ['Structure on 5m: up-trend.'])
        self.assertEqual(g['watch'][0]['side'], 'above')
        self.assertGreaterEqual(g['drawn'], 2)
        self.assertEqual(g['alerts'][0]['works'], False)


class CompanyViewTests(unittest.TestCase):
    """Phase 9: for a share, the app's combined fundamental and technical view rides along with the reading."""
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=21)
        cls.data, cls.truth = render(cls.candles)
        cls.rows = app_rows(cls.candles)
        cls.share = {'instrument': {'status': 'READ', 'kind': 'equity', 'symbol': 'RELIANCE'}, 'timeframe': PARSED['timeframe']}

    def link(self, body):
        link = FakeLink(self.rows, levels_body(self.candles), drawings=drawings_body(self.rows))
        link.company_body = body
        return link

    def test_a_share_gets_the_company_view_and_the_popup_its_short_form(self):
        from engine.store import Store
        r = read_picture(self.data)
        link = self.link(company_body())
        link_reading(r, self.share, link)
        c = r['company']
        self.assertEqual((c['status'], c['symbol'], c['investment']['decision']), ('READ', 'RELIANCE', 'HOLD'))
        self.assertNotIn('INVESTMENT DECISION', [x['label'] for x in c['summary']])     # shown once, as the decision
        self.assertEqual([t['signal'] for t in c['trading']], ['NO TRADE', 'BUY (developing)'])
        self.assertIn(('company', 'RELIANCE'), link.asked)
        self.assertEqual(Store.summary(r)['company']['investment']['entry_zone'], [1200.0, 1240.0])

    def test_an_index_has_no_company_and_a_silent_app_is_said(self):
        r = read_picture(self.data)
        link = self.link(company_body())
        link_reading(r, PARSED, link)                                                   # NIFTY
        self.assertIsNone(r['company'])
        self.assertNotIn('company', [a[0] for a in link.asked])
        r = read_picture(self.data)
        link_reading(r, self.share, self.link(None))
        self.assertEqual(r['company']['status'], 'DATA INSUFFICIENT')
        self.assertIn('no company view', r['company']['reason'])

    def test_a_technical_side_still_being_made_is_asked_again_soon(self):
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(req.full_url)
                return io.BytesIO(json.dumps(company_body(preparing=True)).encode())
        link = AppLink(url='http://127.0.0.1:8765', opener=Opener())
        body, err = link.company('RELIANCE')
        self.assertTrue(body['preparing'])
        self.assertTrue(calls[0].startswith('http://127.0.0.1:8765/api/v1/chart-link/company/RELIANCE'))
        link.company('RELIANCE')
        self.assertEqual(len(calls), 1)                                                 # cached for now ...
        key = next(iter(link.cache))
        import time as _t
        self.assertLess(_t.monotonic() - link.cache[key][0], 400)
        self.assertGreaterEqual(_t.monotonic() - link.cache[key][0], 300 - 15 - 1)     # ... but only for about 15 s


class HigherTimeframeAndOverlayTests(unittest.TestCase):
    """Phase 5: a 1-hour line drawn on the 5-minute picture, and the overlay shapes the extension draws."""
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=21)
        cls.data, cls.truth = render(cls.candles)
        cls.rows = app_rows(cls.candles)
        cls.r = read_picture(cls.data)
        link_reading(cls.r, PARSED, FakeLink(cls.rows, levels_body(cls.candles), drawings=drawings_body(cls.rows),
                                             mtf=mtf_body(cls.rows)))

    def test_a_one_hour_line_follows_its_hours(self):
        mt = self.r['mtf']
        self.assertEqual(mt['status'], 'READ')
        self.assertIn('mixed', mt['alignment']['text'])
        line = next(d for d in mt['items'] if d['type'] == 'trendline')
        hs, f = hours(), self.truth['f']
        by_x = {round(c['x'], 1): c['time'] for c in self.r['candles']['items'] if c.get('time')}
        checked = 0
        for q in line['draw']['points'][:-1]:                              # the last point is the extension to the edge
            t = by_x[round(q['x'], 1)]
            j = max(k for k, h in enumerate(hs) if h <= t)
            k = j + (t - hs[j]) / 3600
            self.assertAlmostEqual(q['y'], f(self.rows[60]['l'] + 5.0 * (k - 2)), delta=1.5)
            checked += 1
        self.assertGreater(checked, 10)
        zone = next(d for d in mt['items'] if d['type'] == 'zone')
        self.assertAlmostEqual(zone['draw']['y2'], f(zone['boundaries']['low']), delta=1.5)
        fib = next(d for d in mt['items'] if d['type'] == 'fibonacci')
        self.assertEqual([x['label'] for x in fib['draw']['rows']], ['61.8%'])  # higher timeframe: key levels only

    def test_overlay_shapes(self):
        from engine import overlay as OV
        o = OV.payload(self.r)
        self.assertEqual(o['status'], 'READY')
        self.assertEqual((o['size']['w'], o['size']['h']), tuple(self.r['size']))
        layers = {sh['layer'] for sh in o['shapes']}
        self.assertTrue({'levels', 'zones', 'trendlines', 'fibonacci', 'harmonics', 'htf'} <= layers, layers)
        self.assertEqual(sum(o['counts'].values()), len(o['shapes']))
        for sh in o['shapes']:
            self.assertIn(sh['type'], ('rect', 'seg', 'poly'))
            if sh['type'] != 'poly':
                self.assertTrue(all(isinstance(sh[k], (int, float)) for k in ('x1', 'y1', 'x2', 'y2')))
        htf = [sh for sh in o['shapes'] if sh['layer'] == 'htf']
        self.assertTrue(any(sh['type'] == 'poly' for sh in htf))
        self.assertTrue(all(sh['label'] is None or sh['label'].startswith('1h ') for sh in htf))
        self.assertIn('Timeframes in step', o['alignment'])
        self.assertEqual(OV.payload({'status': 'DATA INSUFFICIENT', 'reason': 'blank'})['shapes'], [])

    def test_overlay_route_and_summary(self):
        from engine.store import Store
        self.assertIn('mixed', Store.summary(self.r)['mtf']['text'])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        client = TestClient(create_app(tmp.name, worker=False), base_url='http://127.0.0.1:8777', client=('127.0.0.1', 50000))
        got = client.get('/api/overlay?chart_key=NIFTY|5m').json()
        self.assertEqual((got['status'], got['shapes']), ('NOTHING TO DRAW', []))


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
