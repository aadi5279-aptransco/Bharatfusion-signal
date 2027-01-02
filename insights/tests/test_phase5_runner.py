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


class SealedYearTests(unittest.TestCase):
    """A changed input once nearly opened the sealed year again, on 13 December 2026."""
    def research(self, saved, data_hash='same'):
        from insights import phase5_history as history
        lab=history.lab
        report=dict(code_hash='code',data_hash=data_hash,patterns=[],weekly_patterns=[])
        held=dict(patterns=[],weekly_patterns=[],intraday_patterns={})
        with patch.multiple(lab,develop=Mock(return_value=(report,{})),stress=Mock(),pattern_stress=Mock(),gates=Mock(),record_development=Mock(),
                            saved_holdout=Mock(return_value=saved),approve_patterns=Mock(return_value=[]),experiment_count=Mock(return_value={})), \
             patch.object(lab,'holdout',return_value=held) as opened:
            try:
                history.research([],progress=lambda text:None)
                return opened.call_count,''
            except ValueError as exc:
                return opened.call_count,str(exc)

    def saved(self):
        from insights.phase5_history import lab
        return dict(identity=dict(code_hash='code',data_hash='same',start=lab.HOLDOUT_START,end=lab.HOLDOUT_END))

    def test_first_opening_and_a_repeat_of_the_same_study_are_allowed(self):
        self.assertEqual(self.research(None),(1,''))
        self.assertEqual(self.research(self.saved()),(1,''))

    def test_changed_data_stops_before_the_year_is_opened_again(self):
        calls,message=self.research(self.saved(),data_hash='other')
        self.assertEqual(calls,0)
        self.assertIn('saved price data',message)


class HistoryReportTests(unittest.TestCase):
    """A report may only say what was measured in the same run."""
    GOOD={k:dict(status='PASS') for k in ('simulated_day','data_quality','indicators','reference','golden','speed','selection','self_correction','history')}

    def report(self,measured,**options):
        with TemporaryDirectory() as folder, patch('insights.phase5_history.run',**measured) as ran, \
             patch('insights.phase5_check.scan_files',return_value=dict(status='PASS')):
            path,report=run(Path(folder),history=True,**options)
            self.assertEqual(json.loads(path.read_text()),json.loads(json.dumps(report)))
            return report,ran

    def test_perfect_history_cannot_replace_human_labels_live_tests_or_paper_trading(self):
        count=dict(total=90,model_trials=24,pattern_tests=66,holdout_openings=1)
        report,_=self.report(dict(return_value=dict(self.GOOD,research=dict(status='PASS',experiments=count))))
        got={k:v['status'] for k,v in report['components'].items()}
        for name in ('5.1 broker faults and quotas','5.2 pattern accuracy','5.3 paper-forward','5.4 release acceptance'):
            self.assertEqual(got[name],'BLOCKED',name)
        self.assertEqual(got['5.2 performance and soak'],'PASS')
        self.assertEqual(report['overall'],'BLOCKED')
        self.assertEqual(report['experiments'],count)
        self.assertIn('5.3 paper-forward',report['components']['5.4 release acceptance']['open_items'])
        self.assertFalse(report['production_promotion'])

    def test_unmeasured_stages_stay_blocked(self):
        report,ran=self.report(dict(return_value=dict(simulated_day=dict(status='PASS'))),soak=True)
        self.assertTrue(ran.call_args.kwargs['with_soak'])
        for name in ('5.1 market data quality','5.3 research pipeline','5.3 model selection','5.3 historical self-correction','5.2 performance and soak'):
            self.assertEqual(report['components'][name]['status'],'BLOCKED',name)

    def test_one_failed_stage_fails_the_report(self):
        report,_=self.report(dict(return_value=dict(self.GOOD,reference=dict(status='FAIL'),research=dict(status='PASS',experiments={}))))
        self.assertEqual(report['components']['5.2 pattern accuracy']['status'],'FAIL')
        self.assertEqual(report['components']['5.4 release acceptance']['status'],'FAIL')
        self.assertEqual(report['overall'],'FAIL')

    def test_a_stopped_stage_is_reported(self):
        report,_=self.report(dict(side_effect=AssertionError('Hold-out candles reached development')))
        self.assertEqual(report['overall'],'FAIL')
        self.assertIn('Hold-out candles',report['components']['saved_history_run']['error'])

    def test_golden_file_is_complete_and_holds_no_price(self):
        from hashlib import sha256
        from insights.phase5_history import GOLDEN
        from insights import phase5_swing
        saved=json.loads(GOLDEN.read_text('utf-8'))
        rows=saved['detections']
        self.assertGreaterEqual(len(rows),50)
        self.assertEqual(saved['sha256'],sha256(json.dumps(rows).encode()).hexdigest())
        for symbol,day,pattern,side in rows:
            self.assertTrue(saved['since']<=day<=saved['until'])
            self.assertIn(pattern,phase5_swing.catalogue())
            self.assertIn(side,('BUY','SELL'))


class ReferenceTests(unittest.TestCase):
    def test_second_definition_finds_its_shapes_and_a_locked_day_is_not_a_setup(self):
        from types import SimpleNamespace
        import numpy as np
        from insights.phase5_reference import range_reference
        high=np.array([110.,112,111,113,108,120,120,120],float)
        low=np.array([100.,101,100,102,104,118,120,110],float)
        found=range_reference(SimpleNamespace(high=high,low=low,atr=np.full(8,1.),tick=.05))
        self.assertEqual((found['NR4'][0][5],found['NR4'][1][5]),(108.,104.))
        self.assertTrue(np.isnan(found['NR4'][0][7]))      # The candle before it had no range at all.
        self.assertEqual((found['Inside Bar'][0][5],found['Inside Bar'][1][5]),(113.,102.))
