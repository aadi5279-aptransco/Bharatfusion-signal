"""Phase 4: chart patterns and harmonics as drawings (insights/drawing_patterns.py), the alerts on closes
(insights/drawing_alerts.py) and the back-test's trade and yardstick rules (insights/drawing_study.py), on KNOWN prices."""
import json
import unittest

import numpy as np
import pandas as pd

from insights import drawing_alerts as AL, drawing_patterns as DP, drawings as DR
from insights.tests.test_drawings import by_type, candles, channel, tri


def arrays(closes, highs=None, lows=None):
    c = np.asarray(closes, float)
    h = np.asarray(highs if highs is not None else c+.05, float)
    l = np.asarray(lows if lows is not None else c-.05, float)
    return c, h, l


class AlertTests(unittest.TestCase):
    flat = dict(dir=1, price=100., slope=0.)

    def test_breakout_then_retest(self):
        c, h, l = arrays([99, 99.5, 99.8, 100.5, 100.8, 100.4, 100.9])
        l[5] = 100.1                                                       # comes back to the level, closes above
        ev = AL.scan(self.flat, c, h, l, atr=1., start=1, end=6, last=6)
        self.assertEqual([(e['kind'], e['i']) for e in ev], [('BREAKOUT', 3), ('RETEST', 5)])

    def test_failed_breakout_and_rearm(self):
        c, h, l = arrays([99, 99.6, 100.5, 99.7, 99.5, 100.6])
        ev = AL.scan(self.flat, c, h, l, atr=1., start=1, end=5, last=5)
        self.assertEqual([(e['kind'], e['i']) for e in ev], [('BREAKOUT', 2), ('FAILED', 3), ('BREAKOUT', 5)])

    def test_a_wick_or_a_tiny_close_is_not_a_breakout(self):
        c, h, l = arrays([99, 99.5, 99.9, 100.05, 99.8], highs=[99.1, 99.6, 101.5, 100.1, 99.9])
        self.assertEqual(AL.scan(self.flat, c, h, l, atr=1., start=1, end=4, last=4), [])   # 100.05 is within 0.1 ATR

    def test_sloped_level_and_downside(self):
        rising = dict(dir=-1, price=110., slope=1.)                        # a rising support line, 110 on candle 10
        closes = [100+i+.5 for i in range(10)]+[109.4]                     # candle 10 closes .6 under the line
        c, h, l = arrays(closes)
        ev = AL.scan(rising, c, h, l, atr=1., start=1, end=10, last=10)
        self.assertEqual([(e['kind'], e['i']) for e in ev], [('BREAKOUT', 10)])
        self.assertAlmostEqual(ev[0]['level'], 110.)

    def test_reversal_name_for_harmonics(self):
        c, h, l = arrays([99, 99.5, 100.5])
        ev = AL.scan(dict(self.flat, kind='reversal'), c, h, l, atr=1., start=1, end=2, last=2)
        self.assertEqual(ev[0]['kind'], 'REVERSAL')

    def test_live_alerts_come_with_the_drawings(self):
        out = DR.build(channel(), '5m')
        self.assertIn('alerts', out)
        for d in out['drawings']:
            self.assertTrue(d.get('triggers'), d['type'])
            for tr in d['triggers']:
                self.assertIn(tr['dir'], (1, -1))
                self.assertIn('slope', tr)
        json.dumps(out, allow_nan=False)


class HarmonicTests(unittest.TestCase):
    def test_bullish_gartley_prz(self):
        X, A = 100., 110.
        B = A-.618*(A-X)
        C = B+.618*(A-B)
        fits = {f['name']: f for f in DP._fit(X, A, B, C)}
        self.assertIn('Gartley', fits)
        self.assertNotIn('Bat', fits)                                      # B at 0.618 is no Bat (0.382-0.5)
        lo, hi = fits['Gartley']['prz']
        self.assertAlmostEqual(lo, A-(.786+DP.RATIO_TOL)*10, places=6)     # the D level from XA, with its tolerance ...
        self.assertAlmostEqual(hi, A-(.786-DP.RATIO_TOL)*10, places=6)
        self.assertTrue(fits['Gartley']['up'])

    def test_bearish_mirror(self):
        X, A = 110., 100.
        B = A+.618*(X-A)
        C = B-.618*(B-A)
        fit = {f['name']: f for f in DP._fit(X, A, B, C)}['Gartley']
        self.assertFalse(fit['up'])
        lo, hi = fit['prz']
        self.assertTrue(lo < A+.786*10 < hi)

    def test_ab_equals_cd(self):
        fit = DP._abcd(110., 100., 107.)                                   # BC/AB = 0.7, D near 97
        self.assertEqual(fit['name'], 'AB=CD')
        lo, hi = fit['prz']
        self.assertTrue(lo <= 97 <= hi)
        self.assertIsNone(DP._abcd(110., 100., 109.5))                     # BC/AB 0.95: not an AB=CD

    def statuses(self, after):
        """A bullish Gartley whose C is a confirmed swing, then `after` closes."""
        X, A = 100., 110.
        B = A-.618*10
        C = B+.618*(A-B)
        path = list(np.linspace(105, X, 10))+list(np.linspace(X, A, 10))+list(np.linspace(A, B, 8))+list(np.linspace(B, C, 8))
        path += list(np.linspace(C, 106, 6))+after
        f = DR.ta.features(candles(path, wick=.05))
        x = DR._Chart(f, '5m', None)
        pts = [dict(i=9, at=12, price=X), dict(i=19, at=22, price=A), dict(i=27, at=30, price=B), dict(i=35, at=38, price=C)]
        fit = {g['name']: g for g in DP._fit(X, A, B, C)}['Gartley']
        return DP._harmonic_drawing(x, pts, fit, None)

    def test_waiting_in_held_and_failed(self):
        self.assertEqual(self.statuses([105.5, 105])['status'], 'WAITING FOR THE PRZ')
        self.assertEqual(self.statuses([104, 103, 102.2])['status'], 'IN THE PRZ')
        d = self.statuses([104, 103, 102.2, 103.5])
        self.assertEqual(d['status'], 'HELD')
        self.assertEqual(d['triggers'][0]['kind'], 'reversal')
        self.assertEqual(d['direction'], 1)
        self.assertAlmostEqual(d['breakout_level'], d['boundaries']['prz']['high'])
        self.assertEqual(self.statuses([104, 103, 102.2, 100.5])['status'], 'FAILED')
        self.assertEqual(self.statuses([104, 100.0])['status'], 'FAILED')   # straight through without a close inside


class ChartPatternTests(unittest.TestCase):
    def test_double_bottom_from_the_shared_rules(self):
        legs = [(112, 100, 14), (100, 106, 10), (106, 100.2, 10), (100.2, 104.5, 8)]
        path = [110+1.5*tri(i, 12) for i in range(30)]
        for a, b, n in legs:                     # each leg starts one step after the last one ended: one clear low each
            path += list(np.linspace(a, b, n))[1 if path else 0:]
        f = candles(path, wick=.2)
        f['open'] = f['close']                     # each candle's high and low from its own close: one clear low per bottom
        f['high'], f['low'] = f['close']+.2, f['close']-.2
        out = DR.build(f, '15m')
        pats = by_type(out, 'pattern')
        names = [p['name'] for p in pats]
        self.assertIn('Double Bottom', names, out['counts'])
        d = next(p for p in pats if p['name'] == 'Double Bottom')
        self.assertEqual(d['direction'], 1)
        self.assertEqual(d['status'], 'FORMED')
        tr = d['triggers'][0]
        self.assertAlmostEqual(tr['price'], 106.2, delta=.3)               # the neckline: the high between the bottoms
        self.assertAlmostEqual(d['target']['price'], tr['price']+tr['height'], delta=.01)
        self.assertIn('shared pattern rules', d['observation'])
        for k in ('name', 'start', 'end', 'boundaries', 'breakout_level', 'direction', 'confirmation', 'invalidation',
                  'target', 'quality', 'observation'):
            self.assertIn(k, d)


class StudyRuleTests(unittest.TestCase):
    def setUp(self):
        from insights import drawing_study as S
        self.S = S

    def frame(self, rows):
        idx = pd.date_range('2025-01-06 10:00', periods=len(rows), freq='15min', tz='Asia/Kolkata')
        f = pd.DataFrame(rows, columns=['open', 'high', 'low', 'close'], index=idx)
        mins = (f.index.hour*60+f.index.minute).to_numpy()
        day = np.array([d.toordinal() for d in f.index.date])
        arr = tuple(f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))+(mins, day)
        return f, arr, {f.index[0].date(): 930}

    def test_stop_first_and_costs(self):
        f, arr, shut = self.frame([(99, 100.6, 98.9, 100.5), (100.6, 103, 98.9, 102), (102, 102, 101, 101.5)])
        t = self.S.trade(f, arr, 0, 1, 100., 2., 103., .10, shut)        # stop 99.0, target 103 (> 1R) in the same candle
        self.assertEqual((t['entry'], t['why'], t['exit']), (100.6, 'stop', 99.))
        self.assertAlmostEqual(t['net'], (99-100.6)/100.6*100-.10, places=4)

    def test_target_and_default_2r(self):
        f, arr, shut = self.frame([(99, 100.6, 98.9, 100.5), (100.5, 101, 100, 100.8), (100.8, 104.5, 100.7, 104)])
        t = self.S.trade(f, arr, 0, 1, 100., 2., None, .04, shut)         # no drawing target: 2R = 100.5 + 2*1.5
        self.assertEqual((t['why'], t['exit']), ('target', 103.5))

    def test_square_off_and_late_entries(self):
        rows = [(99, 100.6, 98.9, 100.5)]+[(100.6, 101, 100.2, 100.7)]*20
        f, arr, shut = self.frame(rows)
        t = self.S.trade(f, arr, 0, 1, 100., 2., 110., .10, shut)
        self.assertEqual(t['why'], 'square-off')
        self.assertEqual(f.index[0].hour*60+f.index[0].minute+15*t['bars'], 900)   # exits at the close of the 15:00 candle
        late = self.frame([(99, 100.6, 98.9, 100.5)]*20)
        self.assertIsNone(self.S.trade(late[0], late[1], 19, 1, 100., 2., None, .1, late[2]))

    def test_yardstick(self):
        s = lambda n, net, pf: dict(n=n, avg_net=net, pf=pf, win=50., avg_r=.1)
        summary = dict(EARLIER=dict(groups={'zones BREAKOUT': s(150, .02, 1.2), 'zones RETEST': s(50, .3, 2.),
                                            'fibonacci BREAKOUT': s(500, -.01, .9), 'patterns RETEST': s(300, .01, 1.05)}),
                       LATER=dict(groups={'zones BREAKOUT': s(80, -.02, .8), 'harmonics REVERSAL': s(20, .1, 1.5)}))
        v = self.S.decide(summary)
        self.assertTrue(v['zones BREAKOUT']['works'])
        self.assertIn('later year: 80 trades', v['zones BREAKOUT']['later_note'])  # reported, never decides
        self.assertIn('only 50 trades', v['zones RETEST']['why'])
        self.assertIn('lost after costs', v['fibonacci BREAKOUT']['why'])
        self.assertIn('below 1.1', v['patterns RETEST']['why'])
        self.assertFalse(v['harmonics REVERSAL']['works'])


if __name__ == '__main__':
    unittest.main()
