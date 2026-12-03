import copy
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from unittest.mock import Mock, patch

import pandas as pd
from insights.alpha import report_benchmarks, report_stress
from insights.alpha.baselines import fit_logistic
from insights.alpha.multi_validation import Member, analyse, combine, forward_validation
from insights.alpha.readiness import timestamp
from insights.alpha.report_check import compare_exports, inspect_export
from insights.alpha.research import Sample, uniqueness_weights
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.validation_api import ValidationBusy, ValidationJobs
from insights.alpha.validation_reports import ValidationReports, capture_like, catalog, selection
from insights.alpha.workbench import digest
from insights.tests.test_research_benchmarks import IDENTITY, create_stores, daily_data, make_report, session

DAYS = ['2026-11-18','2026-11-19','2026-11-20']
SECOND = dict(IDENTITY,ticker='SECOND',symbol='SECOND',isin='INE222A01022',id='200')


class StoredValidation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.base = create_stores(root)
        self.stresses = EvidenceStore(root/'stress.sqlite')
        self.check = ValidationReports(**{k:self.base[k] for k in ('datasets','reports','sessions','replays')},
            comparisons=self.base['output'],stresses=self.stresses,output=EvidenceStore(root/'study.sqlite'))

    def source(self,identity=IDENTITY,days=DAYS,length=7):
        with patch('insights.tests.test_research_benchmarks.IDENTITY',identity):
            rid = make_report(self.base,list(days),'2026-11-23','2026-11-24',length)
        benchmark = report_benchmarks.run(rid,**self.base)
        stress = report_stress.run(rid,benchmark['receipt_id'],
            **{k:self.base[k] for k in ('datasets','reports','sessions','replays')},
            comparisons=self.base['output'],output=self.stresses)
        return dict(report_id=rid,stress_id=stress['receipt_id']),stress

    def test_single_stock_report_hash_exact_reopen_and_export_check(self):
        first,stress = self.source()
        record = self.check.run([first])
        self.assertEqual(record['scope'],'SINGLE_STOCK')
        self.assertEqual(record['unique_dates'],3)
        self.assertEqual(record['pooled']['net_inr'],stress['scenarios'][0]['net_inr'])
        self.assertIsNone(record['by_stock'][0]['net_without_stock_inr'])
        self.assertEqual(record,self.check.run([first]))
        with patch('insights.alpha.multi_validation.fit_logistic') as fit,patch('insights.alpha.report_benchmarks.download') as fetch:
            saved = self.check.saved(record['report_id'],record['receipt_id'])
            catalogued = catalog(reports=self.check.reports,stresses=self.stresses,output=self.check.output)
            self.assertEqual(catalogued['saved'][0]['receipt_id'],record['receipt_id'])
            self.assertEqual(catalogued['reports'][0]['stress_id'],first['stress_id'])
            fit.assert_not_called()
            fetch.assert_not_called()
        self.assertFalse(saved['inputs_changed'])
        self.assertEqual(inspect_export(saved)['result'],'CONSISTENT_RECEIPTS')
        source = dict(export_type='REPLAY_STRESS_TEST',stress_report=stress)
        self.assertEqual(compare_exports(source,saved)['comparison'],'MATCHING_STRESS_SOURCE')
        other,other_stress = self.source(SECOND)
        self.assertEqual(compare_exports(saved,dict(source,stress_report=other_stress))['comparison'],'STRESS_SOURCE_NOT_IN_VALIDATION')
        changed = copy.deepcopy(saved)
        changed['validation']['members'][0]['used_days'].append('2026-11-23')
        changed['validation']['receipt_id'] = digest({k:v for k,v in changed['validation'].items() if k!='receipt_id'})
        self.assertIn('Source sessions disagree with holdout dates',inspect_export(changed)['issues'])

    def test_multi_stock_dates_aggregation_and_duplicate_security(self):
        first,stress = self.source()
        second,_ = self.source(SECOND)
        overlap,_ = self.source(length=8)
        found = self.check.run([second,overlap,first])
        self.assertEqual((found['unique_dates'],found['stock_sessions'],found['securities']),(3,6,2))
        self.assertEqual(found['duplicate_stock_sessions_removed'],3)
        self.assertEqual(found['pooled']['trades'],2*stress['scenarios'][0]['trades'])
        self.assertAlmostEqual(found['pooled']['net_inr'],2*stress['scenarios'][0]['net_inr'])
        for stock in found['by_stock']:
            self.assertEqual(stock['net_without_stock_inr'],stress['scenarios'][0]['net_inr'])
        self.assertEqual(found,self.check.run([first,second,overlap]))
        self.assertEqual(inspect_export(self.check.saved(found['report_id'],found['receipt_id']))['issues'],{})
        earlier=session(DAYS[0])
        revised=replace(earlier,bars=(replace(earlier.bars[0],volume=1),)+earlier.bars[1:])
        with self.assertRaisesRegex(ValueError,'Conflicting candles'):
            analyse([Member(stress,[earlier]),Member(stress,[revised])])

    def test_reserved_dates_across_other_equities_and_stale_source(self):
        first,stress = self.source()
        old = self.check.run([first])
        with patch('insights.tests.test_research_benchmarks.IDENTITY',SECOND):
            make_report(self.base,['2026-11-16'],'2026-11-19','2026-11-19',6)
        self.assertTrue(self.check.saved(old['report_id'],old['receipt_id'])['inputs_changed'])
        with patch('insights.alpha.validation_reports.collect',wraps=report_benchmarks.collect) as replay:
            filtered = self.check.run([first])
        self.assertEqual(replay.call_args.args[0].days,[DAYS[0],DAYS[-1]])
        self.assertEqual(list(filtered['protected_dates']),[DAYS[1]])
        self.assertEqual(filtered['unique_dates'],2)
        self.assertNotEqual(filtered['receipt_id'],old['receipt_id'])
        self.assertEqual(inspect_export(self.check.saved(filtered['report_id'],filtered['receipt_id']))['issues'],{})
        changed={k:v for k,v in stress.items() if k!='receipt_id'}
        self.stresses.save(dict(changed,revision_note='test'))
        with self.assertRaisesRegex(ValueError,'inputs changed'):
            self.check.run([first])

    def test_template_uses_original_cutoff_and_rejects_non_cash_lookup(self):
        first,_ = self.source()
        svc=Mock();svc._job_lock=Lock();svc._lookup.return_value=SECOND
        candles = daily_data(DAYS[0])+daily_data('2026-11-23')+daily_data('2026-12-01')
        svc.broker.history.return_value=pd.DataFrame(candles).set_index(pd.to_datetime([r['time'] for r in candles]))
        now=timestamp('2026-12-02T10:00:00+05:30')
        args=dict(datasets=self.check.datasets,reports=self.check.reports)
        out=capture_like(svc,first['report_id'],'SECOND',now,**args)
        svc.broker.history.assert_called_once_with(SECOND,timestamp('2026-11-24T16:00:00+05:30'),minutes=5,lookback_days=7)
        self.assertIsNone(out['existing_report_id'])
        self.assertEqual(out['holdout_start'],'2026-11-23T00:00:00+05:30')
        self.assertEqual(out['valid_rows'],144)
        from insights.alpha.workbench import prepare_saved
        ready=prepare_saved(svc,out['dataset_id'],out['holdout_start'],self.check.datasets,self.check.reports)
        self.assertEqual(capture_like(svc,first['report_id'],'SECOND',now,**args)['existing_report_id'],ready['report_id'])
        svc.broker.history.reset_mock()
        svc._lookup.return_value={'instrument':'INDEX','segment':'IDX_I'}
        with self.assertRaisesRegex(ValueError,'NSE cash equity'):capture_like(svc,first['report_id'],'OTHER',now,**args)
        self.assertFalse(svc._job_lock.locked());svc.broker.history.assert_not_called()


class ValidationMath(unittest.TestCase):
    def test_complete_and_unresolved_trade_weighting(self):
        a=dict(trades=2,unresolved=0,net_inr=-15,fees_inr=4,mean_net_r=-1)
        b=dict(trades=4,unresolved=0,net_inr=25,fees_inr=6,mean_net_r=1)
        combined=combine([a,b])
        self.assertEqual((combined['net_inr'],combined['fees_on_resolved_inr']),(10,10))
        self.assertAlmostEqual(combined['mean_net_r'],1/3)
        for extra in (dict(b,unresolved=1,net_inr=None),{'status':'LOT_INCOMPATIBLE'}):
            self.assertIsNone(combine([a,extra])['net_inr'])
            self.assertIsNone(combine([a,extra])['mean_net_r'])

    def test_walk_forward_shared_dates_purge_and_future_invariance(self):
        def labelled(day):
            prior=session(day)
            rows=[]
            for i in range(24,48):
                ret=1 if i%2 else -1
                rows.append(dict(status='RESOLVED',known_at=prior.bars[i].closed_at.isoformat(),
                    end=prior.bars[i+1].closed_at.isoformat(),direction='BUY' if ret>0 else 'SELL',
                    patterns=['Example'],rule_score=80,net_r=ret,net_inr=ret*10,fees_inr=1))
            return replace(prior,replay={'outcomes':[*rows,{'status':'UNSUPPORTED_FILL'}]})
        dates=['2026-11-02','2026-11-03','2026-11-04','2026-11-05','2026-11-06','2026-11-09','2026-11-10','2026-11-11']
        data={d:[(isin,labelled(d)) for isin in ('INE111A01012','INE222A01022')] for d in dates}
        with patch('insights.alpha.multi_validation.fit_logistic',wraps=fit_logistic) as fit:
            result=forward_validation(data,lambda m:None)
        self.assertEqual([f['test_days'] for f in result['folds']],[dates[2:7],dates[7:]])
        first=result['folds'][0]
        self.assertEqual((first['earlier']['resolved'],first['earlier']['securities'],first['earlier']['unresolved_excluded']),(48,2,2))
        for call,fold in zip(fit.call_args_list,result['folds']):
            events=call.args[0]
            self.assertEqual(len({e.signal_id for e in events}),len(events))
            self.assertTrue(all(e.end<timestamp(fold['test_start'])-timedelta(days=1) for e in events))
        self.assertIsNone(first['rules']['net_inr'])
        data[dates[-1]]=[(SECOND['isin'],session(dates[-1]))]
        self.assertEqual(first,forward_validation(data,lambda m:None)['folds'][0])

    def test_uniqueness_sweep_matches_interval_definition(self):
        start=timestamp('2026-11-02T09:30:00+05:30')
        intervals=[(0,20),(0,20),(10,20),(10,45),(20,40),(100,125)]
        minute=lambda n:start+timedelta(minutes=n)
        rows=[Sample(minute(a),minute(b)) for a,b in intervals]
        weights=uniqueness_weights(rows,minute(130),30)
        for (a,b),weight in zip(intervals,weights):
            uniqueness=sum(1/sum(lo<=i<hi for lo,hi in intervals) for i in range(a,b))/(b-a)
            self.assertAlmostEqual(weight,uniqueness*.5**((130-b)/(1440*30)),places=12)

    def test_busy_worker_recovers_and_pins_selection(self):
        started,release=Event(),Event()
        first=[dict(report_id='a'*64,stress_id='b'*64)]
        def work(items,progress):
            progress('Reading saved replays')
            started.set()
            release.wait(3)
            return dict(report_id='c'*64,receipt_id='d'*64)
        jobs=ValidationJobs(work)
        job=jobs.submit(first);self.assertTrue(started.wait(2))
        try:
            self.assertEqual(jobs.current()['job_id'],jobs.submit(first)['job_id'])
            with self.assertRaises(ValidationBusy):jobs.submit([dict(report_id='e'*64,stress_id='f'*64)])
        finally:release.set()
        until=monotonic()+3
        while jobs.get(job['job_id'])['status']=='RUNNING' and monotonic()<until:sleep(.01)
        self.assertEqual(jobs.get(job['job_id'])['status'],'READY')
        self.assertIsNone(jobs.current())
        for bad in ([*first,*first],[],[dict(first[0],seed=4)]):
            with self.assertRaises(ValueError):selection(bad)

    def test_validation_api_origin_and_saved_only(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client()
        root='/api/v1/market-insights/research/validation'
        with patch('insights.alpha.validation_reports.catalog',return_value={'reports':[],'saved':[]}) as inventory:
            self.assertEqual(client.get(root).json['reports'],[])
            inventory.assert_called_once()
        for body in ({'reports':[]},{'reports':[{'bars':[]}]},{'reports':[],'seed':3}):
            self.assertEqual(client.post(root,json=body).status_code,400)
        self.assertEqual(client.get(root,headers={'Origin':'https://example.com'}).status_code,403)
        self.assertEqual(client.get(root+'/jobs/unknown').status_code,404)
        self.assertEqual(client.post(root+'/capture',json={'report_id':'bad','symbol':'ONE'}).status_code,400)
