"""The expiry tool (insights/expiry) on made-up candles and option chains. No real prices, no Dhan calls."""
import math
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import chain as CH, futures as FU, greeks as GK, radar as RD, setup as SU
from insights.expiry.engine import ExpiryEngine, mcx_item, years_left
from insights.expiry.store import Store

NOW = datetime(2026, 12, 17, 11, 2, tzinfo=IST)         # A Thursday, market open.
SPOT = 25500.


def leg(last, prev, oi, poi, iv=12., sid='1'):
    return dict(security_id=sid, last_price=last, previous_close_price=prev, oi=oi, previous_oi=poi, volume=4e5, previous_volume=2e5,
                top_bid_price=round(last-.5, 2), top_ask_price=round(last+.5, 2), top_bid_quantity=750, top_ask_quantity=900,
                implied_volatility=iv)


def make_chain(spot=SPOT, years=5/365, sigma=.12, step=50., width=20):
    """Black prices at `sigma`; put writers add OI below the price and call writers cut it above: a bullish chain."""
    oc = {}
    for k in range(-width, width+1):
        s = round(spot/step)*step+k*step
        ce, pe = GK.price(spot, s, years, sigma, 'CE'), GK.price(spot, s, years, sigma, 'PE')
        ce_oi = 4e6+(8e6 if s == 26000 else 0)
        pe_oi = 4e6+(9e6 if s == 25000 else 0)
        oc[f'{s:.6f}'] = dict(ce=leg(max(.05, round(ce, 2)), max(.05, round(ce*.85, 2)), ce_oi*.9, ce_oi, sid=f'C{int(s)}'),
                              pe=leg(max(.05, round(pe, 2)), max(.05, round(pe*1.15, 2)), pe_oi*1.3, pe_oi, sid=f'P{int(s)}'))
    return dict(last_price=spot, oc=oc)


def session_times(now, days, minutes):
    out, d = [], now.date()
    while len({t.date() for t in out}) < days:
        if d.weekday() < 5:
            start = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
            ts = [start+timedelta(minutes=minutes*i) for i in range(int(375/minutes))]
            out = [t for t in ts if t+timedelta(minutes=minutes) <= now]+out
        d -= timedelta(days=1)
    return pd.DatetimeIndex(out)


def frame(idx, base, drift, oi0=None, oi_step=0.):
    i = np.arange(len(idx), dtype=float)
    close = base+drift*i+6*np.sin(i/5.)
    f = pd.DataFrame(dict(open=close-drift/2, high=close+abs(drift)+4, low=close-abs(drift)-4, close=close,
                          volume=1e5+3e4*(1+np.sin(i/7.))), index=idx)
    if oi0 is not None:
        f['oi'] = oi0+oi_step*i
    return f


class Broker:
    """Made-up NIFTY in a steady rise with a long build-up in its future."""
    def __init__(self, chain=None):
        self.chain = chain or make_chain()
        self.reads = []

    def configured(self):
        return True

    def history(self, item, now, minutes, lookback_days, oi=False):
        self.reads.append(('history', item['id'], minutes))
        idx = session_times(now, min(lookback_days, 6), minutes)
        drift = SPOT*.0006*minutes/5
        f = frame(idx, SPOT-drift*len(idx), drift, 1.2e7 if oi else None, 2e3*minutes if oi else 0.)
        if item['id'] == 'FUT':
            f[['open', 'high', 'low', 'close']] += 60
        return f

    def daily(self, item, now, days, oi=False):
        idx = pd.bdate_range(end=(now-timedelta(days=1)).date(), periods=300, tz=IST)
        return frame(idx, SPOT*.8, SPOT*.2/300, 1e7 if oi else None, 1e4 if oi else 0.)

    def expiry_list(self, item):
        return ['2026-12-15', '2026-12-22', '2026-12-29']

    def option_chain(self, item, expiry):
        self.reads.append(('chain', expiry))
        return self.chain

    def index_future(self, item, now):
        return dict(id='FUT', segment='NSE_FNO', instrument='FUTIDX', expiry='2026-12-29', symbol='NIFTY-Dec2026-FUT')

    def market_quotes(self, items, now):
        return {str(x['id']): dict(last_price=110. if x['id'] == 'S1' else 95., oi=1.2e6 if x['id'] == 'S1' else 1.15e6, volume=1e5)
                for x in items}


class Events:
    def __init__(self):
        self.sent = []

    def publish(self, uid, title, body, tab, *a, **k):
        self.sent.append((uid, title, tab))


def service(root, broker=None):
    nifty = dict(segment='IDX_I', id='13', instrument='INDEX', kind='index', symbol='NIFTY 50')
    stocks = [dict(segment='NSE_EQ', id=f'E{i}', kind='stock', symbol=f'STOCK{i}', ticker=f'STOCK{i}',
                   future=dict(id=f'S{i}', segment='NSE_FNO', instrument='FUTSTK', symbol=f'STOCK{i}-Dec2026-FUT'),
                   options=[dict(id='x', expiry='2026-12-29', strike=100., side='CE', lot=500)]) for i in (1, 2)]
    look = {'NIFTY 50': nifty, 'NIFTY': nifty, **{s['symbol']: s for s in stocks}}
    return SimpleNamespace(broker=broker or Broker(), root=root, instruments=lambda: stocks, _lookup=lambda n: look.get(n.strip().upper()),
                           event_center=Events(), nifty500=None)


class ChainTests(unittest.TestCase):
    def test_positioning_labels(self):
        self.assertEqual(CH.position('CE', 5., 1e5, 1e6)[0], 'Long calls (call buying)')
        self.assertEqual(CH.position('CE', -5., 1e5, 1e6)[0], 'Call writing (short calls)')
        self.assertEqual(CH.position('CE', 5., -1e5, 1e6)[0], 'Call short covering')
        self.assertEqual(CH.position('PE', -5., 1e5, 1e6)[0], 'Put writing (short puts)')
        self.assertEqual(CH.position('PE', 5., -1e5, 1e6)[0], 'Put short covering')
        self.assertEqual(CH.position('PE', .5, 1e5, 1e6)[0], 'No clear change')      # The premium hardly moved.
        self.assertEqual(CH.position('CE', 5., 1e3, 1e6)[0], 'No clear change')      # Nor did OI.

    def test_table_forward_greeks_and_walls(self):
        years = 5/365
        tab = CH.table(OPT_ROWS(), SPOT, years)
        self.assertEqual(tab['atm'], 25500.)
        self.assertEqual(tab['step'], 50.)
        self.assertAlmostEqual(tab['forward'], SPOT, delta=SPOT*.002)           # Put-call parity on made-up Black prices.
        atm = next(r for r in tab['rows'] if r['strike'] == 25500.)
        self.assertAlmostEqual(atm['ce']['delta'], .5, delta=.05)
        self.assertLess(atm['pe']['delta'], 0)
        self.assertEqual(atm['ce']['greeks'], 'computed (Black)')               # Dhan sent IV but no greeks.
        untrusted = CH.table(OPT_ROWS(iv=55.), SPOT, years, trust=False)
        row = next(r for r in untrusted['rows'] if r['strike'] == 25500.)
        self.assertAlmostEqual(row['ce']['iv'], 12., delta=.6)                  # Worked out from premiums, not the 55% sent.
        w = CH.walls(tab['rows'], SPOT, tab['step'])
        self.assertEqual(w['resistance']['strike'], 26000.)
        self.assertEqual(w['support']['strike'], 25000.)
        self.assertEqual(w['max_put_add'][0]['strike'], 25000.)
        b = CH.bias(tab['rows'], tab['atm'], tab['step'])
        self.assertGreater(b['score'], .3)                                        # Put writing and call unwinding: bullish.
        p = CH.pcr(tab['rows'], tab['atm'], tab['step'])
        self.assertGreater(p['oi'], p['previous'])
        view = CH.atm_view(tab, SPOT, years)
        self.assertLess(view['range_straddle'][0], SPOT)
        self.assertGreater(view['range_straddle'][1], SPOT)
        g = CH.gamma(tab, SPOT, years)
        self.assertIn('Theoretical', g['note'])                                   # Never called dealer positioning.

    def test_max_pain_and_pinning(self):
        rows = [dict(strike=s, ce=dict(oi=1e6 if s == 100 else 1e5), pe=dict(oi=1e6 if s == 100 else 1e5)) for s in (90, 95, 100, 105, 110)]
        self.assertEqual(CH.max_pain(rows), 100)
        tab = dict(rows=rows)
        self.assertIsNotNone(CH.pinning(tab, 100.2, .5))
        self.assertIsNone(CH.pinning(tab, 100.2, 3.))                             # Not on expiry day.
        self.assertIsNone(CH.pinning(tab, 102., .5))                              # Not close to the strike.


def OPT_ROWS(iv=12.):
    from insights.technical.options import chain_rows
    ch = make_chain()
    for v in ch['oc'].values():
        v['ce']['implied_volatility'] = v['pe']['implied_volatility'] = iv
    return chain_rows(ch)


class PartsTests(unittest.TestCase):
    def test_futures_buildup(self):
        f = FU.FLAT['index']
        self.assertEqual(FU.classify(.4, 2., f[0], f[1])['label'], 'Long build-up')
        self.assertEqual(FU.classify(-.4, 2., f[0], f[1])['label'], 'Short build-up')
        self.assertEqual(FU.classify(.4, -2., f[0], f[1])['label'], 'Short covering')
        self.assertEqual(FU.classify(-.4, -2., f[0], f[1])['label'], 'Long unwinding')
        self.assertEqual(FU.classify(.05, 2., f[0], f[1])['label'], 'No clear build-up')
        self.assertEqual(FU.classify(None, 2., f[0], f[1])['label'], 'Data unavailable')

    def test_greeks(self):
        c = GK.greeks(25500., 25500., 7/365, .13, 'CE')
        p = GK.greeks(25500., 25500., 7/365, .13, 'PE')
        self.assertAlmostEqual(c['delta']-p['delta'], math.exp(-.065*7/365), places=2)
        self.assertAlmostEqual(c['gamma'], p['gamma'], places=8)
        self.assertLess(c['theta'], 0)

    def test_grades_and_targets_in_order(self):
        self.assertTrue(SU.grade(86).startswith('Strong'))
        self.assertEqual(SU.grade(75), 'High-quality setup')
        self.assertTrue(SU.grade(70).startswith('Developing'))
        self.assertEqual(SU.grade(64), 'No trade')
        P = dict(liquidity=[dict(level=1273.5)])
        for side, entry, stop in ((1, 1242.5, 1233.2), (-1, 1242.5, 1251.8)):
            t = [x['price'] for x in SU.targets(P, {}, side, entry, stop)]
            self.assertEqual(t, sorted(t, reverse=side < 0))                       # T1, T2, T3 never out of order.
            self.assertEqual(len(set(t)), 3)

    def test_premium_levels_include_costs(self):
        leg_ = dict(mid=120., sigma=.12, spread=1.)
        lv = SU.premium_levels(leg_, 25500., 'CE', SPOT, SPOT, 5/365, SPOT, SPOT-60, [dict(price=SPOT+60*k) for k in (1, 2, 3)], 75, 'NSE')
        self.assertLess(lv['stop'], lv['entry'])
        self.assertTrue(lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
        self.assertTrue(all(a < b for a, b in zip(lv['rr_net'], lv['rr'])))       # After costs is always below before.
        self.assertGreater(lv['cost_per_lot'], 0)

    def test_store(self):
        with tempfile.TemporaryDirectory() as root:
            st = Store(root)
            t = NOW.timestamp()
            self.assertTrue(st.save('NIFTY', '2026-12-22', t, '2026-12-17', SPOT, 25500., 200., 12., .9, 25000., 26000., [[25500., 1, 2, 3, 4]]))
            self.assertFalse(st.save('NIFTY', '2026-12-22', t+60, '2026-12-17', SPOT, 25500., 200., 12., .9, 25000., 26000., []))   # Too soon.
            st.save('NIFTY', '2026-12-22', t+300, '2026-12-17', SPOT, 25500., 190., 12., .9, 25000., 26000., [[25500., 1, 2, 3, 4]])
            self.assertEqual(st.first('NIFTY', '2026-12-22', '2026-12-17')['straddle'], 200.)
            self.assertEqual(st.previous('NIFTY', '2026-12-22', t+600)['ts'], t+300)
            self.assertIsNone(st.iv_rank('NIFTY', 12., '2026-12-17')['percentile'])     # Under 20 days of history.
            st.seed_iv('NIFTY', [(f'2026-11-{d:02d}', 8.+d/3) for d in range(1, 29)])
            r = st.iv_rank('NIFTY', 12., '2026-12-17')
            self.assertTrue(0 < r['percentile'] < 100)
            self.assertTrue(st.once('k', t))
            self.assertFalse(st.once('k', t+1))
            st.save_baseline('2026-12-16', [('S1', 100., 1e6)])
            self.assertEqual(st.baseline('2026-12-16')['S1'], (100., 1e6))

    def test_mcx_future_follows_the_options(self):
        master = pd.DataFrame(dict(UNDERLYING_SYMBOL=['CRUDEOIL']*4, EXCH_ID=['MCX']*4, INSTRUMENT=['OPTFUT', 'OPTFUT', 'FUTCOM', 'FUTCOM'],
                                   SM_EXPIRY_DATE=['2027-01-15', '2027-02-16', '2027-01-19', '2027-02-18'], SECURITY_ID=[1., 2., 3., 4.]))
        item, why = mcx_item(NOW, 'CRUDEOIL', None, master)
        self.assertEqual((item['id'], item['expiry']), ('3', '2027-01-19'))
        item, _ = mcx_item(NOW, 'CRUDEOIL', '2027-02-16', master)
        self.assertEqual(item['id'], '4')
        self.assertIsNone(mcx_item(NOW, 'CRUDEOILM', None, master)[0])
        self.assertGreater(years_left('2026-12-17', 15*60+30, NOW.replace(hour=15, minute=29)), 0)


class SessionLevelTests(unittest.TestCase):
    def test_previous_week_is_the_last_complete_week(self):
        # Wednesday 16 Dec 2026: last week is 7-11 Dec. The tool once took the week before it (30 Nov - 4 Dec).
        from insights.expiry import price as PR
        from insights.technical import data as DA
        days = pd.bdate_range('2026-11-23', '2026-12-15', tz=IST)
        daily = pd.DataFrame({'open': 100.0, 'high': [100.0+i for i in range(len(days))],
                              'low': [90.0-i for i in range(len(days))], 'close': 100.0, 'volume': 1.0}, index=days)
        now = pd.Timestamp('2026-12-16 11:00', tz=IST)
        weekly, _ = DA.periods(daily, 'W', now)
        five = pd.DataFrame({'open': 1.0, 'high': 1.0, 'low': 1.0, 'close': 1.0, 'volume': 1.0},
                            index=pd.date_range('2026-12-15 09:15', periods=10, freq='5min', tz=IST).append(
                                pd.date_range('2026-12-16 09:15', periods=10, freq='5min', tz=IST)))
        lv = PR.session_levels({'daily': daily, 'weekly': weekly, '5m': five}, now, 555)
        week = daily[(daily.index >= '2026-12-07') & (daily.index < '2026-12-12')]
        self.assertEqual((lv['PWH'], lv['PWL']), (float(week.high.max()), float(week.low.min())))


class RadarTests(unittest.TestCase):
    def test_one_oi_change_never_confirms(self):
        from insights.expiry.price import analysed
        A = analysed({'5m': frame(session_times(NOW, 3, 5), SPOT, 0.)})            # Flat price.
        P = dict(available=True, price=SPOT, frames=dict(A=A), smc5=dict(sweeps=[], fvgs=[], blocks=[], events=[], trend=0, internal=0), breakouts=[],
                 vwap=None, levels={}, liquidity=[], regimes={})
        fut = dict(available=True, day=dict(label='Short covering', bias=.7, price_pct=.3, oi_pct=-3.),
                   recent=dict(label='Short covering', bias=.7, price_pct=.1, oi_pct=-1.))
        rows = RD.scan(P, fut, dict(table=dict(rows=[]), walls={}, atm={}, gamma={}), None)
        self.assertFalse([r for r in rows if r['state'] == 'CONFIRMED'])


class EngineTests(unittest.TestCase):
    def test_nifty_end_to_end(self):
        with tempfile.TemporaryDirectory() as root:
            svc = service(root)
            eng = ExpiryEngine(svc, clock=lambda: NOW)
            r = eng.analyse('nifty', now=NOW)
            self.assertTrue(r['ok'])
            self.assertEqual((r['name'], r['kind'], r['exchange'], r['expiry']), ('NIFTY', 'index', 'NSE', '2026-12-22'))
            self.assertEqual(r['market'], 'LIVE')
            c = r['card']
            self.assertIn(c['signal'], ('BUY CE', 'BUY PE', 'NO TRADE'))
            self.assertEqual(sum(x['max'] for x in c['components']), 100)
            self.assertTrue(0 <= c['score'] <= 100)
            self.assertEqual(r['chain']['walls']['resistance']['strike'], 26000.)
            self.assertTrue(r['futures']['available'])
            self.assertEqual(r['futures']['day']['label'], 'Long build-up')
            self.assertNotIn('frames', r['price'])                              # No DataFrames reach the browser.
            if c['signal'] != 'NO TRADE':
                self.assertGreaterEqual(c['score'], 75)
                self.assertFalse(c['gates'])
            # The second read inside 45 seconds is the saved one: no new Dhan reads.
            n = len(svc.broker.reads)
            self.assertIs(eng.analyse('NIFTY', now=NOW), r)
            self.assertEqual(len(svc.broker.reads), n)
            s = eng.summary()
            self.assertTrue(next(t for t in s['tiles'] if t['name'] == 'NIFTY')['available'])

    def test_expiry_day_trap_blocks_the_trade(self):
        from unittest import mock
        trap = [dict(rule='Premium collapse', side=0, text='The ATM straddle has lost 30% since 09:45', at='11:00')]

        class ExpiryToday(Broker):
            def expiry_list(self, item):
                return ['2026-12-17', '2026-12-22', '2026-12-29']
        with tempfile.TemporaryDirectory() as root, mock.patch('insights.expiry.engine.TR.find', return_value=trap):
            r = ExpiryEngine(service(root, ExpiryToday()), clock=lambda: NOW).analyse('NIFTY', now=NOW)
            c = r['card']
            self.assertEqual(r['expiry'], '2026-12-17')
            self.assertTrue(c['expiry_traps']['enforced'])
            self.assertEqual(c['signal'], 'NO TRADE')
            self.assertIn('Expiry-day trap: The ATM straddle has lost 30% since 09:45', c['gates'])
        with tempfile.TemporaryDirectory() as root, mock.patch('insights.expiry.engine.TR.find', return_value=trap):
            c = ExpiryEngine(service(root), clock=lambda: NOW).analyse('NIFTY', now=NOW)['card']
            self.assertFalse(c['expiry_traps']['enforced'])                     # 22 Dec expiry: shown, not enforced
            self.assertEqual(c['expiry_traps']['items'], trap)
            self.assertFalse([g for g in c['gates'] if g.startswith('Expiry-day trap')])

    def test_a_failing_trap_check_is_shown_and_blocks_on_expiry_day(self):
        from unittest import mock

        class ExpiryToday(Broker):
            def expiry_list(self, item):
                return ['2026-12-17', '2026-12-22']
        with tempfile.TemporaryDirectory() as root, mock.patch('insights.expiry.engine.TR.find', side_effect=KeyError('close')), \
                self.assertLogs('insights.expiry.engine', 'ERROR'):
            c = ExpiryEngine(service(root, ExpiryToday()), clock=lambda: NOW).analyse('NIFTY', now=NOW)['card']
            self.assertEqual([t['rule'] for t in c['expiry_traps']['items']], ['Trap check unavailable'])
            self.assertEqual(c['signal'], 'NO TRADE')
            self.assertTrue(any('trap check could not run' in g for g in c['gates']))

    def test_no_option_buy_on_expiry_day_on_any_expiry(self):
        from unittest import mock
        from insights.expiry import setup as SU

        class ExpiryToday(Broker):
            def expiry_list(self, item):
                return ['2026-12-17', '2026-12-22', '2026-12-29']
        with tempfile.TemporaryDirectory() as root, mock.patch('insights.expiry.engine.TR.find', return_value=[]):
            eng = ExpiryEngine(service(root, ExpiryToday()), clock=lambda: NOW)
            for pick in (None, '2026-12-22'):                                  # today's expiry, and next week's
                r = eng.analyse('NIFTY', expiry=pick, now=NOW, refresh=True)
                c = r['card']
                self.assertEqual(r['expiry'], pick or '2026-12-17')
                self.assertEqual(c['signal'], 'NO TRADE')
                self.assertEqual(c['gates'][0], SU.EXPIRY_DAY_GATE)
                self.assertFalse(c['actionable'])
                self.assertTrue(c['expiry_traps']['enforced'])
                self.assertIn(SU.EXPIRY_DAY_NOTE, r['notes'])
        with tempfile.TemporaryDirectory() as root, mock.patch('insights.expiry.engine.TR.find', return_value=[]):
            r = ExpiryEngine(service(root), clock=lambda: NOW).analyse('NIFTY', now=NOW)      # next expiry 22 Dec
            self.assertNotIn(SU.EXPIRY_DAY_GATE, r['card']['gates'])
            self.assertNotIn(SU.EXPIRY_DAY_NOTE, r['notes'])

    def test_closed_market_is_never_a_buy(self):
        with tempfile.TemporaryDirectory() as root:
            later = NOW.replace(hour=19)
            eng = ExpiryEngine(service(root), clock=lambda: later)
            r = eng.analyse('NIFTY', now=later)
            self.assertEqual(r['card']['signal'], 'NO TRADE')
            self.assertTrue(any('closed' in g for g in r['card']['gates']))
            self.assertEqual(r['market'], 'CLOSED')

    def test_missing_chain_is_unavailable_not_invented(self):
        class NoChain(Broker):
            def option_chain(self, item, expiry):
                raise RuntimeError('down')
        with tempfile.TemporaryDirectory() as root:
            r = ExpiryEngine(service(root, NoChain()), clock=lambda: NOW).analyse('NIFTY', now=NOW)
            self.assertEqual(r['card']['signal'], 'NO TRADE')
            self.assertEqual(r['card']['classification'], 'DATA UNAVAILABLE')
            self.assertFalse(r['chain']['available'])
            self.assertIn('DATA UNAVAILABLE', ' '.join(r['notes']))

    def test_bad_names_and_expiries(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            with self.assertRaises(ValueError):
                eng.analyse('NIFTY', expiry='2026-12-24', now=NOW)                # Not listed.
            with self.assertRaises(ValueError):
                eng.analyse('', now=NOW)

    def test_stock_radar_ranks_buildups(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            eng.store.save_baseline('2026-12-16', [('S1', 100., 1e6), ('S2', 100., 1e6)])
            out = eng.stock_radar(NOW)
            self.assertEqual([r['symbol'] for r in out['bullish']], ['STOCK1'])       # +10% price, +20% OI.
            self.assertEqual(out['bullish'][0]['label'], 'Long build-up')
            self.assertEqual([r['symbol'] for r in out['bearish']], ['STOCK2'])       # −5% price, +15% OI.
            self.assertEqual(out['bearish'][0]['label'], 'Short build-up')

    def test_the_base_comes_from_five_minute_candles_and_an_impossible_one_is_read_again(self):
        # 30 Dec 2026: Dhan's daily candles gave the January contracts December's last open interest after the monthly expiry.
        class Expired(Broker):
            def history(self, item, now, minutes, lookback_days, oi=False):
                idx = session_times(now, 6, minutes)
                return pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=1e4, oi=1e6), index=idx)

            def daily(self, item, now, days, oi=False):
                raise AssertionError('the daily candles must not be used for the base')
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root, Expired()), clock=lambda: NOW)
            eng.store.save_baseline('2026-12-16', [('S1', 90., 1e5)])                 # a wrong base: OI "up 1,100%"
            out = eng.stock_radar(NOW)
            self.assertEqual([r['symbol'] for r in out['bullish']], [])
            self.assertIn('still without', out['status'])
            out = eng.stock_radar(NOW)
            self.assertEqual([(r['symbol'], r['oi_pct']) for r in out['bullish']], [('STOCK1', 20.)])
            self.assertEqual(eng.futures_rows['STOCK2']['label'], 'Short build-up')

    def test_signals_are_reconciled_from_snapshots(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            t = NOW.timestamp()
            eng.store.add_signal('a', 'NIFTY', '2026-12-17', t, dict(name='NIFTY', expiry='2026-12-22', side='CE', strike=25500., score=80,
                                                                     entry=100., stop=80., targets=[120., 140., 160.], kind='index'))
            for k, p in ((1, 110.), (2, 145.)):
                eng.store.save('NIFTY', '2026-12-22', t+300*k, '2026-12-17', SPOT, 25500., 0, 12., 1., 0, 0, [[25500., 1, 1, p, 50.]])
            eng.reconcile(NOW+timedelta(minutes=15))
            perf = eng.performance()
            self.assertEqual((perf['issued'], perf['closed']), (1, 1))
            self.assertEqual(perf['rows'][0]['outcome']['why'], 'target 2')
            self.assertAlmostEqual(perf['rows'][0]['outcome']['pct'], 45.)



class BuildupEngineTests(unittest.TestCase):
    """The call/put buildup of the last read, for the Index Options board and the AI Chart Reader."""
    def test_board_and_chart_reader_answers(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            before = {r['name']: r for r in eng.buildup()['rows']}
            self.assertEqual(list(before), ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'CRUDEOIL'])
            self.assertFalse(before['NIFTY']['available'])
            eng.analyse('NIFTY', now=NOW)
            r = next(r for r in eng.buildup()['rows'] if r['name'] == 'NIFTY')
            self.assertEqual((r['available'], r['side'], r['support']['strike'], r['resistance']['strike']), (True, 'BULLISH', 25000., 26000.))
            self.assertEqual(r['action'], 'LOOK FOR CE ONLY')
            self.assertTrue(r['tested']['watch_only'])
            got = eng.recent('NIFTY')
            self.assertEqual((got['available'], got['stale'], got['name']), (True, False, 'NIFTY'))
            self.assertEqual(eng._asked, {})                         # fresh: no second read of the chain

    def test_an_expiry_picked_by_hand_does_not_replace_the_nearest_on_the_board(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            near = eng.analyse('NIFTY', now=NOW)['expiry']
            later = [e for e in eng.expiries(*eng.resolve('NIFTY', NOW, None)[:2], NOW) if e != near][0]
            self.assertEqual(eng.analyse('NIFTY', expiry=later, now=NOW)['expiry'], later)
            self.assertEqual(eng.recent('NIFTY')['expiry'], near)

    def test_the_first_question_starts_a_read_and_says_so(self):
        with tempfile.TemporaryDirectory() as root:
            eng = ExpiryEngine(service(root), clock=lambda: NOW)
            got = eng.recent('NIFTY')
            self.assertEqual((got['available'], got['preparing']), (False, True))
            for t in threading.enumerate():
                if t.name == 'ExpiryAsk':
                    t.join(30)
            self.assertTrue(eng.recent('NIFTY')['available'])

    def test_crude_is_read_before_the_long_stock_scan(self):
        with tempfile.TemporaryDirectory() as root:
            eng, order = ExpiryEngine(service(root), clock=lambda: NOW), []
            eng.analyse = lambda name, **k: order.append(name)
            eng.stock_radar = lambda now: order.append('stocks')
            eng.stock_deep = lambda now: order.append('deep')
            eng.tick(NOW)
            self.assertEqual(order[:7], ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'CRUDEOIL', 'stocks'])

    def test_expiry_day_says_no_trade(self):
        class ExpiryToday(Broker):
            def expiry_list(self, item):
                return ['2026-12-17', '2026-12-22', '2026-12-29']

        with tempfile.TemporaryDirectory() as root:
            r = ExpiryEngine(service(root, ExpiryToday()), clock=lambda: NOW).analyse('NIFTY', now=NOW)
            self.assertEqual(r['buildup']['action'], 'NO TRADE TODAY')


class StudyTests(unittest.TestCase):
    """The back-test replay on made-up option candles: costs, one trade at a time, gates and late fills skipped."""

    def test_play(self):
        from insights.expiry import study as ST
        t = pd.date_range('2025-01-02 10:00', periods=14, freq='5min')
        opn = [100., 101., 96., 90., 92., 95., 96., 97., 98., 99., 125., 124., 123., 122.]
        low = [99., 97., 79., 88., 90., 93., 94., 95., 96., 97., 122., 121., 120., 119.]
        high = [102., 103., 97., 93., 96., 97., 98., 99., 100., 101., 127., 126., 125., 124.]
        frame = pd.DataFrame(dict(open=opn, high=high, low=low, close=opn, strike=25500.), index=t)
        ce = ST.by_day(frame)
        self.assertIn((t[0].date(), 25500.), ce)

        def cand(at, **kw):
            c = dict(t=str(at), side='CE', strike=25500., score=70, gates=[], trigger='FVG retest', stop=80.,
                     targets=[120., 140., 160.], lot=75, expiry_day=False)
            c.update(kw)
            return c
        cands = [cand(t[0]), cand(t[1]),                              # the second falls inside the first trade
                 cand(t[5], gates=['choppy']), cand(t[6], score=50),  # gated, below the cut
                 cand(t[10])]                                         # opens above T1: not chased
        trades = ST.play(cands, dict(cut=60, need_trigger=True), ce, {})
        self.assertEqual(len(trades), 1)
        tr = trades[0]
        self.assertEqual((tr['fill'], tr['exit'], tr['why']), (100., 80., 'stop'))
        self.assertGreater(tr['cost'], 0)
        self.assertLess(tr['pct'], -20.)                              # costs make the loss worse than the stop
        st = ST.stats(trades, ('2025-01-01', '2025-01-31'), dict(cut=60))
        self.assertEqual((st['trades'], st['win_rate']), (1, 0.))


if __name__ == '__main__':
    unittest.main()
