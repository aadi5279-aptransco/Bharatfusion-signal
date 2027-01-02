"""The seven checks before an option entry (30 Dec 2026), on made-up readings. No real prices, no Dhan calls."""
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import entry_check as EC
from insights.expiry.engine import ExpiryEngine
from insights.tests.test_expiry import NOW, Broker, service


def row(indicator='MACD', bias=1, kind='Regular bullish divergence'):
    return dict(indicator=indicator, bias=bias, type=kind)


def futures(day, recent=0.):
    return dict(available=True, day=dict(bias=day, label='Long build-up' if day > 0 else 'Short build-up' if day < 0 else 'No clear build-up'),
                recent=dict(bias=recent, label='No clear build-up' if not recent else 'Long build-up' if recent > 0 else 'Short build-up'))


class CheckTests(unittest.TestCase):
    def test_direction_needs_both_timeframes(self):
        r = lambda a, b: {'5m': dict(score=a), '15m': dict(score=b)}
        self.assertEqual([EC.direction(r(*x), 1)['state'] for x in ((60, 40), (60, 0), (60, -40), (-30, 10))], ['YES', 'WAIT', 'NO', 'NO'])
        self.assertEqual(EC.direction(r(-60, -40), -1)['state'], 'YES')
        self.assertEqual(EC.direction({}, 1)['state'], 'NO DATA')

    def test_option_chain_follows_the_buildup_board(self):
        b = lambda side: dict(available=True, side=side, buildup='PUT BUILDUP HEAVY', day=dict(ce_added=1e5, pe_added=9e5), hour=None)
        self.assertEqual([EC.chain(b(s), 1)['state'] for s in ('BULLISH', 'BEARISH', 'MIXED', 'SIDEWAYS')], ['YES', 'NO', 'WAIT', 'WAIT'])
        self.assertEqual(EC.chain(b('BEARISH'), -1)['state'], 'YES')
        self.assertIn('puts +9.0 lakh', EC.chain(b('BULLISH'), 1)['text'])
        self.assertEqual(EC.chain(dict(available=False, reason='No chain'), 1), dict(name='Option chain', state='NO DATA', text='No chain'))

    def test_price_action_needs_a_break_and_a_sweep_or_gap(self):
        ev = lambda kind, d, ago: dict(kind=kind, dir=d, level=100., bars_ago=ago)
        sweep = dict(side='bullish', state='CONFIRMED', level=95.)
        gap = dict(side='bullish', state='Unfilled', bars_ago=5, low=97., high=98.)
        s = lambda **k: dict(dict(events=[], sweeps=[], fvgs=[]), **k)
        self.assertEqual(EC.price_action(s(events=[ev('BOS', 'up', 3)], sweeps=[sweep]), None, 1)['state'], 'YES')
        self.assertEqual(EC.price_action(s(events=[ev('BOS', 'up', 3)], fvgs=[gap]), None, 1)['state'], 'YES')
        self.assertEqual(EC.price_action(s(events=[ev('BOS', 'up', 3)]), None, 1)['state'], 'WAIT')
        self.assertEqual(EC.price_action(s(sweeps=[sweep], fvgs=[gap]), None, 1)['state'], 'WAIT')
        self.assertEqual(EC.price_action(s(events=[ev('CHoCH', 'down', 2), ev('BOS', 'up', 5)], sweeps=[sweep]), None, 1)['state'], 'NO')
        self.assertEqual(EC.price_action(s(), s(events=[ev('BOS', 'down', 2)]), 1)['state'], 'NO')
        self.assertEqual(EC.price_action(s(fvgs=[dict(gap, state='Filled')], events=[ev('BOS', 'up', 3)]), None, 1)['state'], 'WAIT')
        self.assertEqual(EC.price_action(None, None, 1)['state'], 'NO DATA')

    def test_volume_reads_the_futures_and_divergence(self):
        self.assertEqual(EC.volume(futures(1., 1.), [], 1)['state'], 'YES')
        self.assertEqual(EC.volume(futures(-1., -1.), [], 1)['state'], 'NO')
        self.assertEqual(EC.volume(futures(1., 1.), [row(bias=-1, kind='Regular bearish divergence')], 1)['state'], 'WAIT')
        self.assertEqual(EC.volume(futures(0.), [], 1)['state'], 'WAIT')
        self.assertEqual(EC.volume(dict(available=False), [], 1)['state'], 'NO DATA')

    def test_volatility_is_about_the_price_of_the_option(self):
        leg = dict(mid=100., theta=-10., delta=.5, iv=12.)
        calm = dict(value=12., change=1., percentile=30)
        ask = lambda v=calm, l=leg: EC.volatility(v, None, l, 5, 1)['state']
        self.assertEqual(ask(), 'YES')
        self.assertEqual(ask(dict(calm, percentile=95)), 'NO')
        self.assertEqual(ask(l=dict(leg, theta=-40.)), 'NO')                 # decay eats 40% of the premium a day
        self.assertEqual((ask(dict(calm, percentile=80)), ask(l=dict(leg, theta=-25.)), ask(l=dict(leg, delta=.2)), ask(dict(calm, change=-6.))), ('WAIT',)*4)
        self.assertEqual(EC.volatility(None, None, {}, 5, 1)['state'], 'NO DATA')
        self.assertEqual(EC.volatility(None, dict(percentile=95.), leg, 5, 1)['state'], 'NO')

    def test_the_risk_plan(self):
        lv = dict(strike=25500., option='CE', entry=100., stop=80., targets=[120., 150., 180.], rr_net=[.9, 2.3, 3.], underlying_entry=25500., underlying_stop=25450., wide=False)
        self.assertEqual(EC.risk(lv, ('FVG retest',), None)['state'], 'YES')
        self.assertEqual(EC.risk(lv, None, None)['state'], 'WAIT')
        self.assertEqual(EC.risk(dict(lv, rr_net=[.5, 1.2]), ('x',), None)['state'], 'NO')
        far = EC.risk(dict(lv, wide=True, underlying_stop=25200.), ('x',), None)
        self.assertEqual(far['state'], 'WAIT')
        self.assertIn('300 index points', far['text'])
        self.assertEqual(EC.risk(None, None, 'no price'), dict(name='Risk plan', state='NO DATA', text='no price'))

    def test_one_check_against_stops_the_entry_and_missing_data_never_counts_as_yes(self):
        r = lambda *s: [dict(name=str(i), state=x) for i, x in enumerate(s)]
        y, n, w, z = 'YES', 'NO', 'WAIT', 'NO DATA'
        self.assertEqual(EC.verdict(r(y, y, y, y, y, y, w))['word'], 'CHECKS MET')
        self.assertEqual(EC.verdict(r(y, y, y, y, y, y, n))['word'], 'NO ENTRY')
        self.assertEqual(EC.verdict(r(y, y, y, y, y, w, z))['word'], 'ALMOST')
        self.assertEqual(EC.verdict(r(y, y, y, z, z, z, z))['word'], 'WAIT')
        self.assertEqual(EC.verdict(r(*[y]*7), expiry_day=True)['word'], 'NO ENTRY: EXPIRY DAY')
        self.assertEqual(EC.verdict(r(*[y]*7), live=False)['word'], 'MARKET CLOSED')


class InputTests(unittest.TestCase):
    ROWS = [dict(code=c, cells=[dict(instrument='Future', change=f), dict(instrument='CE', change=1000), dict(instrument='PE', change=-1000)])
            for c, f in (('FII', 5000), ('DII', 0), ('PRO', -4000))]

    def test_fii_and_pro_since_the_last_expiry(self):
        t = lambda code, f, c, p: dict(code=code, future=f, call=c, put=p)
        data = dict(date='2026-12-17', rows=self.ROWS, expiries=[dict(after='2026-12-15', last='2026-12-17', complete=False, changes=[t('FII', 9000, 100, -100), t('PRO', 5000, 200, 300)]),
                                                                 dict(after='2026-12-08', last='2026-12-15', complete=True, changes=[t('FII', -1, -1, 1), t('PRO', -1, -1, 1)])])
        f = EC.participant_flow(data)
        self.assertEqual((f['score'], f['date']), (4, '2026-12-17'))
        self.assertIn('bought 9k futures', f['fii'])
        self.assertEqual((EC.participants(f, 1)['state'], EC.participants(f, -1)['state']), ('YES', 'NO'))

    def test_right_after_an_expiry_only_the_futures_count(self):
        f = EC.participant_flow(dict(date='2026-12-15', rows=self.ROWS, expiries=[dict(complete=True, changes=[])]))
        self.assertEqual(f['score'], 0)
        self.assertNotIn('calls', f['fii'])
        self.assertEqual(EC.participants(f, 1)['state'], 'WAIT')

    def test_a_missing_report_is_said(self):
        self.assertEqual(EC.participants(EC.participant_flow(dict(status='WAITING FOR TWO NSE REPORTS', rows=[])), 1)['text'], 'WAITING FOR TWO NSE REPORTS')
        self.assertEqual(EC.participants(None, 1)['state'], 'NO DATA')

    def test_india_vix_against_its_past_year(self):
        v = EC.vix_view([float(x) for x in range(10, 110)], 60.)
        self.assertEqual((v['value'], v['percentile']), (60., 50))
        self.assertLess(v['change'], 0)
        self.assertAlmostEqual(EC.vix_view([10.]*99+[11.])['change'], 10.)
        self.assertIsNone(EC.vix_view([10.]*20))


class VixBroker(Broker):
    def daily(self, item, now, days, oi=False):
        if item.get('kind') != 'volatility':
            return super().daily(item, now, days, oi)
        idx = pd.DatetimeIndex([now-timedelta(days=120-i) for i in range(120)])
        return pd.DataFrame(dict(close=np.linspace(10., 20., 120)), index=idx)

    def history(self, item, now, minutes, lookback_days, oi=False):
        if item.get('kind') != 'volatility':
            return super().history(item, now, minutes, lookback_days, oi)
        self.reads.append('vix')
        return pd.DataFrame(dict(close=[12.]), index=pd.DatetimeIndex([now]))


class EngineTests(unittest.TestCase):
    def test_nifty_has_both_sides_with_premium_levels(self):
        with tempfile.TemporaryDirectory() as root:
            svc = service(root, VixBroker())
            svc.participant_trend = lambda now: dict(date='2026-12-16', rows=InputTests.ROWS, expiries=[])
            e = ExpiryEngine(svc, clock=lambda: NOW)
            r = e.analyse('NIFTY', now=NOW)
            got = r['entry_check']
            self.assertTrue(got['available'])
            for opt, x in got['sides'].items():
                self.assertEqual([c['name'] for c in x['checks']], list(EC.NAMES))
                lv = x['levels']
                self.assertEqual(lv['option'], opt)
                self.assertTrue(lv['stop'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
                self.assertEqual(len(lv['reward_per_lot']), 3)
            ce = {c['name']: c for c in got['sides']['CE']['checks']}
            self.assertEqual((ce['Market direction']['state'], ce['Option chain']['state']), ('YES', 'YES'))
            self.assertIn('India VIX 12.0', ce['Volatility']['text'])
            self.assertEqual(got['better'], 'CE')
            e.analyse('NIFTY', now=NOW, refresh=True)
            self.assertEqual(svc.broker.reads.count('vix'), 1)               # one VIX read serves every index for four minutes
            board = e.entry_board()                                          # the others are asked for in the background
            for t in threading.enumerate():
                if t.name == 'ExpiryAsk':
                    t.join(30)
            self.assertTrue(next(x for x in board['rows'] if x['name'] == 'NIFTY')['available'])

    def test_in_the_evening_crude_is_read_first_and_an_old_index_read_is_not_a_signal(self):
        with tempfile.TemporaryDirectory() as root:
            evening = NOW.replace(hour=21, minute=20)
            e = ExpiryEngine(service(root, VixBroker()), clock=lambda: evening)
            asked = []
            e._read_missing = asked.extend
            side = dict(word='CHECKS MET', yes=6)
            e.nearest['NIFTY'] = dict(entry_check=dict(available=True, sides=dict(CE=side, PE=dict(word='NO ENTRY', yes=1))), expiry='2026-12-22', built='x', market='LIVE')
            rows = {r['name']: r for r in e.entry_board()['rows']}
            self.assertEqual((asked[0], len(asked)), ('CRUDEOIL', 5))
            self.assertEqual((rows['CRUDEOIL']['market'], rows['NIFTY']['market']), ('LIVE', 'CLOSED'))
            self.assertEqual([x['word'] for x in rows['NIFTY']['sides'].values()], ['MARKET CLOSED', 'NO ENTRY'])
            self.assertEqual(side['word'], 'CHECKS MET')                       # the saved read itself is not changed

    def test_missing_inputs_are_no_data_not_a_failure(self):
        with tempfile.TemporaryDirectory() as root:
            svc = service(root, Broker())                                    # no participant report, no VIX
            r = ExpiryEngine(svc, clock=lambda: NOW).analyse('NIFTY', now=NOW)
            states = {c['name']: c['state'] for c in r['entry_check']['sides']['CE']['checks']}
            self.assertEqual(states['FII and PRO'], 'NO DATA')


if __name__ == '__main__':
    unittest.main()
