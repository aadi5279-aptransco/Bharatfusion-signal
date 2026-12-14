"""Data-quality validator: clean synthetic history passes, each planted fault is caught."""
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.history import chunk_key
from insights.exchange_calendar import session_kind
from insights import phase5_corpus as pc, phase5_quality as pq


def days(first, last):
    d, end = date.fromisoformat(first), date.fromisoformat(last)
    while d <= end:
        if session_kind(d) != 'CLOSED':
            yield d
        d += timedelta(days=1)


def series(n=0, first='2026-01-01', last='2026-11-30', period=1440, price=lambda d: 100., drop=()):
    if period == 1440:
        stamps = [pd.Timestamp(d, tz=IST) for d in days(first, last) if d.isoformat() not in drop]
    else:
        stamps = [pd.Timestamp(f'{d} 09:15', tz=IST)+pd.Timedelta(minutes=period*i) for d in days(first, last)
                  if session_kind(d) == 'REGULAR' for i in range(375//period)]
    p = pd.Series([price(t.date().isoformat()) for t in stamps], index=pd.DatetimeIndex(stamps))
    frame = pd.DataFrame(dict(open=p, high=p*1.01, low=p*.99, close=p, volume=1000.))
    months = sorted(set(frame.index.strftime('%Y-%m')))
    chunks = [dict(month=m, until='2026-12-01', fetched=time.time()+9e8, quality={}, bars=1) for m in months]
    return pc.Series(str(n), f'S{n}', f'S{n}', f'INE{n:03d}A01012', 'NSE_EQ', 'EQUITY', period, False, .05, frame, chunks)


class ValidatorTests(unittest.TestCase):
    def panel(self, **first):
        return [series(0, **first)]+[series(n) for n in range(1, 25)]

    def test_clean_history_passes_calendar_candles_and_cross_check(self):
        rows = self.panel()+[series(0, period=15, first='2026-11-02', last='2026-11-30')]
        sessions, calendar = pq.check_calendar(rows)
        self.assertEqual(calendar['status'], 'PASS', calendar)
        self.assertIn('2026-02-01', calendar['weekend_or_special'])
        self.assertEqual(pq.check_candles(rows)['status'], 'PASS')
        self.assertEqual(pq.check_coverage(rows, sessions)['missing_daily_sessions'], 0)
        self.assertEqual(pq.check_two_series(rows)['status'], 'PASS')

    def test_unlisted_trading_day_is_reported(self):
        rows = self.panel()
        for s in rows:
            s.frame = pd.concat([s.frame, s.frame.iloc[[0]].set_axis(pd.DatetimeIndex([pd.Timestamp('2026-11-21', tz=IST)]))]).sort_index()
        self.assertEqual(pq.check_calendar(rows)[1]['traded_but_listed_closed'], ['2026-11-21'])

    def test_every_structural_fault_is_counted(self):
        def broken(change):
            s = series(0, first='2026-11-02', last='2026-11-27', period=15)
            change(s)
            return pq.check_candles([s])
        def price(s): s.frame.iloc[3, 1] = 1.
        def holiday(s): s.frame.index = s.frame.index.map(lambda t: t+pd.Timedelta(days=1) if t.date() == date(2026, 11, 9) else t)
        def early(s): s.frame.index = [t-pd.Timedelta(hours=1) for t in s.frame.index]
        def forming(s): s.chunks[0]['fetched'] = pd.Timestamp('2026-11-27 15:20', tz=IST).timestamp()
        def duplicate(s): s.frame = pd.concat([s.frame, s.frame.iloc[[-1]]])
        def grid(s): s.frame.index = [t+pd.Timedelta(minutes=2) if i == 5 else t for i, t in enumerate(s.frame.index)]
        for change, key in ((price, 'impossible_prices'), (holiday, 'candles_on_a_holiday'), (early, 'before_open'),
                            (forming, 'forming_candles'), (duplicate, 'duplicate_timestamps'), (grid, 'unexplained_off_grid')):
            with self.subTest(key=key):
                report = broken(change)
                self.assertEqual(report['status'], 'FAIL')
                self.assertGreater(report['counts'][key], 0)

    def test_utc_dated_daily_candle_is_a_time_zone_fault(self):
        s = series(0)
        s.frame.index = [t+pd.Timedelta(hours=5, minutes=30) for t in s.frame.index]
        self.assertGreater(pq.check_candles([s])['counts']['daily_not_midnight_ist'], 0)

    def test_missing_sessions_are_grouped(self):
        rows = self.panel(drop=('2026-07-06', '2026-07-07', '2026-09-01'))
        sessions, _ = pq.check_calendar(rows)
        report = pq.check_coverage(rows, sessions)
        self.assertEqual(report['missing_daily_sessions'], 3)
        self.assertEqual([r['sessions'] for r in report['daily'][0]['runs']], [2, 1])

    def test_unadjusted_bonus_fails_and_adjusted_one_passes(self):
        actions = {'INE000A01012': dict(status='OK', events=[dict(ex_date='2026-07-01', purpose='Bonus 1:1')])}
        self.assertEqual(pq.check_adjustment([series(0)], actions)['status'], 'PASS')
        raw = series(0, price=lambda d: 200. if d < '2026-07-01' else 100.)
        report = pq.check_adjustment([raw], actions)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['conflicts'][0]['ex_date'], '2026-07-01')
        self.assertEqual(pq.check_adjustment([raw], {})['status'], 'BLOCKED')

    def test_failed_exchange_lookup_is_never_called_clean(self):
        from insights.alpha.nse_evidence import SourceError
        with tempfile.TemporaryDirectory() as root:
            def fail(url): raise SourceError('NSE could not be reached.')
            saved = pq.collect_actions([series(0)], date(2026, 11, 30), root, fetch=fail, pause=0)
            self.assertEqual(saved['INE000A01012']['status'], 'UNAVAILABLE')
            saved = pq.collect_actions([series(0)], date(2026, 11, 30), root, pause=0,
                                       fetch=lambda url: b'[{"series":"EQ","exDate":"01-Jul-2026","subject":" Bonus 1:1"}]')
            self.assertEqual(saved['INE000A01012']['events'][0]['purpose'], 'Bonus 1:1')


class CorpusTests(unittest.TestCase):
    MASTER = ('EXCH_ID,SEGMENT,SECURITY_ID,ISIN,INSTRUMENT,UNDERLYING_SECURITY_ID,UNDERLYING_SYMBOL,SYMBOL_NAME,TICK_SIZE\n'
              'NSE,E,7,INE007A01012,EQUITY,,FIXTURE,Fixture Ltd,5\n')

    def cache(self, root, months):
        db = sqlite3.connect(Path(root)/'dhan_data.sqlite')
        db.execute('CREATE TABLE history_chunks(key TEXT PRIMARY KEY, payload TEXT, fetched REAL)')
        db.execute('CREATE TABLE instrument_master(id INTEGER, csv BLOB, fetched REAL)')
        db.execute('INSERT INTO instrument_master VALUES(1,?,?)', (self.MASTER.encode(), time.time()))
        for month, price in months:
            start = pd.Timestamp(month+'-01', tz=IST)
            stamps = [int(pd.Timestamp(d, tz=IST).timestamp()) for d in days(month+'-01', (start+pd.offsets.MonthEnd(0)).date().isoformat())]
            data = dict(timestamp=stamps, volume=[10.]*len(stamps), **{k: [price]*len(stamps) for k in ('open', 'high', 'low', 'close')})
            body = dict(securityId='7', exchangeSegment='NSE_EQ', instrument='EQUITY', oi=False, expiryCode=0)
            saved = dict(data=data, until=(start+pd.offsets.MonthBegin(1)).isoformat(), quality={})
            db.execute('INSERT INTO history_chunks VALUES(?,?,?)', (chunk_key('/charts/historical', body, month), json.dumps(saved), time.time()))
        db.commit()
        db.close()

    def load(self, months):
        with tempfile.TemporaryDirectory() as root:
            self.cache(root, months)
            return pc.load(root, now=pd.Timestamp('2026-12-01', tz=IST))

    def test_contiguous_months_join_and_holes_split(self):
        rows, receipt = self.load([('2026-08', 100.), ('2026-09', 100.), ('2026-11', 100.)])
        self.assertEqual([(str(s.frame.index[0].date()), str(s.frame.index[-1].date())) for s in rows],
                         [('2026-08-03', '2026-09-30'), ('2026-11-02', '2026-11-30')])
        self.assertEqual(receipt['partitions_used'], 3)

    def test_months_on_different_price_bases_are_not_joined(self):
        rows, _ = self.load([('2026-09', 200.), ('2026-10', 100.), ('2026-11', 100.)])
        self.assertEqual([len({*s.frame.close}) for s in rows], [1, 1])

    def replace_master(self, root, csv):
        db = sqlite3.connect(Path(root)/'dhan_data.sqlite')
        db.execute('UPDATE instrument_master SET csv=?', (csv.encode(),))
        db.commit()
        db.close()

    def test_history_survives_when_dhan_drops_or_renumbers_a_security(self):
        """Seen on 13 December 2026: A2ZINFRA moved from series EQ to BE and got a new security ID."""
        now = pd.Timestamp('2026-12-01', tz=IST)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            self.cache(root, [('2026-10', 100.), ('2026-11', 100.)])
            before, _ = pc.load(root, now=now)
            self.replace_master(root, self.MASTER.replace('NSE,E,7,', 'NSE,E,20910,'))
            after, receipt = pc.load(root, now=now)
            self.assertEqual([(s.id, s.isin, s.symbol, s.tick, len(s.frame)) for s in after], [(s.id, s.isin, s.symbol, s.tick, len(s.frame)) for s in before])
            self.assertEqual(receipt['absent_from_todays_list'], ['FIXTURE'])

    def test_an_id_given_to_another_company_is_left_out(self):
        now = pd.Timestamp('2026-12-01', tz=IST)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            self.cache(root, [('2026-11', 100.)])
            pc.load(root, now=now)
            self.replace_master(root, self.MASTER.replace('INE007A01012', 'INE999A01012').replace('FIXTURE,Fixture Ltd', 'OTHER,Other Ltd'))
            rows, receipt = pc.load(root, now=now)
            self.assertEqual(rows, [])
            self.assertEqual(receipt['reused_security_ids'], ['OTHER'])

    def test_missing_cache_is_reported(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(pc.load(root)[1]['status'], 'NO_CACHE')


if __name__ == '__main__':
    unittest.main()