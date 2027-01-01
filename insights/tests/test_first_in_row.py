"""What is clicked, and the live index readings, go before the background scans at Dhan's rate gate (data_layer/transport.Bucket)."""
import tempfile
import threading
import time
import unittest
from io import BytesIO
from unittest import mock
from urllib.error import HTTPError

from insights.data_layer import transport as T


class FirstInRow(unittest.TestCase):
    def test_a_click_does_not_wait_behind_a_scan(self):
        b, order, stop = T.Bucket(50.), [], threading.Event()

        def scan():
            while not stop.is_set():
                b.acquire()
                order.append('scan')
        jobs = [threading.Thread(target=scan, daemon=True) for _ in range(12)]
        for j in jobs:
            j.start()
        time.sleep(.2)
        waits = []

        def click():
            T.first()
            for _ in range(5):
                t = time.monotonic()
                b.acquire()
                waits.append(time.monotonic()-t)
                order.append('click')
        c = threading.Thread(target=click)
        before = len(order)
        c.start()
        c.join(5)
        stop.set()
        for j in jobs:
            j.join(5)
        self.assertEqual(len(waits), 5)
        between = order[before:before+order[before:].index('click')+1]
        self.assertLessEqual(len(between), 4)                          # at most the ones that were being served just then
        self.assertLess(max(waits), .5)
        self.assertEqual(b.front, 0)

    def test_the_mark_belongs_to_one_thread_and_to_one_request(self):
        seen = []
        T.first()
        t = threading.Thread(target=lambda: seen.append(T.is_first()))
        t.start()
        t.join()
        self.assertEqual((T.is_first(), seen), (True, [False]))
        self.assertTrue(T.first(False))
        from insights.api import create_app
        app = create_app()

        @app.get('/who-is-first')
        def who():
            return str(T.is_first())
        self.assertEqual(app.test_client().get('/who-is-first').get_data(as_text=True), 'True')
        self.assertFalse(T.is_first())


class OneChartDoesNotHoldAnother(unittest.TestCase):
    """Until 1 January 2027 all candle downloads shared one lock: a clicked chart waited up to 55 seconds behind the scans."""
    def test_another_series_is_read_while_one_hangs_and_the_same_one_is_read_once(self):
        from insights.data_layer.history import HistoryStore
        from insights.tests.test_phase0_data import NOW, raw
        hang, waiting, asked = threading.Event(), threading.Event(), []
        self.addCleanup(hang.set)

        def sender(method, path, payload, headers):
            asked.append(payload['securityId'])
            if payload['securityId'] == 'slow':
                waiting.set()
                hang.wait(20)
            return dict(data=raw())
        with tempfile.TemporaryDirectory() as root:
            h = HistoryStore(T.Transport(root, lambda: ('made-up', 'made-up'), sender=sender, buckets={k: mock.Mock() for k in T.LIMITS}, sleep=mock.Mock()))
            got = {}

            def read(name, who):
                got[who] = h.fetch('/charts/intraday', dict(securityId=name, exchangeSegment='NSE_EQ', instrument='EQUITY', fromDate='2026-11-16 09:15:00', toDate='2026-11-16 10:30:00',
                                                            interval='5', oi=False), NOW)
            slow = [threading.Thread(target=read, args=('slow', f'slow {i}')) for i in range(2)]
            slow[0].start()
            self.assertTrue(waiting.wait(10))
            slow[1].start()
            click = threading.Thread(target=read, args=('clicked', 'click'))
            click.start()
            click.join(10)
            self.assertIn('click', got)
            self.assertEqual(asked, ['slow', 'clicked'])                       # the second reader of the slow chart waits for the first one's candles
            hang.set()
            for t in slow:
                t.join(10)
            self.assertEqual((got['slow 0'], asked), (got['slow 1'], ['slow', 'clicked']))


class Clock:
    def __init__(self):
        self.now = 0.

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def refusal(after=None):
    return HTTPError('', 429, 'too many', {'Retry-After': after} if after else {}, BytesIO(b''))


class SlowDown(unittest.TestCase):
    """Too many requests: all wait together, go on at half the speed, and become faster again with each answer."""
    def setUp(self):
        self.c = Clock()
        self.b = T.Bucket(4., self.c.time, self.c.sleep)

    def rate(self, n=8):
        t = self.c.now
        for _ in range(n):
            self.b.acquire()
        return n/(self.c.now-t)

    def test_one_refusal_halves_the_speed_for_all_and_late_refusals_change_nothing(self):
        self.b.acquire()
        self.assertTrue(self.b.refused())
        self.assertFalse(self.b.refused())                             # a request that was already on its way
        self.assertEqual(self.b.speed, 2.)
        t = self.c.now
        self.b.acquire()
        self.assertAlmostEqual(self.c.now-t, 2.5)                      # the pause, then one place at two a second
        self.assertAlmostEqual(self.rate(), 2.)

    def test_answers_bring_the_speed_back_and_never_above_the_limit(self):
        self.b.refused()
        for _ in range(28):
            self.b.answered()
        self.assertAlmostEqual(self.b.speed, 3.4)                      # soon just below the speed that was refused
        for _ in range(100):
            self.b.answered()
        self.assertTrue(3.4 < self.b.speed < 3.5)                      # from there only very slowly: minutes of scans, not 20 seconds
        for _ in range(1000):
            self.b.answered()
        self.assertEqual(self.b.speed, 4.)
        self.b.acquire()
        self.assertAlmostEqual(self.rate(), 4.)

    def test_refused_again_and_again_it_never_stops_asking_and_never_waits_for_ever(self):
        for _ in range(9):
            self.assertTrue(self.b.refused(500.))
            self.assertLessEqual(self.b.until-self.c.now, 30.)
            self.c.now = self.b.until
        self.assertEqual(self.b.speed, 1.)

    def test_a_request_tells_the_gate(self):
        with tempfile.TemporaryDirectory() as root:
            said = [refusal(), refusal('5'), dict(ok=True)]

            def sender(*a):
                x = said.pop(0)
                if isinstance(x, Exception):
                    raise x
                return x
            w = T.Transport(root, lambda: ('made-up', 'made-up'), sender=sender, buckets=dict(data=self.b), sleep=self.c.sleep)
            with self.assertLogs('insights.data_layer.transport', 'INFO') as said_so:
                self.assertEqual(w.request('POST', '/charts/intraday', {}), dict(ok=True))
            self.assertEqual(len(said_so.output), 2)
            self.assertIn('too many requests (/charts/intraday)', said_so.output[0])
            self.assertNotIn('made-up', ''.join(said_so.output))
            self.assertAlmostEqual(self.b.speed, 1.+4/80)


class ShortPatience(unittest.TestCase):
    def test_live_prices_give_up_early_and_are_tried_twice(self):
        with tempfile.TemporaryDirectory() as root:
            asked, left = [], []

            class Opener:
                def open(self, req, timeout):
                    asked.append(timeout)
                    raise TimeoutError()
            w = T.Transport(root, lambda: ('made-up', 'made-up'), buckets={k: mock.Mock() for k in T.LIMITS}, sleep=mock.Mock())

            def go(fast):
                if fast:
                    T.quick()
                try:
                    w.request('POST', '/marketfeed/quote', {})
                except T.DataError as exc:
                    left.append(exc.code)
            with mock.patch.object(T, 'build_opener', return_value=Opener()):
                for fast in (True, False):
                    t = threading.Thread(target=go, args=(fast,))
                    t.start()
                    t.join()
            self.assertEqual(asked, [8.]*2+[20]*4)
            self.assertEqual(left, ['CONNECTION_UNAVAILABLE']*2)
            self.assertIsNone(T.patience())                            # only the thread that asked for it


if __name__ == '__main__':
    unittest.main()
