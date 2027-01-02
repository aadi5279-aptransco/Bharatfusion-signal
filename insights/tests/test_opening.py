"""Top 5 by 09:40 on made-up one-minute candles: the live code must trade exactly as the study measured."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from insights.config import IST
from insights.smart_money import opening as O
from insights.smart_money import opening_study as S

DAY = datetime(2026, 12, 16, 9, 15, tzinfo=IST)


def candles(n, start=100., drift=.03, volume=3000., close_high=True, after=None):
    """n completed one-minute candles from 09:15; after = (minute, price path) to replace the candles from that minute."""
    t = pd.date_range(DAY, periods=n, freq='1min')
    c = start+drift*np.arange(n)
    if after:
        m, path = after
        c[m:m+len(path)] = path[:n-m]
    h, l = c+.05, c-.05
    close = h-.01 if close_high else l+.01
    return pd.DataFrame(dict(open=c, high=h, low=l, close=close, volume=np.full(n, volume)), index=t)


class WalkTests(unittest.TestCase):
    def test_the_live_walk_matches_the_study_trade_on_random_days(self):
        rng = np.random.default_rng(7)
        checked = 0
        for _ in range(400):
            c = 100*np.exp(np.cumsum(rng.normal(0, .0015, 375)))
            o = np.r_[c[0], c[:-1]]
            h = np.maximum(o, c)*(1+rng.uniform(0, .001, 375))
            l = np.minimum(o, c)*(1-rng.uniform(0, .001, 375))
            hi, lo = h[:O.CHECK].max(), l[:O.CHECK].min()
            for buy in (True, False):
                want = S.trade(o, h, l, c, buy, 'BREAK', 'RANGE', 1., hi, lo, np.nan)
                state, _, _, net = O.walk(o, h, l, c, buy, hi if buy else lo, lo if buy else hi, 1.)
                if np.isnan(want):
                    self.assertIn(state, ('NO BREAK', 'GAPPED'))
                else:
                    self.assertIn(state, ('STOP', 'TARGET', 'CLOSED'))
                    self.assertAlmostEqual(net, want, places=3)
                    checked += 1
        self.assertGreater(checked, 200)

    def test_before_the_end_of_day_a_trade_is_waiting_or_open(self):
        c = np.full(375, 100.)
        c[40:] = 100.6
        o, h, l = c.copy(), c+.02, c-.02
        self.assertEqual(O.walk(o, h, l, c, True, 100.5, 99.9, 1., upto=35)[0], 'WAITING')
        state, k, price, net = O.walk(o, h, l, c, True, 100.5, 99.9, 1., upto=60)
        self.assertEqual((state, O.clock(k)), ('IN TRADE', '09:55'))
        self.assertEqual(O.walk(o, h, l, c, False, 99.0, 100.5, 1., upto=200)[0], 'NO BREAK')


class OpeningTests(unittest.TestCase):
    def test_only_the_first_25_minutes_are_measured(self):
        early = O.opening(candles(25), '2026-12-16', 2e5, 99.)
        later = O.opening(candles(200, after=(25, np.linspace(90, 80, 175))), '2026-12-16', 2e5, 99.)
        for k in ('rvol', 'hold', 'flow', 'persist', 'range_high', 'range_low', 'price', 'change'):
            self.assertEqual(early[k], later[k], k)
        self.assertAlmostEqual(early['range_high'], 100+.03*24+.05, places=2)
        self.assertGreater(early['hold'], .8)
        self.assertGreater(early['flow'], .5)

    def test_too_few_opening_minutes_are_not_judged(self):
        self.assertIsNone(O.opening(candles(10), '2026-12-16', 2e5, 99.))

    def test_lean_needs_three_times_volume_and_three_signs(self):
        row = dict(rvol=3.2, persist=.6, hold=.9, flow=.3, rel=.8, absorb_at=.5)
        self.assertEqual(O.lean(row)[0], 'BUY')
        self.assertEqual(O.lean(dict(row, rvol=2.9))[0], '')
        self.assertEqual(O.lean(dict(row, rel=.1, flow=0.))[0], '')
        self.assertEqual(O.lean(dict(row, hold=.1, flow=-.2, rel=-.9))[0], 'SELL')

    def test_the_0930_read_uses_only_15_minutes_and_a_vwap_stop(self):
        early = O.opening(candles(15), '2026-12-16', 2e5, 99., check=15)
        later = O.opening(candles(200, after=(15, np.linspace(90, 80, 185))), '2026-12-16', 2e5, 99., check=15)
        for k in ('rvol', 'hold', 'flow', 'persist', 'range_high', 'range_low', 'price', 'change'):
            self.assertEqual(early[k], later[k], k)
        self.assertGreater(early['hold'], .8)                                   # held from 09:20, as in the study
        self.assertIsNone(O.opening(candles(10), '2026-12-16', 2e5, 99., check=15))
        x = O.levels(dict(side='BUY', range_high=101., range_low=100., vwap=100.5), 'VWAP', 2.)
        self.assertEqual((x['entry'], x['stop'], x['target1'], x['target2'], x['target']), (101., 100.5, 101.5, 102., 2.))
        self.assertIn('wrong side', O.levels(dict(side='BUY', range_high=101., range_low=100., vwap=101.2), 'VWAP', 2.)['skip'])
        o = c = np.full(375, 100.)
        h, l = o+.02, o-.1
        h = h.copy(); h[20] = 100.2                                             # the break of 100.05 comes at 09:35
        self.assertEqual(O.walk(o, h, l, c, True, 100.05, 99.5, 2., upto=30, check=15)[0], 'IN TRADE')
        self.assertEqual(O.walk(o, h, l, c, True, 100.05, 99.5, 2., upto=30, check=25)[0], 'WAITING')

    def test_levels_put_the_stop_beyond_the_range_and_skip_untested_widths(self):
        x = O.levels(dict(side='BUY', range_high=101., range_low=100.))
        self.assertEqual((x['entry'], x['stop'], x['target1'], x['target2']), (101., 100., 102., 103.))
        x = O.levels(dict(side='SELL', range_high=101., range_low=100.))
        self.assertEqual((x['entry'], x['stop'], x['target1'], x['target2']), (100., 101., 99., 98.))
        self.assertIn('skip', O.levels(dict(side='BUY', range_high=100.1, range_low=100.)))
        self.assertIn('skip', O.levels(dict(side='BUY', range_high=110., range_low=100.)))


class Broker:
    """Six shares; the first three are busy. AAA rises (BUY), BBB falls (SELL), CCC is busy but mixed."""
    def __init__(self):
        self.asked = []

    def market_quotes(self, items, now):
        change = {'AAA': 2., 'BBB': -2., 'CCC': .1}
        return {str(x['id']): dict(last_price=100., change_pct=change.get(x['symbol'], 0.), volume=6e5 if x['symbol'] in change else 1e4,
                                   previous_close=99. if x['symbol'] != 'BBB' else 101.5) for x in items}

    def history(self, item, now, minutes=1, lookback_days=1):
        self.asked.append(item['symbol'])
        n = int((now-DAY.replace(day=now.day)).total_seconds()//60)
        if item['symbol'] == 'BBB':
            return candles(n, start=101., drift=-.03, close_high=False, volume=30000.)
        if item['symbol'] == 'CCC':
            f = candles(n, volume=30000.)
            f['close'] = f['low']+.05
            return f.assign(open=100., high=100.3, low=99.7, close=np.where(np.arange(n) % 2, 100.2, 99.8))
        return candles(n, volume=30000.)


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root/'research'/'gap_study').mkdir(parents=True)
        symbols = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF']
        (root/'research'/'gap_study'/'shares.json').write_text(json.dumps([dict(symbol=s, id=str(i+1)) for i, s in enumerate(symbols)]), 'utf-8')
        home = root/'smart_money'
        home.mkdir()
        days = np.array([f'2026-11-{d:02d}' for d in range(1, 26)])
        shape = (len(days), len(symbols))
        np.savez(home/'panel.npz', days=days, symbols=np.array(symbols), open=np.full(shape, 100.), high=np.full(shape, 101.),
                 low=np.full(shape, 99.), close=np.full(shape, 100.), volume=np.full(shape, 1e6), delivery=np.full(shape, 45.))
        from insights.smart_money.footprints import Footprints
        self.sm = type('SM', (), {})()
        self.sm.root, self.sm.home, self.sm.broker = root, home, Broker()
        self.sm.holidays = lambda: set()
        self.op = O.Opening(self.sm, Footprints(self.sm))

    def tearDown(self):
        self.tmp.cleanup()

    def test_nothing_is_built_before_09_30_and_the_0940_list_waits_its_turn(self):
        # Changed 21 Dec 2026 (the user: big moves can come by 09:40): the footprints are read at 09:30 too.
        self.op.tick(DAY.replace(hour=9, minute=29))
        self.assertEqual(self.sm.broker.asked, [])
        got = self.op.snapshot(DAY.replace(hour=9, minute=29))
        self.assertIn('built at 09:30', got['early']['note'])
        self.assertIn('built at 09:40', got['note'])
        now = DAY.replace(hour=9, minute=31)
        self.op.tick(now)
        got = self.op.snapshot(now)
        self.assertEqual(got['early']['day'], '2026-12-16')
        self.assertIn('built at 09:40', got['note'])
        self.assertIn('09:30', got['early']['tested'])

    def test_the_0930_list_reads_the_first_15_minutes_with_its_own_tested_plan(self):
        now = DAY.replace(hour=9, minute=31)
        self.op.tick(now)
        early = self.op.snapshot(now)['early']
        sides = {x['symbol']: x['side'] for x in early['picks']+early['wide']}
        self.assertEqual(sides, {'AAA': 'BUY', 'BBB': 'SELL'})
        for x in early['picks']:
            self.assertEqual(x['target'], 2.)
            self.assertAlmostEqual(x['stop'], round(x['vwap'], 2), places=2)       # the stop is the 09:30 VWAP
            self.assertEqual(x['guide']['target'] if isinstance(x.get('guide'), dict) and 'target' in x['guide'] else x['target2'], x['target2'])
        later = O.Opening(self.sm, self.op.fp)
        later.tick(DAY.replace(hour=9, minute=41))
        both = later.snapshot(DAY.replace(hour=9, minute=41))
        self.assertEqual(both['early']['day'], '2026-12-16')                    # the 09:30 list is kept when the 09:40 one comes
        self.assertEqual(both['day'], '2026-12-16')

    def test_the_top_list_has_a_buy_and_a_sell_with_levels_and_is_kept_on_disk(self):
        now = DAY.replace(hour=9, minute=41)
        self.op.tick(now)
        got = self.op.snapshot(now)
        self.assertEqual(got['day'], '2026-12-16')
        self.assertFalse(got['late'])
        sides = {x['symbol']: x['side'] for x in got['picks']}
        self.assertEqual(sides, {'AAA': 'BUY', 'BBB': 'SELL'})
        self.assertEqual(sorted(set(self.sm.broker.asked)), ['AAA', 'BBB', 'CCC'])     # Only the busy shares are read.
        buy = next(x for x in got['picks'] if x['side'] == 'BUY')
        self.assertGreater(buy['target1'], buy['entry'])
        self.assertLess(buy['stop'], buy['entry'])
        self.assertIn('tested', got)
        again = O.Opening(self.sm, self.op.fp)
        self.assertEqual(again.snapshot(now)['picks'], got['picks'])
        self.assertIn('Showing the list of 2026-12-16', again.snapshot(now+timedelta(days=1))['note'])

    def test_a_share_whose_range_is_too_wide_is_listed_but_not_picked(self):
        original = O.levels

        def wide(row, *a, **k):
            got = original(row, *a, **k)
            if row['symbol'] == 'BBB':
                got.update(skip='No trade: the stop would be 5.00% away, outside the tested 0.3–3%.', risk_pct=5.)
            return got
        O.levels = wide
        try:
            now = DAY.replace(hour=9, minute=41)
            self.op.tick(now)
            got = self.op.snapshot(now)
        finally:
            O.levels = original
        self.assertEqual([x['symbol'] for x in got['picks']], ['AAA'])
        self.assertEqual([(w['symbol'], w['side'], w['risk_pct']) for w in got['wide']], [('BBB', 'SELL', 5.)])

    def test_a_late_start_still_measures_the_first_25_minutes(self):
        now = DAY.replace(hour=11, minute=0)
        self.op.tick(now)
        got = self.op.snapshot(now)
        self.assertTrue(got['late'])
        self.assertEqual({x['symbol'] for x in got['picks']}, {'AAA', 'BBB'})
        buy = next(x for x in got['picks'] if x['symbol'] == 'AAA')
        self.assertIn(buy['state'], ('IN TRADE', 'TARGET', 'STOP', 'GAPPED'))           # It kept rising after 09:40.
        self.assertIsNotNone(buy.get('at'))


if __name__ == '__main__':
    unittest.main()
