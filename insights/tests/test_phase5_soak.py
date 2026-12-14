"""The simulated trading day must measure honestly: no future candles, no network, real limiter, no false calm."""
from datetime import datetime, timedelta
import json
import socket
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pandas as pd

from insights import phase5_history, phase5_soak as soak
from insights.config import IST
from insights.data_layer.history import chunk_key

AT = datetime(2026, 11, 26, 10, 2, tzinfo=IST)


def saved_day(folder):
    """One made-up day of five-minute candles in the application's own cache layout."""
    body = dict(securityId='1', exchangeSegment='NSE_EQ', instrument='EQUITY', interval='5', oi=False,
                fromDate='2026-11-01', toDate='2026-11-27')
    times = [int(t.timestamp()) for t in pd.date_range('2026-11-26 09:15', '2026-11-26 15:25', freq='5min', tz=IST)]
    data = dict(timestamp=times, **{k: [float(100+i) for i in range(len(times))] for k in ('open', 'high', 'low', 'close')}, volume=[10]*len(times))
    with closing(sqlite3.connect(Path(folder)/'dhan_data.sqlite')) as db:
        db.execute('CREATE TABLE history_chunks(key TEXT PRIMARY KEY, payload TEXT)')
        db.execute('INSERT INTO history_chunks VALUES(?,?)', (chunk_key('/charts/intraday', body, '2026-11', False), json.dumps(dict(data=data))))
        db.commit()
    return body


class ClockTests(unittest.TestCase):
    def test_waiting_moves_the_simulated_clock_without_real_delay(self):
        clock = soak.Clock(AT)
        clock.sleep(3600)
        self.assertGreaterEqual((clock.now()-AT).total_seconds(), 3600)
        self.assertLess((clock.now()-AT).total_seconds(), 3610)
        clock.advance_to(AT)
        self.assertGreaterEqual((clock.now()-AT).total_seconds(), 3600)

    def test_application_modules_see_the_clock_and_are_restored(self):
        from insights import service
        real = service.datetime
        with soak.patched_time(soak.Clock(AT)):
            self.assertEqual(service.datetime.now(IST).date(), AT.date())
            self.assertIsInstance(AT, service.datetime)
        self.assertIs(service.datetime, real)


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.body = saved_day(self.folder.name)
        self.clock = soak.Clock(AT)

    def market(self, faults=()):
        def opened(root):
            return sqlite3.connect((Path(root)/'dhan_data.sqlite').as_uri()+'?mode=ro', uri=True)
        with patch.object(soak, 'open_cache', opened):
            return soak.Market(self.clock, self.folder.name, faults)

    def test_no_candle_from_the_future_is_ever_returned(self):
        market = self.market()
        got = market.send('POST', '/charts/intraday', self.body, {})
        latest = datetime.fromtimestamp(max(got['timestamp']), IST)
        self.assertEqual(latest.strftime('%H:%M'), '10:00')
        self.clock.advance_to(AT+timedelta(minutes=30))
        later = market.send('POST', '/charts/intraday', self.body, {})
        self.assertEqual(len(later['timestamp'])-len(got['timestamp']), 6)

    def test_a_request_over_two_months_is_put_together_from_both(self):
        market = self.market()
        alone = market.candles('/charts/intraday', self.body)
        asked = []
        real = market.read
        def read(key):
            asked.append(key)
            return real(key)
        market.read = read
        first = datetime.fromisoformat(self.body['fromDate']).replace(day=1)-timedelta(days=3)
        joined = market.candles('/charts/intraday', dict(self.body, fromDate=first.strftime('%Y-%m-%d')))
        self.assertEqual(joined['timestamp'], alone['timestamp'])
        self.assertEqual(joined['close'], alone['close'])
        self.assertGreaterEqual(len(set(asked)), 2)

    def test_prices_come_only_from_finished_candles(self):
        rows, _ = self.market().price('1', 'NSE_EQ', 'EQUITY')
        self.assertEqual(rows[-1][0].strftime('%H:%M'), '09:55')

    def test_each_fault_is_the_failure_the_transport_would_meet(self):
        ask = lambda kind: self.market([('10:00', '10:30', kind)]).send('POST', '/charts/intraday', self.body, {})
        for kind, code in (('rate_limited', 429), ('server_error', 503), ('expired_token', 401)):
            with self.subTest(kind), self.assertRaises(HTTPError) as caught:
                ask(kind)
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(URLError):
            ask('timeout')
        self.assertEqual(ask('empty'), {})
        partial = ask('partial')
        self.assertEqual(len(partial['close'])+1, len(partial['open']))


class GuardTests(unittest.TestCase):
    def test_network_is_refused_and_counted_then_restored(self):
        real = socket.socket.connect
        with soak.no_network() as net:
            with self.assertRaises(OSError):
                socket.create_connection(('203.0.113.1', 443), timeout=1)
            with self.assertRaises(OSError):
                socket.getaddrinfo('example.com', 443)
        self.assertEqual(sum(net.refused.values()), 2)
        self.assertIs(socket.socket.connect, real)

    def test_the_real_limiter_holds_under_many_threads(self):
        clock = soak.Clock(AT)
        bucket = soak.Measured(4., clock.elapsed, clock.sleep)
        threads = [threading.Thread(target=lambda: [bucket.acquire() for _ in range(20)]) for _ in range(6)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(len(bucket.granted), 120)
        self.assertLessEqual(soak.busiest(bucket.granted, 10), 41)

    def test_busiest_window_counts_requests(self):
        self.assertEqual(soak.busiest([0, 1, 2, 3, 20, 21], 3), 3)


class VisitTests(unittest.TestCase):
    def test_only_the_tab_that_reads_the_internet_may_report_a_missing_source(self):
        kind = phase5_history.visit_problem
        self.assertIsNone(kind(200, '/api/v1/market-insights/ai-dashboard/smart-money'))
        self.assertEqual(kind(503, '/api/v1/market-insights/ai-dashboard/smart-money'), 'source')
        self.assertEqual(kind(500, '/api/v1/market-insights/ai-dashboard/smart-money'), 'app')
        self.assertEqual(kind(503, '/api/v1/market-insights/intraday'), 'app')
        self.assertEqual(kind(404, '/assets/index.js'), 'app')


class JudgeTests(unittest.TestCase):
    """One defect at a time must turn the result red."""
    def day(self, **changes):
        base = dict(problems=[], repeated_jobs=[], jobs={k: 3 for k in soak.JOBS}, after_close_archives=1,
                    memory=[dict(at='11:00', mb=700.), dict(at='15:00', mb=720.)], api=dict(failures={}, p95_seconds=.2),
                    quota=dict(data=12000, chain=300), granted_per_window=dict(data=dict(allowed=41, largest=40)),
                    forming_candles_removed=5, injected_faults={k: 1 for k in 'abcdef'}, visits={k: dict(status='PASS') for k in 'abc'},
                    longest_cycle_seconds=130., late_cycles=[], job_seconds={})
        return dict(base, **changes)

    def test_clean_run_passes_and_every_defect_fails(self):
        self.assertEqual(phase5_history.judge(self.day(), self.day())['status'], 'PASS')
        late = dict(at='12:30', source='job', error='still failing')
        for name, clean, hurt in (
                ('error', dict(problems=[late]), {}), ('duplicate job', dict(repeated_jobs=['scan ×2']), {}),
                ('job never ran', dict(jobs=dict({k: 3 for k in soak.JOBS}, scan_btst=0)), {}),
                ('no closing archive', dict(after_close_archives=0), {}),
                ('leak', dict(memory=[dict(at='11:00', mb=700.), dict(at='15:00', mb=900.)]), {}),
                ('slow pages', dict(api=dict(failures={}, p95_seconds=3.)), {}),
                ('cycle too slow', dict(longest_cycle_seconds=301.), {}),
                ('limit exceeded', dict(granted_per_window=dict(data=dict(allowed=41, largest=42))), {}),
                ('broken tab', dict(visits={'a': dict(status='FAIL')}), {}),
                ('page down during fault', {}, dict(api=dict(failures={'x': 1}, p95_seconds=.2))),
                ('no recovery', {}, dict(problems=[late]))):
            with self.subTest(name):
                self.assertEqual(phase5_history.judge(self.day(**clean), self.day(**hurt))['status'], 'FAIL')


if __name__ == '__main__':
    unittest.main()