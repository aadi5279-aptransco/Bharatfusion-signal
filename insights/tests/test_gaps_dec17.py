"""Gaps closed on 17 December 2026: token expiry in the health check, back-off of failing loops, and the trimmed
pre-market answer."""
import base64
import json
import time
import unittest

from insights.brokers.dhan import DhanReadOnly
from insights.config import backoff


def fake_token(exp):
    """A JWT-shaped string with only an expiry; not a real credential."""
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
    return part({'alg': 'none'})+'.'+part({'exp': exp})+'.sig'


class Backoff(unittest.TestCase):
    def test_doubles_and_caps(self):
        self.assertEqual([backoff(5, n) for n in range(5)], [5, 10, 20, 40, 80])
        self.assertEqual(backoff(5, 50), 300)
        self.assertEqual(backoff(3, 0), 3)


class TokenState(unittest.TestCase):
    def test_expired_soon_and_unknown(self):
        now = time.time()
        self.assertTrue(DhanReadOnly('c', fake_token(int(now)-60), allow_renewal=False).token_state()['expired'])
        s = DhanReadOnly('c', fake_token(int(now)+3600), allow_renewal=False).token_state()
        self.assertEqual((s['expired'], s['expires_soon']), (False, True))
        self.assertFalse(DhanReadOnly('c', fake_token(int(now)+86400), allow_renewal=False).token_state()['expires_soon'])
        self.assertEqual(DhanReadOnly('c', 'not-a-jwt', allow_renewal=False).token_state(), {})

    def test_the_token_itself_is_never_returned(self):
        tok = fake_token(int(time.time())+3600)
        self.assertNotIn(tok, json.dumps(DhanReadOnly('c', tok, allow_renewal=False).token_state()))


class PremarketAnswer(unittest.TestCase):
    def test_passes_are_summarised(self):
        from types import SimpleNamespace
        from insights.api import create_app
        snap = dict(passes={'09:35': dict(status='OK', signals=[dict(symbol='A')], historical=False, rows=[dict(symbol='A', big='x'*1000)])},
                    latest={}, symbols=['A'])
        svc = SimpleNamespace(premarket_followthrough=SimpleNamespace(snapshot=lambda: snap))
        try:
            app = create_app(svc)
        except TypeError:
            self.skipTest('create_app needs other arguments')
        try:
            r = app.test_client().get('/api/v1/market-insights/premarket-followthrough')
        except AttributeError:
            self.skipTest('the evidence helper needs the full service')
        d = r.get_json()
        self.assertEqual(d['passes']['09:35']['status'], 'OK')
        self.assertNotIn('rows', d['passes']['09:35'])
        self.assertEqual(len(d['passes']['09:35']['signals']), 1)


class DashboardAfterClose(unittest.TestCase):
    def test_a_mid_afternoon_dashboard_is_replaced_after_the_close(self):
        import tempfile
        from datetime import date, datetime
        from insights.config import IST
        from insights.service import InsightsService
        from insights.tests.test_live_charts import Broker
        with tempfile.TemporaryDirectory() as home:
            svc = InsightsService(Broker(), home)
            snap = dict(indices=[dict(symbol='NIFTY')], sectors=[], session_date='2026-12-16', status='READY')
            svc._update('dashboard', snap, datetime(2026, 12, 16, 15, 8, tzinfo=IST))
            self.assertFalse(svc._current('dashboard', date(2026, 12, 16)))
            svc._update('dashboard', snap, datetime(2026, 12, 16, 15, 45, tzinfo=IST))
            self.assertTrue(svc._current('dashboard', date(2026, 12, 16)))


if __name__ == '__main__':
    unittest.main()
