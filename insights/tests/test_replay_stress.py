import sqlite3
import tempfile
import unittest
from dataclasses import replace
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from insights.alpha.outcome_replay import LABELS, candidates, simulate
from insights.alpha.replay_stress import SCENARIOS, charged, metrics, remove_top, run_scenarios
from insights.alpha.report_benchmarks import run as benchmark
from insights.alpha.report_check import compare_exports, inspect_export
from insights.alpha.report_stress import run, saved
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.research import money
from insights.tests.test_outcome_replay import DAY
from insights.tests.test_research_benchmarks import create_stores, make_report, session


class StressMathTests(unittest.TestCase):
    def setUp(self):
        self.s = session(DAY)

    def test_default_reproduces_original_and_double_fees_reduces_net_and_r(self):
        base = self.s.replay['outcomes']
        analysis = run_scenarios([self.s])
        found = {r['key']:r for r in analysis['scenarios']}
        self.assertEqual(list(found),[s.key for s in SCENARIOS])
        normal, expensive = found['base'], found['double_fees']
        self.assertEqual(normal['net_inr'],self.s.replay['net_inr'])
        self.assertEqual(expensive['net_inr'],money(normal['net_inr']-normal['fees_inr']))
        self.assertLess(expensive['mean_net_r'],normal['mean_net_r'])
        fill = next(r for r in base if r['status']=='RESOLVED')
        self.assertEqual(charged(fill,2)['net_r'], fill['gross_r']-2*fill['fees_inr']/(abs(fill['entry']-fill['stop'])*100))
        self.assertIsNone(analysis['sessions'][0]['net_without_day_inr'])

    def test_delay_freezes_signal_atr_and_liquidity_skips_intervening_bar(self):
        s = self.s
        decision = [(i,r) for i,r in candidates(s.bars,s.rules['tick']) if i==37]
        def delayed(bars):
            return simulate(bars,s.rules,signals=decision,entry_delay_bars=1)['outcomes'][0]
        got = delayed(s.bars)
        self.assertEqual(got['start'],s.bars[39].time.isoformat())
        self.assertEqual(got['known_at'],s.bars[37].closed_at.isoformat())
        skipped = replace(s.bars[38], high=5000, low=1, volume=10)
        self.assertEqual(delayed(s.bars[:38]+(skipped,)+s.bars[39:]),got)
        late = [(68,dict(decision[0][1],known_at=s.bars[68].closed_at.isoformat()))]
        self.assertEqual(simulate(s.bars,s.rules,signals=late,entry_delay_bars=1)['counts'],{'AFTER_ENTRY_WINDOW':1})
        overlap = decision+[(38,dict(decision[0][1],known_at=s.bars[38].closed_at.isoformat()))]
        self.assertEqual(simulate(s.bars,s.rules,signals=overlap,entry_delay_bars=1)['outcomes'][1]['status'],'POSITION_OVERLAP')

    def test_slippage_reruns_fill_checks_and_capacity_respects_board_lots(self):
        s=self.s
        signal=[(40,dict(known_at=s.bars[40].closed_at.isoformat(),direction='BUY',patterns=['Example'],rule_score=80))]
        # One adverse tick is supported, a larger impact exceeds the observed high.
        fill=replace(s.bars[41],high=100.1)
        bars=s.bars[:41]+(fill,)+s.bars[42:]
        default=simulate(bars,s.rules,signals=signal)['outcomes'][0]
        self.assertEqual(default['status'],'RESOLVED')
        stronger=replace(LABELS,base_slippage_bps=24)
        self.assertEqual(simulate(bars,s.rules,signals=signal,config=stronger)['counts'],{'UNSUPPORTED_FILL':1})
        self.assertEqual(simulate(bars,s.rules,signals=signal,quantity=5000)['counts'],{'REJECTED_CAPACITY':1})
        odd=replace(s,rules=dict(s.rules,lot=100))
        smaller=next(r for r in run_scenarios([odd])['scenarios'] if r['key']=='shares_50')
        self.assertEqual((smaller['status'],smaller['affected_dates']),('LOT_INCOMPATIBLE',[DAY]))
        self.assertNotIn('net_inr',smaller)

    def test_incomplete_day_withholds_totals_and_top_trade_rank(self):
        s=self.s
        flat=replace(s.bars[38],open=100,high=100,low=100,close=100)
        bars=s.bars[:38]+(flat,)+s.bars[39:]
        replay=simulate(bars,s.rules)
        result=run_scenarios([replace(s,bars=bars,replay=replay)])
        base=result['scenarios'][0]
        self.assertEqual(base['status'],'PARTIAL')
        for k in ('net_inr','gross_inr','mean_net_r','max_drawdown_inr'):
            self.assertIsNone(base[k])
        self.assertEqual(result['top_five_percent']['status'],'UNAVAILABLE')
        self.assertIn('UNSUPPORTED_FILL',base['counts'])

    def test_loss_concentration_drawdown_and_ties(self):
        fill=next(r for r in self.s.replay['outcomes'] if r['status']=='RESOLVED')
        rows=[dict(fill,net_r=x,net_inr=10*x,gross_inr=10*x+1,fees_inr=1,known_at=str(i).zfill(2))
              for i,x in enumerate([2,-3,2,-5])]
        out=remove_top(rows)
        self.assertEqual((out['removed_times'],out['net_inr'],out['trades']),(['00'],-60,3))
        self.assertEqual(metrics(rows)['max_drawdown_inr'],60)
        self.assertEqual(remove_top(rows[:1])['net_inr'],0)
        self.assertEqual(remove_top([dict(rows[0],known_at=str(i)) for i in range(21)])['removed'],2)
        self.assertEqual(remove_top([])['status'],'UNAVAILABLE')

    def test_distinct_sessions_reconcile_and_replay_drift_is_rejected(self):
        periods=[self.s,session('2026-11-20')]
        result=run_scenarios(periods)
        daily=result['sessions']
        self.assertEqual(daily[0]['net_without_day_inr'],daily[1]['net_inr'])
        for groups in result['resolved_breakdowns'].values():
            self.assertAlmostEqual(sum(r['net_inr'] for r in groups),result['scenarios'][0]['net_inr'])
        with self.assertRaisesRegex(ValueError,'chronological'):
            run_scenarios(periods[::-1])
        with self.assertRaisesRegex(ValueError,'differ'):
            run_scenarios([replace(self.s,replay={'outcomes':[]})])


class StressStoreTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        base=create_stores(root)
        self.rid=make_report(base,['2026-11-18','2026-11-19'],'2026-11-23','2026-11-24',7)
        self.bench=benchmark(self.rid,**base)
        self.kw={k:base[k] for k in ('reports','datasets','sessions','replays')}
        self.kw.update(comparisons=base['output'],output=EvidenceStore(root/'stress.sqlite'))

    def test_offline_idempotent_holdout_and_exact_download(self):
        key=self.bench['receipt_id']
        with patch('insights.alpha.report_benchmarks.download',side_effect=AssertionError):
            result=run(self.rid,key,**self.kw)
            self.assertEqual(result,run(self.rid,key,**self.kw))
            with patch('insights.alpha.report_stress.run_scenarios',side_effect=AssertionError):
                export=saved(self.rid,result['receipt_id'],**self.kw)
        self.assertEqual(export['stress_report'],result)
        self.assertFalse(export['inputs_changed'] or result['holdout_evaluated'] or result['training_allowed'])
        self.assertEqual(inspect_export(export)['result'],'CONSISTENT_RECEIPTS')
        parent=dict(export_type='RESEARCH_BENCHMARK',comparison=self.bench)
        self.assertEqual(compare_exports(parent,export)['comparison'],'MATCHING_BENCHMARK')
        with closing(sqlite3.connect(self.kw['output'].path)) as db:
            self.assertEqual(db.execute('select count(*) from checks').fetchone()[0],1)
        broken=dict(export,stress_report=dict(result,ticker='Other'))
        self.assertEqual(inspect_export(broken)['result'],'REVIEW')
        with self.assertRaisesRegex(ValueError,'not found'):
            self.kw['output'].read_receipt('f'*64,result['receipt_id'])

    def test_stale_snapshot_evidence_and_changed_reservations(self):
        key=self.bench['receipt_id']
        result=run(self.rid,key,**self.kw)
        self.kw['reports'].reserve(self._overlapping_snapshot(),'2026-11-19T00:00:00+05:30')
        self.assertTrue(saved(self.rid,**self.kw)['inputs_changed'])
        with patch('insights.alpha.report_stress.run_scenarios',side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,'inputs changed'):run(self.rid,key,**self.kw)
        self.assertEqual(self.kw['output'].latest(self.rid)[0],result)

    def _overlapping_snapshot(self):
        data=self.kw['datasets'].read(self.bench['dataset_id'])
        return self.kw['datasets'].save(dict(data,manifest=dict(data['manifest'],requested_days=8)))['dataset_id']

    def test_exact_export_survives_replacement_and_flags_stale_reference(self):
        first=run(self.rid,self.bench['receipt_id'],**self.kw)
        changed={k:v for k,v in self.bench.items() if k!='receipt_id'}
        changed['nifty']=dict(changed['nifty'],note='New index evidence')
        second=self.kw['comparisons'].save(changed)
        with self.assertRaisesRegex(ValueError,'current saved benchmark'):
            run(self.rid,self.bench['receipt_id'],**self.kw)
        other=run(self.rid,second['receipt_id'],**self.kw)
        self.assertNotEqual(other['receipt_id'], first['receipt_id'])
        current=saved(self.rid,**self.kw)
        old=saved(self.rid,first['receipt_id'],**self.kw)
        self.assertEqual(old['stress_report'],first)
        self.assertTrue(old['inputs_changed'])
        self.assertEqual(compare_exports(dict(export_type='RESEARCH_BENCHMARK',comparison=self.bench),current)['comparison'],'MISMATCHED_BENCHMARK')

    def test_changed_replay_or_disagreeing_benchmark_blocks_all_results(self):
        changed={k:v for k,v in self.bench.items() if k!='receipt_id'}
        changed['rule']=dict(changed['rule'],net_inr=3.14)
        key=self.kw['comparisons'].save(changed)['receipt_id']
        with self.assertRaisesRegex(ValueError,'benchmark totals'):run(self.rid,key,**self.kw)
        old=self.kw['sessions'].latest(self.rid)[0]
        self.kw['sessions'].save({**{k:v for k,v in old.items() if k!='receipt_id'},'source_change':True})
        with self.assertRaisesRegex(ValueError,'inputs changed'):run(self.rid,key,**self.kw)
        self.assertFalse(self.kw['output'].path.exists())

    def test_changed_inputs_during_evaluation_are_not_persisted(self):
        def reserve_while_running(periods):
            result=run_scenarios(periods)
            self.kw['reports'].reserve(self._overlapping_snapshot(),'2026-11-18T00:00:00+05:30')
            return result
        with patch('insights.alpha.report_stress.run_scenarios',side_effect=reserve_while_running):
            with self.assertRaisesRegex(ValueError,'during the calculation'):
                run(self.rid,self.bench['receipt_id'],**self.kw)
        self.assertFalse(self.kw['output'].path.exists())

    def test_local_api_validates_receipt_and_has_no_automatic_work(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client()
        url='/api/v1/market-insights/research/report/'+self.rid+'/stress'
        key=self.bench['receipt_id']
        with (patch('insights.alpha.report_stress.run',return_value={'status':'STRESS_TEST_SAVED'}) as action,
              patch('insights.alpha.report_stress.saved',return_value={'stress_report':None}) as read):
            self.assertEqual(client.get(url).status_code,200)
            read.assert_called_once_with(self.rid,None)
            action.assert_not_called()
            self.assertEqual(client.get(url+'?receipt=bad').status_code,400)
            for body in ({},{'benchmark_id':key,'shares':15},{'benchmark_id':13}):
                self.assertEqual(client.post(url,json=body).status_code,400)
            good={'benchmark_id':key}
            self.assertEqual(client.post(url,json=good,headers={'Origin':'https://example.com'}).status_code,403)
            self.assertEqual(client.post(url.replace(self.rid,'bad'),json=good).status_code,400)
            action.side_effect=ValueError('Benchmark changed')
            self.assertEqual(client.post(url,json=good).status_code,400)
            action.side_effect=None
            self.assertEqual(client.post(url,json=good).status_code,200)
            self.assertEqual(client.get(url+'?receipt='+key).status_code,200)
            read.assert_called_with(self.rid,key)
