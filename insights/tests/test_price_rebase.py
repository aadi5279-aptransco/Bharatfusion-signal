"""A bonus or split re-bases the provider's whole history; cached months must not keep the old prices."""
from datetime import datetime, timedelta
from io import BytesIO
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import pandas as pd

from insights.config import IST
from insights.data_layer.history import HistoryStore
from insights.data_layer.transport import DataError, Transport
from insights.exchange_calendar import session_kind
from insights.pattern_engine import bars_from_frame, evidence

EX_DATE = pd.Timestamp('2026-11-30', tz=IST)  # Monday; 1:1 bonus, so every earlier price halves.


class Provider:
    """Split-adjusted daily history, as Dhan returns it: re-based only once the ex-date arrives."""
    def __init__(self, ex_date=EX_DATE):
        self.ex_date, self.now, self.requests, self.ratio = ex_date, None, [], 2.
        self.listed, self.silent = pd.Timestamp('2000-01-01', tz=IST), ()

    def price(self, day):
        raw = 1000. + (day - pd.Timestamp('2026-01-01', tz=IST)).days
        traded = raw if day < self.ex_date else raw/self.ratio
        return traded/self.ratio if day < self.ex_date <= self.now.normalize() else traded

    def __call__(self, method, path, payload, headers):
        self.requests.append(payload)
        days = pd.date_range(payload['fromDate'], payload['toDate'], freq='D', tz=IST, inclusive='left')
        days = [d for d in days if session_kind(d.date()) == 'REGULAR' and d >= self.listed and d.strftime('%Y-%m') not in self.silent]
        if not days:      # Observed on live Dhan, 13 December 2026.
            raise HTTPError('', 400, '', {}, BytesIO(b'{"errorType":"Data_Error","errorCode":"DH-907","errorMessage":"no data present"}'))
        p = [self.price(d) for d in days]
        return {'status': 'success', 'data': dict(open=p, high=[x*1.01 for x in p], low=[x*.99 for x in p], close=p,
                volume=[1000.]*len(p), timestamp=[int(d.timestamp()) for d in days])}


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.provider = Provider()
        self.store = HistoryStore(Transport(tmp.name, lambda: ('fixture-client', 'fixture-token'), sender=self.provider,
                                            buckets={k: Mock() for k in ('data', 'quote', 'chain', 'profile')}, sleep=Mock()))

    def closes(self, at, start='2026-08-03'):
        self.provider.now = now = pd.Timestamp(at, tz=IST)
        until = now + pd.Timedelta(days=1)
        data = self.store.fetch('/charts/historical', dict(securityId='1', exchangeSegment='NSE_EQ', instrument='EQUITY',
            expiryCode=0, oi=False, fromDate=start, toDate=until.strftime('%Y-%m-%d')), now.to_pydatetime())['data']
        return pd.Series(data['close'], index=pd.to_datetime(data['timestamp'], unit='s', utc=True).tz_convert(IST))

    def largest_jump(self, closes):
        return float((closes/closes.shift()-1).abs().max())


class RebaseTests(StoreCase):
    def test_mid_month_bonus_refreshes_older_candles_of_the_same_month(self):
        self.closes('2026-11-27 16:00')
        after = self.closes('2026-11-30 16:00')
        self.assertEqual(after.index[-1], EX_DATE)
        self.assertLess(self.largest_jump(after), .02)

    def test_bonus_on_first_session_of_a_new_month(self):
        self.provider.ex_date = pd.Timestamp('2026-12-01', tz=IST)
        self.closes('2026-11-30 16:00')
        after = self.closes('2026-12-01 16:00')
        self.assertLess(self.largest_jump(after), .02)

    def test_ordinary_day_still_uses_the_cache(self):
        self.provider.ex_date = pd.Timestamp('2027-06-01', tz=IST)
        self.closes('2026-11-25 16:00')
        self.provider.requests.clear()
        self.closes('2026-11-26 16:00')
        self.assertEqual(len(self.provider.requests), 1)

    def test_genuine_demerger_gap_is_rechecked_once_not_on_every_refresh(self):
        self.provider.ex_date = pd.Timestamp('2026-12-01', tz=IST)
        price = self.provider.price
        self.provider.price = lambda d: 1000. if d < self.provider.ex_date else 500.
        self.closes('2026-11-30 16:00')
        self.closes('2026-12-01 16:00')
        self.provider.requests.clear()
        self.closes('2026-12-02 16:00')
        self.assertLessEqual(len(self.provider.requests), 6)
        self.provider.requests.clear()
        self.closes('2026-12-02 16:01')
        self.assertLessEqual(len(self.provider.requests), 1)


class ClockCase(StoreCase):
    def closes(self, at, start='2026-06-01', until=None):
        self.provider.now = now = pd.Timestamp(at, tz=IST)
        until = until or (now if now.hour < 16 else now+pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        with patch('insights.data_layer.history.time', Mock(time=lambda: now.timestamp())):
            data = self.store.fetch('/charts/historical', dict(securityId='1', exchangeSegment='NSE_EQ', instrument='EQUITY',
                expiryCode=0, oi=False, fromDate=start, toDate=until), now.to_pydatetime())['data']
        return pd.Series(data['close'], index=pd.to_datetime(data['timestamp'], unit='s', utc=True).tz_convert(IST))

    def months(self):
        found = sorted({r['fromDate'][:7] for r in self.provider.requests})
        self.provider.requests.clear()
        return found


class CheckTimingTests(ClockCase):
    """Past months are checked again once a day, but never all at once while the market is open."""
    def test_no_bulk_download_when_yesterdays_check_turns_a_day_old(self):
        self.provider.ex_date = pd.Timestamp('2027-06-01', tz=IST)
        self.closes('2026-11-25 09:50')
        self.months()
        self.closes('2026-11-26 09:52')
        self.assertEqual(self.months(), ['2026-10', '2026-11'])
        self.closes('2026-11-26 15:29')
        self.assertEqual(self.months(), ['2026-11'])
        self.closes('2026-11-26 16:00')
        self.assertEqual(self.months(), ['2026-06', '2026-07', '2026-08', '2026-09', '2026-11'])

    def test_weekend_and_holiday_do_not_count_as_a_missed_check(self):
        self.provider.ex_date = pd.Timestamp('2027-06-01', tz=IST)
        self.closes('2026-11-20 09:50')           # Friday
        self.months()
        self.closes('2026-11-23 09:50')           # Monday
        self.assertEqual(self.months(), ['2026-10', '2026-11'])
        self.closes('2026-11-23 16:00')
        self.months()
        self.closes('2026-11-25 09:49')           # Wednesday; Tuesday was an exchange holiday.
        self.assertEqual(self.months(), ['2026-10', '2026-11'])

    def test_a_check_older_than_the_previous_session_is_repeated(self):
        self.provider.ex_date = pd.Timestamp('2027-06-01', tz=IST)
        self.closes('2026-11-18 16:00')
        self.months()
        self.closes('2026-11-20 10:00')
        self.assertEqual(len(self.months()), 6)

    def test_small_bonus_on_the_first_session_of_a_month_is_noticed_in_the_morning(self):
        """One new share for ten moves prices 9%, too little for the price-gap check."""
        self.provider.ex_date, self.provider.ratio = pd.Timestamp('2026-12-01', tz=IST), 1.1
        self.closes('2026-11-30 16:00')
        morning = self.closes('2026-12-01 09:50')
        self.assertAlmostEqual(morning.iloc[-1], (1000+333)/1.1, places=6)
        self.assertLess(self.largest_jump(morning), .02)
        self.assertLess(self.largest_jump(self.closes('2026-12-01 16:00')), .02)

    def test_small_bonus_after_a_weekend_month_end_refreshes_every_older_month(self):
        self.provider.ex_date, self.provider.ratio = pd.Timestamp('2026-08-03', tz=IST), 1.1
        self.closes('2026-07-31 09:50', start='2026-02-02')
        after = self.closes('2026-08-03 09:50', start='2026-02-02')
        self.assertLess(self.largest_jump(after), .02)


class NoDataMonthTests(ClockCase):
    """Dhan answers DH-907 when a requested month holds no candle at all."""
    def setUp(self):
        super().setUp()
        self.provider.ex_date = pd.Timestamp('2027-06-01', tz=IST)

    def test_first_session_after_a_month_that_begins_with_a_weekend(self):
        after = self.closes('2026-11-02 09:50')       # Sunday the 1st; today's candle is not complete.
        self.assertEqual(after.index[-1].strftime('%Y-%m-%d'), '2026-10-30')
        self.assertGreater(len(after), 90)

    def test_contract_listed_inside_the_window_keeps_its_candles(self):
        self.provider.listed = pd.Timestamp('2026-09-15', tz=IST)
        after = self.closes('2026-11-26 10:00')
        self.assertEqual(after.index[0].strftime('%Y-%m-%d'), '2026-09-15')
        self.assertEqual(self.store.last_quality['no_data_months'], ['2026-06', '2026-07', '2026-08'])
        self.months()
        self.closes('2026-11-26 10:05')
        self.assertEqual(self.months(), [])           # No day has ended since: the saved candles are the newest ones.
        self.closes('2026-11-26 10:31')
        self.assertEqual(self.months(), ['2026-11'])

    def test_the_first_session_of_a_month_before_dhan_has_published_it(self):
        """1 January 2027, 21:00: no daily chart could be read because January was still empty."""
        self.provider.silent = ('2026-12',)
        evening = self.closes('2026-12-01 20:00')
        self.assertEqual(evening.index[-1].strftime('%Y-%m-%d'), '2026-11-30')
        with self.assertRaises(DataError):
            self.closes('2026-12-02 20:00')           # a day later the first session is missing

    def test_a_hole_between_months_is_still_an_error(self):
        self.provider.silent = ('2026-09',)
        with self.assertRaises(DataError):
            self.closes('2026-11-26 10:00')

    def test_a_current_month_that_should_have_candles_is_still_an_error(self):
        self.provider.silent = ('2026-11',)
        with self.assertRaises(DataError):
            self.closes('2026-11-26 10:00')

    def test_no_candle_anywhere_is_still_an_error(self):
        self.provider.listed = pd.Timestamp('2030-01-01', tz=IST)
        with self.assertRaises(DataError) as caught:
            self.closes('2026-11-26 10:00')
        self.assertEqual(caught.exception.code, 'DH-907')


class BrokenBasisPatternTests(unittest.TestCase):
    def frame(self, jump):
        days = [d for d in pd.date_range('2026-01-05', '2026-12-07', freq='D', tz=IST) if session_kind(d.date()) == 'REGULAR']
        p = pd.Series([100. if d < EX_DATE else 100.*jump for d in days], index=pd.DatetimeIndex(days))
        return pd.DataFrame(dict(open=p, high=p*1.01, low=p*.99, close=p, volume=1000.))

    def test_geometry_never_spans_an_unadjusted_split(self):
        now = datetime(2026, 12, 8, 8, tzinfo=IST)
        result = evidence(self.frame(.5), 'daily', now, set(), tick_size=.05)
        self.assertEqual(result['bars'], 6)
        self.assertEqual(result['price_break'], '2026-11-30')
        self.assertFalse(any(p['pattern'] == '52-Week Breakout' for p in result['patterns']))

    def test_ordinary_gap_keeps_full_history(self):
        now = datetime(2026, 12, 8, 8, tzinfo=IST)
        result = evidence(self.frame(.85), 'daily', now, set(), tick_size=.05)
        self.assertGreater(result['bars'], 200)
        self.assertIsNone(result['price_break'])

    def test_option_premium_gaps_are_normal(self):
        now = datetime(2026, 12, 8, 8, tzinfo=IST)
        self.assertGreater(len(bars_from_frame(self.frame(.5), 'daily', now, set(), continuous=False)), 200)


if __name__ == '__main__':
    unittest.main()