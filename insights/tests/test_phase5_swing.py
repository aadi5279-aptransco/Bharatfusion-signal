"""Arithmetic of the daily research labels, checked against a plain one-trade-at-a-time version."""
from dataclasses import replace
from datetime import datetime, timedelta
import unittest

import numpy as np

from insights.alpha.benchmark_strategies import DELIVERY
from insights.config import IST
from insights import phase5_swing as ps
from patterns import Bar


def stock(rows, volume=1_000_000.):
    start = datetime(2024, 1, 1, tzinfo=IST)
    bars = tuple(Bar(start+timedelta(days=i), start+timedelta(days=i, hours=15, minutes=40), *r, volume) for i, r in enumerate(rows))
    return ps.make_stock('INE000A01012', 'FIXTURE', .05, bars)


def reference(s, i, side, spec):
    """Deliberately simple: one trade, one candle at a time."""
    e = i+1+spec.entry_delay
    if not (np.isfinite(s.atr[i]) and np.isfinite(s.average_volume[i])):
        return None
    if e >= len(s.close):
        return 'PENDING'
    quantity = int(spec.notional//s.open[e])
    part = quantity/s.average_volume[i]
    if s.high[e] == s.low[e]:
        return 'LOCKED'
    if part > spec.max_participation or quantity < 1:
        return 'CAPACITY'
    slip = (spec.base_slippage_bps+spec.impact_bps*part**.5)/1e4*spec.cost_multiple
    entry = s.open[e]*(1+side*slip)
    stop, target = entry-side*spec.stop_atr*s.atr[i], entry+side*spec.target_atr*s.atr[i]
    price = None
    for k, j in enumerate(range(e, min(len(s.close), e+spec.horizon+30))):
        if s.high[j] == s.low[j]:
            continue
        if k >= spec.horizon:
            price = s.open[j]
        elif k and side*(s.open[j]-stop) <= 0:
            price = s.open[j]
        elif k and side*(s.open[j]-target) >= 0:
            price = target
        elif side*((s.low if side == 1 else s.high)[j]-stop) <= 0:
            price = stop
        elif side*((s.high if side == 1 else s.low)[j]-target) >= 0:
            price = target
        elif k == spec.horizon-1:
            price = s.close[j]
        if price is not None:
            break
    if price is None:
        return 'PENDING'
    out = price*(1-side*slip)
    buy, sell = (entry, out) if side == 1 else (out, entry)
    day = DELIVERY.valid_from
    fees = DELIVERY.leg(buy, quantity, 1, day)['total']+DELIVERY.leg(sell, quantity, -1, day)['total']
    return (side*(out-entry)*quantity-fees*spec.cost_multiple)/(quantity*spec.stop_atr*s.atr[i]), j


class OutcomeTests(unittest.TestCase):
    def market(self, seed, n=400):
        rng = np.random.default_rng(seed)
        rows, close = [], 500.
        for _ in range(n):
            o = close*(1+rng.normal(0, .012))
            c = o*(1+rng.normal(0, .018))
            rows.append((o, max(o, c)*(1+abs(rng.normal(0, .006))), min(o, c)*(1-abs(rng.normal(0, .006))), c))
            if rng.random() < .03:
                rows[-1] = (o, o, o, o)
            close = rows[-1][3]
        return stock(rows, 400_000.)

    def test_vectorised_outcomes_equal_the_plain_calculation(self):
        for seed, spec in ((1, ps.SPEC), (2, replace(ps.SPEC, entry_delay=1)), (3, replace(ps.SPEC, cost_multiple=2., horizon=5))):
            s = self.market(seed)
            for side in (1, -1):
                got = ps.outcomes(s, side, spec)
                checked = 0
                for i in range(len(s.close)):
                    want = reference(s, i, side, spec)
                    state = got['status'][i]
                    if isinstance(want, tuple):
                        self.assertEqual(state, ps.RESOLVED, (seed, side, i))
                        self.assertEqual(got['exit_at'][i], want[1])
                        self.assertAlmostEqual(got['net_r'][i], want[0], places=2)
                        checked += 1
                    else:
                        self.assertEqual(state, {None: ps.NO_ATR, 'PENDING': ps.PENDING, 'LOCKED': ps.LOCKED, 'CAPACITY': ps.CAPACITY}[want], (seed, side, i))
                self.assertGreater(checked, 300)

    def test_stop_wins_when_one_candle_touches_both(self):
        s = stock([(100, 101, 99, 100)]*30+[(100, 110, 90, 100)]+[(100, 101, 99, 100)]*15)
        r = ps.outcomes(s)
        self.assertLess(r['net_r'][29], -1)
        self.assertEqual(r['exit_at'][29], 30)

    def test_gap_through_the_stop_exits_at_the_open_not_the_stop(self):
        s = stock([(100, 101, 99, 100)]*31+[(80, 81, 79, 80)]+[(80, 81, 79, 80)]*15)
        self.assertLess(ps.outcomes(s)['net_r'][29], -9)

    def test_limit_locked_days_cannot_be_used_to_exit(self):
        s = stock([(100, 101, 99, 100)]*31+[(90, 90, 90, 90), (81, 81, 81, 81), (73, 75, 72, 74)]+[(74, 75, 73, 74)]*15)
        r = ps.outcomes(s)
        self.assertEqual(r['exit_at'][29], 33)
        self.assertLess(r['net_r'][29], -13)

    def test_unfinished_trades_are_pending_not_dropped_silently(self):
        s = stock([(100, 101, 99, 100)]*40)
        r = ps.outcomes(s)
        self.assertEqual(r['status'][-1], ps.PENDING)
        self.assertEqual(r['status'][35], ps.PENDING)
        self.assertEqual(r['status'][20], ps.RESOLVED)

    def test_later_candles_never_change_a_finished_outcome(self):
        s = self.market(7)
        short = stock([(b.open, b.high, b.low, b.close) for b in s.bars[:300]], 400_000.)
        full, part = ps.outcomes(s), ps.outcomes(short)
        done = part['status'] == ps.RESOLVED
        np.testing.assert_array_equal(part['net_r'][done], full['net_r'][:300][done])

    def test_daily_marks_add_up_to_the_net_return(self):
        s = self.market(9)
        for side in (1, -1):
            r = ps.outcomes(s, side)
            for i in np.flatnonzero(r['status'] == ps.RESOLVED)[:60]:
                self.assertAlmostEqual(sum(v for _, v in ps.daily_marks(s, r, i, side)), r['net_return'][i], places=10)


class PortfolioTests(unittest.TestCase):
    def test_places_are_limited_and_a_stock_is_held_once(self):
        panel = {k: stock([(100, 101, 99, 100)]*80) for k in 'ABC'}
        results = {k: ps.outcomes(s) for k, s in panel.items()}
        day = panel['A'].days
        picks = {day[30]: [(1, 'A', 30), (2, 'B', 30), (3, 'C', 30)], day[31]: [(9, 'C', 31)]}
        daily, trades = ps.portfolio(panel, results, picks, slots=2)
        self.assertEqual([(t['isin'], t['day']) for t in trades], [('C', day[30]), ('B', day[30])])
        self.assertAlmostEqual(sum(daily.values()), sum(t['net_return'] for t in trades)/2)


if __name__ == '__main__':
    unittest.main()