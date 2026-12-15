"""The institutional footprint scanner on made-up one-minute candles."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights.config import IST
from insights.smart_money import footprints as F, view
from insights.smart_money import footprint_study as S

NOW = datetime(2026, 12, 16, 11, 20, tzinfo=IST)


def day(n=125, volume=1000., spike_at=None, drift=.02, close_high=True):
    """n completed one-minute candles from 09:15 with steady volume, an optional single huge minute."""
    t = pd.date_range(NOW.replace(hour=9, minute=15), periods=n, freq='1min')
    c = 100+drift*np.arange(n)
    v = np.full(n, volume)
    if spike_at is not None:
        v[spike_at] = volume*60
    h, l = c+.05, c-.05
    close = h-.01 if close_high else l+.01
    return pd.DataFrame(dict(open=c, high=h, low=l, close=close, volume=v), index=t)


class MeasureTests(unittest.TestCase):
    def test_steady_heavy_volume_reads_as_an_algorithm(self):
        got = F.measure(day(volume=1000.), volume20=20000.)
        self.assertGreaterEqual(got['persist'], F.STEADY)
        self.assertLess(got['spike'], F.SPIKE)
        self.assertEqual(F.kind(got), 'Steady, algorithm-like')
        self.assertGreater(got['hold'], .8)          # Rising price stays above its VWAP.
        self.assertGreater(got['flow'], .5)          # Every minute closed near its high.

    def test_one_huge_minute_reads_as_one_print(self):
        got = F.measure(day(volume=50., spike_at=30), volume20=20000.)
        self.assertGreaterEqual(got['spike'], F.SPIKE)
        self.assertEqual(F.kind(got), 'One big print')

    def test_too_few_minutes_are_not_judged(self):
        self.assertIsNone(F.measure(day(n=10), volume20=20000.))

    def test_the_live_and_the_study_measures_agree_on_one_day(self):
        f = day(volume=1000., drift=-.02, close_high=False)
        live = F.measure(f, volume20=20000.)
        g = {k: f[k].to_numpy()[None, :].repeat(2, 0) for k in ('open', 'high', 'low', 'close', 'volume')}
        full = {k[0] if k != 'volume' else 'v': np.pad(a, ((0, 0), (0, 375-a.shape[1])), mode='edge') for k, a in g.items()}
        study = S.measures('X', np.array(['2026-12-15', '2026-12-16']), full, 125).iloc[-1]
        self.assertAlmostEqual(live['hold'], study['hold'], places=2)
        self.assertAlmostEqual(live['flow'], study['flow'], places=2)
        self.assertAlmostEqual(live['spike'], study['spike'], places=3)


class LeanTests(unittest.TestCase):
    base = dict(rvol=3., persist=.5, spike=.02)

    def test_three_agreeing_traces_make_a_lean(self):
        side, why = F.lean(dict(self.base, hold=.9, flow=.2, rel=.8, absorb_at=.5))
        self.assertEqual(side, 'UP')
        self.assertEqual(len(why), 3)
        side, _ = F.lean(dict(self.base, hold=.1, flow=-.3, rel=-.9, absorb_at=.9))
        self.assertEqual(side, 'DOWN')

    def test_no_lean_without_huge_steady_volume_or_agreement(self):
        self.assertEqual(F.lean(dict(self.base, rvol=1.5, hold=.9, flow=.2, rel=.8, absorb_at=.1))[0], '')
        self.assertEqual(F.lean(dict(self.base, persist=.1, hold=.9, flow=.2, rel=.8, absorb_at=.1))[0], '')
        self.assertEqual(F.lean(dict(self.base, hold=.9, flow=-.2, rel=-.8, absorb_at=.5))[0], '')
        self.assertEqual(F.lean(dict(rvol=3.))[0], '')                    # Candles not read yet.


class Broker:
    def __init__(self):
        self.asked = []

    def market_quotes(self, items, now):
        out = {}
        for k, x in enumerate(items):
            busy = k < 2
            out[str(x['id'])] = dict(last_price=101., change_pct=2. if k == 0 else -1., volume=(9e4 if busy else 2e3), average_price=100.5,
                                     day_high=102., day_low=99.5, buy_quantity=3000, sell_quantity=1000)
        return out

    def history(self, item, now, minutes=1, lookback_days=1):
        self.asked.append(item['symbol'])
        return day(volume=1000.)


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root/'research'/'gap_study').mkdir(parents=True)
        symbols = ['AAA', 'BBB', 'CCC', 'DDD']
        (root/'research'/'gap_study'/'shares.json').write_text(json.dumps([dict(symbol=s, id=str(i+1)) for i, s in enumerate(symbols)]), 'utf-8')
        home = root/'smart_money'
        home.mkdir()
        days = np.array([f'2026-11-{d:02d}' for d in range(1, 26)])
        shape = (len(days), len(symbols))
        np.savez(home/'panel.npz', days=days, symbols=np.array(symbols), open=np.full(shape, 100.), high=np.full(shape, 101.),
                 low=np.full(shape, 99.), close=np.full(shape, 100.), volume=np.tile([4e4, 3e4, 2e4, 1e4], (len(days), 1)),
                 delivery=np.full(shape, 45.))
        self.sm = type('SM', (), {})()
        self.sm.root, self.sm.home, self.sm.broker = root, home, Broker()
        self.sm.holidays = lambda: set()

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_universe_is_the_most_traded_shares_with_a_dhan_id(self):
        u = F.universe(self.sm.home, self.sm.root)
        self.assertEqual([r['symbol'] for r in u['rows']], ['AAA', 'BBB', 'CCC', 'DDD'])
        self.assertEqual(u['rows'][0]['volume20'], 4e4)
        self.assertEqual(u['rows'][0]['delivery'], 45.)

    def test_only_huge_volume_is_listed_and_only_the_busiest_are_read(self):
        scan = F.Footprints(self.sm)
        with patch('insights.smart_money.footprints.time.monotonic', return_value=1e6):
            scan.tick(NOW)
        got = scan.snapshot()
        self.assertEqual(got['status'], 'LIVE')
        self.assertEqual([r['symbol'] for r in got['rows']], ['BBB', 'AAA'])         # 9e4 against 3e4 and 4e4 usual.
        self.assertEqual(sorted(self.sm.broker.asked), ['AAA', 'BBB'])
        top = got['rows'][0]
        self.assertGreater(top['rvol'], F.HUGE)
        self.assertEqual(top['book'], 3.)
        self.assertEqual(top['kind'], 'Steady, algorithm-like')
        self.assertIn(top['lean'], ('UP', ''))

    def test_nothing_is_asked_outside_the_session(self):
        scan = F.Footprints(self.sm)
        scan.tick(NOW.replace(hour=9, minute=16))
        scan.tick(datetime(2026, 12, 19, 11, tzinfo=IST))                              # Saturday.
        self.assertEqual(scan.snapshot()['status'], 'WAITING')
        self.assertEqual(self.sm.broker.asked, [])

    def test_the_f_and_o_tab_shows_only_f_and_o_shares(self):
        state = dict(status='LIVE', rows=[dict(symbol='AAA'), dict(symbol='BBB')])
        self.assertEqual([r['symbol'] for r in view.footprints(state, {'BBB'})['rows']], ['BBB'])
        self.assertIn('3 times its usual volume', view.footprints(state)['tested'])


if __name__ == '__main__':
    unittest.main()
