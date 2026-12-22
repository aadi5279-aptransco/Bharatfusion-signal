"""Live Analyse charts of any timeframe, the 25-point Renko box, fake-breakout marks, buy and sell zones, NSE's
end-of-day candle, saved tab results and the NSE archive fallbacks. All on made-up prices."""
from datetime import date, datetime
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from insights import analyse_workflow, fake_breakout as fb, official_close, zones
from insights import fii_stock_deals, nifty500
from insights.api import create_app
from insights.config import IST
from insights.service import InsightsService
from insights.tests.test_analyse_renko import Broker, MASTER, NOW, minutes

OPEN_NOW = datetime(2026, 12, 15, 11, 2, 30, tzinfo=IST)       # A Tuesday morning, NSE open.


def candles(close, spread=.4, volume=1000.):
    close = np.asarray(close, float)
    index = pd.date_range('2026-11-02 09:15', periods=len(close), freq='5min', tz=IST)
    o = np.r_[close[0], close[:-1]]
    return pd.DataFrame(dict(open=o, high=np.maximum(o, close)+spread, low=np.minimum(o, close)-spread, close=close, volume=volume), index=index)


class FakeBreakoutTests(unittest.TestCase):
    def setUp(self):
        base = 100+np.sin(np.arange(60)/3)                      # A range under 101.5.
        self.f = candles(np.r_[base, [101.2, 103.0, 102.2, 101.9, 102.8]])
        self.p = fb.prepare(self.f.open, self.f.high, self.f.low, self.f.close, self.f.volume)

    def test_measures_use_only_candles_up_to_the_signal(self):
        whole = fb.measure(self.p, 64, 61, 1, 101.5)
        cut = self.f.iloc[:65]
        part = fb.measure(fb.prepare(cut.open, cut.high, cut.low, cut.close, cut.volume), 64, 61, 1, 101.5)
        self.assertEqual(whole, part)
        self.assertGreater(whole['beyond'], 0)
        self.assertEqual(whole['bars'], 3)

    def test_a_trap_is_measured_from_the_candle_that_took_the_level_back(self):
        m = fb.measure(self.p, 64, 60, 1, 101.5)                # Candle 60 closed below the level: the break that counts is 61.
        self.assertEqual(m['bars'], 3)
        self.assertEqual(fb.crossing(self.p, 64, 1, 101.5), 61)  # The last close through 101.5 from below.
        self.assertEqual(fb.crossing(self.p, 60, 1, 101.5), 60)  # None yet: the signal candle itself.

    def test_groups_decide_which_warnings_count_and_whether_they_can_avoid(self):
        m = dict(vol=.3, loc=.9, beyond=1.4, depth=.5, stretch=-.5, fails=0, div=1, sig_loc=.9, bars=2)
        hour = fb.judge(m, 'hour')
        self.assertTrue(hour['avoid'])
        self.assertEqual(len(hour['warnings']), 3)              # Divergence, a climax candle and a deep retest.
        self.assertFalse(fb.judge(m, 'daily')['avoid'])         # Daily charts: information only.
        self.assertEqual(len(fb.judge(m, 'daily')['warnings']), 3)
        share = fb.judge(m, 'share-day')
        self.assertTrue(share['avoid'])                         # Against the 20-candle average and thin volume.
        self.assertFalse(fb.judge(m, 'index-day')['avoid'])
        self.assertFalse(fb.judge(dict(m, vol=np.nan), 'share-day')['avoid'])   # Missing volume is not guessed.
        self.assertEqual((fb.group('60m', 'share'), fb.group('1d', 'index'), fb.group('3m', 'index'), fb.group('5m', 'share')),
                         ('hour', 'daily', 'index-day', 'share-day'))

    def test_no_measure_means_no_verdict(self):
        self.assertIsNone(fb.measure(self.p, 5, 9, 1, 101.5))
        self.assertEqual(fb.judge(None)['checked'], False)


class ZoneTests(unittest.TestCase):
    def quiet(self, level, n):
        return [level+(.05 if k % 2 else -.05) for k in range(n)]

    def test_base_before_a_strong_move_up_is_a_buy_zone_until_broken(self):
        close = np.r_[self.quiet(100, 30), [100.1, 99.95, 100.05], [104.5], np.linspace(104.6, 106, 8)]
        f = candles(close, spread=.3)
        found = zones.current(f)
        buy = [z for z in found if z['side'] == 'BUY']
        self.assertTrue(buy)
        self.assertLessEqual(buy[0]['low'], 100.)
        self.assertGreaterEqual(buy[0]['high'], 100.)
        self.assertEqual(buy[0]['strength'], 'Fresh')
        later = candles(np.r_[close, [102, 99.0]], spread=.3)   # A close under the zone ends it.
        self.assertFalse([z for z in zones.current(later) if z['side'] == 'BUY' and z['low'] <= 100 <= z['high']])

    def test_a_return_counts_as_a_test(self):
        close = np.r_[self.quiet(100, 30), [100.1, 99.95, 100.05], [104.5], np.linspace(104.6, 106, 6), [103, 100.3, 102.5, 104]]
        z = [z for z in zones.current(candles(close, spread=.3)) if z['side'] == 'BUY']
        self.assertEqual(z[0]['tests'], 1)
        self.assertEqual(z[0]['strength'], 'Tested once')

    def test_a_short_chart_has_no_zones(self):
        self.assertEqual(zones.current(candles([100]*10)), [])


class OfficialCloseTests(unittest.TestCase):
    def frame(self, last_close=200.):
        index = pd.DatetimeIndex([pd.Timestamp('2026-12-11', tz=IST), pd.Timestamp('2026-12-14', tz=IST)])
        return pd.DataFrame(dict(open=[198., 199.], high=[201., 202.], low=[197., 198.], close=[199., last_close], volume=[10., 12.]), index=index)

    def test_today_is_added_only_when_nse_agrees_with_dhan(self):
        rows = {'ABC': dict(open=200., high=206., low=199., close=205., volume=50., previous=200.)}
        item = dict(segment='NSE_EQ', ticker='ABC', symbol='ABC LIMITED')
        evening = datetime(2026, 12, 15, 20, 0, tzinfo=IST)
        got = official_close.fill(self.frame(), item, evening, rows)
        self.assertEqual(got.index[-1].date(), date(2026, 12, 15))
        self.assertEqual(float(got.close.iloc[-1]), 205.)
        self.assertEqual(got.attrs['official_fill']['day'], '2026-12-15')
        self.assertEqual(len(official_close.fill(self.frame(190.), item, evening, rows)), 2)       # A missing session or an adjustment.
        self.assertEqual(len(official_close.fill(self.frame(), dict(item, segment='NSE_FNO'), evening, rows)), 2)

    def test_indices_use_nse_names(self):
        text = ('Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume\n'
                + ''.join(f'Index {k},15-12-2026,10,11,9,10.5,0,0,5\n' for k in range(25)) + 'Nifty 50,15-12-2026,100,104,99,103,3,3,7\n')
        rows = official_close.parse_indices(text.encode(), date(2026, 12, 15))
        got = official_close.fill(self.frame(100.), dict(segment='IDX_I', symbol='NIFTY'), datetime(2026, 12, 15, 19, tzinfo=IST), rows)
        self.assertEqual(float(got.close.iloc[-1]), 103.)
        with self.assertRaises(ValueError):
            official_close.parse_indices(text.encode(), date(2026, 12, 14))


class SavedTabTests(unittest.TestCase):
    def test_tab_results_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as home:
            first = InsightsService(Broker(), home)
            first._update('dashboard', dict(indices=[dict(symbol='NIFTY')], sectors=[], session_date='2026-12-15', status='READY'), datetime(2026, 12, 15, 16, tzinfo=IST))
            first._save_snapshot('swing-trades', dict(signals=[dict(symbol='ABC')], status='DONE', updated_at='2026-12-15T16:00:00+05:30'))
            first._save_snapshot('pre-market', dict(gainers=[]))                       # Pre-Market keeps its own file.
            again = InsightsService(Broker(), home)
            snap = again.snapshot('swing-trades')
            self.assertEqual(snap['signals'], [dict(symbol='ABC')])
            self.assertIn('Saved result from 15 Dec 2026 16:00', snap['restored_note'])
            self.assertTrue(again._current('swing-trades', date(2026, 12, 15)))
            self.assertFalse(again._current('swing-trades', date(2026, 12, 16)))
            self.assertTrue(again._current('dashboard', date(2026, 12, 15)))
            self.assertFalse(again._current('dashboard', date(2026, 12, 16)))
            self.assertFalse(again._current('multibagger', date(2026, 12, 15)))

    def started(self, home):
        broker = SimpleNamespace(configured=lambda: True, instruments=lambda: [], daily=lambda *a, **k: None)
        svc = InsightsService(broker, home)
        svc.scan_premarket = Mock(return_value=dict(assessed=3))
        svc.dashboard = Mock(return_value={})
        svc.scan_longterm = Mock(return_value={})
        svc.liquidity.selected = Mock(return_value=[])
        return svc

    def test_a_morning_start_prepares_the_last_session_at_once_and_only_once(self):
        with tempfile.TemporaryDirectory() as home, patch('insights.service._holiday_set', return_value=set()):
            svc = self.started(home)
            at = datetime(2026, 12, 16, 8, 10, tzinfo=IST)
            first = svc.run_due(at)
            self.assertEqual(first['status'], 'PRE-MARKET WATCHLIST COMPLETE')
            self.assertIn('dashboard', first['prepared'])
            self.assertIn('Swing Trades and Multibagger', first['prepared'])
            self.assertEqual(svc.run_due(at)['status'], 'PRE-MARKET WATCHLIST ALREADY COMPLETE')     # Nothing repeats.
            self.assertEqual((svc.scan_premarket.call_count, svc.dashboard.call_count, svc.scan_longterm.call_count), (1, 1, 1))

    def test_a_late_morning_start_leaves_the_long_scan_for_after_the_close(self):
        with tempfile.TemporaryDirectory() as home, patch('insights.service._holiday_set', return_value=set()):
            svc = self.started(home)
            svc.run_due(datetime(2026, 12, 16, 9, 5, tzinfo=IST))
            self.assertEqual((svc.dashboard.call_count, svc.scan_longterm.call_count), (1, 0))

    def test_a_dashboard_failure_never_stops_the_daily_scans(self):
        with tempfile.TemporaryDirectory() as home, patch('insights.service._holiday_set', return_value=set()):
            svc = self.started(home)
            svc.dashboard.side_effect = RuntimeError('quote limit')
            out = svc.run_due(datetime(2026, 12, 16, 20, 30, tzinfo=IST))
            self.assertEqual(out['status'], 'DAILY LONGTERM COMPLETE')
            self.assertIn('quote limit', svc._last_error)
            svc.scan_premarket.assert_called_once()

    def test_a_weekend_start_fills_every_daily_tab(self):
        with tempfile.TemporaryDirectory() as home, patch('insights.service._holiday_set', return_value=set()):
            svc = self.started(home)
            def prepared(now):
                svc._snapshots['pre-market'] = dict(previous_session='2026-12-18', assessed=3)
                return dict(assessed=3)
            svc.scan_premarket.side_effect = prepared
            at = datetime(2026, 12, 19, 11, tzinfo=IST)
            self.assertIn('OFF-HOURS', svc.run_due(at)['status'])
            self.assertIn('Swing Trades and Multibagger', svc.run_due(at)['status'])
            self.assertEqual(svc.run_due(at)['status'], 'PRE-MARKET WATCHLIST SAVED')
            self.assertEqual((svc.dashboard.call_count, svc.scan_longterm.call_count), (1, 1))


class FallbackTests(unittest.TestCase):
    def test_no_records_is_an_empty_report(self):
        raw = b'Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price\nNO RECORDS,,,,,,\n'
        self.assertEqual(fii_stock_deals.parse_report(raw, 'block'), [])

    def test_deals_fall_back_to_the_archive_of_the_same_day(self):
        with patch.object(fii_stock_deals, '_report', side_effect=ValueError('Unexpected NSE deal report redirect')), \
             patch.object(fii_stock_deals, '_archive', return_value=(b'x', 'archive')) as archive:
            self.assertEqual(fii_stock_deals._fetch('bulk', date(2026, 12, 15)), (b'x', 'archive'))
            archive.assert_called_once()
        with patch.object(fii_stock_deals, '_report', side_effect=ValueError('first')), \
             patch.object(fii_stock_deals, '_archive', side_effect=ValueError('NSE archive deal file is for 2026-12-14')):
            with self.assertRaisesRegex(ValueError, 'first'):
                fii_stock_deals._fetch('bulk', date(2026, 12, 15))

    def test_nifty500_tries_nse_archive_when_the_first_source_sends_a_page(self):
        good = 'Company Name,Industry,Symbol,Series,ISIN Code\n' + ''.join(f'Co {k},X,SYM{k},EQ,INE{k:07d}A0\n' for k in range(500))
        answers = iter([b'<!DOCTYPE html><html></html>', good.encode()])

        class Reply:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return self.body
        with patch.object(nifty500, 'urlopen', side_effect=lambda req, timeout: Reply(next(answers))):
            self.assertEqual(len(nifty500.constituents(nifty500.Nifty500Universe._download())), 500)


class LiveChartTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.broker = Broker()
        self.service = InsightsService(self.broker, self.home.name)
        self.service.instruments = self.broker.instruments
        hold = patch.dict('sys.modules', data=SimpleNamespace(_MASTER=MASTER))
        hold.start()
        self.addCleanup(hold.stop)
        analyse_workflow._charts.clear()

    def test_every_timeframe_gives_candles_signals_and_zones(self):
        page = create_app(self.service).test_client()
        with patch('insights.api.datetime', wraps=datetime) as clock:
            clock.now.return_value = NOW
            for tf in ('1m', '3m', '5m', '15m', '60m'):
                got = page.get('/api/v1/market-insights/analyse/chart?symbol=NIFTY&tf='+tf).get_json()
                self.assertEqual((got['symbol'], got['timeframe']), ('NIFTY', tf))
                self.assertTrue(got['candles'])
                self.assertIn('rows', got['calls'])
                self.assertIsInstance(got['zones'], list)
                self.assertFalse(got['live'])
                self.assertIsNone(got['refresh_seconds'])
                times = [c['time'] for c in got['candles']]
                self.assertEqual(times, sorted(times))
                step = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '60m': 3600}[tf]
                self.assertLessEqual(times[-1]+step, int(NOW.timestamp()))                # Completed candles only.
                for r in got['calls']['rows']:
                    self.assertIn('fake', r)
            self.assertEqual(page.get('/api/v1/market-insights/analyse/chart?symbol=NIFTY&tf=2m').status_code, 400)
            missing = page.get('/api/v1/market-insights/analyse/chart?symbol=NOSUCHSHARE&tf=5m')
            self.assertEqual((missing.status_code, missing.json['status']), (200, 'UNAVAILABLE'))   # The chart says so and asks again.
            self.assertTrue(missing.json['error'])

    def test_three_minutes_are_built_on_the_nine_fifteen_grid(self):
        got = analyse_workflow.price_chart(self.service, 'NIFTY', '3m', NOW, None)
        minutes_of_day = {(datetime.fromtimestamp(c['time'], IST).hour*60+datetime.fromtimestamp(c['time'], IST).minute-555) % 3 for c in got['candles']}
        self.assertEqual(minutes_of_day, {0})

    def test_open_market_shows_the_forming_candle_apart_and_refreshes(self):
        self.broker.market_quotes = lambda items, now: {str(items[0]['id']): dict(last_price=999.)}
        with patch.object(analyse_workflow, 'market_open', return_value=True):
            got = analyse_workflow.price_chart(self.service, 'NIFTY', '5m', OPEN_NOW, None)
        self.assertTrue(got['live'])
        self.assertEqual(got['refresh_seconds'], 20)
        self.assertEqual(got['forming']['close'], 999.)
        self.assertGreater(got['forming']['time'], got['candles'][-1]['time'])

    def test_renko_offers_a_fixed_25_point_box_for_indices(self):
        self.broker.history = lambda item, now, minutes=1, lookback_days=10: globals()['minutes'](now, opens=555, closes=930, level=24000., step=4.)
        got = self.service.analyse_renko('NIFTY', NOW)
        self.assertIn(25., got['choices'])
        self.assertEqual(got['fixed'], [25.])
        self.assertEqual(got['choices'], sorted(got['choices']))
        fixed = self.service.analyse_renko('NIFTY', NOW, box='25')
        self.assertEqual(fixed['box'], 25.)
        self.assertIn('not been tested', fixed['calls']['untested'])
        self.assertTrue(all(r['box'] == 25. for r in fixed['calls']['rows']))
        self.assertTrue(all('fake' in r for r in fixed['calls']['rows']))

    def test_a_live_refresh_writes_nothing_new(self):
        with patch.object(self.service.tab_integration, 'publish', wraps=self.service.tab_integration.publish) as publish:
            self.service.analyse('NIFTY', NOW, record=False)
            publish.assert_not_called()


if __name__ == '__main__':
    unittest.main()
