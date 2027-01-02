"""Sector-led intraday lists (insights/sector_flow.py) and their back-test helpers, on made-up quotes and candles."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST
from insights import sector_flow as SF
from insights import sector_flow_study as ST

SECTORS = {'Metals': 'M', 'Information Technology': 'I', 'Healthcare': 'H', 'Automobile and Auto Components': 'A',
           'Financial Services': 'F', 'Oil Gas & Consumable Fuels': 'O', 'Capital Goods': 'C', 'Fast Moving Consumer Goods': 'G'}


def quotes():
    """Six shares in each of eight sectors: Metals up strongly, IT down strongly, the rest mixed around zero."""
    rows, industry = [], {}
    rng = np.random.default_rng(3)
    for name, code in SECTORS.items():
        for k in range(6):
            sym = f'{code}{k}'
            industry[sym] = name
            base = 2.0 if name == 'Metals' else -2.0 if name == 'Information Technology' else rng.normal(0, .4)
            ch = round(base+(k-2.5)*.2, 2)
            price = 100*(1+ch/100)
            vwap = price*(1-.003) if ch > 0 else price*(1+.003)
            rows.append(dict(symbol=sym, id=str(1000+len(rows)), price=round(price, 2), change=ch, rvol=2.0 if k in (0, 4, 5) else 1.0,
                             quote_vwap=round(vwap, 2), high=price+1, low=price-1, open=100.))
    return rows, industry


class SectorTests(unittest.TestCase):
    def test_moving_up_and_falling_sectors(self):
        rows, industry = quotes()
        table, up, down = SF.sectors(rows, industry)
        self.assertEqual([t['sector'] for t in up], ['Metals'])
        self.assertEqual([t['sector'] for t in down], ['Information Technology'])
        self.assertEqual(table[0]['sector'], 'Metals')
        self.assertEqual(table[0]['state'], 'Moving up')
        self.assertEqual(table[-1]['state'], 'Falling')
        self.assertEqual(table[0]['breadth'], 100)
        self.assertEqual(len({t['market'] for t in table}), 1)                # One market figure: the middle share.

    def test_strong_needs_most_shares_up(self):
        mk = lambda t, vs, br: dict(sector=t, vs_market=vs, breadth=br)
        self.assertEqual(SF.state(mk('a', .17, 20), [], []), 'In line')      # Ahead of a falling market, 80% of shares down.
        self.assertEqual(SF.state(mk('b', .65, 57), [], []), 'Strong')
        self.assertEqual(SF.state(mk('c', -.18, 0), [], []), 'Weak')
        self.assertEqual(SF.state(mk('d', -.2, 70), [], []), 'In line')

    def test_leaders_above_vwap_with_volume_are_bought(self):
        rows, industry = quotes()
        _, up, down = SF.sectors(rows, industry)
        buy = SF.candidates(rows, industry, up[0], 1)
        self.assertEqual([r['symbol'] for r in buy], ['M5', 'M4'])                 # Leaders first, only those with 1.5x volume.
        sell = SF.candidates(rows, industry, down[0], -1)
        self.assertEqual([r['symbol'] for r in sell], ['I0'])                      # Trailing the sector, below VWAP, with volume.

    def test_levels_stop_beyond_vwap(self):
        lv = SF.levels(100., 99.5, 1)
        self.assertAlmostEqual(lv['stop'], 99.4)                                    # 0.5 below plus 0.1% room.
        self.assertAlmostEqual(lv['target2'], 101.2)
        self.assertAlmostEqual(SF.levels(100., 99.99, 1)['stop'], 99.65)            # At least 0.35% away.
        self.assertIsNone(SF.levels(100., 98., 1))                                  # More than 1.5%: skipped.
        self.assertIsNone(SF.levels(100., 100.5, 1))                                # A buy must be above VWAP.

    def test_smc_check_on_five_minute_candles(self):
        idx = pd.date_range('2026-12-17 09:15', periods=30, freq='5min', tz=IST)
        c = np.r_[np.linspace(100, 101, 6), np.linspace(101, 100.4, 8), np.linspace(100.4, 102.5, 16)]
        f = pd.DataFrame(dict(open=c-.05, high=c+.15, low=c-.15, close=c, volume=1e4), index=idx)
        got = SF.confirm(f, 1)
        self.assertTrue(got['checks'][0]['ok'])                                     # Above the 09:15-09:45 high.
        self.assertFalse(SF.confirm(f, -1)['checks'][0]['ok'])


class FakePrints:
    def __init__(self, rows, now):
        self.rows, self.now = rows, now

    def everything(self):
        return dict(rows=self.rows, day=str(self.now.date()), checked=self.now.isoformat(), market=0.)


class FakeBroker:
    def __init__(self):
        self.asked = []

    def history(self, item, now, minutes=5, lookback_days=4):
        self.asked.append(item['symbol'])
        return None


class FakeService:
    def __init__(self, root, industry):
        self.root = root
        self.broker = FakeBroker()
        csv = 'Company Name,Industry,Symbol,Series,ISIN Code\n'+''.join(f'{s} Ltd,{i},{s},EQ,INE{k:06d}\n' for k, (s, i) in enumerate(industry.items()))
        (Path(root)/'nifty500_constituents.json').write_text(json.dumps(dict(csv=csv)), 'utf-8')


class FlowTests(unittest.TestCase):
    def test_lists_and_the_ten_oclock_list_followed_to_the_stop(self):
        rows, industry = quotes()
        with tempfile.TemporaryDirectory() as d:
            svc = FakeService(d, industry)
            early = datetime(2026, 12, 17, 9, 50, tzinfo=IST)
            flow = SF.SectorFlow(svc, FakePrints(rows, early))
            got = flow.build(early)
            self.assertEqual(got['status'], 'EARLY')
            self.assertEqual(got['up'], ['Metals'])
            ten = datetime(2026, 12, 17, 10, 2, tzinfo=IST)
            flow.prints = FakePrints(rows, ten)
            got = flow.build(ten)
            self.assertEqual([p['symbol'] for p in got['buy']], ['M5', 'M4'])
            self.assertEqual([p['symbol'] for p in got['sell']], ['I0'])
            self.assertLessEqual(len(svc.broker.asked), SF.CHECK)
            self.assertEqual(len(got['ten']), 3)
            self.assertTrue(got['result']['buy']['watch_only'])
            m5 = next(r for r in rows if r['symbol'] == 'M5')
            m5['price'] = 90.                                                       # Falls through its stop.
            later = datetime(2026, 12, 17, 11, 0, tzinfo=IST)
            flow.prints = FakePrints(rows, later)
            got = flow.build(later)
            self.assertEqual(next(p for p in got['ten'] if p['symbol'] == 'M5')['state'], 'STOP')
            close = datetime(2026, 12, 17, 15, 16, tzinfo=IST)
            flow.prints = FakePrints(rows, close)
            got = flow.build(close)
            self.assertEqual(next(p for p in got['ten'] if p['symbol'] == 'M4')['state'], 'CLOSED 15:15')

    def test_waiting_before_the_first_quote_round(self):
        with tempfile.TemporaryDirectory() as d:
            flow = SF.SectorFlow(FakeService(d, {}), None)
            self.assertEqual(flow.build(datetime(2026, 12, 17, 9, 20, tzinfo=IST))['status'], 'WAITING')


class StudyTests(unittest.TestCase):
    def test_trade_stop_target_and_square_off(self):
        n = ST.SLOTS
        o = np.full(n, 100.)
        P = {k: np.full((1, 1, n), 100.) for k in ('open', 'high', 'low', 'close')}
        P['open'][0, 0] = o
        F = dict(vwap=np.array([[99.5]]))
        self.assertAlmostEqual(ST.trade(P, F, 0, 0, 8, 1, None), 0.)                # Flat day: out at 15:15 at the entry.
        P['low'][0, 0, 20] = 99.                                                    # Stop 99.4 hit.
        self.assertAlmostEqual(ST.trade(P, F, 0, 0, 8, 1, None), -.006)
        P['low'][0, 0, 20] = 100.
        P['high'][0, 0, 15] = 101.3                                                 # 2R target 101.2 reached first.
        self.assertAlmostEqual(ST.trade(P, F, 0, 0, 8, 1, 2.), .012)


if __name__ == '__main__':
    unittest.main()
