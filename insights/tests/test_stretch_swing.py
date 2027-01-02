"""The 25% stretch rule held for a week (the user, 28 Dec 2026): the back-test's replay and the live record. Made-up prices."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from insights.config import IST
from insights.smart_money import results as R
from insights.smart_money import stretch as ST
from insights.smart_money import stretch_swing_study as SW


def panel(rows, n=12):
    """One share: day -> (open, high, low, close); other days are flat at 100."""
    a = np.full((n, 4), 100.)
    for k, v in rows.items():
        a[k] = v
    p = {name: a[:, [i]] for i, name in enumerate(('open', 'high', 'low', 'close'))}
    return dict(p, days=np.array([f'2024-02-{d+1:02d}' for d in range(n)]), symbols=np.array(['X']), volume=np.full((n, 1), 1e7), raw=p['close'])


class StudyTests(unittest.TestCase):
    def test_week_over_stop_target_and_gap(self):
        self.assertEqual(SW.play(panel({4: (100, 104, 99, 103)}), 0, 0, 'BUY')[1:], (4, 'week over'))
        self.assertAlmostEqual(SW.play(panel({4: (100, 104, 99, 103)}), 0, 0, 'BUY')[0], 3-.5)
        self.assertAlmostEqual(SW.play(panel({4: (100, 104, 99, 103)}), 0, 0, 'SELL')[0], -3-.5)
        got = SW.play(panel({2: (99, 130, 91, 120)}), 0, 0, 'BUY', 8, 125.)       # touches both: the stop counts first
        self.assertEqual((round(got[0], 6), got[1], got[2]), (-8.5, 2, 'stop'))
        got = SW.play(panel({2: (85, 90, 84, 88)}), 0, 0, 'BUY', 8)                # a gap through the stop fills at the open
        self.assertAlmostEqual(got[0], -15.5)
        got = SW.play(panel({3: (100, 126, 99, 124)}), 0, 0, 'BUY', 8, 125.)
        self.assertEqual((round(got[0], 6), got[2]), (24.5, 'target'))
        got = SW.play(panel({1: (100, 109, 99, 101)}), 0, 0, 'SELL', 8, 75.)
        self.assertEqual((round(got[0], 6), got[2]), (-8.5, 'stop'))
        self.assertIsNone(SW.play(panel({}), 9, 0, 'BUY'))                          # not enough sessions left

    def test_a_short_locked_at_its_circuit_goes_out_at_the_next_open(self):
        p = panel({4: (101, 105, 101, 105), 5: (110, 111, 108, 109)})
        got = SW.play(p, 0, 0, 'SELL')
        self.assertEqual(got[1:], (5, 'locked, out next open'))
        self.assertAlmostEqual(got[0], -10.5)
        self.assertEqual(SW.play(p, 0, 0, 'BUY')[2], 'week over')                    # an upper circuit does not trap a buyer

    def test_one_trade_at_a_time_and_short_sides(self):
        p = panel({})
        sig = [(0, 0, -.3, 'BUY'), (1, 0, -.3, 'BUY'), (4, 0, -.3, 'BUY'), (5, 0, -.3, 'BUY'), (6, 0, .3, 'SELL')]
        self.assertEqual([t[0] for t in SW.trades(p, sig, 'BUY')], [0, 5])           # days 1 and 4 fall inside the first trade
        self.assertEqual([t[0] for t in SW.trades(p, sig, 'SELL')], [6])

    def test_the_published_result_is_watch_only(self):
        b = R.STRETCH_SWING['BUY']
        self.assertLess(b['LATER']['pf'], SW.MIN_PF)
        self.assertTrue(R.STRETCH_SWING_TEXT.startswith('Watch only'))
        for part in ('46% won', '40% won', '1.74%'):
            self.assertIn(part, R.STRETCH_SWING_TEXT)


class LiveTests(unittest.TestCase):
    def trade(self, side='BUY'):
        x = dict(symbol='X', id='1', side=side, entry=100., ma20=140. if side == 'BUY' else 70., stretch=-28.6)
        return ST.swing_trade(x, '2026-12-01')

    def test_steps(self):
        t = self.trade()
        self.assertEqual((t['stop'], t['target'], t['net']), (92., 140., -.5))
        ST.swing_step(t, '2026-12-01', 100., 150., 90., 101., False)                 # the entry day's range is from before 09:30
        self.assertEqual((t['state'], t['seen'], t['net']), ('OPEN', 1, .5))
        ST.swing_step(t, '2026-12-02', 101., 102., 99., 100., True)
        ST.swing_step(t, '2026-12-02', 101., 103., 99., 102., True)                  # the same day again is not another session
        self.assertEqual(t['seen'], 2)
        ST.swing_step(t, '2026-12-03', 90., 95., 89., 94., False)
        self.assertEqual((t['state'], t['exit'], t['net']), ('STOP', 90., -10.5))
        ST.swing_step(t, '2026-12-04', 200., 200., 200., 200., True)                 # closed stays closed
        self.assertEqual(t['exit'], 90.)
        s = self.trade('SELL')
        self.assertEqual(s['stop'], 108.)
        for d in range(2, 5):
            ST.swing_step(s, f'2026-12-0{d}', 99., 101., 95., 96., True)
        self.assertEqual((s['state'], s['seen']), ('OPEN', 4))
        ST.swing_step(s, '2026-12-05', 96., 97., 90., 91., False)
        self.assertEqual(s['state'], 'OPEN')                                          # the fifth session is still running
        ST.swing_step(s, '2026-12-05', 96., 97., 90., 90., True)
        self.assertEqual((s['state'], s['net']), ('WEEK OVER', 9.5))

    def test_days_with_the_app_closed_are_settled_from_the_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            days = np.array([f'2026-12-{d:02d}' for d in (1, 2, 3, 4, 7, 8)])
            c = np.array([[98., 100.], [98., 100.], [50., 100.], [51., 100.], [52., 100.], [53., 100.]])       # X splits 2-for-1 on day 3
            np.savez(Path(tmp)/'panel.npz', days=days, symbols=np.array(['X', 'Y']), open=c, high=c+.5, low=c-.5, close=c, volume=c, delivery=c)
            t = self.trade()
            self.assertTrue(ST.settle([t], tmp))
            self.assertEqual((t['state'], t['exit_day'], t['seen']), ('WEEK OVER', '2026-12-07', 5))
            self.assertAlmostEqual(t['net'], 3.5, places=2)                           # 52 after the split is 104 on the entry's scale
            gone = dict(self.trade(), symbol='NOT LISTED')
            self.assertFalse(ST.settle([gone], tmp))

    def test_a_split_while_the_trade_is_followed_live_is_not_a_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            quote = {}
            broker = type('B', (), dict(market_quotes=lambda self, items, now: {str(x['id']): dict(quote) for x in items}))()
            sm = type('SM', (), dict(home=Path(tmp), root=Path(tmp), holidays=lambda self: set(), broker=broker))()
            st = ST.Stretch(sm)
            st._swing_save([self.trade()])
            quote.update(last_price=51., day_open=50., day_high=52., day_low=49.5, previous_close=50.)
            st._swing_follow(datetime(2026, 12, 2, 10, 0, tzinfo=IST))
            quote.update(last_price=54., day_high=54.)                                 # the same day again, 8% up
            st._swing_follow(datetime(2026, 12, 2, 11, 0, tzinfo=IST))
            t = st._swing_load()[0]
            self.assertEqual((t['state'], t['last'], t['net']), ('OPEN', 108., 7.5))
            quote.update(last_price=53., day_open=54., day_high=54.5, day_low=52.8, previous_close=54.)
            st._swing_follow(datetime(2026, 12, 3, 10, 0, tzinfo=IST))
            self.assertEqual(st._swing_load()[0]['last'], 106.)                        # and on the days after it
            quote.clear()
            st._swing_follow(datetime(2026, 12, 4, 10, 0, tzinfo=IST))                 # no quote: nothing changes
            self.assertEqual(st._swing_load()[0]['last_day'], '2026-12-03')

    def test_the_tab_lists_only_what_can_be_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            sm = type('SM', (), dict(home=Path(tmp), root=Path(tmp), holidays=lambda self: set(), broker=None))()
            st = ST.Stretch(sm)
            done = dict(self.trade(), symbol='OLD', state='TARGET', net=12., exit=112., exit_day='2026-12-02')
            st._swing_save([self.trade(), dict(self.trade('SELL'), symbol='CASH'), dict(self.trade('SELL'), symbol='FUT'), done])
            got = st.swing(lambda s: s == 'FUT')
            self.assertEqual({t['symbol'] for t in got['open']}, {'X', 'FUT'})
            self.assertEqual((got['not_allowed'], got['live']), (1, dict(n=1, won=1, mean=12.)))
            self.assertEqual(got['preview'], [])
            json.dumps(got)
            self.assertEqual(len(ST.Stretch(sm).swing(lambda s: True)['open']), 3)     # kept on disk
            st._swing_open([dict(symbol='X', id='1', side='BUY', entry=90., ma20=130., stretch=-30., upper=None, lower=None)], '2026-12-02')
            self.assertEqual(sum(t['symbol'] == 'X' for t in st._swing_load()), 1)      # one trade at a time per share


if __name__ == '__main__':
    unittest.main()
