from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from insights.alpha import challengers
from insights.alpha.forward_lab import live_decision
from insights.alpha.outcome_replay import candidates
from insights.config import IST
from insights.data_layer.transport import DataError, ReadOnlyViolation
from insights.phase5_broker import ProbeTransport, read_sandbox, run_broker
from insights.phase5_check import run
from insights.phase5_replay import replay
from insights.tests.test_alpha_lab import samples
from insights.tests.test_research_benchmarks import session


class RunnerTests(unittest.TestCase):
    def test_missing_sandbox_stops_even_if_live_configured(self):
        factory=Mock()
        with TemporaryDirectory() as folder:
            stages=run_broker(Path(folder),Mock(),environ={'DHAN_CLIENT_ID':'x','DHAN_ACCESS_TOKEN':'y'},factory=factory)
        self.assertEqual((stages['sandbox']['status'],stages['live']['status']),('BLOCKED','NOT_RUN'))
        factory.assert_not_called()

    def test_no_credentials_or_raw_error_in_failed_probe(self):
        wire=Mock(sent={'/profile':1})
        env={k:'sentinel-token' for k in ('DHAN_SANDBOX_CLIENT_ID','DHAN_SANDBOX_ACCESS_TOKEN','DHAN_CLIENT_ID','DHAN_ACCESS_TOKEN')}
        sandbox=Mock(side_effect=DataError('sentinel-token'))
        with TemporaryDirectory() as folder:
            stages=run_broker(Path(folder),Mock(),environ=env,factory=Mock(return_value=wire),sandbox=sandbox,live=Mock(side_effect=AssertionError))
        self.assertNotIn('sentinel',json.dumps(stages))
        self.assertEqual(stages['live']['status'],'NOT_RUN')

    def test_pinned_origins_and_sequential_entitlement(self):
        env=dict(DHAN_SANDBOX_CLIENT_ID='sandbox-id',DHAN_SANDBOX_ACCESS_TOKEN='sandbox',
                 DHAN_CLIENT_ID='live-id',DHAN_ACCESS_TOKEN='live')
        called=[]
        def fake(environment,method,path,payload,headers):
            called.append((environment,path,headers['access-token']))
            if path=='/profile':
                return {'data':{'dataPlan':'Active'}}
            stamp=datetime.now(IST).timestamp()-86400
            return dict(timestamp=[stamp],open=[10],high=[11],low=[9],close=[10],volume=[1])
        def live(live,broker,cash_samples):
            self.assertTrue(live)
            self.assertFalse(broker.allow_renewal)
            broker.transport.request('GET','/profile')
            broker.transport.request('POST','/charts/intraday',{})
            return dict(smoke_checks_passed=True,checked_at='fixture',checks=[],status='OK')
        with TemporaryDirectory() as folder, patch.object(ProbeTransport,'send_to',staticmethod(fake)):
            stages=run_broker(Path(folder),Mock(),environ=env,live=live)
        self.assertEqual([x[0] for x in called],['sandbox','sandbox','live','live'])
        self.assertTrue(all(x[0]==x[2] for x in called))
        self.assertEqual(stages['live']['status'],'PASS')

    def test_probe_denies_renewal_orders_and_wrong_origin(self):
        with TemporaryDirectory() as folder:
            wire=ProbeTransport(folder,('a','b'),'sandbox')
            for method,path in (('GET','/RenewToken'),('GET','/orders'),('POST','/orders'),('POST','https://api.dhan.co/v2/charts/intraday')):
                with self.assertRaises(ReadOnlyViolation):wire.request(method,path)
            self.assertEqual(wire.sent,{})
            self.assertEqual(wire.status()['requests'],{})

    def test_inactive_sandbox_plan_and_invalid_chart_remain_unverified(self):
        wire=Mock()
        wire.credentials.return_value=('sandbox-id','sandbox-token')
        wire.request.side_effect=[{'data':{'dataPlan':'Inactive'}}, {'data':{}}]
        sample=read_sandbox(wire,datetime.now(IST))
        self.assertEqual((sample['entitlement'],sample['reason'],sample['live_permitted']),('INACTIVE','INVALID_HISTORY',False))
        self.assertEqual(wire.request.call_count,2)

    def test_reports_fail_closed_and_do_not_overwrite_other_runs(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            first,report=run(root)
            second,bad=run(root,research=root/'missing.json',broker=True)
            self.assertNotEqual(first,second)
            self.assertEqual(json.loads(first.read_text())['overall'],'BLOCKED')
            self.assertEqual(bad['overall'],'FAIL')
            self.assertEqual(bad['components']['live']['status'],'NOT_RUN')
            self.assertFalse(report['production_promotion'])

    def test_sealed_registry_does_not_access_outcomes_or_model_fit(self):
        from insights.phase5_registry import prospective
        from insights.alpha.model_lab import code_hash
        frozen=dict(receipt='test',code_hash=code_hash(),holdout_start='2026-11-19',paper_start='2026-12-30',paper_end='2027-03-03')
        with patch('insights.phase5_registry.Registry') as reg, patch('insights.phase5_registry.decision') as decision:
            reg.return_value.records.return_value=[dict(body=frozen)]
            result=prospective(Path('.'),datetime(2026,12,9,10,tzinfo=IST))
            self.assertTrue(result['holdout_sealed'])
            reg.return_value.records.assert_called_once_with(('FROZEN',),limit=1)
            decision.assert_not_called()

    def test_gold_confusion_matrix_includes_missed_and_negative_bars(self):
        from datetime import timedelta
        from insights.phase5_gold import compare_gold
        times=[datetime(2026,11,18,10,tzinfo=IST)+timedelta(minutes=5*i) for i in range(4)]
        observed=dict(zip(times,[{'Hammer'},{'Hammer'},set(),set()]))
        data=dict(version='phase5-gold-v1',scope='all_pattern_names_at_labeled_closes',
                  report_id='fixture',reviewer='Independent analyst',blind_review=True,
                  annotated_at=times[-1].isoformat(),
                  labels=[dict(closed_at=t.isoformat(),patterns=['Hammer'] if i in (0,2) else []) for i,t in enumerate(times)])
        result=compare_gold(data,observed,'fixture',times[-1])['per_pattern']['Hammer']
        self.assertEqual([result[k] for k in ('tp','fp','fn','tn')],[1,1,1,1])
        self.assertEqual((result['precision'],result['recall'],result['f1']),(.5,.5,.5))
        with self.assertRaises(ValueError):compare_gold(data,observed,'different-report',times[-1])
        with self.assertRaises(ValueError):compare_gold(dict(data,labels=data['labels']*2),observed,'fixture',times[-1])

    def test_tampered_export_rejected_before_replay(self):
        with patch('insights.phase5_replay.inspect_report',return_value={'issues':{'hash':1}}), patch('insights.phase5_replay.scan') as scan:
            with self.assertRaises(ValueError):replay({})
            scan.assert_not_called()

    @unittest.skipIf(challengers.tree_library() is None,'Requires Phase 3 LightGBM')
    def test_full_deployed_prediction_identical_at_t_for_five_fixed_models(self):
        days,examples,rows=samples(62)
        models=challengers.fit_suite(rows,examples,days)
        self.assertEqual(set(models),set(challengers.TRIALS))
        held=session('2026-11-18')
        i=next(i for i,r in candidates(held.bars,held.rules['tick']) if i>=20 and r['direction']!='CONFLICT')
        clock=held.bars[i].closed_at
        self.assertLess(days[-1],held.day)
        for name,model in models.items():
            with self.subTest(name=name):
                expected=live_decision(held.bars[:i+1],'TEST',held.day,model,held.rules)
                self.assertIsNotNone(expected)
                self.assertEqual(live_decision(held.bars,'TEST',held.day,model,held.rules,asof=clock),expected)
