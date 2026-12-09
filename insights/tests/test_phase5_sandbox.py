"""Broker diagnostics must identify the failed stage and keep secrets on their own host."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import json
from urllib.error import HTTPError

from insights.config import IST
from insights.phase5_broker import ProbeTransport, run_broker
from insights.data_layer.transport import DataError, ReadOnlyViolation, Transport


class SandboxDiagnosticTests(unittest.TestCase):
    def probe(self, profile, history=None, identity=None):
        calls = []
        replies = {'/profile': profile, '/charts/intraday': history, '/fundlimit': identity}
        def send(environment, method, path, payload, headers):
            self.assertEqual(headers['access-token'], environment + '-secret')
            self.assertEqual(headers['client-id'], environment + '-account')
            calls.append((environment, path))
            if environment == 'live':
                return {'ok': True}
            result = replies[path]
            if isinstance(result, BaseException):
                raise result
            self.assertIsNotNone(result, 'Unexpected sandbox request ' + path)
            return result
        def matrix(enabled, broker, cash_samples):
            self.assertTrue(enabled)
            self.assertFalse(broker.allow_renewal)
            broker.transport.request('POST', '/charts/intraday', {})
            return dict(smoke_checks_passed=True, checked_at='fixture', checks=[], status='OK')
        env = dict(DHAN_SANDBOX_CLIENT_ID='sandbox-account', DHAN_SANDBOX_ACCESS_TOKEN='sandbox-secret',
                   DHAN_CLIENT_ID='live-account', DHAN_ACCESS_TOKEN='live-secret')
        with TemporaryDirectory() as folder, patch.object(ProbeTransport, 'send_to', staticmethod(send)):
            result = run_broker(Path(folder), Mock(), environ=env, live=matrix)
        public = json.dumps(result)
        for private in ('-secret', '-account', 'private-body', '987654.99'):
            self.assertNotIn(private, public)
        return result['sandbox'], result['live'], calls

    def chart(self, time=None):
        return dict(open=[100], high=[105], low=[99], close=[102], volume=[8],
                    timestamp=[time if time is not None else datetime.now(IST).timestamp()-86400])

    def test_absent_or_inactive_plan_can_read_completed_history(self):
        for plan, expected in (({}, 'NOT_REPORTED'), ({'dataPlan': 'Deactive'}, 'INACTIVE')):
            with self.subTest(plan=plan):
                s, live, calls = self.probe({'data': dict(plan, dhanClientId='sandbox-account')}, self.chart())
                self.assertEqual((s['status'], s['entitlement'], s['history']['rows'], live['status']),
                                 ('PASS', expected, 1, 'PASS'))
                self.assertNotIn(('sandbox', '/fundlimit'), calls)

    def test_profile_unavailable_can_be_followed_by_working_history(self):
        s, live, _ = self.probe(DataError('private-body', 'HTTP_404'), self.chart())
        self.assertEqual((s['profile']['code'], s['history']['status'], live['status']), ('HTTP_404','PASS','PASS'))

    def test_auth_or_network_error_stops_at_profile_with_safe_next_action(self):
        for code in ('DH-901', 'AUTH_REJECTED', 'CONNECTION_UNAVAILABLE', 'HTTP_429', 'HTTP_503'):
            with self.subTest(code=code):
                s, live, calls = self.probe(DataError('private-body', code))
                self.assertEqual((s['stage'], s['code'], s['history']['status'], live['status']),
                                 ('profile', code, 'NOT_RUN','NOT_RUN'))
                self.assertTrue(s['next_action'])
                self.assertEqual(calls, [('sandbox','/profile')])

    def test_mismatched_profile_never_starts_chart_or_live(self):
        s, live, calls = self.probe({'dhanClientId':'other-account', 'dataPlan':'Active'})
        self.assertEqual((s['reason'],live['status'],len(calls)), ('CLIENT_ID_MISMATCH','NOT_RUN',1))

    def test_auth_confirmed_capability_gap_allows_only_separate_live_smoke(self):
        for code in ('HTTP_404', 'DH-902', '806'):
            with self.subTest(code=code):
                s, live, calls = self.probe({'dhanClientId':'sandbox-account'}, DataError('private-body', code))
                self.assertEqual((s['status'], s['stage'], s['history']['code'], live['status']),
                                 ('BLOCKED','history',code,'PASS'))
                self.assertNotIn(('sandbox','/fundlimit'), calls)

    def test_missing_profile_and_history_can_verify_sandbox_identity_only(self):
        unavailable = DataError('private-body', 'HTTP_404')
        s, live, calls = self.probe(unavailable, unavailable, {'data':{'dhanClientId':'sandbox-account','availabelBalance':987654.99}})
        self.assertEqual((s['status'],s['identity']['status'],live['status']), ('BLOCKED','VERIFIED','PASS'))
        self.assertEqual(calls[:3], [('sandbox','/profile'),('sandbox','/charts/intraday'),('sandbox','/fundlimit')])
        for reply in ({'dhanClientId':'other-account'}, {'availableBalance':987654.99}, DataError('private-body','HTTP_404')):
            with self.subTest(reply=type(reply).__name__):
                s, live, _ = self.probe(unavailable, unavailable, reply)
                self.assertEqual((s['stage'],live['status']), ('identity','NOT_RUN'))

    def test_bad_chart_does_not_unlock_live_even_with_confirmed_identity(self):
        profile={'dhanClientId':'sandbox-account'}
        cases = [(DataError('private-body','807'), 'AUTH_OR_ACCESS_REJECTED'),
                 (DataError('private-body','DH-907'), 'REQUEST_REJECTED'),
                 ({'data':{}}, 'INVALID_HISTORY'),
                 ({k:[] for k in self.chart()}, 'EMPTY_HISTORY'),
                 (self.chart(datetime.now(IST).timestamp()), 'NO_COMPLETED_HISTORY'),
                 (self.chart(datetime.now(IST).timestamp()-10*86400), 'OUTSIDE_REQUESTED_WINDOW')]
        for reply, reason in cases:
            with self.subTest(reason=reason):
                s, live, calls = self.probe(profile, reply)
                self.assertEqual((s['stage'],s['reason'],live['status']), ('history',reason,'NOT_RUN'))
                self.assertEqual(len(calls), 2)

    def test_structured_http_error_is_sanitized_and_status_retained(self):
        from io import BytesIO
        for status, response, expected in (
                (400, b'{"errorCode":"806","errorMessage":"private-body"}', '806'),
                (401, b'{"errorCode":"806","secret":"private-body"}', 'AUTH_REJECTED'),
                (404, b'private-body', 'HTTP_404')):
            with self.subTest(status=status):
                http = HTTPError('https://sandbox.dhan.co/v2/profile', status, 'private-body', {},
                                 BytesIO(response))
                with TemporaryDirectory() as folder:
                    wire=ProbeTransport(folder,('a','b'),'sandbox')
                    wire.sender=Mock(side_effect=http)
                    with self.assertRaises(DataError) as caught:wire.request('GET','/profile')
                    self.assertEqual((caught.exception.code, caught.exception.http_status), (expected,status))
                    self.assertNotIn('private-body',str(caught.exception))

    def test_live_profile_denial_retains_safe_http_status(self):
        env=dict(DHAN_SANDBOX_CLIENT_ID='a',DHAN_SANDBOX_ACCESS_TOKEN='first',
                 DHAN_CLIENT_ID='b',DHAN_ACCESS_TOKEN='second')
        # Let the production Phase 0 matrix call the real profile parser.
        with TemporaryDirectory() as folder, patch.object(ProbeTransport,'send_to',
                side_effect=DataError('private-body',code='AUTH_REJECTED',http_status=403)):
            result=run_broker(Path(folder),Mock(),environ=env,
                              sandbox=Mock(return_value=dict(status='PASS',live_permitted=True)))
        item=result['live']
        self.assertEqual((item['stage'],item['code'],item['http_status']),('profile','AUTH_REJECTED',403))
        self.assertEqual(item['requests_by_path'],{'/profile':1})
        self.assertNotIn('private-body',json.dumps(result))

    def test_identical_tokens_never_reach_live(self):
        env = dict(DHAN_SANDBOX_CLIENT_ID='a', DHAN_SANDBOX_ACCESS_TOKEN='shared-fixture',
                   DHAN_CLIENT_ID='b', DHAN_ACCESS_TOKEN='shared-fixture')
        wire=Mock(sent={'/profile':1,'/charts/intraday':1})
        factory=Mock(return_value=wire)
        with TemporaryDirectory() as folder:
            report=run_broker(Path(folder), Mock(), environ=env, factory=factory,
                              sandbox=Mock(return_value=dict(status='PASS',live_permitted=True)), live=Mock(side_effect=AssertionError))
        self.assertEqual(report['live']['reason'],'TOKEN_REUSED_ACROSS_ENVIRONMENTS')
        self.assertEqual(factory.call_count,1)
        self.assertNotIn('shared-fixture',json.dumps(report))

    def test_broker_command_prints_reason_action_attempts_and_path(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from insights.phase5_check import main
        s,live,_=self.probe(DataError('private-body','DH-901'))
        report=dict(overall='BLOCKED',components=dict(sandbox=s,live=live))
        stdout=StringIO()
        with patch('sys.argv',['phase5','--broker']), patch('insights.phase5_check.run',return_value=(Path('report.json'),report)), redirect_stdout(stdout):
            self.assertEqual(main(),2)
        for item in ('stage: profile','code: DH-901','next_action:', '"/profile": 1','Report report.json'):
            self.assertIn(item,stdout.getvalue())
        self.assertNotIn('private-body',stdout.getvalue())

    def test_fundlimit_blocked_for_live_and_regular_application(self):
        with TemporaryDirectory() as folder:
            for wire in (ProbeTransport(folder,('a','b'),'live'), Transport(folder,Mock())):
                with self.assertRaises(ReadOnlyViolation):wire.request('GET','/fundlimit')
                self.assertEqual(wire.status()['requests'],{})
            sandbox=ProbeTransport(folder,('a','b'),'sandbox')
            for origin, path in (('live','/profile'),('sandbox','/RenewToken'),('sandbox','/orders')):
                with self.assertRaises(ReadOnlyViolation):sandbox.send_to(origin,'GET',path,None,{})
            with self.assertRaises(ReadOnlyViolation):Transport.send_to('live','GET','/fundlimit',None,{})
