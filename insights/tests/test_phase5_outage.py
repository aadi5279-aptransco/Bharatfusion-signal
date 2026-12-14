"""When Dhan is down or refuses the account, a scan must end quickly, say why, and recover by itself."""
from datetime import datetime
from io import BytesIO
import tempfile
import unittest
from urllib.error import HTTPError, URLError

from insights.config import IST
from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport
from insights.phase5_broker import ProbeTransport
from insights.phase5_soak import Clock, patched_time

NO_PLAN = b'{"errorType":"Invalid_Access","errorCode":"DH-902","errorMessage":"This API requires a Data APIs Plan. Current plan: Free Plan"}'
GOOD = dict(status='success', data=dict(timestamp=[1]))


class OutageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.clock = Clock(datetime(2026, 12, 14, 10, tzinfo=IST))
        self.enterContext(patched_time(self.clock))
        self.sent, self.fault, self.token = [], None, 'first-token'
        self.wire = Transport(folder.name, lambda: ('client', self.token), sender=self.answer, sleep=self.clock.sleep,
                              buckets={k: Bucket(v, self.clock.elapsed, self.clock.sleep) for k, v in LIMITS.items()})

    def answer(self, method, path, payload, headers):
        self.sent.append(path)
        if self.fault and path != '/profile':
            raise self.fault()
        return GOOD

    def scan(self, stocks=60, path='/charts/intraday'):
        begin, failed = self.clock.elapsed(), []
        for _ in range(stocks):
            try:
                self.wire.request('POST', path, {})
            except DataError as exc:
                failed.append(exc)
        return self.clock.elapsed()-begin, failed

    def test_a_scan_during_an_outage_ends_within_a_minute(self):
        for name, fault in (('timeout', lambda: URLError('down')), ('503', lambda: HTTPError('', 503, '', {}, None)), ('429', lambda: HTTPError('', 429, '', {}, None))):
            with self.subTest(name):
                self.fault = fault
                seconds, failed = self.scan()
                self.assertEqual(len(failed), 60)
                self.assertLess(seconds, 60)
                self.fault = None
                self.clock.sleep(21)
                self.assertEqual(self.scan(5)[1], [])

    def test_while_paused_one_single_attempt_checks_again(self):
        self.fault = lambda: URLError('down')
        self.scan(3)
        self.assertEqual(len(self.sent), 12)                 # Three requests with four attempts each.
        self.scan(10)
        self.assertEqual(len(self.sent), 12)
        self.clock.sleep(21)
        self.scan(10)
        self.assertEqual(len(self.sent), 13)

    def test_one_bad_moment_keeps_all_retries(self):
        self.fault = lambda: URLError('down')
        self.scan(2)
        self.fault = None
        self.scan(1)
        self.fault, self.sent = (lambda: URLError('down')), []
        self.scan(2)
        self.assertEqual(len(self.sent), 8)

    def test_missing_data_plan_is_named_and_not_asked_for_every_stock(self):
        self.fault = lambda: HTTPError('', 401, '', {}, BytesIO(NO_PLAN))
        seconds, failed = self.scan()
        self.assertEqual(len(self.sent), 3)
        self.assertLess(seconds, 5)
        for exc in (failed[0], failed[-1]):
            self.assertEqual((exc.code, exc.http_status), ('AUTH_REJECTED', 401))
            self.assertIn('no active Data API plan', str(exc))
        self.assertIn('no active Data API plan', self.wire.status()['last_error'])
        self.wire.request('GET', '/profile')                 # The account status stays readable.

    def test_a_new_token_is_tried_at_once(self):
        self.fault = lambda: HTTPError('', 401, '', {}, None)
        self.scan(5)
        self.fault, self.token = None, 'second-token'
        self.assertEqual(self.scan(1)[1], [])

    def test_ordinary_data_errors_never_pause_other_stocks(self):
        self.fault = lambda: HTTPError('', 400, '', {}, BytesIO(b'{"errorCode":"DH-907"}'))
        self.scan(10)
        self.assertEqual(len(self.sent), 10)

    def test_pausing_one_kind_leaves_the_others_open(self):
        self.fault = lambda: URLError('down')
        self.scan(5)
        before = len(self.sent)
        self.scan(1, '/marketfeed/quote')
        self.assertEqual(len(self.sent), before+4)

    def test_acceptance_probes_always_ask_dhan(self):
        self.assertIsNone(ProbeTransport.pause_after)


if __name__ == '__main__':
    unittest.main()