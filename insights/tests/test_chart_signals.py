"""BUY and SELL signals and the 3-minute timeframe of Stock Research, on made-up prices."""
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights.ai_dashboard import analysis, market, signal_results, signals
from insights.ai_dashboard.service import Dashboard
from insights.config import IST
from insights.tests.test_break_retest import candles as five_minutes
from insights.tests.test_gap_finder import sessions

LAST = date(2026, 12, 9)
EVERY = {(k, tf): None for k in ('share', 'index') for tf in ('1m', '3m', '5m', '15m', '60m', '1d')}


def walk(step, days=20, seed=1, size=.12, level=100.):
    """Candles of `step` minutes from 09:15 to 15:30. Busy enough to give signals."""
    rng = np.random.default_rng(seed)
    n = 375//step
    index = pd.DatetimeIndex([pd.Timestamp(d, tz=IST)+pd.Timedelta(minutes=555+step*i) for d in sessions(LAST, days) for i in range(n)])
    move = rng.normal(0, size, len(index))
    move[::n] += rng.normal(0, size*6, days)
    close = level+np.cumsum(move)
    start = np.r_[level, close[:-1]]
    pad = abs(rng.normal(0, size*.6, (2, len(index))))
    return pd.DataFrame(dict(open=start, high=np.maximum(start, close)+pad[0], low=np.minimum(start, close)-pad[1], close=close, volume=rng.integers(800, 1400, len(index)).astype(float)), index=index)


def days(n=900, seed=3):
    rng = np.random.default_rng(seed)
    index = pd.DatetimeIndex([pd.Timestamp(d, tz=IST) for d in sessions(LAST, n)])
    close = 100*np.exp(np.cumsum(rng.normal(0, .012, n)))
    start = np.r_[100., close[:-1]]*(1+rng.normal(0, .003, n))
    return pd.DataFrame(dict(open=start, high=np.maximum(start, close)*1.005, low=np.minimum(start, close)*.995, close=close, volume=1000.), index=index)


def key(r):
    return r['known'], r['side'], r['kind'], r['level'], r['stop'], tuple(r['weak'])


class ThreeMinuteTests(unittest.TestCase):
    def test_three_one_minute_candles_make_one(self):
        f = walk(1, days=2)
        out = market.joined(f, 3, now=f.index[-1]+pd.Timedelta(hours=1))
        self.assertEqual(len(out), 250)
        self.assertEqual({(t.hour*60+t.minute-555) % 3 for t in out.index}, {0})
        g = f.iloc[3:6]
        row = out.iloc[1]
        self.assertEqual((row.open, row.high, row.low, row.close, row.volume), (g.open.iloc[0], g.high.max(), g.low.min(), g.close.iloc[-1], g.volume.sum()))

    def test_the_candle_still_forming_is_left_out(self):
        f = walk(1, days=1).iloc[:8]                             # 09:15 to 09:22.
        at = f.index[-1]+pd.Timedelta(minutes=1)
        self.assertEqual([t.strftime('%H:%M') for t in market.joined(f, 3, now=at).index], ['09:15', '09:18'])
        starts = lambda minutes: len(market.joined(f, 3, now=at+pd.Timedelta(minutes=minutes)))
        self.assertEqual([starts(1), starts(2)], [2, 2])         # 09:24 and 09:25: the minute from 09:23 has not arrived yet.
        self.assertEqual(starts(3), 3)                           # It never came, so nobody traded in it.
        self.assertEqual(len(market.joined(walk(1, days=1).iloc[:9], 3, now=at+pd.Timedelta(minutes=1))), 3)

    def test_the_public_source_is_asked_for_one_minute(self):
        f = walk(1, days=3)
        stamps = [int(t.timestamp()) for t in f.index]
        body = dict(chart=dict(result=[dict(timestamp=stamps, indicators=dict(quote=[{k: f[k].tolist() for k in f}]))]))
        with patch.object(market, 'get_json', return_value=body) as ask:
            out = market.history('RELIANCE', '3m')
        self.assertIn('interval=1m', ask.call_args[0][0])
        self.assertEqual(len(out), 375)
        read = analysis.chart_read(out, '3m')
        self.assertTrue(read['candles'])


class SignalTests(unittest.TestCase):
    def test_every_timeframe_gives_signals_with_stop_and_targets_on_the_right_side(self):
        for tf, f in {'1m': walk(1, 8, size=.05), '3m': walk(3, 8, size=.09), '5m': walk(5), '15m': walk(15, size=.2), '60m': walk(60, 250, size=.5), '1d': days()}.items():
            with patch.object(signal_results, 'TESTED', EVERY):
                out = signals.read(f, tf, False)
            self.assertTrue(out['rows'], tf)
            self.assertEqual(out['rows'], sorted(out['rows'], key=lambda r: -r['time']), tf)
            for r in out['rows']:
                sign = 1 if r['side'] == 'BUY' else -1
                self.assertTrue(sign*r['stop'] < sign*r['entry'] < sign*r['t1'] < sign*r['t2'], (tf, r))
                self.assertGreaterEqual(r['known'], r['time'])
                if r['state'] == 'CLOSED':
                    self.assertTrue(r['exits'] and min(r['exits']) > r['time'])
            json.dumps(out, allow_nan=False)                     # Plain numbers only.

    def test_later_candles_never_change_a_signal(self):
        with patch.object(signal_results, 'TESTED', EVERY):
            for tf, f, cuts in (('3m', walk(3, 8, size=.09), range(12, 125, 9)), ('5m', walk(5), range(8, 75, 7)), ('1d', days(), range(1, 60, 6)), ('60m', walk(60, 250, size=.5), range(1, 60, 6))):
                whole = signals.read(f, tf, False)['rows']
                for cut in cuts:
                    g = f.iloc[:-cut]
                    end = int(g.index[-1].timestamp())
                    part = signals.read(g, tf, False)['rows']
                    old = [key(r) for r in whole if r['time'] <= end]
                    self.assertEqual([key(r) for r in part][:len(old)], old[:len(part)], (tf, cut))
                    again = {key(r): r for r in whole}
                    for r in part:
                        if r['state'] == 'CLOSED' and key(r) in again:
                            self.assertEqual((r['r'], r['exits']), (again[key(r)]['r'], again[key(r)]['exits']))

    def test_an_older_start_of_the_history_changes_nothing(self):
        """The public source drops its oldest day every day. Signals still on the page must stay as they were."""
        f = walk(3, 9, size=.09)
        with patch.object(signal_results, 'TESTED', EVERY):
            longer, shorter = (signals.read(g, '3m', False)['rows'] for g in (f, f.iloc[125:]))
        self.assertTrue(longer)
        self.assertEqual([(key(r), r['r']) for r in longer], [(key(r), r['r']) for r in shorter])

    def test_every_retest_that_held_is_given(self):
        from insights.strategies import break_retest as rule
        with patch.object(signal_results, 'TESTED', EVERY):
            for tf, f in (('3m', walk(3, 8, size=.09)), ('5m', walk(5))):
                rows = signals.read(f, tf, False)['rows']
                x = signals.chart(f, tf, 'index')
                k = len(x.days)-1
                kept = rule.day(x, k, signals.tested(x, k, signals.BACK[tf]))[0]
                held = {(int(x.index[r['at']].timestamp()), 'BUY' if r['side'] > 0 else 'SELL') for r in kept
                        if r['state'] == 'SIGNAL' and r['kind'] in rule.KINDS and x.minute[r['at']]+x.session.step < x.session.exit}
                given = {(r['time'], r['side']) for r in rows if r['time'] >= int(x.index[x.starts[k]].timestamp())}
                self.assertEqual(given, held, tf)

    def test_a_signal_against_the_market_is_weak(self):
        quiet = [list(100+.55*np.sin(np.arange(25)*2*np.pi/8+k)) for k in range(24)]
        go = [101.8, 101.9, 102., 101.9, 102.6, 102.9, 102.5, 102.1, 102.6, 103.]+[103.5]*15      # Opens 1.8% up, breaks the opening range, comes back, goes on.
        f = five_minutes(quiet+[go])
        last = f.index.date == f.index[-1].date()
        down = f.copy()                                          # The same market until today, when it falls.
        fall = f.close[~last].iloc[-1]*(1-.01*np.linspace(.2, 1, last.sum()))
        for k in ('open', 'high', 'low', 'close'):
            down.loc[last, k] = fall
        with patch.object(signal_results, 'TESTED', EVERY):
            today = int(pd.Timestamp(f.index[-1].date(), tz=IST).timestamp())
            taken = [r for r in signals.read(f, '5m', True, f)['rows'] if r['time'] > today]
            self.assertIn(('BUY', []), [(r['side'], r['weak']) for r in taken])
            against = signals.read(f, '5m', True, down)
            same = [r for r in against['rows'] if r['time'] > today]
            self.assertEqual({(r['time'], r['side']) for r in same}, {(r['time'], r['side']) for r in taken})       # Every retest that held is still given,
            buys = [r for r in same if r['side'] == 'BUY']
            self.assertTrue(buys and all(any('NIFTY was down' in w for w in r['weak']) for r in buys))              # but marked weak, with the reason.
            self.assertTrue(all(r['entry'] and r['stop'] and r['t1'] and r['t2'] for r in buys))
            alone = signals.read(f, '5m', True, None)                                                                # NIFTY missing: still given, as weak.
            self.assertTrue(alone['rows'] and all('NIFTY could not be read' in r['weak'][0] for r in alone['rows']))

    def test_a_signal_that_could_not_be_entered_is_still_listed(self):
        with patch.object(signal_results, 'TESTED', EVERY):
            for seed in range(1, 12):
                f = walk(5, seed=seed)
                r = next((r for r in signals.read(f, '5m', False)['rows'] if r['state'] == 'CLOSED' and r['side'] == 'BUY'), None)
                if r:
                    break
            at = int(np.flatnonzero(f.index == pd.Timestamp(r['time'], unit='s', tz='UTC').tz_convert(IST))[0])
            f = f.iloc[:at+2].copy()
            f.iloc[-1, [f.columns.get_loc(c) for c in ('open', 'high', 'low', 'close')]] = r['stop']*.98          # It opens far below the stop.
            got = next(v for v in signals.read(f, '5m', False)['rows'] if v['time'] == r['time'] and v['side'] == 'BUY')
            self.assertEqual((got['state'], got['move_pct'], got['stop'], got['weak']), ('MISSED', None, r['stop'], r['weak']))
            self.assertIn('beyond the stop', got['result'])

    def test_a_small_move_on_the_day_is_weak_with_its_reason(self):
        x = SimpleNamespace(move=np.array([.004, -.004, .02, np.nan]))
        buy = lambda i: signals.quiet(dict(side=1), x, i)
        self.assertIn('only up 0.4%', buy(0)[0])
        self.assertIn('was down 0.4%', buy(1)[0])
        self.assertEqual(buy(2), [])
        self.assertTrue(buy(3))
        self.assertIn('needs to be 1.5% down', signals.quiet(dict(side=-1), x, 2)[0])

    def test_a_timeframe_that_lost_money_says_so(self):
        off = dict(EVERY)
        off['share', '1d'] = dict(off='It lost money here.', rows=[], text='')
        with patch.object(signal_results, 'TESTED', off):
            out = signals.read(days(), '1d', True)
        self.assertEqual((out['off'], out['note']), ('It lost money here.', None))       # A warning above the signals; they are always given.
        self.assertTrue(out['rows'])

    def test_every_chart_has_its_measured_result(self):
        for (kind, tf), t in signal_results.TESTED.items():
            self.assertIn('off', t)
            self.assertEqual([r['period'] for r in t['rows']], ['Jan 2024 to Nov 2025', 'Dec 2025 to Dec 2026'])
            self.assertEqual([r['period'] for r in t['weak']], [r['period'] for r in t['rows']])
            lost = any(r['high'] < 0 for r in t['rows'])
            self.assertEqual(bool(t['off']), lost, (kind, tf))       # The rule was written before the tests.
        self.assertEqual(set(signal_results.TESTED), set(EVERY))


class ServiceTests(unittest.TestCase):
    def test_chart_carries_the_signals_and_survives_their_failure(self):
        frames = {'3m': walk(3, 8, size=.09), '1d': days(), '5m': walk(5), '15m': walk(15), '60m': walk(60, 250), '1m': walk(1, 8)}
        with tempfile.TemporaryDirectory() as root, patch.object(market, 'history', side_effect=lambda t, tf: frames[tf]):
            board = Dashboard(Path(root))
            got = board.chart('NIFTY', '3m', 'VCP tightening break', 'rr3_40')
            self.assertEqual((got['timeframe'], got['calls']['version']), ('3m', signals.VERSION))
            with patch.object(signals, 'same_day', side_effect=KeyError('x')), self.assertLogs('insights.ai_dashboard.service', 'WARNING'):
                got = board.chart('NIFTY', '5m', 'VCP tightening break', 'rr3_40')
            self.assertTrue(got['candles'])
            self.assertIn('could not be worked out', got['calls']['note'])


if __name__ == '__main__':
    unittest.main()
