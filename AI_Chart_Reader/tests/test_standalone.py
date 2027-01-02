"""Phase 9 standalone mode: drawings from the picture's own candles when the BharatSignal app gives none, on any chart."""
import unittest

import chartgen
from chartgen import random_candles, render
from engine import overlay, standalone as S
from engine.enrich import link_reading
from engine.store import Store
from engine.vision.reader import read_picture
from test_coords import PARSED, FakeLink, app_rows, levels_body

OPTION = {'instrument': {'status': 'READ', 'kind': 'option', 'symbol': 'NIFTY24500CE'}, 'timeframe': PARSED['timeframe']}
FOREIGN = {'instrument': {'status': 'READ', 'kind': 'equity_foreign', 'symbol': 'AAPL', 'display': 'AAPL'}, 'timeframe': PARSED['timeframe']}


class PictureOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=9)
        cls.data, cls.truth = render(cls.candles)
        cls.reading = read_picture(cls.data)

    def test_swings_from_the_picture_are_the_true_swings(self):
        picture = self.reading['candles']['items']
        truth = [dict(i=k, x=c['x'], o=c['o'], h=c['h'], l=c['l'], c=c['c']) for k, c in enumerate(self.truth['candles'])]
        tol = 2 * self.reading['candles']['precision']
        half = self.reading['candles']['pitch_px'] / 2
        got, want = S.swings(picture[:-1]), S.swings(truth[:-1])
        self.assertGreaterEqual(len(want), 6)
        found = 0
        for w in want:                                                            # the same candle: within half a candle width
            hit = [g for g in got if g['kind'] == w['kind'] and abs(g['x'] - w['x']) <= half]
            if hit:
                found += 1
                self.assertAlmostEqual(hit[0]['price'], w['price'], delta=tol)
        self.assertGreaterEqual(found, len(want) - 1)                             # at most one differs, at the picture's edge
        self.assertLessEqual(len(got), len(want) + 1)

    def test_zones_trendline_fibonacci_and_guide(self):
        d = S.analyse(self.reading, '15m', 'The BharatSignal app is not reachable.')
        self.assertEqual((d['status'], d['source']), ('READ', 'picture'))
        self.assertEqual(d['tf'], '15m (picture)')
        self.assertEqual(d['counts'], {'zones': 2, 'trendlines': 1, 'fibonacci': 1})
        close = self.reading['candles']['items'][-2]['c']
        for z in (x for x in d['items'] if x['type'] == 'zone'):
            b = z['boundaries']
            self.assertEqual(z['role'], 'resistance' if b['low'] > close else 'support' if b['high'] < close else 'inside')
            self.assertGreaterEqual(z['touches'], 2)
            self.assertEqual(z['draw']['shape'], 'rect')
        self.assertIn('up-trend', d['guide']['summary'][0])
        self.assertIn('lost after costs', d['guide']['tested'])
        self.assertTrue(all(a['tested']['works'] is False for a in d['alerts']))
        self.assertTrue(d['guide']['watch'])
        self.assertIn('not reachable', d['guide']['note'])

    def test_every_chart_style(self):
        for theme in chartgen.THEMES:
            for kw in ({}, dict(log=True), dict(volume='pane', decimals=1), dict(grid=False, legend=False, price_line=False)):
                r = read_picture(render(self.candles, theme=theme, **kw)[0])
                d = S.analyse(r, '5m')
                self.assertEqual(d['status'], 'READ', (theme, kw, d.get('reason')))
                self.assertGreaterEqual(d['counts'].get('zones', 0), 1, (theme, kw))

    def test_too_few_candles_or_no_scale_is_said(self):
        r = dict(self.reading, candles=dict(self.reading['candles'], items=self.reading['candles']['items'][:10]))
        self.assertIn('Only 10 candles', S.analyse(r)['reason'])
        self.assertEqual(S.analyse(dict(self.reading, price_scale={}))['reason'], 'No price scale on this picture.')


class TakesOver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=9)
        cls.data, _ = render(cls.candles)
        cls.rows = app_rows(cls.candles)

    def test_the_app_is_stopped(self):
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink(self.rows, levels_body(self.candles), down=True))
        self.assertEqual((r['drawings']['status'], r['drawings']['source']), ('READ', 'picture'))
        g = Store.summary(r)['guide']
        self.assertEqual(g['tf'], '5m (picture)')
        shapes = overlay.build(r)['shapes']                                       # drawn on the broker's chart as well
        self.assertTrue(any(s['layer'] == 'zones' for s in shapes))
        self.assertTrue(any(s['layer'] == 'trendlines' for s in shapes))

    def test_the_link_is_off_or_the_chart_is_not_one_the_app_reads(self):
        for parsed, link in ((PARSED, None), (OPTION, FakeLink(self.rows)), (FOREIGN, FakeLink(self.rows))):
            r = read_picture(self.data)
            link_reading(r, parsed, link)
            self.assertNotEqual(r['chart_link']['status'], 'LINKED')
            self.assertEqual(r['drawings']['status'], 'READ', parsed)
            self.assertTrue(r['drawings']['app_reason'])
            self.assertEqual(r['levels']['status'], 'DATA INSUFFICIENT')          # period levels still need dates

    def test_the_apps_drawings_win_when_it_answers(self):
        from test_coords import drawings_body
        r = read_picture(self.data)
        link_reading(r, PARSED, FakeLink(self.rows, levels_body(self.candles), drawings=drawings_body(self.rows)))
        self.assertNotEqual(r['drawings'].get('source'), 'picture')


if __name__ == '__main__':
    unittest.main()
