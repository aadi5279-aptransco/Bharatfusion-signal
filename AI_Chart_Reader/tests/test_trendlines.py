"""The Trendlines button: lines, shape, support and resistance and the direction on made-up candles, and where they are drawn."""
import math
import unittest

from chartgen import random_candles, render
from engine import overlay, trendlines as TL
from engine.enrich import link_reading
from engine.store import Store
from engine.vision.reader import read_picture
from test_coords import PARSED, FakeLink, app_rows, levels_body


def wave(n=160, slope=.5, size=6., base=1000., period=20, squeeze=0., last=None):
    """A zigzag around a straight line; squeeze > 0 makes the swings smaller towards the end."""
    out, prev = [], None
    for i in range(n):
        c = base+slope*i+size*(1-squeeze*i/n)*math.sin(2*math.pi*i/period)
        o = c-slope if prev is None else prev
        out.append(dict(o=o, h=max(o, c)+.4, l=min(o, c)-.4, c=c))
        prev = c
    for c in last or []:
        out.append(dict(o=prev, h=max(prev, c)+.4, l=min(prev, c)-.4, c=c))
        prev = c
    return out


class Lines(unittest.TestCase):
    def test_a_rising_market(self):
        r = TL.analyse(wave())
        self.assertEqual((r['status'], r['direction']['word'], r['direction']['strong']), ('READ', 'UP', True))
        names = {x['name'] for x in r['lines']}
        self.assertIn('Main uptrend line', names)
        self.assertIn('Main rising resistance line', names)
        self.assertEqual(r['shape']['name'], 'Rising channel')
        line = next(x for x in r['lines'] if x['name'] == 'Main uptrend line')
        self.assertAlmostEqual(line['slope'], .5, delta=.05)
        self.assertGreaterEqual(line['touches'], 3)
        self.assertTrue(all(a['price'] < r['price'] for a in r['support']) and all(a['price'] > r['price'] for a in r['resistance']))
        self.assertIn('would weaken it', r['turn'])

    def test_the_mirror_falls(self):
        up, down = TL.analyse(wave()), TL.analyse(wave(slope=-.5, size=-6.))
        self.assertEqual((down['direction']['word'], down['direction']['points']), ('DOWN', -up['direction']['points']))
        self.assertEqual(down['shape']['name'], 'Falling channel')

    def test_a_flat_market_is_sideways(self):
        r = TL.analyse(wave(slope=0.))
        self.assertEqual(r['direction']['word'], 'SIDEWAYS')
        self.assertIn('Sideways channel', r['shape']['name'])
        self.assertIn('wait for a close outside', r['turn'])
        self.assertTrue(any('flat zone' in x['why'] for x in r['support']+r['resistance']))

    def test_closing_lines_are_a_triangle_not_a_channel(self):
        self.assertEqual(TL.analyse(wave(slope=0., squeeze=.8))['shape']['name'], 'Symmetrical triangle')

    def test_a_broken_line_changes_sides(self):
        base = wave()
        c = base[-1]['c']
        r = TL.analyse(base+wave(1, last=[c-6*k for k in range(1, 7)])[1:])
        x = next(x for x in r['lines'] if x['name'] == 'Main uptrend line')
        self.assertTrue(x['status'].startswith('BROKEN'))
        self.assertEqual(x['role'], 'resistance')
        self.assertIn('was broken', x['text'])
        self.assertTrue(any(v['points'] == -2 for v in r['direction']['votes']))
        self.assertNotEqual(r['direction']['word'], 'UP')

    def test_higher_timeframes_count(self):
        a = TL.analyse(wave(slope=0.))['direction']['points']
        self.assertEqual(TL.analyse(wave(slope=0.), dict(h1=1, day=1))['direction']['points'], a+2)

    def test_a_line_never_has_a_close_through_it(self):
        for seed in range(6):
            c = [dict(o=x['o'], h=x['h'], l=x['l'], c=x['c']) for x in random_candles(260, seed=seed)]
            r = TL.analyse(c)
            for x in r['lines']:
                s = 1 if x['kind'] == 'L' else -1
                end = x['broken'] if x['broken'] is not None else len(c)
                worst = min(s*(c[i]['c']-(x['p1']+x['slope']*(i-x['i1']))) for i in range(x['i1'], end))
                self.assertGreaterEqual(worst, -TL.TOL*r['atr']-.01)

    def test_too_few_candles(self):
        self.assertEqual(TL.analyse(wave(20))['status'], 'DATA INSUFFICIENT')


class OnTheChart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candles = random_candles(160, seed=9)
        cls.data, _ = render(cls.candles)

    def check(self, r):
        t = r['trendlines']
        self.assertEqual(t['status'], 'READ')
        self.assertTrue(t['shapes'])
        left, top, right, bottom = r['layout']['price_pane']
        for s in t['shapes']:
            self.assertEqual(s['layer'], 'tl')
            self.assertTrue(left-1 <= s['x1'] < s['x2'] <= right+1)
        p = overlay.payload(r)
        self.assertEqual(p['counts']['tl'], len(t['shapes']))
        self.assertEqual(p['trend']['word'], t['direction']['word'])
        short = Store.summary(r)['trend']
        self.assertEqual(short['support'], t['support'])
        self.assertNotIn('shapes', short)
        return t

    def test_on_the_pictures_own_candles(self):
        r = read_picture(self.data)
        link_reading(r, PARSED, None)
        t = self.check(r)
        self.assertIn('read off the picture', t['source'])

    def test_on_dhans_candles_when_matched(self):
        r = read_picture(self.data)
        rows = app_rows(self.candles)
        link_reading(r, PARSED, FakeLink(rows, levels_body(self.candles)))
        self.assertEqual(r['chart_map']['status'], 'MATCHED')
        t = self.check(r)
        self.assertIn('Dhan candles', t['source'])
        by = {x['name']: x for x in t['lines']}
        for s in t['shapes']:                                        # a line passes over its own first swing on the picture
            x = next((x for n, x in by.items() if s['label'] and n in s['label']), None)
            if x is None:
                continue
            want = next((i for i in r['candles']['items'] if i.get('time') == rows[x['i1']]['t']), None)
            if want:
                self.assertAlmostEqual(s['x1'], want['x'], delta=3)


if __name__ == '__main__':
    unittest.main()
