"""The index + strike reading (insights/technical/strike_oi.py) on made-up chains and candles."""
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights.config import IST
from insights.technical import strike_oi as SO

NOW = datetime(2026, 12, 17, 10, 32, tzinfo=IST)


def candles(start_price, step, oi0, oi_step, n=15):
    idx = pd.date_range('2026-12-17 09:15', periods=n, freq='5min', tz=IST)
    close = start_price+step*np.arange(n)
    return pd.DataFrame(dict(open=close-step/2, high=close+abs(step), low=close-abs(step), close=close,
                             volume=1000., oi=oi0+oi_step*np.arange(n)), index=idx)


class Broker:
    """Put writers add OI while the CE rises; call OI is shed while the PE falls: every part points to the CE."""
    def __init__(self):
        self.calls = []

    def expiry_list(self, item):
        return ['2026-12-16', '2026-12-22', '2026-12-29']

    def option_chain(self, item, expiry):
        leg = lambda sid, last, prev, oi, poi: dict(security_id=sid, last_price=last, previous_close_price=prev, oi=oi,
                                                    previous_oi=poi, top_bid_price=last-.5, top_ask_price=last+.5,
                                                    implied_volatility=13., volume=1e6)
        oc = {f'{k}.000000': dict(ce=leg(str(1000+k//50), 120., 100., 5e5, 6e5), pe=leg(str(2000+k//50), 90., 110., 9e5, 6e5))
              for k in range(25400, 25700, 50)}
        return dict(last_price=25540., oc=oc)

    def history(self, item, now, minutes, days, oi=False):
        self.calls.append(item['id'])
        if item['segment'] == 'IDX_I':
            return candles(25500., 3., 0, 0)
        if item['id'].startswith('1'):
            return candles(100., 1.5, 6e5, -5e3)             # CE rising, call OI falling.
        return candles(110., -1.5, 6e5, 2e4)                 # PE falling, put OI rising.


class StrikeTests(unittest.TestCase):
    def test_sheet_reading(self):
        self.assertEqual(SO.sheet_side(5e4, 3., -1e4, -2.), 'CE')       # Put writing, CE up.
        self.assertEqual(SO.sheet_side(-1e4, -3., 5e4, 2.), 'PE')       # Call writing, PE up.
        self.assertIsNone(SO.sheet_side(-1e4, 3., -1e4, 2.))
        self.assertEqual(SO.buildup(2., 100.), 'Long buildup')
        self.assertEqual(SO.buildup(-2., 100.), 'Short buildup (writing)')
        self.assertEqual(SO.buildup(2., -100.), 'Short covering')
        self.assertEqual(SO.buildup(-2., -100.), 'Long unwinding')

    def test_index_names(self):
        self.assertEqual(SO.index_item('bank nifty')['id'], '25')
        self.assertEqual(SO.index_item('SENSEX')['id'], '51')
        self.assertIsNone(SO.index_item('NIFTY IT'))

    def test_reading_points_to_ce_with_levels_and_journal(self):
        with tempfile.TemporaryDirectory() as root:
            tab = SimpleNamespace(analyse=lambda s: dict(plans=[dict(style='intraday', side=1, status='Confirmed')],
                                                         decision=dict(primary='Intraday Buy')))
            svc = SimpleNamespace(broker=Broker(), root=root)
            so = SO.StrikeOI(svc, tab, lambda item, now: True, clock=lambda: NOW)
            so._run_ta('NIFTY')                                           # As if the background run had finished.
            r = so.analyse('NIFTY', '25550', now=NOW)
            self.assertEqual((r['strike'], r['atm'], r['expiry']), (25550., 25550., '2026-12-22'))
            self.assertEqual(r['day']['reading'], 'CE')
            self.assertEqual(r['side'], 'CE')
            self.assertEqual(r['verdict'], 'Leans CE: 25550 CE, watch-only')      # it lost in the back-test: never "buy"
            self.assertGreaterEqual(r['score'], SO.LEAN)
            self.assertEqual(set(r['parts']), {'sheet', 'recent', 'charts', 'index'})
            lv = r['card']['levels']
            self.assertLess(lv['stop'], lv['entry'])
            self.assertLessEqual(lv['risk_per_unit'], .15*lv['entry']+.05)                    # the smallest stop (expiry/stops.py)
            self.assertGreaterEqual(lv['targets'][0]+.01, lv['entry']+lv['risk_per_unit'])
            self.assertEqual(r['table'][1]['reading'], 'CE')                # Each five-minute row of the sheet.
            self.assertEqual(len(r['record']), 1)
            with self.assertRaises(ValueError):
                so.analyse('NIFTY', '25575', now=NOW)                       # Not a listed strike.

    def test_expiry_day_is_not_picked_by_default(self):
        class Today(Broker):
            def expiry_list(self, item):
                return ['2026-12-17', '2026-12-22']
        with tempfile.TemporaryDirectory() as root:
            so = SO.StrikeOI(SimpleNamespace(broker=Today(), root=root), SimpleNamespace(analyse=lambda s: {}), lambda i, n: True)
            self.assertEqual(so.analyse('NIFTY', now=NOW)['expiry'], '2026-12-22')
            self.assertEqual(so.analyse('NIFTY', expiry='2026-12-17', now=NOW)['expiry'], '2026-12-17')     # Still on the list.
            for day in ('2026-12-17', '2026-12-22'):                         # No option buy on expiry day, on any expiry.
                r = so.analyse('NIFTY', expiry=day, now=NOW)
                self.assertIn('No trade today, expiry day', r['verdict'])
                self.assertIsNone(r['card'])
                self.assertIn('no option is bought today', r['gate'])

    def test_strike_without_candles_today_waits(self):
        class Quiet(Broker):
            def history(self, item, now, minutes, days, oi=False):
                f = super().history(item, now, minutes, days, oi)
                f.index = f.index-pd.Timedelta(days=1)            # Only yesterday's candles: nothing traded today.
                return f
        with tempfile.TemporaryDirectory() as root:
            so = SO.StrikeOI(SimpleNamespace(broker=Quiet(), root=root), SimpleNamespace(analyse=lambda s: {}), lambda i, n: True)
            r = so.analyse('NIFTY', now=NOW)
            self.assertEqual(r['table'], [])
            self.assertIsNone(r['side'])
            self.assertIn('too little trading', r['verdict'])

    def test_study_walk_stop_trail_and_targets(self):
        from insights.technical import strike_oi_study as ST
        lv = dict(stop=90., targets=[110., 120., 130.])
        idx = pd.date_range('2026-12-17 10:00', periods=4, freq='5min', tz=IST)
        bar = lambda lows, highs: pd.DataFrame(dict(open=100., low=lows, high=highs, close=100.), index=idx)
        self.assertEqual(ST.walk(bar([95, 89, 95, 95], [105]*4), 100., lv), (90., 'stop'))
        self.assertEqual(ST.walk(bar([95, 99, 99.5, 95], [111, 105, 105, 105]), 100., lv), (100., 'trail after T1'))
        self.assertEqual(ST.walk(bar([95, 101, 115, 95], [111, 121, 131, 105]), 100., lv), (130., 'T3'))
        late = pd.DataFrame(dict(open=[101., 104.], low=95., high=105., close=100.),
                            index=pd.DatetimeIndex([pd.Timestamp('2026-12-17 15:10', tz=IST), pd.Timestamp('2026-12-17 15:15', tz=IST)]))
        self.assertEqual(ST.walk(late, 100., lv), (104., 'square-off'))
        self.assertEqual(ST.decide(dict(sheet=.8, recent=.5, charts=.2), ST.VARIANTS[0]), 'CE')
        self.assertIsNone(ST.decide(dict(sheet=-.2, recent=.9, charts=.9), ST.VARIANTS[0]))     # Sheet against: wait.
        self.assertEqual(ST.lot_on(__import__('datetime').date(2026, 12, 17)), 65)

    def test_mixed_evidence_waits(self):
        self.assertEqual(SO.sheet_score(0, 0, 0, 0), 0.)
        self.assertGreater(SO.sheet_score(5e4, 1e4, 4., -3.), .6)
        self.assertLess(SO.sheet_score(1e4, 5e4, -4., 3.), -.6)


class RepairTests(unittest.TestCase):
    """Dhan's past option candles mix two strikes when the index crosses the middle between them (30 Dec 2026)."""
    def test_a_mixed_candle_is_rebuilt_from_its_close_and_a_clean_one_stays(self):
        import pandas as pd
        from insights.technical import strike_oi_study as ST
        t = pd.date_range('2026-12-16 10:00', periods=3, freq='5min', tz='Asia/Kolkata')
        index = pd.DataFrame(dict(open=[25510., 25520., 25530.], high=[25522., 25531., 25535.], low=[25505., 25518., 25528.], close=[25520., 25530., 25532.]), index=t)
        f = pd.DataFrame(dict(open=[150., 90., 160.], high=[156., 162., 164.], low=[147., 88., 158.], close=[155., 160., 161.], volume=1., oi=1., iv=12., strike=25500., spot=index.close), index=t)
        got = ST.repair(f, index, {t[0].date(): t[0].date()+pd.Timedelta(days=6)}, True)
        self.assertEqual(got.rebuilt.tolist(), [False, True, False])            # 25,525 lies between 25,518 and 25,531
        pd.testing.assert_frame_equal(got[~got.rebuilt][['open', 'high', 'low', 'close']], f.iloc[[0, 2]][['open', 'high', 'low', 'close']])
        bad = got.iloc[1]
        self.assertEqual((bad.open, bad.close), (155., 160.))                   # the open is the strike's own last close
        self.assertTrue(150 < bad.low <= 155 and 160 <= bad.high < 163, (bad.low, bad.high))


if __name__ == '__main__':
    unittest.main()
