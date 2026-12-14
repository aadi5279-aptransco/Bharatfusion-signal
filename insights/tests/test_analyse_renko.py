"""Renko chart, Crude Oil and the trading-hours changes of the Analyse tab, on made-up prices."""
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights import analyse_workflow, renko, scanner_quality
from insights.api import create_app
from insights.brokers.dhan import DhanReadOnly
from insights.config import IST
from insights.service import InsightsService
from insights.tests.test_analyse_atm import AnalyseATMBroker, option_chain
import tempfile

NOW = datetime(2026, 12, 14, 21, 0, tzinfo=IST)               # A Monday evening: NSE closed, MCX open.
MASTER = pd.DataFrame([
    dict(SECURITY_ID='501', EXCH_ID='MCX', INSTRUMENT='FUTCOM', UNDERLYING_SYMBOL='CRUDEOIL', SM_EXPIRY_DATE='2026-12-18'),
    dict(SECURITY_ID='502', EXCH_ID='MCX', INSTRUMENT='FUTCOM', UNDERLYING_SYMBOL='CRUDEOIL', SM_EXPIRY_DATE='2027-01-19'),
    dict(SECURITY_ID='601', EXCH_ID='MCX', INSTRUMENT='OPTFUT', UNDERLYING_SYMBOL='CRUDEOIL', SM_EXPIRY_DATE='2026-12-16'),
    dict(SECURITY_ID='602', EXCH_ID='MCX', INSTRUMENT='OPTFUT', UNDERLYING_SYMBOL='CRUDEOIL', SM_EXPIRY_DATE='2027-01-15'),
    dict(SECURITY_ID='701', EXCH_ID='MCX', INSTRUMENT='FUTCOM', UNDERLYING_SYMBOL='CRUDEOILM', SM_EXPIRY_DATE='2026-12-18')])


def minutes(now, days=16, opens=540, closes=1410, level=100., step=.03, seed=4):
    """One-minute candles of a random walk, up to `now`."""
    rng = np.random.default_rng(seed)
    when = []
    d = pd.Timestamp(now.date(), tz=IST)
    while len(when) < days:
        if d.weekday() < 5:
            when.append(d)
        d -= pd.Timedelta(days=1)
    index = pd.DatetimeIndex([d+pd.Timedelta(minutes=m) for d in when[::-1] for m in range(opens, closes)])
    index = index[index+pd.Timedelta(minutes=1) <= pd.Timestamp(now)]
    close = level+np.cumsum(rng.normal(0, step, len(index)))
    return pd.DataFrame(dict(open=close, high=close+step, low=close-step, close=close, volume=1.), index=index)


class Broker(AnalyseATMBroker):
    def __init__(self):
        self.asked = []

    def history(self, item, now, minutes=5, lookback_days=10):
        self.asked.append((item['id'], item['segment'], item['instrument'], minutes))
        f = globals()['minutes'](now, opens=540 if item['segment'].startswith('MCX') else 555, closes=1410 if item['segment'].startswith('MCX') else 930)
        if minutes == 1:
            return f
        return f.resample(f'{minutes}min', origin='start_day', offset='15min' if minutes == 60 and item['segment'] == 'IDX_I' else '0min').agg(
            dict(open='first', high='max', low='min', close='last', volume='sum')).dropna()

    def expiry_list(self, item):
        self.asked.append(('expiry', item['id'], item['segment']))
        return ['2026-12-16', '2027-01-15'] if item['segment'] == 'MCX_COMM' else ['2026-12-29']

    def option_chain(self, item, expiry):
        return dict(option_chain(), last_price=55.)                # Dhan names one price for every crude expiry.


class RenkoTests(unittest.TestCase):
    def test_a_brick_needs_a_full_box_and_a_turn_needs_two(self):
        move = lambda prices: [(i, s) for i, s, *_ in renko.bricks(prices, 10.)]
        self.assertEqual(move([100, 109, 110, 119, 131]), [(2, 1), (4, 1), (4, 1)])
        self.assertEqual(move([100, 120, 111, 101, 100]), [(1, 1), (1, 1), (4, -1)])          # 110 is one box back and 100 is two.
        up, down = renko.bricks([100, 120, 100], 10.)[1:]
        self.assertEqual((up[2:], down[2:]), ((110., 120.), (100., 110.)))                     # The first brick down starts one box below the top.
        self.assertEqual(renko.bricks([], 10.), [])

    def test_later_prices_never_change_a_brick(self):
        close = minutes(NOW).close.to_numpy()
        whole = renko.bricks(close, .5)
        for cut in (300, 2000, 5000):
            part = renko.bricks(close[:cut], .5)
            self.assertEqual(part, whole[:len(part)])

    def test_box_size_is_readable_and_gives_about_thirty_bricks(self):
        for level, step in ((24000, 4.), (64000, 12.), (7200, 2.), (100, .03)):
            f = minutes(NOW, level=level, step=step)
            box = renko.auto_box(f)
            lead = box/10**np.floor(np.log10(box))
            self.assertIn(round(lead, 6), (1., 2., 2.5, 5.))
            usual = np.median([len(renko.bricks(g.to_numpy(), box)) for _, g in f.close.groupby(f.index.date)])
            self.assertTrue(12 <= usual <= 75, (level, box, usual))

    def test_levels_are_the_prices_where_bricks_turned(self):
        path = [100, 150, 100, 150, 100, 150, 120]
        found = renko.bricks(path, 10.)
        rows = renko.levels(found, 10., 120.)
        self.assertEqual([(r['side'], r['price'], r['tops'], r['bottoms']) for r in rows], [('resistance', 150., 3, 0), ('support', 100., 0, 2)])
        self.assertEqual([r['grade'] for r in rows], ['Moderate', 'Weak'])
        lone = renko.levels(renko.bricks([100, 150, 60, 90, 150, 110], 10.), 10., 110.)        # One low only: it is still shown, as weak.
        self.assertEqual([(r['side'], r['touches'], r['grade']) for r in lone], [('resistance', 2, 'Weak'), ('support', 1, 'Weak')])


class AnalyseTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.broker = Broker()
        self.service = InsightsService(self.broker, self.home.name)
        self.service.instruments = self.broker.instruments
        hold = patch.dict('sys.modules', data=SimpleNamespace(_MASTER=MASTER))
        hold.start()
        self.addCleanup(hold.stop)

    def test_crude_future_is_the_one_behind_the_options(self):
        near, far = (analyse_workflow.crude_item(NOW, e) for e in (None, '2027-01-15'))
        self.assertEqual((near['id'], near['expiry'], far['id']), ('501', '2026-12-18', '502'))
        self.assertEqual(analyse_workflow.crude_item(datetime(2026, 12, 17, 10, tzinfo=IST))['id'], '502')      # The December options have expired, so January counts.
        self.assertIsNone(analyse_workflow.crude_item(NOW, master=MASTER[:0]))

    def test_crude_oil_is_listed_with_the_indices(self):
        rows = self.service.analyse_choices(NOW)['indices']
        self.assertEqual([r['symbol'] for r in rows], ['NIFTY', 'CRUDE OIL'])

    def test_crude_is_analysed_in_its_own_hours_with_its_own_future_price(self):
        for name in ('CRUDE OIL', 'crudeoil'):
            r = self.service.analyse(name, NOW)
            self.assertEqual((r['symbol'], r['asset_type'], r['expiry']), ('CRUDE OIL', 'commodity', '2026-12-16'))
            self.assertNotEqual(r['spot'], 55.)
            self.assertAlmostEqual(r['spot'], minutes(NOW).close.iloc[-1], places=6)
            self.assertFalse([b for b in r['smc_model']['blockers'] if 'stale' in b.lower()], r['smc_model']['blockers'])
            self.assertEqual(r['evidence_rows'], [])
            self.assertTrue(all(c['patterns'] == [] for c in r['charts']))
        self.assertTrue(all(x[0] in ('501', 'expiry') for x in self.broker.asked))
        self.service.analyse('CRUDE OIL', NOW, '2027-01-15')
        self.assertEqual({x[0] for x in self.broker.asked if x[0] not in ('expiry', '501')}, {'502'})

    def test_renko_endpoint(self):
        page = create_app(self.service).test_client()
        with patch('insights.api.datetime', wraps=datetime) as clock:
            clock.now.return_value = NOW
            got = page.get('/api/v1/market-insights/analyse/renko?symbol=NIFTY').get_json()
            self.assertEqual(got['symbol'], 'NIFTY')
            self.assertIn(got['usual'], got['choices'])
            self.assertEqual(got['box'], got['usual'])
            self.assertFalse(got['live'])
            self.assertEqual(got['day'], '2026-12-14')
            times = [b['time'] for b in got['bricks']]
            self.assertTrue(all(a < b for a, b in zip(times, times[1:])))
            self.assertTrue(all(abs(abs(b['close']-b['open'])-got['box']) < .011 for b in got['bricks']))
            self.assertEqual([p['name'] for p in got['previous']], ['Previous day high', 'Previous day low'])
            self.assertEqual({v['side'] for v in got['levels']}, {'support', 'resistance'})
            self.assertEqual(got['calls']['version'], 'renko-signals-2')
            self.assertTrue(all(b['today'] in (True, False) for b in got['calls']['rows']))
            with patch('insights.renko_signals.recent', side_effect=KeyError('x')), self.assertLogs('insights.analyse_workflow', 'WARNING'):
                self.assertIsNone(page.get('/api/v1/market-insights/analyse/renko?symbol=NIFTY').get_json()['calls'])      # The chart itself stays.
            finer = page.get(f"/api/v1/market-insights/analyse/renko?symbol=NIFTY&box={got['choices'][0]}").get_json()
            self.assertEqual((finer['box'], finer['usual']), (got['usual']/2, got['usual']))
            self.assertGreater(len(finer['bricks']), len(got['bricks']))
            crude = page.get('/api/v1/market-insights/analyse/renko?symbol=CRUDE%20OIL&expiry=2027-01-15').get_json()
            self.assertEqual((crude['symbol'], crude['contract'], crude['live']), ('CRUDE OIL', '2027-01-19', True))
            for bad in ('symbol=', 'symbol=NOSUCH', 'symbol=NIFTY&box=7.77', 'symbol=NIFTY&box=x'):
                self.assertEqual(page.get('/api/v1/market-insights/analyse/renko?'+bad).status_code, 400, bad)

    def test_todays_moves_do_not_change_todays_box(self):
        quiet, wild = minutes(NOW), minutes(NOW)
        wild.loc[wild.index.date == NOW.date(), ['open', 'high', 'low', 'close']] *= np.linspace(1, 1.4, (wild.index.date == NOW.date()).sum())[:, None]
        sizes = []
        for f in (quiet, wild):
            self.broker.history = lambda *a, f=f, **k: f
            sizes.append(self.service.analyse_renko('NIFTY', NOW)['usual'])
        self.assertEqual(*sizes)


class HoursTests(unittest.TestCase):
    def test_market_hours(self):
        item = dict(kind='commodity')
        at = lambda *t: datetime(*t, tzinfo=IST)
        self.assertTrue(analyse_workflow.market_open(item, at(2026, 12, 14, 21, 0), None))
        self.assertFalse(analyse_workflow.market_open(item, at(2026, 12, 14, 8, 30), None))
        self.assertFalse(analyse_workflow.market_open(item, at(2026, 12, 13, 21, 0), None))
        self.assertEqual(scanner_quality.NSE_CANDLES, ((9, 15), (15, 25)))


class DepthTests(unittest.TestCase):
    def test_the_day_comes_first_in_the_last_trade_time(self):
        """05/12/2026 is the fifth of December. Read the other way round, the depth was never called recent on the first twelve days of a month."""
        now = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        rows = lambda n: [dict(quantity=n)]*5
        broker = DhanReadOnly('client', 'token', allow_renewal=False)
        for last, recent in (('05/12/2026 10:59:30', True), ('2026-12-05 10:59:30', True), ('05/12/2026 10:50:00', False), ('12/05/2026 10:59:30', False), (None, False)):
            answer = {'data': {'IDX_I': {'13': dict(depth=dict(buy=rows(20), sell=rows(10)), last_trade_time=last)}}, 'status': 'success'}
            with patch.object(broker.transport, 'request', return_value=answer), patch.object(broker, '_check', side_effect=lambda v: v):
                got = broker.depth_snapshots([dict(segment='IDX_I', id='13')], now)['13']
            self.assertEqual((got['verified'], got['bid_ask_ratio']), (recent, 2.), last)


if __name__ == '__main__':
    unittest.main()
