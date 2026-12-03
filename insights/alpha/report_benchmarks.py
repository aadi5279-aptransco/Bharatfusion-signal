"""Build a report-level comparison from dated evidence and existing pre-holdout replays."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from insights.alpha.benchmark_strategies import (ATTEMPTS, MIN_FIT, PATHS, VERSION, Session, account,
                                                 buy_and_hold, logistic_benchmark, random_benchmark)
from insights.alpha.datasets import DatasetStore
from insights.alpha.index_benchmark import nifty_reference
from insights.alpha.nse_evidence import actions_result, actions_url, download, source_result
from insights.alpha.outcome_replay import QUANTITY, replay_bars, settings
from insights.alpha.price_basis import research_days
from insights.alpha.readiness import timestamp
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.session_replay import replay_store
from insights.alpha.workbench import WorkbenchStore
from insights.config import ROOT


def benchmark_store():
    return EvidenceStore(ROOT/'research'/'benchmark_comparisons.sqlite')


@dataclass
class Window:
    report_id: str
    report: dict
    data: dict
    days: list
    clipped: list
    start: datetime
    end: datetime


def load_window(key, reports, datasets):
    report=reports.read(key)
    days=research_days(report)
    data=datasets.read(report['dataset_id'])
    manifest=data['manifest']
    if report['instrument']!=manifest['instrument'] or manifest['timeframe']!='5m':
        raise ValueError('Report and snapshot must identify the same five-minute cash equity.')
    end=timestamp(manifest['as_of'])
    start=end-timedelta(days=manifest['requested_days'])
    # Exclude a partial capture boundary by its clock, before inspecting any outcomes.
    clipped=[day for day in days if timestamp(day+'T09:15:00+05:30')<start]
    days=[day for day in days if day not in clipped]
    if not days:
        raise ValueError('This report contains no full research session before its holdout.')
    return Window(key,report,data,days,clipped,start,end)


def cached_inputs(report_id, store):
    return {row['session_date']:row for row in store.latest(report_id)}


def protect_dates(days, instrument, reports, datasets):
    reservations = reports.holdout_reservations()
    ends = datasets.capture_ends(instrument)
    for key,start in reservations.items():
        if key in ends:
            lo,hi=timestamp(start).date().isoformat(),timestamp(ends[key]).date().isoformat()
            if overlap:=next((day for day in days if lo<=day<=hi),None):
                raise ValueError('Research date '+overlap+' overlaps a reserved holdout for this security.')


def collect(w, sessions, replays, needed, issues, blocked=None):
    records=cached_inputs(w.report_id,sessions)
    saved=cached_inputs(w.report_id,replays)
    by_day=defaultdict(list)
    selected=set(w.days)
    for row in w.data['rows']:
        day=timestamp(row['time']).date().isoformat()
        if day in selected:
            by_day[day].append(row)
    result=[]
    identities=set()
    inputs={}
    for day in w.days:
        rec,run=records.get(day),saved.get(day)
        if (not run or run.get('status')=='REPLAY_COMPLETE' and run.get('config')!=settings(date.fromisoformat(day)) or run.get('dataset_id')!=w.report['dataset_id']
                or (run.get('session_receipt') and (not rec or run['session_receipt']!=rec['receipt_id']))):
            needed.append(dict(report_id=w.report_id,date=day))
            continue
        if run.get('status')!='REPLAY_COMPLETE':
            issues.append(day+' · '+(' '.join(run.get('issues',[])) or 'Historical replay blocked.'))
            if blocked is not None:
                blocked.append(dict(report_id=w.report_id,date=day))
            continue
        if (not rec or rec['dataset_id']!=w.report['dataset_id'] or rec['receipt_id']!=run.get('session_receipt')
                or run['holdout_start']!=w.report['holdout_start']):
            needed.append(dict(report_id=w.report_id,date=day))
            continue
        identity=rec['cash']
        identities.add((identity['ticker'],identity['isin']))
        rules=run['eligibility']['master']
        bars=replay_bars(by_day[day],day,rules,rec['cas_master']['grid']['regular_close_ist'])
        result.append(Session(day,bars,rules,run))
        inputs[day]={'replay':run['receipt_id'],'session':rec['receipt_id']}
    if len(identities)>1:
        issues.append('The verified ticker or ISIN changed within a report.')
    for session in w.report['audit']['sessions']:
        if (w.start <= timestamp(session['date']+'T09:15:00+05:30') < timestamp(w.report['holdout_start'])
                and session['classification'] in ('HOLIDAY_DATA_CONFLICT','NO_ROWS_CALENDAR_UNVERIFIED')):
            issues.append(session['date']+' · Exchange calendar or missing session needs review.')
    return result,inputs,next(iter(identities)) if len(identities)==1 else None


def run(report_id,reference_report_id=None,*,reports=None,datasets=None,sessions=None,replays=None,output=None,fetch=None):
    reports=reports or WorkbenchStore()
    datasets=datasets or DatasetStore()
    sessions=sessions or EvidenceStore()
    replays=replays or replay_store()
    output=output or benchmark_store()
    fetch=fetch or download
    evaluation=load_window(report_id,reports,datasets)
    earlier=None
    if reference_report_id is not None:
        if reference_report_id==report_id:
            raise ValueError('Select a different earlier report for the reference sample.')
        earlier=load_window(reference_report_id,reports,datasets)
        if (earlier.report['instrument']['id']!=evaluation.report['instrument']['id']
                or earlier.end>=evaluation.start or earlier.report['dataset_id']==evaluation.report['dataset_id']):
            raise ValueError('Use the same equity and two disjoint capture windows. The earlier snapshot must end before the later capture begins.')
    windows=[earlier,evaluation] if earlier else [evaluation]
    protect_dates([d for w in windows for d in w.days],evaluation.report['instrument'],reports,datasets)
    issues,needed,blocked=[],[],[]
    results=[collect(w,sessions,replays,needed,issues,blocked) for w in windows]
    bundle={w.report_id:group[1] for w,group in zip(windows,results)}
    target,_,identity=results[-1]
    if earlier and all(r[2] for r in results) and results[0][2]!=identity:
        issues.append('The dated security identities differ across the two reports.')
    if needed or issues:
        return dict(status='REPLAY_INPUTS_NEEDED' if needed else 'BLOCKED',needed=needed,issues=issues,blocked_replays=blocked,
                    promotion_allowed=False,holdout_evaluated=False)
    reference=results[0][0] if earlier else []
    ticker,isin=identity
    first,last=map(date.fromisoformat,(evaluation.days[0],evaluation.days[-1]))
    actions=source_result(actions_url(first,ticker,end=last),
                          lambda raw: actions_result(raw,first,ticker,isin,end=last),fetch)
    nifty=nifty_reference(first,last,fetch)
    passive=buy_and_hold(target,actions)
    rule=account(r for s in target for r in s.replay['outcomes'])
    comparator=random_benchmark(target,isin)
    logistic=logistic_benchmark(reference,target)
    notional=QUANTITY*target[0].bars[0].close
    for arm in (passive,rule,logistic):
        arm['return_pct']=100*arm['net_inr']/notional if arm.get('net_inr') is not None else None
    comparator['median_return_bounds_pct']=[None if v is None else v*100/notional for v in comparator['median_net_bounds_inr']]
    summary=dict(version=VERSION,status='COMPARISON_SAVED',report_id=report_id,dataset_id=evaluation.report['dataset_id'],
                 reference_report_id=reference_report_id,reference_dataset_id=earlier.report['dataset_id'] if earlier else None,
                 mode='SEPARATE_HISTORICAL_PERIOD' if earlier else 'SINGLE_REPORT_DIAGNOSTIC',
                 session_date=evaluation.days[-1],holdout_start=evaluation.report['holdout_start'],days=evaluation.days,
                 clipped_capture_dates=evaluation.clipped, reference_days=earlier.days if earlier else [],
                 reference_holdout_start=earlier.report['holdout_start'] if earlier else None,
                 reference_rule=account(r for s in reference for r in s.replay['outcomes']) if earlier else None,
                 input_receipts=bundle,ticker=ticker,isin=isin,reference_notional_inr=notional,
                 rule=rule,random=comparator,passive=passive,nifty=nifty,logistic=logistic,action_window=actions,
                 training_allowed=False,promotion_allowed=False,holdout_evaluated=False,
                 config=dict(random_paths=PATHS,attempts_per_day=ATTEMPTS,minimum_fit_labels=MIN_FIT),
                 sessions=[dict(date=s.day,**account(s.replay['outcomes'])) for s in target])
    return output.save(summary)


def inputs_changed(result, instrument, reports, datasets, sessions, replays):
    try:
        protect_dates(result['days']+result['reference_days'],instrument,reports,datasets)
    except ValueError:
        return True
    for key,days in result['input_receipts'].items():
        records=cached_inputs(key,sessions)
        outcomes=cached_inputs(key,replays)
        if any(outcomes.get(d,{}).get('receipt_id')!=ids['replay'] or
               records.get(d,{}).get('receipt_id')!=ids['session'] for d,ids in days.items()):
            return True
    return False


def saved(report_id, *, receipt_id=None):
    reports=WorkbenchStore()
    report=reports.read(report_id)
    store=benchmark_store()
    if receipt_id is None:
        results=store.latest(report_id)
        result=results[-1] if results else None
    else:
        result=store.read_receipt(report_id,receipt_id)
    changed=bool(result and inputs_changed(result,report['instrument'],reports,DatasetStore(),EvidenceStore(),replay_store()))
    options=[{'report_id':r['report_id'],'symbol':r['instrument']['symbol'],'holdout_start':r['holdout_start']}
             for r in reports.inventory() if r['report_id']!=report_id and
             r['instrument'].get('id')==report['instrument'].get('id') and r['holdout_start']<report['holdout_start']]
    return dict(export_type='RESEARCH_BENCHMARK',comparison=result,inputs_changed=changed,references=options)
