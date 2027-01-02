"""The weekly Super Trend, EMA 34 band and MACD watchlist (insights/smart_money/weekly_watch.py) on made-up prices."""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights import own_setups_study as Y
from insights.config import IST
from insights.smart_money import weekly_watch as W

HOLIDAY = {date(2026, 12, 25)}


def table(seed=5, n=260, shares=12, end='2026-12-31', wave=.035, noise=.3):
    """Trending shares with swings, so that some pull back to the band and turn up again."""
    rng = np.random.default_rng(seed)
    days = [d.strftime('%Y-%m-%d') for d in pd.bdate_range(end=end, periods=n+1) if d.date() not in HOLIDAY]
    k = np.arange(len(days))[:, None]
    c = 500*np.exp(.0022*k+wave*np.sin(k/9+rng.uniform(0, 6, shares))+rng.normal(0, .006, (len(days), shares)).cumsum(0)*noise)
    o = np.vstack([c[:1], c[:-1]])*(1+rng.normal(0, .002, c.shape))
    h, l = np.maximum(o, c)*(1+rng.uniform(0, .008, c.shape)), np.minimum(o, c)*(1-rng.uniform(0, .008, c.shape))
    names = [f'S{i}' for i in range(shares)]
    f = lambda a: pd.DataFrame(a, index=days, columns=names)
    x = dict(c=f(c), h=f(h), l=f(l), o=f(o), v=f(np.full(c.shape, 1e6)))
    return dict(x=x, rs=f(np.full(c.shape, 80.)))


class Rule(unittest.TestCase):
    def test_super_trend_is_the_usual_one(self):
        x = table()['x']
        up, line = W.super_trend(x['h'], x['l'], x['c'])
        from insights.technical import ta
        for s in x['c'].columns:
            want, d = ta.supertrend(pd.DataFrame(dict(high=x['h'][s], low=x['l'][s], close=x['c'][s])))
            self.assertEqual(list(up[s].iloc[30:]), list(d.iloc[30:] > 0))
            np.testing.assert_allclose(line[s].iloc[60:], want.iloc[60:], rtol=5e-3)                     # the two ATRs start differently
        falling = x['c'].iloc[::-1].set_axis(x['c'].index)
        self.assertFalse(W.super_trend(falling+3, falling-3, falling)[0].iloc[-1].any())

    def test_every_listed_share_meets_the_picture(self):
        p = W.parts(table())
        on = W.rule(p)[0]
        self.assertGreater(int(on.to_numpy().sum()), 20)
        for i, j in zip(*np.nonzero(on.to_numpy())):
            g = lambda k, a=0: p[k].iloc[i-a, j]
            self.assertTrue(g('up') and g('macd') > g('sig') and g('c') > g('mid'))
            self.assertLessEqual(min(g('l', a)-g('top', a) for a in range(5)), 0)                      # came back to the band within five sessions
            self.assertTrue(all(g('c', a) >= g('bot', a) for a in range(10)))                          # and never closed under it

    def test_nothing_after_the_day_changes_the_list(self):
        t = table()
        cut = dict(x={k: v.iloc[:-15] for k, v in t['x'].items()}, rs=t['rs'].iloc[:-15])
        pd.testing.assert_frame_equal(W.rule(W.parts(cut))[0], W.rule(W.parts(t))[0].iloc[:-15])

    def test_nearest_to_the_band_first_and_ten_at_most(self):
        on = pd.DataFrame(True, index=[0], columns=range(14))
        got = W.best(on, pd.DataFrame([np.arange(14.)]))
        self.assertEqual(list(np.flatnonzero(got.iloc[0])), list(range(4, 14)))


class Trades(unittest.TestCase):
    def test_the_list_follows_exactly_the_tested_trade(self):
        t = table(seed=9, n=400, shares=60, wave=.02, noise=2.5)
        p = W.parts(t)
        a = {k: t['x'][k].to_numpy() for k in 'ohlc'}
        on = W.rule(p)[0].to_numpy()
        tg, sp, bot = p['h'].rolling(5, min_periods=3).max().to_numpy(), (p['h']-3*p['a14']).to_numpy(), p['bot'].to_numpy()
        n = len(on)
        want = {(r[0], r[1]): r for r in Y.trades(a, on, tg, sp, 0, n-30, hold=W.HOLD, risk=(.0, 99.), gap=0, line=bot, targets=(3.,))[3.]}
        self.assertGreater(len(want), 100)
        seen = set()
        for i, j in zip(*np.nonzero(on[:n-30])):
            s = W.follow(*(a[k] for k in 'ohlc'), bot, i, j, tg[i, j], sp[i, j])
            if (i, j) in want:
                r = want[i, j]
                self.assertEqual((s['entry_at'], s['at'], s['state']), (r[2], r[3], dict(stop='STOP', target='TARGET', trail='BAND', time='TIME')[r[6]]))
                self.assertAlmostEqual(s['net'], r[4])
                seen.add(s['state'])
            else:
                self.assertIn(s['state'], ('CANCELLED', 'GAPPED', 'EXPIRED'))
        self.assertTrue({'BAND', 'TIME', 'TARGET', 'STOP'} <= seen)


class Weekend(unittest.TestCase):
    closed = staticmethod(lambda d: d in HOLIDAY)

    def test_which_week(self):
        end = lambda *d: str(W.week_end(date(*d), self.closed))
        self.assertEqual([end(2027, 1, 2), end(2027, 1, 3), end(2027, 1, 4), end(2027, 1, 8)], ['2027-01-01']*4)       # Saturday, Sunday, and the days after when the app was closed
        self.assertEqual([end(2026, 12, 26), end(2027, 1, 1)], ['2026-12-24']*2)                                     # Christmas was a Friday; a Friday is still in its own week

    def test_the_week_is_over_at_its_last_close(self):
        end = lambda *d: str(W.week_end(datetime(*d, tzinfo=IST), self.closed))
        self.assertEqual([end(2027, 1, 8, 15, 30), end(2027, 1, 8, 15, 40), end(2027, 1, 9, 2), end(2027, 1, 10, 23), end(2027, 1, 11, 8, 59), end(2027, 1, 11, 16)],
                         ['2027-01-01']+['2027-01-08']*5)                                            # from Friday 15:40 through the weekend to Monday morning, and later when the app was closed
        self.assertEqual([end(2026, 12, 24, 15), end(2026, 12, 24, 16), end(2026, 12, 25, 11)], ['2026-12-18', '2026-12-24', '2026-12-24'])      # Christmas on Friday: the Thursday ends the week

    def make(self, home, now, end='2026-12-31'):
        t = table(end=end, shares=60)
        pn = SimpleNamespace(days=np.array(t['x']['c'].index), symbols=np.array(t['x']['c'].columns))
        return W.build(t, pn, {'S1': '11'}, home, {}, now, self.closed)

    def test_the_list_is_of_the_week_just_over_and_kept_when_prices_are_missing(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(W.snapshot(home)['status'], 'WAITING')
            first = self.make(home, datetime(2026, 12, 26, 9))
            self.assertEqual((first['week'], len(first['earlier'])), ('2026-12-24', W.KEEP))
            self.assertIsNone(self.make(home, datetime(2027, 1, 2, 9)))                                # Friday's prices are not here yet
            self.assertEqual(W.load(home)['week'], '2026-12-24')
            new = self.make(home, datetime(2027, 1, 2, 10), '2027-01-01')
            self.assertEqual((new['week'], new['earlier'][0]['week']), ('2027-01-01', '2026-12-24'))
            self.assertEqual(self.make(home, datetime(2027, 1, 3, 10), '2027-01-01')['made'], new['made'])
            s = W.snapshot(home)
            self.assertIn('not a proven strategy', s['tested'])
            for r in first['rows']+new['rows']:
                self.assertTrue(r['stop'] < r['band'] < r['entry'] < r['target1'] < r['target2'] < r['target3'])
                self.assertEqual(len(r['why']), 4)
            self.assertTrue(first['rows'] and all(r['state'] == 'WAITING' for r in new['rows']))

    def test_the_clock_makes_it_once_and_tells_once(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root)/'smart_money').mkdir()
            day, started, told = ['2026-12-31'], [], []
            w = W.Weekly(root, lambda: day[0], tell=lambda *a: told.append(a), spawn=lambda: started.append(1) or SimpleNamespace(poll=lambda: 0), closed=self.closed)
            sat = datetime(2027, 1, 2, 9, 30, tzinfo=IST)
            w.tick(sat)
            self.assertEqual(started, [])                                                             # the evening build has to bring Friday's prices first
            day[0] = '2027-01-01'
            w.tick(sat)
            w.tick(sat)
            self.assertEqual(len(started), 1)
            (Path(root)/'smart_money'/W.FILE).write_text(json.dumps(dict(week='2027-01-01', made=sat.isoformat(), asof='2027-01-01', rows=[dict(symbol='S1')], earlier=[])), 'utf-8')
            w._last = -1e9
            w.tick(sat)
            w.tick(sat)
            self.assertEqual((len(started), len(told), told[0][3]), (1, 1, 'Swing Trades'))
            self.assertFalse(w.due(datetime(2027, 1, 8, 20, tzinfo=IST)))
            self.assertTrue(w.due(datetime(2027, 1, 9, 9, tzinfo=IST)) is False)                       # the panel does not hold that Friday yet


if __name__ == '__main__':
    unittest.main()
