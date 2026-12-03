from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import unittest
from unittest.mock import Mock,patch

import pandas as pd
from insights.alpha import probability_validation as prob
from insights.alpha.benchmark_strategies import EMBARGO
from insights.alpha.multi_validation import LEGACY_VERSION, VERSION
from insights.alpha.readiness import timestamp
from insights.alpha.report_check import inspect_export, inspect_probability
from insights.alpha.validation_reports import capture_like, catalog, previous_window
from insights.alpha.workbench import digest, prepare_saved
from insights.tests.test_multi_validation import DAYS,SECOND
from insights.tests.test_research_benchmarks import IDENTITY,create_stores,daily_data,make_report,session


def example_days(number=29):
    """Synthetic dated decisions with two stocks per market date and varying outcomes."""
    days=[]
    q=date(2026,7,1)
    while len(days)<number:
        if q.weekday()<5:
            d=q.isoformat()
            opening=timestamp(d+'T09:15:00+05:30')
            attempts=[]
            for i in range(8):
                instrument=SECOND if i%2 else IDENTITY
                x=(len(days)*8+i)%11-5
                gain=x+(1 if i%3 else -3)
                t=opening+timedelta(minutes=120+5*(i//2))
                value=float(gain)/4
                attempts.append(prob.Attempt(instrument['isin'],instrument['ticker'],'BUY',t,
                    (x/4,i%2,len(days)%3), 'RESOLVED',t+timedelta(minutes=5),value))
            days.append(prob.TradingDay(d,opening,opening+timedelta(hours=6),tuple(attempts)))
        q+=timedelta(days=1)
    return days


def record_for(days):
    return dict(by_date=[dict(date=d.date,trades=sum(a.net_r is not None for a in d.attempts),
                              unresolved=sum(a.net_r is None for a in d.attempts)) for d in days],
                session_sources=[dict(date=d.date,isin=isin) for d in days for isin in {a.isin for a in d.attempts}])


class ProbabilityTests(unittest.TestCase):
    def test_stage_gates_and_no_fit_on_short_or_one_class_history(self):
        days=example_days()
        for subset,need in ((days[:2],'NEED_MODEL'),(days[:6],'NEED_CALIBRATION')):
            with patch.object(prob,'fit_logistic') as fit:
                report=prob.diagnose(subset)
                self.assertEqual(report['status'],need)
                self.assertIsNone(report['metrics']);fit.assert_not_called()
                inspect_probability(report,record_for(subset))
        one_class=[replace(d,attempts=tuple(replace(a,net_r=0.) for a in d.attempts)) for d in days]
        with patch.object(prob,'fit_logistic') as fit:
            self.assertEqual(prob.diagnose(one_class)['status'],'NEED_MODEL');fit.assert_not_called()
        middle=prob.diagnose(days[:13])
        self.assertEqual(middle['status'],'NEED_REFERENCE')
        self.assertIsNone(middle['limits'])
        inspect_probability(middle,record_for(days[:13]))

    def test_frozen_fit_embargo_unique_dates_and_untouched_future(self):
        days=example_days()
        with patch.object(prob,'fit_logistic',wraps=prob.fit_logistic) as fit:
            report=prob.diagnose(days)
        fit.assert_called_once()
        self.assertEqual(report['status'],'EVALUATED')
        groups=report['stages']
        for a,b in zip(prob.STAGES,prob.STAGES[1:]):
            self.assertLess(timestamp(groups[a]['last_close'])+EMBARGO,timestamp(groups[b]['first_open']))
        self.assertEqual(len(fit.call_args.args[0]),groups['model']['resolved'])
        self.assertTrue(all(e.known_at.date().isoformat() in groups['model']['dates'] for e in fit.call_args.args[0]))
        self.assertEqual((report['limits']['dates'],report['limits']['rank']),(9,9))
        self.assertEqual(len(report['metrics']['reliability']),5)
        self.assertEqual(report['metrics']['resolved'],sum(b['count'] for b in report['metrics']['reliability']))
        inspect_probability(report,record_for(days))
        modified=[replace(d,attempts=tuple(replace(a,net_r=-10.) for a in d.attempts)) if d.date in groups['test']['dates']
                  else d for d in days]
        other=prob.diagnose(modified)
        self.assertEqual((report['limits'],report['parameters']),(other['limits'],other['parameters']))
        def as_issued(rows):
            return [{k:v for k,v in r.items() if k not in ('end','observed_net_r','status')} for r in rows]
        self.assertEqual(as_issued(report['predictions']),as_issued(other['predictions']))
        self.assertNotEqual(report['metrics']['errors'],other['metrics']['errors'])
        shorter=prob.diagnose(days[:-2])
        self.assertEqual(shorter['predictions'],report['predictions'][:len(shorter['predictions'])])

    def test_uncertain_and_empty_days_are_visible(self):
        days=example_days()
        original=prob.diagnose(days)
        ref=original['stages']['reference']['dates'][0]
        test=original['stages']['test']['dates'][-1]
        changed=[replace(d,attempts=(replace(d.attempts[0],net_r=None,end=None,status='UNSUPPORTED_FILL'),*d.attempts[1:]))
                 if d.date in (ref,test) else d for d in days]
        report=prob.diagnose(changed)
        self.assertEqual(report['limits']['class_cutoff'],1.)
        self.assertIsNone(report['limits']['net_r_radius'])
        self.assertTrue(all(r['low_r'] is None and len(r['outcome_set'])==2 for r in report['predictions']))
        self.assertEqual(report['metrics']['unresolved'],1)
        self.assertEqual(report['metrics']['complete_dates'],len(report['stages']['test']['dates'])-1)
        inspect_probability(report,record_for(changed))
        empty=[replace(d,attempts=()) if d.date in original['stages']['test']['dates'] else d for d in days]
        report=prob.diagnose(empty)
        self.assertEqual(report['status'],'NEED_TEST');self.assertIsNone(report['metrics'])
        inspect_probability(report,record_for(empty))

    def test_sigmoid_finite_rank_and_known_scoring(self):
        a,b=prob.fit_platt([(.5,i%3==0) for i in range(30)])
        self.assertAlmostEqual(prob._sigmoid(a*prob._logit(.5)+b),1/3,places=6)
        a,b=prob.fit_platt([(0.,False),(1.,True)]*12)
        self.assertTrue(0<=prob._sigmoid(a*prob._logit(0.)+b)<prob._sigmoid(a*prob._logit(1.)+b)<=1)
        scores=[dict(date=str(i),class_score=i/20,absolute_error_r=float(i)) for i in range(19)]
        self.assertEqual(prob.ranked_limits(scores)['net_r_radius'],17.)
        attempt=example_days(1)[0].attempts[0]
        def row(p,net):
            return prob.score_attempt('2026-07-01',replace(attempt,net_r=net),lambda _:(p,p,0.),
                                       dict(class_cutoff=.25,net_r_radius=1.))
        result=prob.evaluate([row(.8,1.),row(.2,-1.)],.5)
        self.assertAlmostEqual(result['errors']['calibrated']['brier'],.04)
        self.assertEqual(result['errors']['base_rate']['brier'],.25)
        self.assertAlmostEqual(result['calibration_error'],.2)
        self.assertEqual(result['class_date_coverage'],1.)
        self.assertEqual(row(.5,1.)['outcome_set'],[])

    def test_prefix_features_identities_and_decision_clock(self):
        s=session(DAYS[0])
        sampled=prob.observations({s.day:[(IDENTITY['isin'],s)]},{IDENTITY['isin']:'EXAMPLE'})[0]
        attempt=sampled.attempts[0]
        i=next(i for i,b in enumerate(s.bars) if b.closed_at==attempt.known)
        altered=replace(s,bars=s.bars[:i+1]+tuple(replace(b,volume=b.volume*10) for b in s.bars[i+1:]))
        other=prob.observations({s.day:[(IDENTITY['isin'],altered)]},{IDENTITY['isin']:'EXAMPLE'})[0]
        self.assertEqual(attempt.features,other.attempts[0].features)
        bad=deepcopy(s.replay)
        for row in bad['outcomes']:
            if row['status']=='RESOLVED':
                row['end']='2026-11-19T09:15:00+05:30';break
        with self.assertRaisesRegex(ValueError,'crosses'):
            prob.observations({s.day:[(IDENTITY['isin'],replace(s,replay=bad))]},{IDENTITY['isin']:'EXAMPLE'})

    def test_out_of_order_market_days_and_future_ends_are_rejected(self):
        first,second=example_days(2)
        with self.assertRaisesRegex(ValueError,'chronological'):
            prob.diagnose([second,first])
        bad=replace(first.attempts[0],end=second.close)
        with self.assertRaisesRegex(ValueError,'crosses'):
            prob.diagnose([replace(first,attempts=(bad,))])

    def test_checker_detects_resigned_misleading_outputs(self):
        days=example_days()
        report=prob.diagnose(days)
        for change in (
            lambda c:c['metrics']['errors']['calibrated'].update(brier=0.),
            lambda c:c['predictions'][0].update(probability=.1234),
            lambda c:c['limits'].update(rank=2),
            lambda c:c['stages']['test'].update(first_open=c['stages']['reference']['last_close']),
            lambda c:c['predictions'].append(c['predictions'][0])
        ):
            bad=deepcopy(report);change(bad)
            with self.assertRaises(ValueError):inspect_probability(bad,record_for(days))


class EarlierWindowTests(unittest.TestCase):
    def test_historical_cutoff_skips_weekend_holiday_and_exact_boundary(self):
        for cutoff,expected in [('2026-11-30T10:00:00+05:30','2026-11-20'),('2026-12-01T16:00:00+05:30','2026-11-23'),
                                ('2026-11-27T15:40:00+05:30','2026-11-19')]:
            end,holdout=previous_window(dict(as_of=cutoff,instrument=IDENTITY,requested_days=7))
            self.assertEqual(end.isoformat(),expected+'T15:40:00+05:30')
            self.assertEqual(holdout,expected+'T00:00:00+05:30')
            self.assertLess(end,timestamp(cutoff)-timedelta(days=7))

    def test_earlier_capture_checks_identity_and_reuses_saved_report_offline(self):
        with TemporaryDirectory() as td:
            stores=create_stores(Path(td))
            rid=make_report(stores,DAYS,'2026-11-23','2026-11-24',7)
            kw={k:stores[k] for k in ('reports','datasets')}
            service=Mock();service._job_lock=Lock();service._lookup.return_value=SECOND
            clock=timestamp('2026-12-03T09:00:00+05:30')
            with self.assertRaisesRegex(ValueError,'mapping'):capture_like(service,rid,None,clock,previous=True,**kw)
            service.broker.history.assert_not_called()
            service._lookup.return_value=IDENTITY
            rows=daily_data('2026-11-16')+daily_data('2026-11-17')+daily_data('2026-11-19')
            service.broker.history.return_value=pd.DataFrame(rows).set_index(pd.to_datetime([r['time'] for r in rows]))
            earlier=capture_like(service,rid,None,clock,previous=True,**kw)
            service.broker.history.assert_called_once_with(IDENTITY,timestamp('2026-11-17T15:40:00+05:30'),minutes=5,lookback_days=14)
            self.assertEqual(earlier['valid_rows'],144)
            self.assertEqual(earlier['holdout_start'],'2026-11-17T00:00:00+05:30')
            result=prepare_saved(service,earlier['dataset_id'],earlier['holdout_start'],kw['datasets'],kw['reports'])
            again=capture_like(service,rid,None,clock,previous=True,**kw)
            self.assertEqual(again['existing_report_id'],result['report_id'])
            self.assertEqual(service.broker.history.call_count,1)
            self.assertFalse(service._job_lock.locked())

    def test_saved_legacy_and_new_versions_accessible_without_fit(self):
        from insights.tests.test_multi_validation import StoredValidation
        source=StoredValidation()
        source.setUp()
        self.addCleanup(source.doCleanups)
        option,_=source.source()
        fresh=source.check.run([option])
        legacy={k:v for k,v in fresh.items() if k not in ('receipt_id','probability_check')}
        legacy=source.check.output.save(dict(legacy,version=LEGACY_VERSION))
        self.assertEqual(fresh['version'],VERSION)
        with patch.object(prob,'fit_logistic') as fit:
            for saved in (legacy,fresh):
                exported=source.check.saved(saved['report_id'],saved['receipt_id'])
                self.assertFalse(exported['inputs_changed'])
                self.assertEqual(inspect_export(exported)['issues'],{})
            fit.assert_not_called()
        found=catalog(reports=source.check.reports,stresses=source.stresses,output=source.check.output)
        self.assertEqual({r['receipt_id'] for r in found['saved']},{legacy['receipt_id'],fresh['receipt_id']})
        bad=deepcopy(fresh);bad['probability_check']['stages']['model']['resolved']+=1
        bad['receipt_id']=digest({k:v for k,v in bad.items() if k!='receipt_id'})
        self.assertTrue(inspect_export({'export_type':'MULTI_STOCK_VALIDATION','validation':bad})['issues'])
