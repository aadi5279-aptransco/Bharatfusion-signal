"""Technical Analysis tab: swings, structure, gaps, targets, candle building, the full report and the API route.
Synthetic candles only; no broker and no real prices."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.technical import data as DA, plan as P, report as R, smc, ta
from insights.technical.tab import TechnicalTab


def frame(close, start='2025-01-01', freq='B', spread=.6, vol=None):
    c = np.asarray(close, float)
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range(start, periods=len(c), freq=freq, tz=IST)
    v = np.full(len(c), 1e6) if vol is None else np.asarray(vol, float)
    return pd.DataFrame(dict(open=o, high=np.maximum(o, c)+spread, low=np.minimum(o, c)-spread, close=c, volume=v), index=idx)


def zigzag(legs, step=1.):
    """Straight legs: (+5, -3) means 5 bars up then 3 bars down, `step` a bar."""
    out, p = [100.], 100.
    for n in legs:
        for _ in range(abs(n)):
            p += step*np.sign(n)
            out.append(p)
    return out


def walk(n, seed=3, drift=.0006):
    rng = np.random.default_rng(seed)
    return 500*np.exp(np.cumsum(rng.normal(drift, .015, n)))


class SwingTests(unittest.TestCase):
    def test_swings_alternate_and_label_a_rising_market(self):
        f = ta.features(frame(zigzag([8, -4, 8, -4, 8, -4, 8])))
        sw = smc.label(smc.pivots(f, 2), f.atr.to_numpy())
        kinds = [s['kind'] for s in sw]
        self.assertTrue(all(a != b for a, b in zip(kinds, kinds[1:])))          # Highs and lows take turns.
        labels = [s['label'] for s in sw[2:]]
        self.assertTrue(set(labels) <= {'HH', 'HL'}, labels)
        self.assertTrue(all(s['at'] == s['i']+2 for s in sw))                     # A swing is known only k bars later.

    def test_break_of_structure_then_change_of_character(self):
        up = zigzag([8, -4, 8, -4, 8])
        down = list(np.array(up[-1])-np.cumsum([1.5]*16))
        f = ta.features(frame(up+down))
        sw = smc.label(smc.pivots(f, 2), f.atr.to_numpy())
        trend, events = smc.structure(f, sw)
        kinds = [(e['kind'], e['dir']) for e in events]
        self.assertIn(('BOS', 1), kinds)
        self.assertIn(('CHoCH', -1), kinds)                                      # The first break against the trend.
        self.assertEqual(trend, -1)
        first_choch = next(e for e in events if e['kind'] == 'CHoCH')
        self.assertGreater(first_choch['t'], max(e['t'] for e in events if e['dir'] == 1))

    def test_fair_value_gap_and_its_fill(self):
        c = [100]*30+[100, 106, 112, 112.5, 113]+[113]*5
        f = frame(c, spread=.2)
        f = ta.features(f)
        gaps = smc.gaps(f, f.atr.to_numpy())
        bull = [g for g in gaps if g['type'].startswith('Bull')]
        self.assertTrue(bull)
        g = bull[0]
        self.assertLess(g['low'], g['high'])
        self.assertAlmostEqual(g['ce'], (g['low']+g['high'])/2, places=2)
        self.assertFalse(g['filled'])
        back = ta.features(frame(c+[104, 100, 99], spread=.2))
        g2 = [x for x in smc.gaps(back, back.atr.to_numpy()) if x['type'].startswith('Bull')][0]
        self.assertTrue(g2['filled'])


class TargetTests(unittest.TestCase):
    def test_targets_rise_by_at_least_half_an_r_and_respect_one_two_three_r(self):
        for side, levels in ((1, [101, 102.1, 102.2, 102.3, 104]), (-1, [99, 97.9, 97.8, 97.7, 96])):
            entry, stop = 100., 100-side*1.
            t = P.targets(entry, stop, side, levels)
            prices = [x['price'] for x in t]
            self.assertEqual(len(prices), 3)
            for k, p in enumerate(prices, 1):
                self.assertGreaterEqual(round((p-entry)*side, 6), k*1.-1e-9)
            for a, b in zip(prices, prices[1:]):
                self.assertGreaterEqual(round((b-a)*side, 6), .5-1e-9)

    def test_no_target_without_risk(self):
        self.assertEqual(P.targets(100., 100., 1, [110]), [])


class CandleTests(unittest.TestCase):
    def test_three_minute_candles_from_one_minute_and_the_running_one_dropped(self):
        idx = pd.date_range('2026-12-15 09:15', periods=10, freq='1min', tz=IST)
        f = pd.DataFrame(dict(open=np.arange(10.), high=np.arange(10.)+1, low=np.arange(10.)-1, close=np.arange(10.)+.5, volume=1.), index=idx)
        g = DA.bucket(f, 3, pd.Timestamp('2026-12-15 09:25', tz=IST))
        self.assertEqual(list(g.index.strftime('%H:%M')), ['09:15', '09:18', '09:21'])           # 09:24 is still running.
        self.assertEqual(g.iloc[0].open, 0.)
        self.assertEqual(g.iloc[0].close, 2.5)
        self.assertEqual(g.iloc[0].high, 3.)
        self.assertEqual(g.iloc[0].volume, 3.)

    def test_weekly_candle_still_forming_is_kept_apart(self):
        d = frame(np.linspace(100, 120, 15), start='2026-11-23', freq='B')           # Mon 23 Nov to Fri 11 Dec.
        g, forming = DA.periods(d, 'W', pd.Timestamp('2026-12-09 12:00', tz=IST))
        self.assertIsNotNone(forming)
        self.assertEqual(forming['start'], '2026-12-07')
        self.assertEqual(len(g), 2)
        g, forming = DA.periods(d, 'W', pd.Timestamp('2026-12-12 10:00', tz=IST))
        self.assertIsNone(forming)
        self.assertEqual(len(g), 3)

    def test_clean_makes_everything_json_safe(self):
        got = R.clean(dict(a=np.float64('nan'), b=[np.int64(3), np.inf], c=np.bool_(True), d=(1.5,)))
        self.assertEqual(got, dict(a=None, b=[3, None], c=True, d=[1.5]))
        json.dumps(got, allow_nan=False)


class ReportTests(unittest.TestCase):
    def build(self, seed=3, drift=.0006):
        daily = frame(walk(400, seed, drift), start='2025-05-01')
        now = datetime(2026, 12, 16, 20, 0, tzinfo=IST)
        weekly, fw = DA.periods(daily, 'W', now)
        raw = dict(daily=daily, weekly=weekly)
        meta = dict(name='Test Co', industry='Software', market_cap=None, sector=None, cap_source=None, sector_index=None)
        return R.build(raw, dict(monthly='too few candles'), dict(weekly=fw), meta, now, False)

    def test_report_has_every_step_and_is_json_safe(self):
        for seed, drift in ((3, .0006), (5, -.0008), (11, 0.)):
            r = self.build(seed, drift)
            json.dumps(r, allow_nan=False)
            for key in ('overview', 'timeframes', 'smc', 'volume', 'divergences', 'indicators', 'phase', 'zones', 'breakouts',
                        'plans', 'decision', 'monitor', 'charts', 'disclaimer'):
                self.assertIn(key, r)
            self.assertEqual([t['tf'] for t in r['timeframes']], ['daily', 'weekly'])
            self.assertIn('not estimated', r['volume']['order_flow'].lower())        # Order flow is never estimated.
            self.assertEqual(len(r['decision']['verdict']), 7)
            for p in r['plans']:
                self.assertIn(p['status'], ('Confirmed', 'Developing', 'Watchlist', 'No trade'))
                if p['status'] != 'No trade':
                    self.assertTrue(p.get('entry') and p.get('stop'))
                    side = 1 if p['direction'] == 'Buy' else -1
                    self.assertGreater((p['entry']-p['stop'])*side, 0)
                    prices = [t['price'] for t in p['targets']]
                    self.assertEqual(prices, sorted(prices, reverse=side < 0))
                else:
                    self.assertTrue(p.get('reason'))
            self.assertTrue(all(m['state'] in ('Confirmed', 'Developing', 'Watchlist') for m in r['monitor']))

    def test_intraday_plan_says_why_when_minute_candles_are_missing(self):
        r = self.build()
        intra = next(p for p in r['plans'] if p['style'] == 'intraday')
        self.assertEqual(intra['status'], 'No trade')
        self.assertTrue(intra['reason'])


class MarketTests(unittest.TestCase):
    """Indices (no volume in Dhan's candles) and the MCX crude oil future (evening session)."""

    def test_mcx_closes_at_2330_in_us_summer_and_2355_otherwise(self):
        from datetime import date
        self.assertEqual(DA.mcx_close(date(2026, 12, 16)), 23*60+55)
        self.assertEqual(DA.mcx_close(date(2026, 7, 1)), 23*60+30)
        self.assertEqual(DA.hours(dict(kind='index'), date(2026, 7, 1)), (DA.OPEN, DA.CLOSE))
        self.assertEqual(DA.hours(dict(kind='commodity'), date(2026, 12, 16)), (9*60, 23*60+55))

    def test_crude_is_open_in_the_evening_and_shares_are_not(self):
        evening = datetime(2026, 12, 16, 20, 0, tzinfo=IST)
        self.assertTrue(DA.market_open(evening, (), dict(kind='commodity')))
        self.assertFalse(DA.market_open(evening, (), dict(kind='stock')))
        self.assertFalse(DA.market_open(datetime(2026, 12, 19, 20, 0, tzinfo=IST), (), dict(kind='commodity')))   # Saturday.

    def test_crude_four_hour_candles_start_at_0900(self):
        idx = pd.date_range('2026-12-15 09:00', periods=8, freq='1h', tz=IST)
        f = pd.DataFrame(dict(open=1., high=2., low=.5, close=1.5, volume=10.), index=idx)
        g = DA.bucket(f, 240, pd.Timestamp('2026-12-15 23:58', tz=IST), 9*60, 23*60+55)
        self.assertEqual(list(g.index.strftime('%H:%M')), ['09:00', '13:00'])

    def test_index_report_leaves_volume_checks_out(self):
        daily = frame(walk(400, 7), start='2025-05-01', vol=np.zeros(400))
        now = datetime(2026, 12, 16, 20, 0, tzinfo=IST)
        weekly, fw = DA.periods(daily, 'W', now)
        meta = dict(name='NIFTY index', kind='index', market_cap=None, sector_index=None)
        r = R.build(dict(daily=daily, weekly=weekly), {}, dict(weekly=fw), meta, now, False)
        json.dumps(r, allow_nan=False)
        self.assertTrue(r['volume']['note'])
        self.assertEqual(r['volume']['by_tf'], {})
        self.assertFalse(r['overview']['has_volume'])
        self.assertIsNone(r['timeframes'][0]['rvol'])
        self.assertFalse(any(d['indicator'] == 'OBV' for d in r['divergences']))
        obv = next(x for x in r['indicators']['daily']['rows'] if x['name'] == 'OBV')
        self.assertIn('not available', obv['read'])
        for b in r['breakouts'].values():
            if b and b.get('checks'):
                vol = next(c for c in b['checks'] if c['name'].startswith('Volume'))
                self.assertIsNone(vol['ok'])
        self.assertIn('Index Options', r['volume']['oi'])

    def test_crude_daily_is_built_from_hourly_candles_when_dhan_daily_is_rejected(self):
        now = datetime(2026, 12, 16, 20, 0, tzinfo=IST)
        days = pd.bdate_range('2026-09-01', '2026-12-16', tz=IST)
        stamps = [d+pd.Timedelta(hours=h) for d in days for h in range(9, 23)]
        hourly = pd.DataFrame(dict(open=100., high=101., low=99., close=100.5, volume=5.), index=pd.DatetimeIndex(stamps))

        class Broker:
            asked = []

            def daily(self, item, now, days):
                self.asked.append(days)
                raise RuntimeError('Invalid timestamp/OHLCV/OI; response quarantined')

            def history(self, item, now, minutes, lookback_days):
                f = hourly[(hourly.index <= now) & (hourly.index > now-pd.Timedelta(days=lookback_days))]
                return f if minutes == 60 else f.iloc[:0]
        b = Broker()
        raw, why, forming, fetched = DA.frames(b, dict(kind='commodity'), now)
        self.assertEqual(b.asked, [1100, 200, 120])                                   # Shorter windows asked for first.
        self.assertNotIn('daily', why)
        self.assertGreater(len(raw['daily']), 60)
        self.assertLess(raw['daily'].index[-1].date(), now.date())                    # Today's MCX session is still running.
        self.assertTrue(fetched['notes'])
        self.assertIn('daily', fetched['seconds'])

    def test_index_names_people_type_reach_the_dhan_names(self):
        svc = Mock()
        known = {'NIFTY': dict(symbol='NIFTY', segment='IDX_I', id='13', kind='index'),
                 'BANKNIFTY': dict(symbol='BANKNIFTY', segment='IDX_I', id='25', kind='index')}
        svc._lookup.side_effect = lambda name: known.get(name)
        svc.nifty500 = None
        now = datetime(2026, 12, 16, 10, 0, tzinfo=IST)
        from insights.service import _norm
        self.assertEqual(R.resolve(svc, 'Nifty 50', now, _norm)['id'], '13')
        self.assertEqual(R.resolve(svc, 'bank nifty', now, _norm)['id'], '25')
        svc._lookup.side_effect = lambda name: dict(symbol='India VIX', segment='IDX_I', id='21', kind='volatility') if name == 'INDIAVIX' else None
        with self.assertRaises(ValueError):
            R.resolve(svc, 'INDIAVIX', now, _norm)

    def test_both_tested_styles_are_watch_only_with_their_numbers(self):
        from insights.technical.results import TESTED
        for style in ('swing', 'positional'):
            self.assertTrue(TESTED[style]['tested'])
            self.assertFalse(TESTED[style]['profitable'])
            self.assertTrue(TESTED[style]['label'].startswith('WATCH-ONLY'))
        self.assertTrue(TESTED['intraday']['watch_only'])


class OptionMathTests(unittest.TestCase):
    def test_atm_strike_is_the_nearest_listed_one(self):
        from insights.technical.option_math import nearest_strike
        self.assertEqual(nearest_strike([25500, 25550, 25600, 25650], 25612), 25600)
        self.assertEqual(nearest_strike([100, 150], 125), 100)                     # A tie goes to the lower strike.
        self.assertIsNone(nearest_strike([], 10))

    def test_buy_plan_becomes_ce_levels_that_rise_with_the_targets(self):
        from insights.technical.option_math import levels
        plan = dict(entry=25600, stop=25550, targets=[dict(price=25650), dict(price=25700), dict(price=25750)])
        got = levels(1, 25600, plan, dict(premium=120., delta=.5, gamma=.0005, theta=-20.), lot=75, hold_days=.2, cost_per_lot=60)
        self.assertEqual(got['entry'], 120.)
        self.assertLess(got['stop'], got['entry'])
        self.assertEqual(got['targets'], sorted(got['targets']))
        self.assertGreater(got['targets'][0], got['entry'])
        self.assertAlmostEqual(got['risk_per_lot'], round((got['entry']-got['stop'])*75+60))
        self.assertFalse(got['estimated'])

    def test_sell_plan_becomes_pe_levels_with_negative_delta(self):
        from insights.technical.option_math import levels
        plan = dict(entry=7220, stop=7270, targets=[dict(price=7170), dict(price=7120), dict(price=7070)])
        got = levels(-1, 7210, plan, dict(premium=150., delta=-.48, gamma=.001), lot=100)
        self.assertGreater(got['entry'], 0)
        self.assertLess(got['entry'], 150.)                                         # The PE is cheaper by the entry, 10 points higher.
        self.assertLess(got['stop'], got['entry'])
        self.assertTrue(all(t > got['entry'] for t in got['targets']))

    def test_no_premium_or_no_greeks(self):
        from insights.technical.option_math import levels
        plan = dict(entry=100, stop=95, targets=[dict(price=105)])
        self.assertIsNone(levels(1, 100, plan, dict(premium=None), lot=1))
        got = levels(1, 100, plan, dict(premium=4.), lot=10)
        self.assertTrue(got['estimated'])                                           # 0.5 delta assumed, said so.
        self.assertEqual(got['stop'], 1.5)


class FakeChainBroker:
    """Option chain and quotes shaped like Dhan's, with made-up prices."""
    def __init__(self):
        self.chains = []
        self.prices = {}
        self.transport = self

    def configured(self):
        return True

    def expiry_list(self, item):
        return ['2026-12-16', '2026-12-23', '2026-12-30']

    def option_chain(self, item, expiry):
        self.chains.append(expiry)
        oc = {}
        for k in range(25400, 25850, 50):
            leg = lambda side, sid, p: dict(security_id=str(sid), last_price=p, top_bid_price=p-.5, top_ask_price=p+.5,
                                            implied_volatility=12., oi=1e5, volume=1e6, greeks=dict(delta=.5 if side == 'ce' else -.5, gamma=.001, theta=-8.))
            oc[f'{k}.000000'] = dict(ce=leg('ce', 1000+k//50, max(0., 25600-k)+90.), pe=leg('pe', 2000+k//50, max(0., k-25600)+90.))
        return dict(last_price=25600., oc=oc)

    def request(self, method, path, body):
        data = {}
        for seg, ids in body.items():
            for sid in ids:
                q = self.prices.get((seg, str(sid)))
                if q:
                    bid, ask, last = q
                    data.setdefault(seg, {})[str(sid)] = dict(last_price=last, depth=dict(buy=[dict(price=bid)] if bid else [], sell=[dict(price=ask)] if ask else []))
        return dict(data=data)


def _plans():
    t = lambda *v: [dict(price=x) for x in v]
    return [dict(style='intraday', side=1, status='Developing', entry=25600., stop=25550., targets=t(25650, 25700, 25750)),
            dict(style='swing', side=-1, status='Watchlist', entry=25700., stop=25780., targets=t(25600, 25520, 25440)),
            dict(style='positional', side=1, status='No trade', entry=25000., stop=24500., targets=t(26000, 26500, 27000))]


class OptionSuggestTests(unittest.TestCase):
    def setUp(self):
        from insights.service import _norm
        self.norm = _norm
        self.now = datetime(2026, 12, 16, 10, 0, tzinfo=IST)

    def test_index_plans_become_atm_ce_and_pe_on_a_later_expiry(self):
        from insights.technical import options as OPT
        b = FakeChainBroker()
        cards, note = OPT.suggest(b, dict(symbol='NIFTY', id='13', segment='IDX_I', kind='index'), 'index', _plans(), 25600., self.now, self.norm)
        self.assertEqual([c['style'] for c in cards], ['intraday', 'swing'])                # Positional: no option card.
        ce, pe = cards
        self.assertEqual((ce['side'], ce['action'], ce['strike'], ce['expiry']), ('CE', 'BUY CE', 25600., '2026-12-23'))
        self.assertEqual((pe['side'], pe['action'], pe['strike']), ('PE', 'Wait, then BUY PE', 25700.))
        self.assertEqual(b.chains, ['2026-12-23'])                                        # Today's expiry skipped; one chain read.
        lv = ce['levels']
        self.assertAlmostEqual(lv['entry'], 90., delta=.5)                                  # At the entry the premium is the quoted one.
        self.assertTrue(lv['stop'] < lv['entry'] < lv['targets'][0] < lv['targets'][1] < lv['targets'][2])
        self.assertIn("Black's formula", lv['model'])
        self.assertEqual((ce['security_id'], ce['segment']), ('1512', 'NSE_FNO'))
        self.assertGreater(lv['cost_per_lot'], 40)
        self.assertIn('lot size could not be read', ce['note'])                              # No instrument file in the test.
        self.assertIn('WATCH-ONLY', ce['tested'])

    def test_live_index_price_from_the_chain_replaces_an_old_candle(self):
        from insights.technical import options as OPT
        b = FakeChainBroker()
        item = dict(symbol='NIFTY', id='13', segment='IDX_I', kind='index')
        # At 09:15 the last completed candle is yesterday's close; the chain's live price (25600) decides the ATM strike.
        cards, _ = OPT.suggest(b, item, 'index', _plans(), 25480., self.now, self.norm, live=True)
        self.assertTrue(cards[0]['spot_live'])
        self.assertEqual(cards[0]['levels']['spot'], 25600.)
        self.assertEqual(cards[0]['atm_now'], 25600.)
        # Closed market, or a chain price far from the candle: the candle price stays.
        cards, _ = OPT.suggest(b, item, 'index', _plans(), 25480., self.now, self.norm, live=False)
        self.assertFalse(cards[0]['spot_live'])
        self.assertEqual(cards[0]['levels']['spot'], 25480.)
        cards, _ = OPT.suggest(b, item, 'index', _plans(), 24000., self.now, self.norm, live=True)
        self.assertFalse(cards[0]['spot_live'])

    def test_no_options_on_sector_indices(self):
        from insights.technical import options as OPT
        cards, note = OPT.suggest(FakeChainBroker(), dict(symbol='NIFTY IT', segment='IDX_I', kind='sector'), 'index', _plans(), 40000., self.now, self.norm)
        self.assertEqual(cards, [])
        self.assertIn('Options are listed on', note)

    def test_expiry_choice(self):
        from insights.technical.options import pick_expiries
        from datetime import date
        self.assertEqual(pick_expiries(['2026-12-16', '2026-12-18', '2026-12-30'], date(2026, 12, 16)), ('2026-12-18', '2026-12-30'))
        self.assertEqual(pick_expiries(['2026-12-16'], date(2026, 12, 16)), (None, None))


class PaperCase(unittest.TestCase):
    def setUp(self):
        import tempfile
        from insights.technical.paper import PaperBook
        self.dir = tempfile.TemporaryDirectory()
        self.broker = FakeChainBroker()
        self.now = datetime(2026, 12, 16, 10, 0, tzinfo=IST)
        self.book = PaperBook(self.dir.name, self.broker, lambda item, now: True, clock=lambda: self.now, background=False)
        self.card = dict(style='intraday', side='CE', security_id='1512', segment='NSE_FNO', exchange='NSE', kind='index', lot=65,
                         contract='NIFTY 23 DEC 25600 CE', strike=25600., expiry='2026-12-23', status='Developing', underlying='NIFTY',
                         underlying_stop=25550., square_off='15:15', levels=dict(entry=100., stop=80., targets=[120., 140., 160.]))
        self.report = dict(built=self.now.isoformat(), symbol='NIFTY', underlying_id='13', underlying_segment='IDX_I', options=[self.card])

    def tearDown(self):
        self.dir.cleanup()

    def price(self, bid, ask, last=None, under=25600.):
        self.broker.prices[('NSE_FNO', '1512')] = (bid, ask, last or bid)
        self.broker.prices[('IDX_I', '13')] = (None, None, under)


class PaperTests(PaperCase):
    def test_fill_at_ask_then_stop_steps_up_behind_targets(self):
        self.price(100., 101.)
        v = self.book.open(self.report, 'intraday')
        t = v['open'][0]
        self.assertEqual((t['entry'], t['lot'], t['stop']), (101., 65, 80.))
        self.assertGreater(t['cost'], 40)
        self.price(121., 122.)
        self.book.tick(force=True)
        t = self.book.view(tick=False)['open'][0]
        self.assertEqual((t['stage'], t['stop']), (1, 101.))                                 # After T1 the stop is the entry.
        self.assertEqual(t['pnl'], round((121.-101.)*65))
        self.price(100., 100.5)
        self.book.tick(force=True)
        v = self.book.view(tick=False)
        self.assertEqual(v['open'], [])
        c = v['closed'][0]
        self.assertEqual((c['exit'], c['exit_reason']), (100., 'Trailing stop hit'))
        self.assertEqual(c['pnl_net'], round(-65-c['cost']))
        self.assertEqual(v['totals']['closed'], 1)

    def test_target_three_square_off_and_underlying_stop(self):
        self.price(100., 101.)
        self.book.open(self.report, 'intraday')
        self.price(161., 162.)
        self.book.tick(force=True)
        self.assertEqual(self.book.view(tick=False)['closed'][0]['exit_reason'], 'Target 3 reached')
        self.price(100., 101.)
        self.book.open(self.report, 'intraday')
        self.price(99., 100., under=25540.)
        self.book.tick(force=True)
        self.assertIn('crossed its stop', self.book.view(tick=False)['closed'][0]['exit_reason'])
        self.price(100., 101.)
        self.book.open(self.report, 'intraday')
        self.now = datetime(2026, 12, 16, 15, 16, tzinfo=IST)
        self.book.tick(force=True)
        self.assertEqual(self.book.view(tick=False)['closed'][0]['exit_reason'], 'Square-off time')

    def test_refusals_and_manual_close(self):
        self.price(100., 101.)
        old = dict(self.report, built=datetime(2026, 12, 16, 9, 40, tzinfo=IST).isoformat())
        with self.assertRaisesRegex(ValueError, 'Refresh'):
            self.book.open(old, 'intraday')
        self.price(79., 79.5)
        with self.assertRaisesRegex(ValueError, 'below the stop'):
            self.book.open(self.report, 'intraday')
        self.price(100., 101.)
        v = self.book.open(self.report, 'intraday')
        with self.assertRaisesRegex(ValueError, 'already open'):
            self.book.open(self.report, 'intraday')
        self.price(105., 106.)
        v = self.book.close(v['open'][0]['id'])
        self.assertEqual((v['closed'][0]['exit'], v['closed'][0]['exit_reason']), (105., 'Closed by you'))
        from insights.technical.paper import PaperBook
        again = PaperBook(self.dir.name, self.broker, background=False)                     # Saved to disk.
        self.assertEqual(len(again.trades), 1)


class PaperWhileAway(PaperCase):
    """The app was closed, or Dhan did not answer: the trade ends at its own time and price, and the screen is free for the next one."""
    def setUp(self):
        super().setUp()
        self.minutes, self.under, self.asked, self.fail, self.told, self.market = {}, 25600., [], 0, [], True
        self.broker.history = self.history
        self.book.notify = lambda *a: self.told.append(a)
        self.book.is_open = lambda item, now: self.market
        self.price(100., 100.)
        self.trade = self.book.open(self.report, 'intraday')['open'][0]                       # bought at 100, stop 80, targets 120, 140, 160

    def history(self, item, now, minutes=5, lookback_days=6):
        self.asked.append((item['instrument'], item['segment'], minutes, now))
        if self.fail:
            self.fail -= 1
            raise RuntimeError('no answer')
        idx = pd.date_range('2026-12-16 09:15', '2026-12-16 15:29', freq='1min', tz=IST)
        c = pd.Series(100. if item['segment'] == 'NSE_FNO' else self.under, idx)
        for at, px in (self.minutes if item['segment'] == 'NSE_FNO' else {}).items():
            c[c.index >= pd.Timestamp(f'2026-12-16 {at}', tz=IST)] = px
        f = pd.DataFrame(dict(open=c, high=c+.5, low=c-.5, close=c, volume=1.))
        return f[f.index+pd.Timedelta(minutes=1) <= pd.Timestamp(now)]

    def back(self, *when, rounds=1):
        self.now = datetime(*when, tzinfo=IST)
        self.price(300., 301.)                                                                # a price of another day, which must not be used
        for _ in range(rounds):
            self.book.tick(force=True)
        return self.book.view(tick=False)

    def test_an_app_closed_before_the_end_closes_the_trade_at_its_square_off_price(self):
        self.minutes = {'12:00': 110., '15:15': 50.}
        v = self.back(2026, 12, 17, 9, 20)
        c = v['closed'][0]
        self.assertEqual((v['open'], c['exit'], c['closed'], c['exit_reason']), ([], 110., '2026-12-16T15:15:00+05:30', 'Square-off time'))
        self.assertEqual({a[:3] for a in self.asked}, {('OPTIDX', 'NSE_FNO', 1), ('INDEX', 'IDX_I', 1)})
        self.assertIsNone(v['recent'])                                                        # it ended yesterday: nothing is in the way today
        self.assertEqual(v['totals']['today_net'], 0)
        self.assertEqual(len(self.told), 1)
        self.assertIn('Ready for a new paper trade', self.told[0][2])

    def test_a_stop_that_was_hit_while_the_app_was_closed_counts(self):
        self.minutes = {'11:00': 70., '11:30': 130.}                                          # opens below the stop of 80: sold at 70, not at 80
        c = self.back(2026, 12, 16, 12, 0)['closed'][0]
        self.assertEqual((c['exit'], c['exit_reason'], c['closed'][11:16]), (70., 'Stop-loss hit', '11:01'))

    def test_targets_and_the_stop_behind_them(self):
        self.minutes = {'11:00': 125., '11:30': 95.}
        c = self.back(2026, 12, 16, 12, 0)['closed'][0]
        self.assertEqual((c['exit'], c['exit_reason'], c['stage']), (95., 'Trailing stop hit', 1))

    def test_the_stop_of_the_underlying_counts_too(self):
        self.under = 25500.                                                                   # the plan ends below 25,550
        c = self.back(2026, 12, 16, 12, 0)['closed'][0]
        self.assertIn('crossed its stop', c['exit_reason'])

    def test_still_open_after_a_pause_goes_on_with_live_prices(self):
        self.now = datetime(2026, 12, 16, 12, 0, tzinfo=IST)
        self.price(104., 105.)
        self.book.tick(force=True)
        t = self.book.view(tick=False)['open'][0]
        self.assertEqual((t['mark'], len(self.asked)), (104., 2))
        self.now = datetime(2026, 12, 16, 12, 0, 10, tzinfo=IST)
        self.book.tick(force=True)
        self.assertEqual(len(self.asked), 2)                                                  # seen ten seconds ago: no candles needed

    def test_dhan_is_asked_three_times_then_the_last_seen_price_is_used_and_said(self):
        self.fail = 9
        self.assertEqual(len(self.back(2026, 12, 17, 9, 20, rounds=2)['open']), 1)
        c = self.back(2026, 12, 17, 9, 21)['closed'][0]
        self.assertEqual((c['exit'], c['closed']), (100., '2026-12-16T15:15:00+05:30'))
        self.assertIn('last price seen 16 Dec 10:00', c['exit_reason'])

    def test_the_line_about_the_last_trade_goes_after_ten_minutes_or_with_the_next_trade(self):
        self.price(79., 80.)
        self.now = datetime(2026, 12, 16, 10, 1, tzinfo=IST)
        self.book.tick(force=True)
        v = self.book.view(tick=False)
        self.assertEqual((v['open'], v['recent']['exit_reason']), ([], 'Stop-loss hit'))
        self.now = datetime(2026, 12, 16, 10, 12, tzinfo=IST)
        self.assertIsNone(self.book.view(tick=False)['recent'])
        self.assertEqual(len(self.book.view(tick=False)['closed']), 1)                         # kept among the past trades
        self.now = datetime(2026, 12, 16, 10, 2, tzinfo=IST)
        self.price(100., 101.)
        v = self.book.open(self.report, 'intraday')                                           # the same contract can be traded again at once
        self.assertEqual((len(v['open']), v['recent']), (1, None))
        self.book.close(v['open'][0]['id'])
        self.assertEqual(len(self.told), 1)                                                   # no message for what the person closed

    def test_a_swing_trade_rests_at_night_and_stays_open(self):
        self.book.trades[0].update(style='swing')
        self.market = False
        n = len(self.broker.asked) if hasattr(self.broker, 'asked') else None
        v = self.back(2026, 12, 16, 20, 0)
        self.assertEqual((len(v['open']), self.asked, v['open'][0]['mark']), (1, [], 100.))
        if n is not None:
            self.assertEqual(len(self.broker.asked), n)


class FakeStockBroker(FakeChainBroker):
    def expiry_list(self, item):
        return ['2026-12-17', '2026-12-29', '2027-01-27']

    def option_chain(self, item, expiry):
        self.chains.append(expiry)
        leg = lambda sid, p: dict(security_id=str(sid), last_price=p, top_bid_price=p-.1, top_ask_price=p+.1, implied_volatility=25., oi=5e4, volume=2e5)
        return dict(last_price=800., oc={f'{k}.000000': dict(ce=leg(5000+k, max(0., 800-k)+12.), pe=leg(6000+k, max(0., k-800)+12.)) for k in range(760, 845, 5)})

    def history(self, item, now, minutes=15, lookback_days=10):
        idx = pd.DatetimeIndex([t for d in pd.bdate_range('2026-12-03', '2026-12-16') for t in pd.date_range(f'{d.date()} 09:15', periods=25, freq='15min', tz=IST)])
        x = np.arange(len(idx))
        c = 800+6*np.sin(x/6)+.02*x
        return pd.DataFrame(dict(open=c-.5, high=c+1.5, low=c-1.5, close=c, volume=1e5+0*x), index=idx)


class FakeService:
    def __init__(self, root):
        self.root = root
        self.broker = FakeStockBroker()
        self.option_retest = None

    def fno_symbols(self):
        return {'SBIN'}

    def _lookup(self, name):
        return dict(symbol='SBIN', id='3045', segment='NSE_EQ', kind='stock') if name.upper() == 'SBIN' else None

    def snapshot(self, name):
        return dict(signals=[dict(underlying='SBIN', direction='SELL')])

    def smart_money_tab(self, name):
        raise RuntimeError('not built')


class StockPaperTests(unittest.TestCase):
    def test_pick_price_and_paper_trade_an_fno_stock_option(self):
        from insights.technical.paper import PaperBook
        from insights.technical.stock_paper import StockTickets
        with tempfile.TemporaryDirectory() as d:
            svc = FakeService(d)
            now = datetime(2026, 12, 16, 11, 0, tzinfo=IST)
            book = PaperBook(d, svc.broker, lambda item, n: True, clock=lambda: now, background=False)
            t = StockTickets(svc, book, lambda item, n: True)
            self.assertEqual(t.choices()['rows'][0], dict(symbol='SBIN', side='PE', source='Top 8 F&O picks'))
            with self.assertRaisesRegex(ValueError, 'no stock options'):
                t.preview('RELIANCE', 'CE', now)
            r = t.preview('SBIN', 'PE', now)
            c = r['card']
            self.assertEqual((c['side'], c['strike'], c['expiry'], c['action']), ('PE', 800., '2026-12-29', 'BUY PE (your pick)'))
            self.assertEqual(svc.broker.chains, ['2026-12-29'])                            # The expiry a day away is skipped.
            lv = c['levels']
            self.assertTrue(lv['stop'] < lv['entry'] < lv['targets'][0])
            self.assertGreater(c['underlying_stop'], 800.)                                  # A PE's stop is above the stock.
            svc.broker.prices[('NSE_FNO', c['security_id'])] = (lv['entry']-.1, lv['entry']+.1, lv['entry'])
            v = t.open('SBIN', 'PE', now)
            self.assertEqual(v['open'][0]['contract'], c['contract'])
            self.assertEqual(svc.broker.chains, ['2026-12-29'])                            # The preview was reused.


class TabTests(unittest.TestCase):
    def test_bad_symbols_are_refused_before_any_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = Mock()
            svc.root = Path(tmp)
            tab = TechnicalTab(svc)
            for bad in ('', 'rel;ance', '../etc', 'A'*50):
                with self.assertRaises(ValueError):
                    tab.analyse(bad)
            svc.broker.assert_not_called()

    def test_api_route_returns_400_for_a_bad_symbol_and_503_when_candles_fail(self):
        from insights.api import create_app
        svc = Mock()
        svc.technical.analyse.side_effect = ValueError('Enter an NSE symbol such as RELIANCE or TCS.')
        client = create_app(svc).test_client()
        got = client.get('/api/v1/technical/bad;symbol')
        self.assertEqual(got.status_code, 400)
        svc.technical.analyse.side_effect = RuntimeError('Dhan down')
        got = client.get('/api/v1/technical/RELIANCE?refresh=1')
        self.assertEqual(got.status_code, 503)
        self.assertNotIn('Dhan down', got.get_json()['error'])                  # No raw error text to the screen.
        svc.technical.analyse.assert_called_with('RELIANCE', refresh=True)


if __name__ == '__main__':
    unittest.main()
