"""Exchange calendar behaviour proven against sessions observed in real Dhan history.

Only public session dates are stored here; no market data is redistributed.
"""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from insights.config import IST, is_market_session
from insights.pattern_engine import bars_from_frame, evidence


def candles(days, volume=100000.):
    ix = pd.DatetimeIndex([pd.Timestamp(d, tz=IST) for d in days])
    return pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=volume), index=ix)


def at(day, hour=10, minute=0):
    d = date.fromisoformat(day) if isinstance(day, str) else day
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=IST)


def traded_days(first, last):
    """Real exchange sessions, including weekend sessions, between two dates."""
    from insights.exchange_calendar import session_kind
    d, end = date.fromisoformat(first), date.fromisoformat(last)
    while d <= end:
        if session_kind(d) != 'CLOSED':
            yield d
        d += timedelta(days=1)


class ClosureTests(unittest.TestCase):
    def test_published_closures_block_even_when_configured_file_is_incomplete(self):
        for day in ('2026-01-15', '2026-01-26', '2026-10-20', '2026-11-10', '2026-11-24', '2026-12-25'):
            self.assertFalse(is_market_session(at(day), {'2026-11-10'}), day)
        self.assertTrue(is_market_session(at('2026-11-25'), {'2026-11-10'}))

    def test_missing_calendar_still_fails_closed(self):
        self.assertFalse(is_market_session(at('2026-11-25'), None))

    def test_service_calendar_includes_published_closures(self):
        from insights import service
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'h.json'
            path.write_text(json.dumps(dict(year=2026, holidays=['2026-11-10'])), 'utf-8')
            with patch.dict(os.environ, INSIGHTS_HOLIDAY_FILE=str(path)), patch.object(service, 'datetime') as clock:
                clock.now.return_value = at('2026-12-12')
                self.assertTrue({'2026-12-25', '2026-11-24', '2026-11-10'} <= service._holiday_set())

    def test_utc_and_ist_day_boundary(self):
        from datetime import timezone
        # 03:45 UTC is 09:15 IST. 18:31 UTC on Thursday is already Friday, a holiday, in India.
        self.assertTrue(is_market_session(datetime(2026, 11, 25, 3, 45, tzinfo=timezone.utc), set()))
        self.assertFalse(is_market_session(datetime(2026, 11, 25, 3, 44, tzinfo=timezone.utc), set()))
        self.assertTrue(is_market_session(datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), set()))
        self.assertFalse(is_market_session(datetime(2026, 11, 25, 10, 1, tzinfo=timezone.utc), set()))
        self.assertFalse(is_market_session(datetime(2026, 12, 24, 18, 31, tzinfo=timezone.utc), set()))

    def test_special_sessions_never_open_the_regular_scanner_window(self):
        for day in ('2026-02-01', '2026-11-08', '2024-11-01', '2025-10-21', '2024-03-02'):
            self.assertFalse(is_market_session(at(day), set()), day)


class SpecialSessionPatternTests(unittest.TestCase):
    def test_daily_history_across_budget_and_muhurat_sessions_is_usable(self):
        days = list(traded_days('2025-09-01', '2026-12-07'))
        self.assertIn(date(2026, 2, 1), days)
        self.assertIn(date(2026, 11, 8), days)
        result = evidence(candles(days), 'daily', at('2026-12-08', 8), {'2026-11-10'}, tick_size=.05)
        self.assertEqual(result['status'], 'READY — PATTERN RESEARCH', result.get('reason'))

    def test_full_budget_session_kept_and_one_hour_sessions_left_out_of_daily_bars(self):
        bars = bars_from_frame(candles(traded_days('2025-10-01', '2026-12-07')), 'daily', at('2026-12-08', 8), set())
        days = {b.time.date() for b in bars}
        self.assertIn(date(2026, 2, 1), days)
        self.assertNotIn(date(2026, 11, 8), days)
        self.assertNotIn(date(2025, 10, 21), days)

    def test_intraday_history_spanning_muhurat_is_usable(self):
        days = [d for d in traded_days('2026-11-02', '2026-11-13')]
        parts = []
        for d in days:
            start, n = ('14:20', 11) if d == date(2026, 11, 8) else ('09:15', 75)
            ix = pd.date_range(f'{d} {start}', periods=n, freq='5min', tz=IST)
            parts.append(pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=1000.), index=ix))
        bars = bars_from_frame(pd.concat(parts), '5m', at('2026-11-13', 16), {'2026-11-10'})
        self.assertFalse(any(b.time.date() == date(2026, 11, 8) for b in bars))
        self.assertEqual(len(bars), 75 * (len(days) - 1))

    def test_weekly_and_monthly_bars_survive_past_holidays_and_special_sessions(self):
        days = list(traded_days('2022-06-27', '2026-12-04'))
        frame = candles(days)
        weekly = bars_from_frame(frame, 'weekly', at('2026-12-08', 8), {'2026-11-10'})
        weeks = {d - timedelta(days=d.weekday()) for d in days}
        self.assertEqual({b.time.date() for b in weekly}, weeks)
        monthly = bars_from_frame(frame, 'monthly', at('2026-12-08', 8), {'2026-11-10'})
        self.assertEqual(len(monthly), 53)  # July 2022 through November 2026, every month complete.

    def test_short_session_prices_still_belong_to_the_week(self):
        days = list(traded_days('2026-11-02', '2026-11-08'))
        frame = candles(days)
        frame.loc[pd.Timestamp('2026-11-08', tz=IST), ['high', 'close']] = [105., 104.]
        bar, = bars_from_frame(frame, 'weekly', at('2026-11-09', 8), set())
        self.assertEqual((bar.high, bar.close), (105., 104.))

    def test_incomplete_week_and_unreviewed_weekend_candle_still_rejected(self):
        days = [d for d in traded_days('2026-11-16', '2026-11-20') if d != date(2026, 11, 18)]
        self.assertEqual(bars_from_frame(candles(days), 'weekly', at('2026-11-23'), set()), ())
        bad = candles(list(traded_days('2026-11-16', '2026-11-20')) + [date(2026, 11, 21)])
        with self.assertRaisesRegex(ValueError, 'Unreviewed special-session'):
            bars_from_frame(bad, 'daily', at('2026-11-23'), set())

    def test_future_special_session_can_be_reviewed_in_the_holiday_file(self):
        bad = candles(list(traded_days('2026-11-16', '2026-11-20')) + [date(2026, 11, 21)])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'h.json'
            path.write_text(json.dumps(dict(year=2026, holidays=[], special_sessions={'2026-11-21': 'FULL'})), 'utf-8')
            with patch.dict(os.environ, INSIGHTS_HOLIDAY_FILE=str(path)):
                self.assertEqual(len(bars_from_frame(bad, 'daily', at('2026-11-23'), set())), 6)
            path.write_text(json.dumps(dict(year=2026, holidays=[], special_sessions={'2026-11-21': 'maybe'})), 'utf-8')
            with patch.dict(os.environ, INSIGHTS_HOLIDAY_FILE=str(path)), self.assertRaises(ValueError):
                bars_from_frame(bad, 'daily', at('2026-11-23'), set())


class DhanIntradayGridTests(unittest.TestCase):
    """Shapes Dhan really returned for NSE history, reproduced with invented prices."""
    def intraday(self, stamps):
        ix = pd.DatetimeIndex([pd.Timestamp(s, tz=IST) for s in stamps])
        return pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=1000.), index=ix)

    def test_hourly_series_with_fifteen_minute_closing_stub_is_usable(self):
        stamps = [f'{d} {h:02d}:15' for d in ('2026-12-08', '2026-12-09') for h in range(9, 16)]
        bars = bars_from_frame(self.intraday(stamps), '1h', at('2026-12-10', 8), set())
        self.assertEqual(len(bars), 12)
        self.assertEqual({b.time.hour for b in bars}, {9, 10, 11, 12, 13, 14})
        result = evidence(self.intraday(stamps), '1h', at('2026-12-10', 8), set(), tick_size=.05)
        self.assertEqual(result['status'], 'READY — PATTERN RESEARCH', result.get('reason'))

    def test_first_candle_stamped_at_first_trade_is_returned_to_its_interval(self):
        bars = bars_from_frame(self.intraday(['2026-12-09 09:17', '2026-12-09 09:30']), '15m', at('2026-12-09', 10), set())
        self.assertEqual([b.time.strftime('%H:%M') for b in bars], ['09:15', '09:30'])
        self.assertEqual(bars[0].closed_at.strftime('%H:%M'), '09:30')

    def test_contract_first_traded_late_in_the_session(self):
        bars = bars_from_frame(self.intraday(['2026-12-09 13:09', '2026-12-09 13:15']), '15m', at('2026-12-09', 14), set())
        self.assertEqual([b.time.strftime('%H:%M') for b in bars], ['13:00', '13:15'])

    def test_first_candle_is_not_released_before_its_interval_closes(self):
        bars = bars_from_frame(self.intraday(['2026-12-09 09:17']), '15m', at('2026-12-09', 9, 29), set())
        self.assertEqual(bars, ())

    def test_derivatives_candles_after_the_cash_close_are_left_out(self):
        bars = bars_from_frame(self.intraday(['2026-12-09 15:25', '2026-12-09 15:30', '2026-12-09 15:40']), '5m',
                               at('2026-12-09', 16), set())
        self.assertEqual([b.time.strftime('%H:%M') for b in bars], ['15:25'])

    def test_unexplained_off_grid_candles_still_rejected(self):
        for stamps in (['2026-12-09 09:15', '2026-12-09 09:33'], ['2026-12-09 09:08'], ['2026-12-09 09:15', '2026-12-09 09:17']):
            result = evidence(self.intraday(stamps), '15m', at('2026-12-09', 10), set())
            self.assertEqual(result['status'], 'UNAVAILABLE', stamps)


if __name__ == '__main__':
    unittest.main()