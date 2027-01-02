"""BUY and SELL on the Renko chart, on made-up prices."""
from datetime import datetime
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights import renko, renko_results, renko_signals as rs, renko_study
from insights.config import IST
from insights.tests.test_analyse_renko import NOW, minutes


def arrays(close, opens=555):
    close = np.asarray(close, float)
    before = np.r_[close[0], close[:-1]]
    return SimpleNamespace(o=before, h=np.maximum(before, close), l=np.minimum(before, close), c=close, minute=opens+np.arange(len(close)))


def path(*points, step=1.):
    """A close every minute, moving `step` at a time from one price to the next."""
    out = [float(points[0])]
    for p in points[1:]:
        n = int(round(abs(p-out[-1])/step))
        out += list(np.linspace(out[-1], p, n+1)[1:])
    return out


# Yesterday the bricks turned at 120 several times. Today they go through it, come back and turn.
YESTERDAY = path(100, 120, 100, 120, 100, 120, 110)
BREAK = path(110, 140, 120, 150)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.close = YESTERDAY+BREAK
        self.start = len(YESTERDAY)
        self.turned = rs.turns(self.close, 5., self.start, 120., 100.)

    def test_breakout_and_retest(self):
        fits = [t for t in self.turned if 'RETEST' in t['fits']]
        self.assertEqual([(t['side'], t['end']) for t in fits], [(1, 120.)])
        price, name = fits[0]['fits']['RETEST']
        self.assertEqual(price, 120.)
        self.assertIn(name, ('Resistance tested 2 times', 'Previous day high'))
        straight = rs.turns(YESTERDAY+path(110, 160), 5., self.start, 120., 100.)
        self.assertFalse([t for t in straight if t['side'] > 0 and t['fits']])                # It never came back, so there is no signal.

    def test_falling_prices_are_the_same_rule_upside_down(self):
        flipped = rs.turns(list(240-np.array(self.close)), 5., self.start, 140., 120.)
        self.assertEqual([(t['at'], -t['side'], sorted(t['fits'])) for t in flipped], [(t['at'], t['side'], sorted(t['fits'])) for t in self.turned])

    def test_lines_come_from_before_the_day(self):
        more = rs.turns(self.close+path(150, 130, 150, 130, 160), 5., self.start, 120., 100.)
        self.assertEqual(more[:len(self.turned)], self.turned)
        names = {x[0] for t in more for x in t['fits'].values() if x}
        self.assertTrue(names <= {120., 100.}, names)


class TradeTests(unittest.TestCase):
    """The whole plan on one session that starts at 09:15 after a session that ended at 110."""
    def trades(self, today, plan=rs.PLAN, final=True, opens=555, cut=None, every=False):
        close = YESTERDAY+today
        x = arrays(close)
        x.minute = np.r_[555+np.arange(len(YESTERDAY)), opens+np.arange(len(today))]
        if cut is not None:
            x = SimpleNamespace(**{k: v[:cut] for k, v in vars(x).items()})
        turned = rs.turns(x.c, 5., len(YESTERDAY), 120., 100.)
        return rs.trades(x, turned, 5., plan, rs.CASH, 110., final, every)

    def test_entry_stop_targets_and_exit(self):
        r, = self.trades(BREAK+path(150, 190))
        self.assertEqual((r['kind'], r['side'], r['entry'], r['stop']), ('RETEST', 1, 130., 115.))     # The turn needs two boxes, the stop is one box under the pullback.
        self.assertEqual((r['t1'], r['t2'], r['why']), (152.5, 167.5, 'TARGET 2'))
        self.assertAlmostEqual(r['move'], 100*2*15/130)

    def test_times_direction_and_smallest_stop(self):
        self.assertEqual(self.trades(BREAK, opens=870), [])                                             # After the last entry: not among the tested ones.
        self.assertEqual([r['side'] for r in self.trades(BREAK, rs.Plan('RETEST', 'TARGETS', .5, True))], [1])
        wide, = self.trades(BREAK, rs.Plan('RETEST', 'TARGETS', .5, True))
        self.assertAlmostEqual(wide['stop'], 65.)
        x = arrays(YESTERDAY+BREAK)
        turned = rs.turns(x.c, 5., len(YESTERDAY), 120., 100.)
        x.minute = np.r_[555+np.arange(len(YESTERDAY)), 575+np.arange(len(BREAK))]
        self.assertEqual(rs.trades(x, turned, 5., rs.PLAN, rs.CASH, 200.), [])                          # Nor is a BUY while the day is down.

    def test_every_retest_that_held_is_given_and_marked(self):
        late, = self.trades(BREAK, opens=830, every=True)
        self.assertIn('late in the day', late['weak'][0])
        again = BREAK+path(150, 120, 150)                        # A second pullback to the line while the first trade is open.
        rows = self.trades(again, every=True)
        self.assertEqual([r['weak'] for r in rows][:1], [[]])
        self.assertEqual([r for r in rows if not r['weak']], self.trades(again))
        x = arrays(YESTERDAY+BREAK)
        x.minute = np.r_[555+np.arange(len(YESTERDAY)), 575+np.arange(len(BREAK))]
        against, = rs.trades(x, rs.turns(x.c, 5., len(YESTERDAY), 120., 100.), 5., rs.PLAN, rs.CASH, 200., every=True)
        self.assertEqual(against['weak'], ['price was down on the day'])

    def test_later_minutes_never_change_a_signal(self):
        whole = self.trades(BREAK+path(150, 190))
        seen = []
        for cut in range(len(YESTERDAY)+10, len(YESTERDAY)+len(BREAK)+30):
            part = self.trades(BREAK+path(150, 190), cut=cut, final=False)
            self.assertLessEqual(len(part), 1)
            seen += [(r['at'], r['side'], r['stop']) for r in part]
        self.assertEqual(set(seen), {(whole[0]['at'], whole[0]['side'], whole[0]['stop'])})
        first = self.trades(BREAK+path(150, 190), cut=whole[0]['at']+1, final=False)
        self.assertEqual([r['state'] for r in first], ['NEW'])                                          # Known at the close, entered a minute later.

    def test_the_other_way_out_follows_the_bricks(self):
        r, = self.trades(BREAK+path(150, 130), rs.Plan('RETEST', 'TURN', .0025, True))
        self.assertEqual((r['why'], r['entry']), ('TURN', 130.))
        self.assertGreater(r['move'], 0)


class PageTests(unittest.TestCase):
    def frame(self, seed=4):
        return minutes(NOW, days=16, opens=555, closes=930, level=24000., step=5., seed=seed)

    def test_recent_days_are_what_each_day_knew(self):
        got = 0
        for seed in range(4):
            f = self.frame(seed)
            today = f.index.date == f.index[-1].date()
            whole = rs.recent(f, 'index', 1, False)
            earlier = rs.recent(f[~today], 'index', 1, False)
            same = lambda rows: [(r['known'], r['side'], r['entry'], r['stop'], r['box'], r['result'], r['move_pct'], r['weak']) for r in rows]
            old = [r for r in whole['rows'] if not r['today']]
            self.assertEqual(same(old), same(earlier['rows'])[:len(old)])                               # A day later, yesterday's signals are the same.
            got += len(whole['rows'])
            json.dumps(whole, allow_nan=False)
            for r in whole['rows']:
                sign = 1 if r['side'] == 'BUY' else -1
                self.assertTrue(sign*r['stop'] < sign*r['entry'] < sign*r['t1'] < sign*r['t2'])
        self.assertGreater(got, 3)

    def test_the_page_signals_are_the_studied_ones(self):
        f = self.frame()
        day = f.index[-1].strftime('%Y-%m-%d')
        with patch.object(renko_study, 'load', return_value=f):
            rows = renko_study.one((dict(instrument='INDEX', symbol='NIFTY', id='13'), ('2026-11-01', day), [(0, rs.PLAN)], True))
        shown = {size: rs.recent(f, 'index', size, False)['rows'] for size in renko_study.SIZES}
        for size, page in shown.items():
            clock = lambda r: pd.Timestamp(r['known'], unit='s', tz='UTC').tz_convert(IST)
            page = [(int(clock(r).strftime('%Y%m%d')), clock(r).hour*60+clock(r).minute, 1 if r['side'] == 'BUY' else -1, r['move_pct'], bool(r['weak'])) for r in page][::-1]
            study = [(r[5], r[6], r[7], round(r[9]+renko_study.COST['INDEX'], 2), r[0]) for r in rows if r[3] == size]
            self.assertEqual(page, study[len(study)-len(page):])

    def test_every_size_has_its_measured_result(self):
        from insights.analyse_workflow import BOXES
        self.assertEqual(set(renko_results.TESTED), {(k, s) for k in ('index', 'share', 'commodity') for s in BOXES})
        for key, t in renko_results.TESTED.items():
            self.assertEqual(bool(t['off']), any(r['high'] < 0 for r in t['rows']), key)
        for kind, size in renko_results.BEST.items():
            self.assertFalse(renko_results.TESTED[kind, size]['off'])
        self.assertIsNone(rs.recent(self.frame(), 'index', 4, False)['better'])
        self.assertEqual(rs.recent(self.frame(), 'stock', 1, False)['better'], 4)


if __name__ == '__main__':
    unittest.main()
