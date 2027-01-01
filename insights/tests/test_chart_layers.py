"""The marks over the candle and Renko charts (insights/chart_layers.py) and the wider order-flow feed, on made-up prices."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights import chart_layers as C
from insights.config import IST


def candles(n=400, seed=5):
    rng = np.random.default_rng(seed)
    c = 7000+np.cumsum(rng.normal(0, 6, n))+60*np.sin(np.arange(n)/25)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame(dict(open=o, high=np.maximum(o, c)+rng.uniform(0, 5, n), low=np.minimum(o, c)-rng.uniform(0, 5, n), close=c, volume=rng.uniform(100, 900, n)),
                        index=pd.date_range('2026-12-30 09:00', periods=n, freq='5min', tz=IST))


class Layers(unittest.TestCase):
    def test_marks_are_near_few_and_on_candles(self):
        f = candles()
        r = C.read(f)
        s, times, price = r['smc'], {int(t.timestamp()) for t in f.index}, float(f.close.iloc[-1])
        self.assertTrue(s['events'])
        self.assertLessEqual(len(s['events']), C.EVENTS)
        self.assertEqual([e['time'] for e in s['events']], sorted(e['time'] for e in s['events']))
        for e in s['events']:
            self.assertIn(e['kind'], ('BOS', 'CHoCH'))
            self.assertTrue({e['time'], e['since']} <= times and e['since'] < e['time'])
        for group in (s['blocks'], s['gaps']):
            for side in ('BUY', 'SELL'):
                zones = [z for z in group if z['side'] == side]
                self.assertLessEqual(len(zones), C.EACH)
                for z in zones:
                    self.assertLess(z['low'], z['high'])
                    self.assertTrue(z['low'] <= price if side == 'BUY' else z['high'] >= price)
        for t in r['traps']['rows']:
            self.assertIn(t['kind'], ('Bull trap', 'Bear trap'))
            self.assertIn(t['time'], times)

    def test_past_marks_do_not_move_when_candles_arrive(self):
        f = candles()
        a = {(e['time'], e['kind'], e['level']) for e in C.read(f.iloc[:-30])['smc']['events'] if e['scope'] == 'main'}
        b = {(e['time'], e['kind'], e['level']) for e in C.read(f)['smc']['events'] if e['scope'] == 'main'}
        first = min((t for t, *_ in b), default=0)
        last = int(f.index[-31].timestamp())
        self.assertEqual({x for x in a if x[0] >= first}, {x for x in b if x[0] <= last})

    def test_a_failing_part_never_takes_the_chart_away(self):
        self.assertIsNone(C.read(candles(40))['smc'])
        with mock.patch('insights.technical.smc.analyse', side_effect=ValueError), mock.patch('insights.ai_dashboard.traps.read', side_effect=KeyError):
            r = C.read(candles())
        self.assertEqual((r['smc'], r['traps']), (None, dict(rows=[], waiting=[])))


class Feed(unittest.TestCase):
    def test_crude_and_all_five_indices_are_mapped_and_crude_keeps_its_own_hours(self):
        import threading
        from insights.orderflow import SEGMENTS, IndexOrderFlow
        names = ('NIFTY 50', 'NIFTY BANK', 'SENSEX', 'FINNIFTY', 'MIDCPNIFTY', 'INDIA VIX')
        broker = SimpleNamespace(_sdk=lambda: None, instruments=lambda: [dict(kind='index', symbol=n) for n in names],
                                 index_future=lambda item, now: dict(id=str(100+names.index(item['symbol'])), segment='BSE_FNO' if item['symbol'] == 'SENSEX' else 'NSE_FNO', tick_size=.05, symbol='F'))
        flow = IndexOrderFlow(broker, 'x', lambda: {'2027-01-26'}, threading.Lock())
        with mock.patch('insights.expiry.engine.mcx_item', return_value=(dict(id='77', segment='MCX_COMM', symbol='CRUDEOIL'), None)):
            got = flow.map_contracts(datetime(2026, 12, 17, 10, 0, tzinfo=IST))
        self.assertEqual(sorted(c['underlying'] for c in got.values()), sorted(names[:5]+('CRUDEOIL',)))
        self.assertEqual(got['MCX_COMM:77']['tick_size'], 1.)
        self.assertIn('MCX_COMM', SEGMENTS.values())
        evening = datetime(2026, 12, 17, 19, 0, tzinfo=IST)
        self.assertEqual((flow.open_for('NSE_FNO', evening), flow.open_for('MCX_COMM', evening), flow.any_open(evening)), (False, True, True))


if __name__ == '__main__':
    unittest.main()
