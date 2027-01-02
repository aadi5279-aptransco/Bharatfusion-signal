"""Broker diagnostics must identify the failed stage and keep secrets on their own host."""
from datetime import datetime, timedelta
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


class WindowComparisonTests(unittest.TestCase):
    asof = datetime(2026, 12, 9, 13, 54, 33, tzinfo=IST)
    old = datetime(2026, 11, 27, 15, 10, tzinfo=IST)
    recent = datetime(2026, 12, 9, 13, 45, tzinfo=IST)

    @staticmethod
    def bars(*times):
        n = len(times)
        return dict(timestamp=[t.timestamp() for t in times], open=[100]*n, high=[101]*n,
                    low=[99]*n, close=[100]*n, volume=[8]*n)

    def check(self, sandbox_bars, live_bars=None, *, compare=True, identified=True, live_plan='Active',
              sandbox_failure=None, live_failure=None, live_token='production-fixture', matrix_error=False, cached_matrix=False,
              live_identity='prd-identity'):
        calls = []
        profiles = {'sandbox': {'dataPlan':'Inactive'}, 'live':{'dataPlan':live_plan,'dhanClientId':live_identity}}
        if identified:
            profiles['sandbox']['dhanClientId'] = 'sbx-identity'
        replies = {'sandbox':sandbox_bars,'live':live_bars}
        def send(environment, method, path, payload, headers):
            self.assertEqual(headers['access-token'], 'sandbox-fixture' if environment=='sandbox' else live_token)
            calls.append((environment, path, payload))
            if path == '/profile':
                failure = sandbox_failure if environment=='sandbox' else live_failure
                if failure is not None:
                    raise failure
                return profiles[environment]
            if (environment, method, path) == ('live', 'POST', '/charts/historical'):
                return self.bars(self.recent)
            self.assertEqual((method,path), ('POST','/charts/intraday'))
            self.assertIsNotNone(replies[environment], 'unexpected '+environment+' chart request')
            return replies[environment]
        def run_matrix(enabled, broker, cash_samples):
            self.assertTrue(enabled)
            self.assertFalse(broker.allow_renewal)
            if matrix_error:
                raise DataError('private-body')
            if not cached_matrix:
                broker.transport.request('POST','/charts/historical',{})
            return dict(smoke_checks_passed=True, checked_at=self.asof.isoformat(),
                        profile={'status':'VERIFIED RESPONSE'}, checks=[{'check':'fixture','status':'PASS'}], status='ok')
        matrix = Mock(side_effect=run_matrix)
        env=dict(DHAN_SANDBOX_CLIENT_ID='sbx-identity', DHAN_SANDBOX_ACCESS_TOKEN='sandbox-fixture',
                 DHAN_CLIENT_ID='prd-identity', DHAN_ACCESS_TOKEN=live_token)
        with TemporaryDirectory() as folder, patch.object(ProbeTransport,'send_to',staticmethod(send)), \
                patch('insights.phase5_broker.datetime', wraps=datetime) as clock:
            clock.now.return_value=self.asof
            stages=run_broker(Path(folder), Mock(), environ=env, live=matrix, compare_live=compare)
        for private in ('sbx-identity','prd-identity','sandbox-fixture','production-fixture','private-body'):
            self.assertNotIn(private,json.dumps(stages))
        return stages, calls, matrix


    def test_expired_local_token_preserves_reason_without_contacting_live(self):
        import base64
        expiry = self.old
        claim = base64.urlsafe_b64encode(json.dumps({'exp':int(expiry.timestamp())}).encode()).decode().rstrip('=')
        token = 'fixture.' + claim + '.example'
        with patch('insights.brokers.dhan.time.time',return_value=self.asof.timestamp()):
            stages,calls,matrix = self.check(self.bars(self.old), live_token=token)
        live = stages['live']
        self.assertEqual(live['reason'],'LIVE_TOKEN_EXPIRED_LOCALLY')
        self.assertEqual((live['profile_request_attempts'],live['history_network_attempts']), (0,0))
        self.assertEqual(live['token_expiry_ist'],expiry.isoformat())
        self.assertEqual(live['requests_by_path'],{})
        self.assertFalse(any(env=='live' for env,_,_ in calls))
        matrix.assert_not_called()
        self.assertNotIn(token,json.dumps(stages))

    def test_regular_broker_mode_preserves_local_expiry(self):
        import base64
        claim = base64.urlsafe_b64encode(b'{"exp":1}').decode().rstrip('=')
        env=dict(DHAN_SANDBOX_CLIENT_ID='sbx',DHAN_SANDBOX_ACCESS_TOKEN='sandbox-fixture',
                 DHAN_CLIENT_ID='live',DHAN_ACCESS_TOKEN='demo.'+claim+'.example')
        with TemporaryDirectory() as folder, patch.object(ProbeTransport,'send_to') as send:
            stages = run_broker(Path(folder),Mock(),environ=env,sandbox=lambda *_:dict(status='PASS',live_permitted=True))
        self.assertEqual(stages['live']['reason'],'LIVE_TOKEN_EXPIRED_LOCALLY')
        self.assertEqual(stages['live']['profile_request_attempts'],0)
        send.assert_not_called()

    def test_local_profile_failure_counts_only_this_check(self):
        from insights.phase5_broker import live_profile_issue
        wire=Mock(sent={'/profile':1},profile_error=('HTTP_403',403))
        profile={'status':'UNAVAILABLE','local_reason':'LOCAL_TOKEN_EXPIRED'}
        issue=live_profile_issue(wire,profile,previous_attempts=1)
        self.assertEqual((issue['profile_request_attempts'],issue['reason']), (0,'LIVE_TOKEN_EXPIRED_LOCALLY'))
        self.assertNotIn('code',issue)

    def test_sent_profile_distinguishes_server_rejection_plan_and_service(self):
        for kwargs,reason in (
                ({'live_plan':'Deactive'}, 'LIVE_DATA_PLAN_INACTIVE'),
                ({'live_plan':'unexpected'}, 'LIVE_PROFILE_RESPONSE_UNVERIFIED'),
                ({'live_failure':DataError('private-body','AUTH_REJECTED',403)}, 'LIVE_AUTH_OR_ACCESS_REJECTED'),
                ({'live_failure':DataError('private-body','HTTP_429',429)}, 'LIVE_PROFILE_RATE_LIMITED'),
                ({'live_failure':DataError('private-body','CONNECTION_UNAVAILABLE')}, 'LIVE_PROFILE_SERVICE_UNAVAILABLE'),
                ({'live_failure':DataError('private-body','DATA_ERROR')}, 'LIVE_PROFILE_REQUEST_FAILED')):
            with self.subTest(reason=reason):
                stages,calls,matrix=self.check(self.bars(self.old),**kwargs)
                live=stages['live']
                self.assertEqual((live['reason'],live['profile_request_attempts'],live['history_network_attempts']), (reason,1,0))
                self.assertEqual([p for env,p,_ in calls if env=='live'], ['/profile'])
                self.assertNotIn('token_expiry_ist',live)
                self.assertNotIn('sandbox',live['next_action'].lower())
                matrix.assert_not_called()

    def test_unsent_profile_without_expiry_evidence_does_not_infer_expiry(self):
        from insights.brokers.dhan import DhanReadOnly
        with patch.object(DhanReadOnly,'check_profile',return_value={'status':'UNAVAILABLE','error':'private-body'}):
            stages,calls,matrix=self.check(self.bars(self.old))
        self.assertEqual(stages['live']['reason'],'LIVE_PROFILE_NOT_SENT')
        self.assertEqual(stages['live']['profile_request_attempts'],0)
        self.assertNotIn('token_expiry_ist',stages['live'])
        matrix.assert_not_called()

    def test_new_broker_checks_profile_during_first_minute_of_system_uptime(self):
        from insights.brokers.dhan import DhanReadOnly
        with TemporaryDirectory() as folder:
            wire=ProbeTransport(Path(folder),('client','fixture'),'live')
            broker=DhanReadOnly('client','fixture',transport=wire,allow_renewal=False)
            with patch('insights.brokers.dhan.time.monotonic',return_value=3), \
                    patch.object(wire,'request',return_value={'dataPlan':'Active'}) as request:
                self.assertEqual(broker.check_profile()['status'],'VERIFIED RESPONSE')
                self.assertEqual(broker.check_profile()['status'],'VERIFIED RESPONSE')
            request.assert_called_once_with('GET','/profile')

    def test_cli_token_source_respects_environment_precedence_without_printing_values(self):
        from insights.phase5_check import load_check_settings
        import os
        with TemporaryDirectory() as folder:
            settings=Path(folder)/'.env'
            settings.write_text('DHAN_ACCESS_TOKEN=file-example\n',encoding='utf-8')
            for inherited,source,value in ((None,'INSTALLED_ENV_FILE','file-example'),
                                         ('inherited-example','PROCESS_ENVIRONMENT','inherited-example'),
                                         ('','PROCESS_ENVIRONMENT','')):
                with self.subTest(source=source), patch.dict(os.environ,{},clear=True):
                    if inherited is not None:
                        os.environ['DHAN_ACCESS_TOKEN']=inherited
                    self.assertEqual(load_check_settings(settings),source)
                    self.assertEqual(os.environ['DHAN_ACCESS_TOKEN'],value)
            with patch.dict(os.environ,{},clear=True):
                self.assertEqual(load_check_settings(Path(folder)/'absent'),'UNSET')

    def test_utc_and_ist_request_the_same_week_and_naive_clock_is_rejected(self):
        from datetime import timezone
        from insights.phase5_broker import history_probe
        wire=Mock()
        wire.request.return_value=self.bars(self.recent)
        local=history_probe(wire,self.asof)
        utc=history_probe(wire,self.asof.astimezone(timezone.utc))
        self.assertEqual(utc,local)
        self.assertEqual(wire.request.call_args_list[0],wire.request.call_args_list[1])
        with self.assertRaises(ValueError):
            history_probe(wire,self.asof.replace(tzinfo=None))
        self.assertEqual(wire.request.call_count,2)

    def test_verified_older_sandbox_sample_compares_identical_windows(self):
        stages, calls, matrix = self.check(self.bars(self.old), self.bars(self.recent))
        sandbox, live = stages['sandbox'], stages['live']
        self.assertEqual((sandbox['status'],sandbox['history']['reason'],sandbox['live_permitted']),
                         ('BLOCKED','OUTSIDE_REQUESTED_WINDOW',True))
        self.assertEqual((sandbox['identity']['status'],sandbox['entitlement']),('VERIFIED','INACTIVE'))
        self.assertEqual([r[:2] for r in calls],[('sandbox','/profile'),('sandbox','/charts/intraday'),
                                                 ('live','/profile'),('live','/charts/intraday'),('live','/charts/historical')])
        self.assertEqual(calls[1][2],calls[3][2])
        self.assertEqual((calls[1][2]['fromDate'],calls[1][2]['toDate']),('2026-12-02 13:54:33','2026-12-09 13:54:33'))
        window=sandbox['history']['window']
        self.assertEqual((window['first_completed_ist'],window['last_completed_ist'],window['in_window_rows']),
                         (self.old.isoformat(),self.old.isoformat(),0))
        sample=live['history_comparison']
        self.assertEqual((sample['status'],sample['window']['last_completed_ist'],sample['window']['in_window_rows']),
                         ('PASS',self.recent.isoformat(),1))
        self.assertEqual(live['status'],'PASS')
        matrix.assert_called_once()

    def test_standard_mode_and_unverified_identity_still_stop_on_old_sample(self):
        for compare, identified in ((False,True),(True,False)):
            with self.subTest(compare=compare,identified=identified):
                stages,calls,matrix=self.check(self.bars(self.old),compare=compare,identified=identified)
                self.assertEqual(stages['live']['status'],'NOT_RUN')
                self.assertEqual(stages['sandbox']['history']['window']['completed_rows'],1)
                self.assertFalse(stages['sandbox']['live_permitted'])
                self.assertEqual(len(calls),2)
                matrix.assert_not_called()

    def test_comparison_rejects_empty_invalid_future_and_forming_sandbox(self):
        for bars in (self.bars(),{'data':{}},self.bars(self.asof),self.bars(self.old,self.asof+timedelta(days=1))):
            with self.subTest(timestamps=bars.get('timestamp')):
                stages,calls,matrix=self.check(bars)
                self.assertEqual(stages['live']['status'],'NOT_RUN')
                self.assertFalse(stages['sandbox']['live_permitted'])
                self.assertEqual(len(calls),2)
                matrix.assert_not_called()

    def test_denied_or_reused_credentials_do_not_unlock_live_history(self):
        for opts, live_status, count in (
                ({'sandbox_failure':DataError('private-body','DH-901')},'NOT_RUN',1),
                ({'live_plan':'Inactive'},'BLOCKED',3),
                ({'live_identity':'unrelated-live-id'},'BLOCKED',3),
                ({'live_token':'sandbox-fixture'},'BLOCKED',2),
                ({'live_failure':DataError('private-body','AUTH_REJECTED',403)},'BLOCKED',3)):
            with self.subTest(case=next(iter(opts))):
                stages,calls,matrix=self.check(self.bars(self.old),**opts)
                self.assertEqual(stages['live']['status'],live_status)
                self.assertEqual(len(calls),count)
                if 'live_identity' in opts:
                    self.assertEqual(stages['live']['reason'],'LIVE_CLIENT_ID_MISMATCH')
                matrix.assert_not_called()

    def test_live_stale_or_invalid_range_blocks_matrix(self):
        for bars,reason in ((self.bars(self.old),'OUTSIDE_REQUESTED_WINDOW'),(self.bars(),'EMPTY_HISTORY'),
                            (self.bars(self.asof),'NO_COMPLETED_HISTORY'),({'data':{}},'INVALID_HISTORY'),
                            (self.bars(self.recent,self.asof+timedelta(days=1)),'FUTURE_HISTORY')):
            with self.subTest(reason=reason):
                stages,_,matrix=self.check(self.bars(self.old),bars)
                live=stages['live']
                self.assertEqual((live['status'],live['stage'],live['reason']),('BLOCKED','history_comparison',reason))
                self.assertEqual(live['history_comparison']['status'],'BLOCKED')
                matrix.assert_not_called()

    def test_window_boundaries_and_preserved_live_evidence_on_matrix_failure(self):
        start=self.asof-timedelta(days=7)
        end=self.asof-timedelta(minutes=5)
        stages,_,matrix=self.check(self.bars(self.old),self.bars(start-timedelta(seconds=1),start,end,self.asof),matrix_error=True)
        live=stages['live']
        self.assertEqual(live['status'],'BLOCKED')
        comparison=live['history_comparison']
        self.assertEqual(comparison['status'],'PASS')
        self.assertEqual((comparison['window']['in_window_rows'],comparison['window']['completed_rows']), (2,3))
        self.assertEqual(comparison['quality']['forming_removed'],1)
        matrix.assert_called_once()

    def test_passing_direct_chart_keeps_cached_only_matrix_blocked(self):
        stages,_,matrix=self.check(self.bars(self.old),self.bars(self.recent),cached_matrix=True)
        item=stages['live']
        self.assertEqual((item['history_comparison']['status'],item['status'],item['matrix_history_network_attempts']),
                         ('PASS','BLOCKED',0))
        self.assertEqual(item['history_network_attempts'],1)
        matrix.assert_called_once()

    def test_compare_live_cli_runs_broker_and_shows_dates_in_a_separate_report(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from insights.phase5_check import main
        stages,_,_=self.check(self.bars(self.old),self.bars(self.recent))
        with TemporaryDirectory() as folder:
            def send_check(root,checkpoint,*,compare_live=False):
                self.assertTrue(compare_live)
                checkpoint(stages)
            stdout=StringIO()
            private_value = 'example-'.join(('transient','input'))
            with patch.dict('os.environ',{'BHARATSIGNAL_INSIGHTS_HOME':folder,'DHAN_ACCESS_TOKEN':private_value}), patch('dotenv.load_dotenv'), \
                    patch('sys.argv',['phase5','--compare-live']),patch('insights.phase5_check.run_broker',side_effect=send_check),redirect_stdout(stdout):
                self.assertEqual(main(),2)
            reports=list((Path(folder)/'phase5_reports').glob('*.json'))
            self.assertEqual(len(reports),1)
            receipt=json.loads(reports[0].read_text())
            self.assertEqual((receipt['overall'],receipt['components']['local_regression']['status']),('BLOCKED','NOT_RUN'))
            self.assertIn(self.old.isoformat(),stdout.getvalue())
            self.assertIn(self.recent.isoformat(),stdout.getvalue())
            self.assertFalse(receipt['production_promotion'])
            self.assertEqual(receipt['live_token_source'],'PROCESS_ENVIRONMENT')
            self.assertIn('Live token source: PROCESS_ENVIRONMENT',stdout.getvalue())
            self.assertNotIn(private_value,json.dumps(receipt)+stdout.getvalue())
