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
