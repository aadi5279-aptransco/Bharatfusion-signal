"""Every tab must stay honest when Dhan is down, empty, partial, rate limited or the token has expired."""
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pandas as pd

from insights.api import create_app
from insights.brokers.dhan import DhanReadOnly
from insights.config import IST
from insights.data_layer.transport import LIMITS, Bucket, Transport
from insights.phase5_soak import PAGES
from insights.service import BrokerUnavailable, InsightsService

NOW = datetime(2026, 11, 26, 11, 2, tzinfo=IST)
SECRET = 'secret-token-value'
ITEMS = [dict(kind='index', symbol='NIFTY', segment='IDX_I', id='13', instrument='INDEX'),
         dict(kind='index', symbol='BANKNIFTY', segment='IDX_I', id='25', instrument='INDEX'),
         dict(kind='stock', symbol='RELIANCE', segment='NSE_EQ', id='2885', instrument='EQUITY', isin='INE002A01018')]
JOBS = ('dashboard', 'scan_premarket', 'refresh_liquidity', 'scan_intraday', 'scan_fo', 'scan_index_options', 'scan_btst',
        'scan_btst_closing', 'scan_longterm')


def fault(kind):
    def send(method, path, body, headers):
        if kind == 'down': raise URLError('refused')
        if kind == 'rate limited': raise HTTPError('', 429, 'slow down', {}, None)
        if kind == 'server error': raise HTTPError('', 503, 'unavailable', {}, None)
        if kind == 'expired token': raise HTTPError('', 401, 'expired', {}, None)
        if kind == 'empty': return {}
        if kind == 'no data': return dict(status='failure', errorCode='DH-905')
        if path.startswith('/charts'):     # Partial: one closing price is missing, the rest looks healthy.
            times = [int(t.timestamp()) for t in pd.date_range('2026-11-26 09:15', periods=20, freq='5min', tz=IST)]
            return dict(timestamp=times, **{k: [100.]*20 for k in ('open', 'high', 'low')}, close=[100.]*19, volume=[1]*20)
        return dict(status='success', data={})
    return send


def words(value, path=''):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from words(v, f'{path}/{k}')
    elif isinstance(value, list):
        for v in value:
            yield from words(v, path)
    else:
        yield path, value


class DegradedTests(unittest.TestCase):
    def check(self, kind):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, patch.dict(os.environ):
            # A verified calendar, so every failure below comes from Dhan.
            calendar = Path(folder)/'holidays.json'
            calendar.write_text(json.dumps(dict(year=2026, holidays=[])), 'utf-8')
            os.environ['INSIGHTS_HOLIDAY_FILE'] = str(calendar)
            wire = Transport(folder, lambda: ('1', SECRET), sender=fault(kind), sleep=lambda s: None,
                             buckets={k: Bucket(1e9) for k in LIMITS})
            broker = DhanReadOnly('1', SECRET, transport=wire, allow_renewal=False)
            broker.instruments = lambda: [dict(x) for x in ITEMS]
            broker.longterm_instruments = lambda: [dict(ITEMS[2])]
            service = InsightsService(broker, folder)
            try:
                for name in JOBS:
                    try:
                        getattr(service, name)(NOW)
                    except Exception as exc:
                        # The scheduler handles these; anything else would end the scheduler thread.
                        self.assertIsInstance(exc, (BrokerUnavailable, ValueError, KeyError, TypeError), name)
                client = create_app(service).test_client()
                for page in PAGES:
                    with self.subTest(f'{kind} {page}'):
                        answer = client.get('/api/v1/market-insights/'+page)
                        text = answer.get_data(as_text=True)
                        self.assertIn(answer.status_code, (200, 503), text[:300])
                        body = json.loads(text, parse_constant=lambda c: self.fail(f'{c} in JSON'))
                        self.assertNotIn(SECRET, text)
                        self.assertNotIn('Traceback', text)
                        if answer.status_code == 503:
                            self.assertTrue(body.get('error') or body.get('note') or body.get('status'), text[:200])
                            continue
                        for path, value in words(body):
                            self.assertFalse(path.endswith('/entry') and isinstance(value, (int, float)) and value, f'{path} {value}')
                            self.assertFalse(path.endswith('/entry_ready') and value, path)
                            if path == '/status':
                                self.assertNotRegex(str(value), r'^(LIVE|OK|READY)\b')
                status = client.get('/api/v1/market-insights/status')
                self.assertEqual(status.status_code, 200)
                if kind not in ('empty', 'partial', 'no data'):
                    self.assertTrue(wire.status()['last_error'])
            finally:
                service.stop()

    def test_down(self): self.check('down')
    def test_empty(self): self.check('empty')
    def test_no_data(self): self.check('no data')
    def test_partial(self): self.check('partial')
    def test_rate_limited(self): self.check('rate limited')
    def test_server_error(self): self.check('server error')
    def test_expired_token(self): self.check('expired token')


if __name__ == '__main__':
    unittest.main()