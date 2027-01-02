"""Zones, trendlines, channels, pitchfork, Fibonacci and the guide (insights/drawings.py), on candles drawn from KNOWN
geometry: a rising channel, a flat range, one leg up. Plus the any-timeframe rule of insights/chart_link.py."""
import unittest

import numpy as np
import pandas as pd

from insights import drawings as DR
from insights.config import IST

FIELDS = ('name', 'timeframe', 'start', 'end', 'boundaries', 'breakout_level', 'direction', 'status', 'confirmation',
          'invalidation', 'target', 'quality', 'observation', 'layer', 'id')


def tri(i, period):
    """A triangle wave from -1 to 1: troughs at multiples of `period`, peaks half way."""
    ph = (i % period)/period
    return 4*ph-1 if ph < .5 else 3-4*ph


def candles(closes, wick=.3):
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range('2026-12-01 09:15', periods=len(c), freq='5min', tz=IST)
    return pd.DataFrame(dict(open=o, high=np.maximum(o, c)+wick, low=np.minimum(o, c)-wick, close=c, volume=1e5), index=idx)


def channel(n=200, slope=.2, amp=3., period=16):
    return candles([100+slope*i+amp*tri(i, period) for i in range(n)])


def by_type(out, kind):
    return [d for d in out['drawings'] if d['type'] == kind]


class TrendlineChannelTests(unittest.TestCase):
    def test_rising_channel_is_found_with_its_slope(self):
        out = DR.build(channel(), '5m')
        self.assertEqual(out['status'], 'READ')
        lines = [d for d in by_type(out, 'trendline') if d['name'].startswith('Rising')]
        self.assertTrue(lines, out['counts'])
        t = lines[0]
        self.assertEqual(t['status'], 'INTACT')
        self.assertAlmostEqual(t['boundaries'][0]['slope'], .2, delta=.02)
        # the line passes through the troughs: low = 100 + .2 i - 3 - .3
        p1 = t['start']
        i1 = len(channel())-1-p1['back']
        self.assertAlmostEqual(p1['price'], 100+.2*i1-3.3, delta=.05)
        self.assertGreaterEqual(t['touches'], 3)
        self.assertEqual(t['direction'], -1)                               # a support line breaks downward
        self.assertIn('close below', t['confirmation'])
        ch = by_type(out, 'channel')
        self.assertTrue(ch)
        self.assertEqual(ch[0]['status'], 'INSIDE')
        self.assertAlmostEqual(ch[0]['height'], 6.6, delta=.2)            # peaks 3.3 above the mid line, troughs 3.3 below
        self.assertAlmostEqual(ch[0]['target']['up']['price']-ch[0]['breakout_level']['up'], ch[0]['height'], delta=.02)

    def test_every_drawing_has_the_spec_fields(self):
        import json
        out = DR.build(channel(), '5m')
        json.dumps(out, allow_nan=False)                                   # plain numbers only, no NaN: the engine sends it on
        f = channel()
        f['volume'] = np.nan                                               # index candles carry no volume
        json.dumps(DR.build(f, '5m'), allow_nan=False)
        self.assertTrue(out['drawings'])
        for d in out['drawings']:
            for k in FIELDS:
                self.assertIn(k, d, (d['type'], k))
            self.assertTrue(0 <= d['quality']['score'] <= 100)
            self.assertTrue(d['observation'])
            self.assertEqual(d['basis'], 'calculated')
            for p in (d['start'], d['end']):
                self.assertEqual(set(p), {'t', 'at', 'back', 'price'})

    def test_a_close_breaks_it_and_a_wick_does_not(self):
        f = channel()
        line_now = 100+.2*len(f)-3.3
        wick = candles(list(f.close)+[line_now+1.0])
        wick.iloc[-1, wick.columns.get_loc('low')] = line_now-4          # a long wick through the line, close above it
        lines = [d for d in by_type(DR.build(wick, '5m'), 'trendline') if d['name'].startswith('Rising')]
        self.assertEqual(lines[0]['status'], 'INTACT')
        drop = list(f.close)+[line_now-2.5, line_now-3.5, line_now-4.0]
        out = DR.build(candles(drop), '5m')
        broken = [d for d in by_type(out, 'trendline') if d['name'].startswith('Rising') and d['status'] != 'INTACT']
        self.assertTrue(broken, [d['status'] for d in by_type(out, 'trendline')])
        self.assertEqual(broken[0]['status'], 'BROKEN')
        self.assertIn('Broken: closed below it', broken[0]['confirmation'])
        n = len(drop)
        back_to_line = drop+[100+.2*n-3.3-.6]                              # reaches the line, closes under it
        f2 = candles(back_to_line)
        f2.iloc[-1, f2.columns.get_loc('high')] = 100+.2*n-3.3
        retested = [d for d in by_type(DR.build(f2, '5m'), 'trendline') if d['name'].startswith('Rising')
                    and d['status'] != 'INTACT']
        self.assertEqual(retested[0]['status'], 'BROKEN, RETESTED')

    def test_a_failed_break_is_not_drawn(self):
        f = channel()
        line_now = 100+.2*len(f)-3.3
        back = list(f.close)+[line_now-2.5, line_now+2.0, line_now+2.5]
        out = DR.build(candles(back), '5m')
        self.assertFalse([d for d in by_type(out, 'trendline') if d['status'].startswith('BREAK FAILED')])


class ZoneTests(unittest.TestCase):
    def test_range_gives_resistance_and_support(self):
        f = candles([105+5*tri(i, 20) for i in range(220)])
        out = DR.build(f, '5m')
        z = by_type(out, 'zone')
        res = [d for d in z if d['role'] == 'resistance']
        sup = [d for d in z if d['role'] == 'support']
        self.assertTrue(res and sup, [(d['role'], d['boundaries']) for d in z])
        self.assertTrue(res[0]['boundaries']['low'] <= 110.3 <= res[0]['boundaries']['high'])
        self.assertTrue(sup[0]['boundaries']['low'] <= 99.7 <= sup[0]['boundaries']['high'])
        self.assertGreaterEqual(res[0]['touches'], 4)
        self.assertEqual(res[0]['breakout_level'], res[0]['boundaries']['high'])
        self.assertEqual((res[0]['direction'], sup[0]['direction']), (1, -1))
        self.assertIn('no close has crossed it', res[0]['observation'])
        self.assertEqual(res[0]['quality']['parts']['respected'], 20)

    def test_a_level_crossed_again_and_again_is_not_a_zone(self):
        closes = [105+(1 if i % 2 else -1)*1.5 for i in range(80)]
        f = DR.ta.features(candles(closes))
        x = DR._Chart(f, '5m', None)
        s = dict(swings=[dict(i=10, at=15, kind='H', price=105.0, label='H')],
                 internal_swings=[dict(i=30, at=32, kind='H', price=105.1, label='H')])
        self.assertEqual(DR._clusters(x, s), [])


class FibAndPitchforkTests(unittest.TestCase):
    def leg(self):
        closes = [100+2*tri(i, 20) for i in range(40)]                  # a base with swings at 102 and 98
        closes += list(np.linspace(98, 120, 40))                         # the rise closes above 102: an up-trend
        closes += list(np.linspace(119.5, 112, 15))
        closes += [112+.3*tri(i, 4) for i in range(10)]
        return candles(closes)

    def test_fibonacci_of_the_last_leg(self):
        out = DR.build(self.leg(), '5m')
        self.assertTrue(out['guide']['summary'][0].startswith('Structure on 5m: up-trend'), out['guide']['summary'][0])
        fib = by_type(out, 'fibonacci')
        self.assertTrue(fib)
        d = fib[0]
        self.assertEqual(d['direction'], 1)
        lo, hi = d['boundaries']['low'], d['boundaries']['high']
        self.assertAlmostEqual(hi, 120.3, delta=.01)
        self.assertLess(lo, 100)
        lv = {x['label']: x['price'] for x in d['levels']}
        self.assertAlmostEqual(lv['61.8%'], hi-.618*(hi-lo), delta=.01)
        self.assertAlmostEqual(lv['127.2%'], lo+1.272*(hi-lo), delta=.01)
        self.assertAlmostEqual(d['retraced'], 100*(hi-out['price'])/(hi-lo), delta=.2)
        self.assertEqual(d['breakout_level'], hi)
        self.assertEqual(d['target']['price'], lv['127.2%'])

    def test_pitchfork_median_runs_through_the_middle(self):
        out = DR.build(channel(), '5m')
        pf = by_type(out, 'pitchfork')
        self.assertTrue(pf)
        d = pf[0]
        med = next(b for b in d['boundaries'] if b['role'] == 'median')
        up = next(b for b in d['boundaries'] if b['role'] == 'upper')
        lo = next(b for b in d['boundaries'] if b['role'] == 'lower')
        n = len(channel())-1
        i1, i2 = n-up['p1']['back'], n-lo['p1']['back']
        mid_i, mid_p = (i1+i2)/2, (up['p1']['price']+lo['p1']['price'])/2
        i0 = n-med['p1']['back']
        self.assertAlmostEqual(med['p1']['price']+med['slope']*(mid_i-i0), mid_p, delta=.02)
        self.assertAlmostEqual(up['slope'], med['slope'], places=6)
        self.assertEqual(d['start']['price'], med['p1']['price'])


class GuideTests(unittest.TestCase):
    def test_guide_lists_what_to_watch(self):
        f = candles([105+5*tri(i, 20) for i in range(220)])
        out = DR.build(f, '5m', now_price=float(f.close.iloc[-1]), forming=True)
        g = out['guide']
        self.assertTrue(g['summary'][0].startswith('Structure on 5m'))
        self.assertIn('candle still forming', g['summary'][1])
        sides = [w['side'] for w in g['watch']]
        self.assertIn('above', sides)
        self.assertIn('below', sides)
        above = [abs(w['distance_pct']) for w in g['watch'] if w['side'] == 'above']
        self.assertEqual(above, sorted(above))
        self.assertIn('Not a buy or sell signal', g['note'])

    def test_the_forming_price_moves_only_the_guide(self):
        f = channel()
        a = DR.build(f, '5m')
        b = DR.build(f, '5m', now_price=float(f.close.iloc[-1])+.05, forming=True)
        strip = lambda o: [(d['name'], d['status'], d['breakout_level'] if not isinstance(d['breakout_level'], dict)
                            else tuple(d['breakout_level'].values())) for d in o['drawings'] if d['type'] != 'zone']
        self.assertEqual(strip(a), strip(b))

    def test_too_few_candles(self):
        out = DR.build(channel(40), '5m')
        self.assertEqual(out['status'], 'DATA INSUFFICIENT')
        self.assertIn('60 are needed', out['reason'])


class TimeframeTests(unittest.TestCase):
    def test_swing_sizes_follow_the_technical_tab(self):
        for tf, k in (('5m', (5, 2)), ('2m', (5, 2)), ('45m', (4, 2)), ('2h', (3, 2)), ('1D', (5, 2)), ('1W', (3, 2)),
                      ('1Mo', (2, 1))):
            self.assertEqual(DR.swing_sizes(tf), k, tf)

    def test_any_minute_or_hour_timeframe(self):
        from insights.chart_link import tf_spec
        self.assertEqual(tf_spec('2m'), ('built', '1m', 2))
        self.assertEqual(tf_spec('10m'), ('built', '5m', 10))
        self.assertEqual(tf_spec('45m'), ('built', '15m', 45))
        self.assertEqual(tf_spec('75m'), ('built', '15m', 75))
        # Hours come from 15-minute candles (Dhan's 60-minute series has no 15:15 bar; fixed 21 Dec 2026).
        self.assertEqual(tf_spec('2h'), ('built', '15m', 120))
        self.assertEqual(tf_spec('60m'), ('built', '15m', 60))
        self.assertEqual(tf_spec('1h'), ('built', '15m', 60))
        self.assertEqual(tf_spec('5m'), ('fetch', '5m'))
        self.assertEqual(tf_spec('1W'), ('period', 'W'))
        for bad in ('30s', '13h', '0m', '2D', 'abc'):
            with self.assertRaises(ValueError, msg=bad):
                tf_spec(bad)


if __name__ == '__main__':
    unittest.main()
