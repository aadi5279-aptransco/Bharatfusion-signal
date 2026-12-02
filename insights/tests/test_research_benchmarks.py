import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from unittest.mock import Mock, patch

import pandas as pd
from insights.alpha.benchmark_strategies import (ATTEMPTS, PATHS, Session, account, buy_and_hold, features,
    logistic_benchmark, middle_bounds, random_benchmark, random_entries, random_slots)
from insights.alpha.datasets import DatasetStore, capture
from insights.alpha.index_benchmark import index_url, nifty_reference, nifty_row
from insights.alpha.nse_evidence import SourceError, actions_url
from insights.alpha.outcome_replay import candidates, replay_bars, settings, simulate
from insights.alpha.readiness import timestamp
from insights.alpha.report_benchmarks import run, saved
from insights.alpha.report_check import inspect_export
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import WorkbenchStore
from insights.tests.test_outcome_replay import DAY, IDENTITY, RULES, session_rows


def index_file(day,opening=100,close=102):
    return ('Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\n'
            + f'Nifty 50,{day:%d-%m-%Y},{opening},110,90,{close}\n').encode()


def sources(url):
    if 'corporateActions' in url:
        return b'[]'
    from datetime import datetime
    day=datetime.strptime(url[-12:-4],'%d%m%Y').date()
    return index_file(day)


def daily_data(day):
    return [dict(b,time=b['time'].replace(DAY,day),closed_at=b['closed_at'].replace(DAY,day))
            for b in session_rows()]


def session(day):
    bars=replay_bars(daily_data(day),day,RULES,'15:15')
    return Session(day,bars,RULES,simulate(bars,RULES))


def create_stores(directory):
    return dict(reports=WorkbenchStore(directory/'reports.sqlite'),datasets=DatasetStore(directory/'datasets.sqlite'),
                sessions=EvidenceStore(directory/'sessions.sqlite'),replays=EvidenceStore(directory/'replays.sqlite'),
                output=EvidenceStore(directory/'bench.sqlite'),fetch=sources)


def make_report(stores, days, holdout, end, length, missing=(), restricted=()):
    symbol=dict(IDENTITY)
    rows=[r for day in days for r in daily_data(day)]
    # No held-out OHLCV is available. Any attempt to value that candle fails the test.
    rows.append({'time':holdout+'T09:15:00+05:30'})
    did=stores['datasets'].save({'manifest':dict(timeframe='5m',instrument=symbol,
                  as_of=end+'T16:00:00+05:30',requested_days=length),'rows':rows})['dataset_id']
    reserved=holdout+'T00:00:00+05:30'
    stores['reports'].reserve(did,reserved)
    rid=stores['reports'].save(dict(dataset_id=did,instrument=symbol,holdout_start=reserved,
        audit={'sessions':[dict(date=d,present=72,classification='OBSERVED_GRID_COMPLETE') for d in days+[holdout]]}))['report_id']
    for d in days:
        if d in missing:continue
        receipt=stores['sessions'].save(dict(report_id=rid,session_date=d,dataset_id=did,
            cash=dict(ticker=symbol['ticker'],isin=symbol['isin']),cas_master={'grid':{'regular_close_ist':'15:15'}}))
        result=session(d).replay
        if d in restricted:result=dict(status='REPLAY_BLOCKED',issues=['Trading suspended'])
        stores['replays'].save(dict(result,report_id=rid,dataset_id=did,session_date=d,session_receipt=receipt['receipt_id'],
            holdout_start=reserved,config=settings(),eligibility={'master':RULES}))
    return rid


class BenchmarkTests(unittest.TestCase):
    def test_index_requires_date_unique_identity_and_consistent_prices(self):
        d=date(2026,11,18)
        raw=index_file(d)
        result=nifty_row(raw,d)
        self.assertEqual((result['open'],result['close']),(100,102))
        for invalid in (raw.replace(b'18-11',b'17-11'),raw.replace(b'Nifty 50,',b'Nifty 50 TRI,'),
                        raw+raw.splitlines(keepends=True)[1],raw.replace(b',110,',b',98,'),b'not a CSV'):
            with self.assertRaises(SourceError):nifty_row(invalid,d)
        fetch=Mock(return_value=raw)
        self.assertAlmostEqual(nifty_reference(d,d,fetch)['return_pct'],2)
        fetch.assert_called_once_with(index_url(d))

    def test_random_clock_and_causal_features(self):
        day=session(DAY)
        slots=random_slots('INE111A01012',DAY,17)
        self.assertEqual(slots,random_slots('INE111A01012',DAY,17))
        self.assertEqual(len({i for i,_ in slots}),ATTEMPTS)
        self.assertTrue(all(22<=i<=68 for i,_ in slots))
        i,_=slots[0]
        # Future price corruption cannot enter a scheduled decision.
        poisoned=replace(day,bars=day.bars[:i+1]+(replace(day.bars[i+1],high=float('nan')),))
        self.assertEqual(list(random_entries(day,slots[:1])),list(random_entries(poisoned,slots[:1])))
        entry=next(r for _,r in candidates(day.bars,.1) if r['direction'] in ('BUY','SELL'))
        cutoff=next(i for i,b in enumerate(day.bars) if b.closed_at.isoformat()==entry['known_at'])
        point=features(day.bars[:cutoff+1],entry)
        self.assertEqual(point,features(day.bars[:cutoff+1],dict(entry,net_r=50,end='future')))

    def test_ambiguous_outcomes_dont_turn_into_zero_or_selected_path_medians(self):
        self.assertIsNone(account([{'status':'UNSUPPORTED_FILL'}])['net_inr'])
        self.assertEqual(account([])['net_inr'],0)
        self.assertEqual(middle_bounds(list(range(64)),64),[31.5,31.5])
        self.assertEqual(middle_bounds(list(range(63)),64),[30.5,31.5])
        self.assertEqual(middle_bounds([1]*10,64),[None,None])
        result=random_benchmark([session(DAY)],'INE111A01012')
        self.assertEqual(result['paths'],PATHS)
        self.assertEqual(result,random_benchmark([session(DAY)],'INE111A01012'))

    def test_buy_hold_uses_delivery_fees_and_supported_fills(self):
        windows=[session(DAY),session('2026-11-20')]
        # The second candle has room for an adversely rounded entry.
        found=buy_and_hold(windows,{'status':'NO_RECORD_RETURNED'})
        self.assertEqual(found['status'],'SIMULATED')
        self.assertEqual(found['entry']['time'][11:16],'09:20')
        self.assertEqual(found['exit']['time'][11:16],'15:05')
        self.assertEqual(found['exit']['charges']['dp'],12.50)
        self.assertAlmostEqual(found['gross_inr']-found['fees_inr'],found['net_inr'])
        self.assertEqual(buy_and_hold(windows[:1],{'status':'NO_RECORD_RETURNED'})['exit']['charges']['dp'],0)
        self.assertEqual(buy_and_hold(windows,{'status':'EX_DATE_REVIEW'})['status'],'UNAVAILABLE')

    def test_logistic_fit_only_receives_earlier_labels(self):
        evaluation=[session('2026-11-20')]
        self.assertEqual(logistic_benchmark([],evaluation)['status'],'EARLIER_REPORT_REQUIRED')
        prior=[session('2026-11-04'),session('2026-11-05')]
        self.assertEqual(logistic_benchmark(prior,evaluation)['status'],'MORE_REFERENCE_OUTCOMES_NEEDED')
        def labelled(s):
            rows=[]
            for i in range(24,48):
                b=s.bars[i]
                rows.append(dict(status='RESOLVED',known_at=b.closed_at.isoformat(),end=s.bars[i+1].closed_at.isoformat(),
                                 direction='BUY' if i%2 else 'SELL',patterns=['Example'],rule_score=80,net_r=1 if i%2 else -1))
            return replace(s,replay={'outcomes':rows})
        reference=[labelled(s) for s in prior]
        with patch('insights.alpha.benchmark_strategies.fit_logistic', wraps=__import__('insights.alpha.baselines',fromlist=['fit_logistic']).fit_logistic) as fitted:
            result=logistic_benchmark(reference+[labelled(session('2026-11-19'))],evaluation)
        self.assertEqual((result['status'],result['usable_labels']),('RESEARCH_FIT',48))
        self.assertTrue(all(e.end < evaluation[0].bars[0].time-timedelta(days=1) for e in fitted.call_args.args[0]))
        restricted=replace(prior[0],replay={'outcomes':[{'status':'PENDING'}]})
        self.assertEqual(logistic_benchmark([restricted],evaluation)['status'],'INCOMPLETE_REFERENCE_OUTCOMES')


class StoredBenchmarks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kw=create_stores(Path(tmp.name))
        self.rid=make_report(self.kw,['2026-11-18','2026-11-19','2026-11-20'],'2026-11-23','2026-11-24',7)

    def test_single_report_download_repeat_and_source_failure(self):
        first=run(self.rid,**self.kw)
        self.assertEqual(first['mode'],'SINGLE_REPORT_DIAGNOSTIC')
        self.assertEqual(run(self.rid,**self.kw),first)
        self.assertFalse(first['holdout_evaluated'] or first['promotion_allowed'])
        self.assertEqual(first['days'],['2026-11-18','2026-11-19','2026-11-20'])
        export=dict(export_type='RESEARCH_BENCHMARK',comparison=first)
        self.assertEqual(inspect_export(export)['result'],'CONSISTENT_RECEIPTS')
        self.assertEqual(inspect_export(dict(export,comparison=dict(first,ticker='Other')))['result'],'REVIEW')
        self.kw['fetch']=Mock(side_effect=SourceError('Unavailable'))
        missing=run(self.rid,**self.kw)
        self.assertEqual(missing['nifty']['status'],'UNAVAILABLE')
        self.assertEqual(missing['passive']['status'],'UNAVAILABLE')
        self.assertEqual(missing['rule'],first['rule'])

    def test_independent_pair_and_no_pooled_reference_trades(self):
        prior=make_report(self.kw,['2026-11-04','2026-11-05'],'2026-11-06','2026-11-06',4)
        result=run(self.rid,prior,**self.kw)
        self.assertEqual(result['mode'],'SEPARATE_HISTORICAL_PERIOD')
        self.assertEqual(result['reference_days'],['2026-11-04','2026-11-05'])
        self.assertEqual(result['rule'],run(self.rid,**self.kw)['rule'])
        self.assertEqual(result['logistic']['status'],'MORE_REFERENCE_OUTCOMES_NEEDED')
        self.assertIsNotNone(result['reference_rule'])

    def test_duplicate_overlap_third_party_holdout_and_wrong_side(self):
        other=make_report(self.kw,['2026-11-11'],'2026-11-12','2026-11-17',7)
        self.kw['fetch']=Mock()
        for a,b in ((self.rid,self.rid),(self.rid,other),(other,self.rid)):
            with self.assertRaises(ValueError):run(a,b,**self.kw)
        make_report(self.kw,['2026-11-16'],'2026-11-18','2026-11-18',4)
        with self.assertRaisesRegex(ValueError,'reserved holdout'):run(self.rid,**self.kw)
        self.kw['fetch'].assert_not_called()

    def test_missing_stale_or_blocked_sessions_are_not_silently_skipped(self):
        ref=make_report(self.kw,['2026-11-04','2026-11-05'],'2026-11-06','2026-11-06',4,
                        missing=['2026-11-05'],restricted=['2026-11-04'])
        self.kw['fetch']=Mock()
        found=run(self.rid,ref,**self.kw)
        self.assertEqual(found['needed'],[dict(report_id=ref,date='2026-11-05')])
        self.assertIn('suspended',found['issues'][0])
        self.assertNotIn('rule',found)
        old=self.kw['sessions'].latest(self.rid)[0]
        new=dict(old,comment='fresh input');new.pop('receipt_id')
        self.kw['sessions'].save(new)
        self.assertEqual(run(self.rid,**self.kw)['needed'],[dict(report_id=self.rid,date='2026-11-18')])
        self.kw['fetch'].assert_not_called()

    def test_reopen_offline_never_runs_fit_or_fetch(self):
        result=run(self.rid,**self.kw)
        module='insights.alpha.report_benchmarks.'
        with patch(module+'WorkbenchStore',return_value=self.kw['reports']),patch(module+'DatasetStore',return_value=self.kw['datasets']),patch(module+'replay_store',return_value=self.kw['replays']),patch(module+'benchmark_store',return_value=self.kw['output']),patch(module+'EvidenceStore',return_value=self.kw['sessions']),patch(module+'download') as fetch,patch(module+'logistic_benchmark') as fit:
            self.assertEqual(saved(self.rid)['comparison'],result)
            self.assertFalse(saved(self.rid)['inputs_changed'])
            fetch.assert_not_called()
            fit.assert_not_called()

    def test_historical_end_reaches_broker_and_excludes_future_candles(self):
        svc=Mock();svc._job_lock=Lock();svc._lookup.return_value=IDENTITY
        rows=daily_data('2026-11-05')+daily_data('2026-11-18')
        frame=pd.DataFrame(rows).set_index(pd.to_datetime([r['time'] for r in rows]))
        svc.broker.history.return_value=frame
        now=timestamp('2026-12-02T14:00:00+05:30')
        for bad in ('2026-12-03','2026-12-02','20261105','bad'):
            with self.assertRaises(ValueError):capture(svc,'EXAMPLE',3,now,self.kw['datasets'],end_date=bad)
        svc.broker.history.assert_not_called()
        result=capture(svc,'EXAMPLE',3,now,self.kw['datasets'],end_date='2026-11-06')
        self.assertEqual(result['valid_rows'],72)
        self.assertEqual(svc.broker.history.call_args.args[1],timestamp('2026-11-06T15:40:00+05:30'))

    def test_api_is_local_and_rejects_caller_supplied_samples(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client()
        url='/api/v1/market-insights/research/report/'+self.rid+'/benchmarks'
        with patch('insights.alpha.report_benchmarks.saved',return_value={'comparison':None,'references':[]}) as read,patch('insights.alpha.report_benchmarks.run',return_value={'status':'COMPARISON_SAVED'}) as evaluate:
            self.assertEqual(client.get(url).status_code,200)
            read.assert_called_once()
            evaluate.assert_not_called()
            self.assertEqual(client.post(url,json={'reference_report_id':None,'seed':2}).status_code,400)
            self.assertEqual(client.post(url,json={'reference_report_id':'bad'}).status_code,400)
            self.assertEqual(client.post(url,json={'reference_report_id':None},headers={'Origin':'https://example.com'}).status_code,403)
            self.assertEqual(client.post(url,json={'reference_report_id':None}).status_code,200)
