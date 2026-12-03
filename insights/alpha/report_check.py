"""Print a private, read-only consistency check for a downloaded Phase 3 report."""
from collections import Counter
from datetime import date, timedelta
import json
import math
from pathlib import Path

from insights.alpha.readiness import timestamp
from insights.alpha.workbench import digest


def inspect_report(export):
    if not isinstance(export, dict) or export.get('version') != 'research-preparation-v1':
        raise ValueError('Expected an exported Phase 3 research-preparation report.')
    immutable = {k: v for k, v in export.items() if k not in ('report_id', 'reviews')}
    issues = Counter()
    if digest(immutable) != export.get('report_id'):
        issues['Report content differs from its saved ID'] += 1
    cutoff = timestamp(export['holdout_start'])
    if any(export.get(key) is not False for key in ('holdout_evaluated', 'training_allowed', 'promotion_allowed')):
        issues['Unexpected research permissions or holdout status'] += 1
    if export.get('status') != 'PREPARED_RESEARCH_ONLY':
        issues['Unexpected report status'] += 1
    total = export['research_bars']
    if type(total) is not int or not 30 <= total <= 1000:
        raise ValueError('Invalid research candle count.')
    patterns = Counter()
    ids = set()
    detection_closes = set()
    candles = {}
    conflicting = set()
    invalid = set()
    interval = timedelta(minutes=5)
    for row in export['detections']:
        when = timestamp(row['available_at'])
        detection_closes.add(when)
        patterns[row['pattern']] += 1
        rid = row['review_id']
        if rid in ids or row.get('source_dataset_id') != export['dataset_id']:
            issues['Duplicate detection or mismatched source snapshot'] += 1
        ids.add(rid)
        if when >= cutoff or not (timestamp(row['start']) <= timestamp(row['end']) <= when):
            issues['Detection crosses its availability or holdout boundary'] += 1
        if type(row['bar_index']) is not int or not 0 <= row['bar_index'] < total:
            issues['Detection falls outside the research candle count'] += 1
        times = [timestamp(bar['time']) for bar in row['chart_bars']]
        if not times or times != sorted(set(times)) or times[-1]+interval > when:
            issues['Chart context is unordered, empty or extends beyond the detection'] += 1
        for t, bar in zip(times, row['chart_bars']):
            if t + interval > when or t + interval >= cutoff:
                continue
            values = tuple(bar.get(field) for field in ('open','high','low','close','volume'))
            if not all(type(v) in (float, int) and math.isfinite(v) for v in values):
                invalid.add(t)
                continue
            opening, high, low, closing, volume = values
            if not (0 < low <= min(opening, closing) <= max(opening, closing) <= high and volume > 0):
                invalid.add(t)
                continue
            if candles.setdefault(t, values) != values:
                conflicting.add(t)
        if row.get('confirmed') is not False or any(row.get(k) is not None for k in ('entry','stop','target')):
            issues['Research geometry has unexpected trade fields'] += 1
    if dict(patterns) != export.get('pattern_counts'):
        issues['Pattern totals differ from the detection list'] += 1
    if conflicting:
        issues['Overlapping chart excerpts disagree on OHLCV'] = len(conflicting)
    if invalid:
        issues['Invalid OHLCV in chart excerpts'] = len(invalid)
    if len(candles.keys() | invalid) > total:
        issues['Chart excerpts contain more distinct bars than the research window'] += 1
    sessions = {}
    for t in sorted(candles.keys() - conflicting - invalid):
        _, high, low, _, volume = candles[t]
        day = t.date().isoformat()
        s = sessions.setdefault(day, dict(date=day, candles=0, low=low, high=high, volume=0))
        s['candles'] += 1
        s['low'] = min(s['low'], low)
        s['high'] = max(s['high'], high)
        s['volume'] += volume
    reviews = export.get('reviews', [])
    last = {}
    for row in reviews:
        if row['review_id'] not in ids or row['verdict'] not in ('CONFIRM', 'REJECT', 'UNSURE'):
            issues['Review refers to an unknown detection or verdict'] += 1
        else:
            last[row['review_id']] = row['verdict']
    return dict(report_id=export['report_id'], symbol=export['instrument']['symbol'], status=export['status'],
                research_bars=total, holdout_start=cutoff.isoformat(), holdout_evaluated=export['holdout_evaluated'],
                distinct_detection_closes=len(detection_closes), chart_evidence_sessions=list(sessions.values()),
                detections=sum(patterns.values()), pattern_counts=dict(patterns), review_events=len(reviews),
                reviewed_detections=len(last), latest_verdicts=dict(Counter(last.values())),
                issues=dict(issues), result='REVIEW' if issues else 'CONSISTENT_EXPORT')


def inspect_evidence(export):
    """Check the append-only receipt envelope; source bytes are verified separately."""
    prices = 'review' in export
    outcomes = export.get('export_type') == 'HISTORICAL_REPLAYS'
    kind = 'HISTORICAL_REPLAYS' if outcomes else 'PRICE_REVIEW' if prices else 'SESSION_CHECKS'
    if prices:
        records = [] if export['review'] is None else [export['review']]
    else:
        records = export.get('sessions')
    if not isinstance(records, list) or len(records) > 31:
        raise ValueError('Expected a list of up to 31 saved session checks.')
    issues = Counter()
    receipts, rows, identities = {}, [], set()
    for evidence in records:
        if not isinstance(evidence, dict):
            raise ValueError('Expected a saved receipt object.')
        expected = ('nse-price-basis-v1',) if prices else ('nse-session-evidence-v1','nse-session-evidence-v2')
        if outcomes:
            expected = ('nse-cash-pattern-replay-v1',)
        if evidence.get('version') not in expected:
            raise ValueError('Unrecognised evidence version.')
        receipt_id = evidence.get('receipt_id')
        if not receipt_id or digest({k:v for k,v in evidence.items() if k != 'receipt_id'}) != receipt_id:
            issues['Receipt content differs from its saved hash'] += 1
        report_id, dataset_id = evidence.get('report_id'), evidence.get('dataset_id')
        for key in (report_id, dataset_id):
            if not isinstance(key, str) or len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
                raise ValueError('Invalid report or dataset ID in receipt.')
        identities.add((report_id,dataset_id))
        day = evidence['session_date']
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError('Invalid session date in receipt.')
        if day in receipts:
            issues['Multiple latest receipts for one date'] += 1
        if evidence.get('training_allowed') is not False or evidence.get('holdout_evaluated') is not False:
            issues['Unexpected training or holdout flag in receipt'] += 1
        if outcomes:
            if day >= timestamp(evidence['holdout_start']).date().isoformat():
                issues['Replay date crosses the reserved holdout'] += 1
            resolved = [r for r in evidence.get('outcomes',[]) if r['status']=='RESOLVED']
            if evidence['status']=='REPLAY_COMPLETE' and len(resolved)!=evidence.get('resolved'):
                issues['Resolved replay count differs from the outcome rows'] += 1
            rows.append(dict(date=day,status=evidence['status'],resolved=len(resolved),net_inr=evidence.get('net_inr')))
        elif prices:
            if not evidence['from_date'] <= day < timestamp(evidence['holdout_start']).date().isoformat():
                issues['Price review window crosses its holdout or is invalid'] += 1
            rows.append(dict(date=day, from_date=evidence['from_date'], status=evidence['status']))
        else:
            grid = (evidence.get('cas_master') or {}).get('grid') or {}
            rows.append(dict(date=day, bars=evidence['bars']['count'], cash=evidence['cash']['status'],
                             expected=grid.get('expected'), present=grid.get('present'),
                             missing=len(grid['missing']) if 'missing' in grid else None))
        receipts[day] = receipt_id
    if len(identities) > 1:
        issues['Receipt bundle mixes reports or datasets'] += 1
    return dict(export_type=kind, report_id=next(iter(identities))[0] if len(identities)==1 else None,
                receipts=receipts, sessions=rows, issues=dict(issues),
                result='REVIEW' if issues else 'CONSISTENT_RECEIPTS' if records else 'NO_SAVED_RECEIPTS')


def inspect_stress(export):
    from insights.alpha.replay_stress import SCENARIOS, VERSION
    record = export.get('stress_report')
    kind = 'REPLAY_STRESS_TEST'
    if record is None:
        return dict(export_type=kind, report_id=None, receipts={}, issues={}, result='NO_SAVED_RECEIPTS')
    if not isinstance(record, dict) or record.get('version') != VERSION:
        raise ValueError('Unrecognised stress test version.')
    issues = {}
    if digest({k:v for k,v in record.items() if k!='receipt_id'}) != record.get('receipt_id'):
        issues['Stress test content differs from its saved hash'] = 1
    if any(record.get(k) is not False for k in ('training_allowed','holdout_evaluated','promotion_allowed')):
        issues['Unexpected stress test permission flags'] = 1
    days = record['days']
    if (not days or sorted(set(days)) != days or days[-1] != record['session_date'] or
            days[-1] >= timestamp(record['holdout_start']).date().isoformat() or
            set(days) != set(record['input_receipts']) or [s['date'] for s in record['sessions']] != days):
        issues['Research dates disagree with the saved session evidence or holdout'] = 1
    if [s['key'] for s in record['scenarios']] != [s.key for s in SCENARIOS]:
        issues['Preset scenarios differ from the registered stress test'] = 1
    if any(s.get('unresolved',0) and s.get('net_inr') is not None for s in record['scenarios']):
        issues['Full-period net reported for unresolved fills'] = 1
    if export.get('inputs_changed'):
        issues['Saved benchmark inputs have changed'] = 1
    return dict(export_type=kind, report_id=record['report_id'], benchmark_id=record['benchmark_id'], issues=issues,
                receipts={record['session_date']:record.get('receipt_id')},
                result='REVIEW' if issues else 'CONSISTENT_RECEIPTS')


def _same_metrics(a,b):
    if isinstance(b,dict):
        return isinstance(a,dict) and a.keys()==b.keys() and all(_same_metrics(a[k],v) for k,v in b.items())
    if isinstance(b,list):
        return isinstance(a,list) and len(a)==len(b) and all(_same_metrics(x,y) for x,y in zip(a,b))
    if isinstance(b,float):
        return type(a) in (int,float) and math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-12)
    return a==b


def inspect_probability(check, record):
    from insights.alpha.benchmark_strategies import EMBARGO, UNKNOWN
    from insights.alpha.probability_validation import (STAGES,VERSION,settings,evaluate,ranked_limits,_logit,_sigmoid)
    if check['version']!=VERSION or check['settings']!=settings():
        raise ValueError('Unknown probability validation configuration.')
    s = check['settings']
    daily = {d['date']:d for d in record['by_date']}
    sources = {(r['isin'],r['date']) for r in record['session_sources']}
    counts = check['stages']
    all_days = list(check['embargo_dates'])
    previous_close = None
    possible_gaps = set()
    expected_status = 'NEED_TEST'
    for key in STAGES:
        c = counts[key]
        days = c['dates']
        if days!=sorted(set(days)) or not set(days)<=daily.keys():
            raise ValueError('Probability stages contain unknown or repeated dates.')
        all_days.extend(days)
        if not days:
            if c['first_open'] is not None or c['last_close'] is not None:
                raise ValueError('An empty stage has a date range.')
        else:
            opening,close = timestamp(c['first_open']),timestamp(c['last_close'])
            if (opening.date().isoformat()!=days[0] or close.date().isoformat()!=days[-1]
                    or opening>=close or previous_close is not None and opening-EMBARGO<=previous_close):
                raise ValueError('Probability validation stages cross their embargo or use inconsistent clocks.')
        resolved = sum(daily[d]['trades'] for d in days)
        unknown = sum(daily[d]['unresolved'] for d in days)
        if (c['resolved']!=resolved or c['unresolved']!=unknown or min(c['profitable'],c['nonprofitable'])<0
                or c['profitable']+c['nonprofitable']!=resolved
                or c['active_dates']!=sum(bool(daily[d]['trades']+daily[d]['unresolved']) for d in days)):
            raise ValueError('Probability stage coverage differs from the daily replays.')
        ready = (c['resolved']>=s[key+'_min'] and min(c['profitable'],c['nonprofitable'])>=s['min_per_class']
                 if key in ('model','calibration') else c['active_dates']>=s['reference_dates'] if key=='reference' else resolved>0)
        if expected_status=='NEED_TEST' and not ready:
            expected_status = 'NEED_'+key.upper()
        elif days and expected_status!='NEED_TEST':
            raise ValueError('Probability stage used data before the preceding stage was ready.')
        if days and ready and key!='test':
            previous_close = close
            possible_gaps.update(d for d in daily if d>days[-1] and timestamp(d+'T09:15:00+05:30')-EMBARGO<=close)
    if (sorted(all_days)!=sorted(daily) or set(check['embargo_dates'])!=possible_gaps
            or check['status']!=('EVALUATED' if counts['test']['resolved'] else expected_status)):
        raise ValueError('Probability stage dates or readiness differ from the source study.')
    params = check['parameters']
    expected_params = check['status'] not in ('NEED_MODEL','NEED_CALIBRATION')
    expect_limits = check['status'] in ('NEED_TEST','EVALUATED')
    if (params is not None)!=expected_params or (check['limits'] is not None)!=expect_limits:
        raise ValueError('Probability parameters are inconsistent with available history.')
    if params and (not all(math.isfinite(v) for v in params.values()) or params['mean_win_r']<=0 or params['mean_nonpositive_r']>0
                   or params['base_rate']!=counts['model']['profitable']/counts['model']['resolved']):
        raise ValueError('Invalid historical probability parameters.')
    limits = check['limits']
    if limits:
        scores = limits['daily_scores']
        if [r['date'] for r in scores]!=[d for d in counts['reference']['dates'] if daily[d]['trades'] or daily[d]['unresolved']]:
            raise ValueError('Uncertainty reference scores use different trading dates.')
        for row in scores:
            residual = row['absolute_error_r']
            if not 0<=row['class_score']<=1 or (residual is None)!=(daily[row['date']]['unresolved']>0) or (
                    residual is not None and (not math.isfinite(residual) or residual<0)) or (residual is None and row['class_score']!=1):
                raise ValueError('Uncertainty reference scores disagree with unresolved replay evidence.')
        if not _same_metrics(limits,ranked_limits(scores)):
            raise ValueError('Conformal rank or threshold differs from its recorded date scores.')
    seen, actual = set(),Counter()
    for row in check['predictions']:
        day,isin = row['date'],row['isin']
        key = (isin,timestamp(row['known_at']))
        outcome,net = row['status'],row['observed_net_r']
        if (not limits or day not in counts['test']['dates'] or (isin,day) not in sources or key in seen
                or key[1].date().isoformat()!=day or row['direction'] not in ('BUY','SELL')):
            raise ValueError('A prediction is duplicated or outside the later test sessions.')
        seen.add(key)
        if net is None:
            if outcome not in UNKNOWN or row['end'] is not None:
                raise ValueError('Invalid unresolved prediction.')
        elif (outcome!='RESOLVED' or not math.isfinite(net) or timestamp(row['end'])<=key[1]
              or timestamp(row['end']).date().isoformat()!=day):
            raise ValueError('Invalid realised return or exit time.')
        actual[day,net is None] += 1
        raw,p = row['raw_probability'],row['probability']
        if not 0<=raw<=1 or not 0<=p<=1 or not _same_metrics(p,_sigmoid(params['slope']*_logit(raw)+params['intercept'])):
            raise ValueError('Probability differs from the frozen sigmoid.')
        predicted = p*params['mean_win_r']+(1-p)*params['mean_nonpositive_r']
        radius = limits['net_r_radius']
        expected = [predicted,predicted-radius if radius is not None else None,predicted+radius if radius is not None else None]
        labels = [name for name,score in [('NONPROFITABLE',p),('PROFITABLE',1-p)] if score<=limits['class_cutoff']]
        if row['outcome_set']!=labels or not _same_metrics([row['expected_net_r'],row['low_r'],row['high_r']],expected):
            raise ValueError('A prediction differs from the frozen uncertainty bounds.')
    if (any((actual[d,False],actual[d,True])!=(daily[d]['trades'],daily[d]['unresolved']) for d in counts['test']['dates'])
            or not _same_metrics(check['metrics'],evaluate(check['predictions'],params['base_rate'] if params else 0))):
        raise ValueError('Probability measurements differ from the exported predictions.')


def inspect_validation(export):
    from insights.alpha.benchmark_strategies import EMBARGO, MIN_CLASS, MIN_FIT
    from insights.alpha.multi_validation import LEGACY_VERSION, VERSION
    from insights.alpha.replay_stress import SCENARIOS
    from insights.alpha.validation_reports import is_id
    record = export['validation']
    if not isinstance(record,dict) or record.get('version') not in (LEGACY_VERSION,VERSION):
        raise ValueError('Unrecognised validation report.')
    issues = {}
    if digest({k:v for k,v in record.items() if k!='receipt_id'}) != record.get('receipt_id'):
        issues['Validation content differs from its saved hash'] = 1
    if any(record.get(k) is not False for k in ('training_allowed','holdout_evaluated','promotion_allowed')):
        issues['Unexpected validation permissions'] = 1
    members = record['members']
    ids = [m['report_id'] for m in members]
    if not ids or sorted(set(ids))!=ids or digest(ids)!=record['report_id']:
        issues['Validation sources differ from the saved selection'] = 1
    dates = set()
    expected = {}
    for m in members:
        if not all(is_id(m.get(k)) for k in ('report_id','dataset_id','benchmark_id','stress_id')):
            issues['Invalid source receipt identifier'] = 1
        days = m['requested_days']
        if (not days or days!=sorted(set(days)) or days[-1]>=timestamp(m['holdout_start']).date().isoformat()
                or m['used_days'] != [d for d in days if d not in record['protected_dates']]):
            issues['Source sessions disagree with holdout dates'] = 1
        dates.update(days)
        for day in m['used_days']:
            expected.setdefault((m['isin'],day),[]).append(m['report_id'])
    if (not dates or record['session_date']!=max(dates) or not set(record['protected_dates'])<=dates
            or any(not guards or any(not g['first']<=day<=g['last'] or not is_id(g['dataset_id']) for g in guards)
                   for day,guards in record['protected_dates'].items())):
        issues['Reserved dates or source window end disagree'] = 1
    lineage = [dict(isin=isin,date=d,reports=sorted(v)) for (isin,d),v in sorted(expected.items())]
    days = sorted({day for _,day in expected})
    stocks = sorted({isin for isin,_ in expected})
    if (lineage!=record['session_sources'] or len(expected)!=record['stock_sessions']
            or len(stocks)!=record['securities'] or len(days)!=record['unique_dates']
            or record['duplicate_stock_sessions_removed']!=sum(len(r)-1 for r in expected.values())
            or [s['isin'] for s in record['by_stock']]!=stocks or [s['date'] for s in record['by_date']]!=days
            or record['scope']!=('SINGLE_STOCK' if len(stocks)==1 else 'MULTIPLE_STOCKS')):
        issues['Distinct dates, securities or duplicate counts disagree'] = 1
    arms = record['scenarios']
    pool = record['pooled']
    if ([s['key'] for s in arms]!=[s.key for s in SCENARIOS]
            or any((s['unresolved'] or s['incompatible_stocks']) and s['net_inr'] is not None for s in [pool,*arms])
            or pool['trades']!=sum(d['trades'] for d in record['by_date'])
            or pool['unresolved']!=sum(d['unresolved'] for d in record['by_date'])
            or (pool['net_inr'] is not None and abs(pool['net_inr']-sum(d['net_inr'] for d in record['by_date']))>.005)):
        issues['Aggregate trades, costs or scenario coverage disagree'] = 1
    forward = record['walk_forward']
    tested = []
    for fold in forward['folds']:
        test, earlier = fold['test_days'], fold['earlier']
        if (not test or test!=sorted(set(test)) or timestamp(fold['test_start']).date().isoformat()!=test[0]
                or timestamp(fold['train_last_end'])>=timestamp(fold['test_start'])-EMBARGO
                or earlier['resolved']<MIN_FIT or min(earlier['profitable'],earlier['nonprofitable'])<MIN_CLASS
                or earlier['resolved']!=earlier['profitable']+earlier['nonprofitable']):
            issues['Fold training history or embargo failed verification'] = 1
        tested.extend(test)
    warmup = [w['date'] for w in forward['warmup']]
    if (tested!=sorted(set(tested)) or len(tested)!=forward['tested_dates'] or sorted(warmup+tested)!=days
            or forward['min_labels']!=MIN_FIT or forward['min_per_class']!=MIN_CLASS
            or forward['embargo_hours']!=EMBARGO.total_seconds()/3600):
        issues['Walk-forward coverage differs from the research dates or fixed thresholds'] = 1
    if record['version']==VERSION:
        try:
            inspect_probability(record['probability_check'],record)
        except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError) as exc:
            issues['Probability check failed: '+str(exc)] = 1
    elif 'probability_check' in record:
        issues['Unexpected probability results in a legacy report'] = 1
    if export.get('inputs_changed'):
        issues['Saved validation inputs have changed'] = 1
    return dict(export_type='MULTI_STOCK_VALIDATION',report_id=record['report_id'],securities=len(stocks),
                dates=len(days),trades=pool['trades'],net_inr=pool['net_inr'],tested_dates=len(tested),
                receipts={record['session_date']:record['receipt_id']},issues=issues,
                result='REVIEW' if issues else 'CONSISTENT_RECEIPTS')


def inspect_export(export):
    if isinstance(export,dict) and export.get('export_type')=='MULTI_STOCK_VALIDATION':
        return inspect_validation(export)
    if isinstance(export,dict) and export.get('export_type')=='REPLAY_STRESS_TEST':
        return inspect_stress(export)
    if isinstance(export,dict) and export.get('export_type')=='RESEARCH_BENCHMARK':
        record=export.get('comparison')
        if record is None:
            return dict(export_type='RESEARCH_BENCHMARK',report_id=None,receipts={},issues={},result='NO_SAVED_RECEIPTS')
        if not isinstance(record,dict) or record.get('version')!='cash-benchmarks-v1':
            raise ValueError('Unknown historical benchmark format.')
        issues={}
        if digest({k:v for k,v in record.items() if k!='receipt_id'})!=record.get('receipt_id'):
            issues['Benchmark content differs from its receipt hash']=1
        if any(record.get(k) is not False for k in ('holdout_evaluated','training_allowed','promotion_allowed')):
            issues['Unexpected benchmark permission flags']=1
        for dates,cutoff in ((record['days'],record['holdout_start']),(record['reference_days'],record['reference_holdout_start'])):
            if dates and (not cutoff or any(d>=timestamp(cutoff).date().isoformat() for d in dates)):
                issues['Benchmark dates cross a reserved holdout']=1
        if record['reference_days'] and max(record['reference_days'])>=min(record['days']):
            issues['Earlier and evaluation sample dates overlap']=1
        return dict(export_type='RESEARCH_BENCHMARK',report_id=record['report_id'],issues=issues,
                    receipts={record['session_date']:record.get('receipt_id')},mode=record['mode'],
                    result='REVIEW' if issues else 'CONSISTENT_RECEIPTS')
    if isinstance(export, dict) and 'version' not in export and ('sessions' in export or 'review' in export):
        return inspect_evidence(export)
    return inspect_report(export)


def compare_exports(previous, current):
    first, last = inspect_export(previous), inspect_export(current)
    old_type = first.get('export_type', 'RESEARCH_REPORT')
    new_type = last.get('export_type', 'RESEARCH_REPORT')
    if old_type != 'RESEARCH_REPORT' or new_type != 'RESEARCH_REPORT':
        delta = dict(previous_type=old_type, current_type=new_type, current=last)
        if first['issues'] or last['issues']:
            delta.update(comparison='INCONSISTENT_EXPORT', previous_issues=first['issues'])
        elif not first['report_id'] or not last['report_id']:
            delta['comparison'] = 'NO_SAVED_RECEIPTS'
        elif {old_type,new_type} == {'MULTI_STOCK_VALIDATION','REPLAY_STRESS_TEST'}:
            study, source = ((previous,current) if old_type=='MULTI_STOCK_VALIDATION' else (current,previous))
            stress = source['stress_report']
            match = any(m['report_id']==stress['report_id'] and m['stress_id']==stress['receipt_id']
                        and m['dataset_id']==stress['dataset_id'] and m['benchmark_id']==stress['benchmark_id']
                        and m['requested_days']==stress['days'] and m['holdout_start']==stress['holdout_start']
                        for m in study['validation']['members'])
            delta['comparison'] = 'MATCHING_STRESS_SOURCE' if match else 'STRESS_SOURCE_NOT_IN_VALIDATION'
        elif first['report_id'] != last['report_id']:
            delta['comparison'] = 'DIFFERENT_RESEARCH_REPORT'
        elif {old_type,new_type} == {'REPLAY_STRESS_TEST','RESEARCH_BENCHMARK'}:
            from insights.alpha.report_stress import matches_account
            benchmark, stress = (previous,current) if old_type=='RESEARCH_BENCHMARK' else (current,previous)
            comparison, test = benchmark['comparison'], stress['stress_report']
            match = (test['benchmark_id']==comparison['receipt_id'] and test['days']==comparison['days']
                     and test['dataset_id']==comparison['dataset_id'] and test['holdout_start']==comparison['holdout_start']
                     and test['input_receipts']==comparison['input_receipts'][test['report_id']]
                     and matches_account(test['scenarios'][0],comparison['rule']))
            delta['comparison'] = 'MATCHING_BENCHMARK' if match else 'MISMATCHED_BENCHMARK'
        elif old_type != new_type:
            delta['comparison'] = 'DIFFERENT_EXPORT_TYPES_FOR_SAME_REPORT'
        else:
            old, new = first['receipts'], last['receipts']
            delta.update(comparison='SAME_RECEIPTS' if old == new else 'RECEIPTS_CHANGED',
                         added_dates=sorted(new.keys()-old.keys()), absent_dates=sorted(old.keys()-new.keys()),
                         rechecked_dates=sorted(d for d in new.keys()&old.keys() if new[d] != old[d]))
        return delta
    same_report = first['report_id'] == last['report_id']
    old_history, new_history = previous.get('reviews', []), current.get('reviews', [])
    delta = dict(same_report=same_report, previous_report_id=first['report_id'],
                 current_report_id=last['report_id'], previous_review_events=len(old_history),
                 current_review_events=len(new_history), current=last)
    if first['issues'] or last['issues']:
        delta.update(comparison='INCONSISTENT_EXPORT', previous_issues=first['issues'])
    elif not same_report:
        delta['comparison'] = 'DIFFERENT_RESEARCH_REPORT'
    elif old_history == new_history:
        delta['comparison'] = 'SAME_RESEARCH_AND_REVIEWS'
    elif new_history[:len(old_history)] == old_history:
        delta.update(comparison='REVIEW_HISTORY_EXTENDED', added_review_events=len(new_history)-len(old_history))
    else:
        delta['comparison'] = 'REVIEW_HISTORY_DIFFERS'
    return delta


def read_export(path):
    if path.stat().st_size > 64*1024*1024:
        raise ValueError('Report exceeds the supported 64 MiB limit.')
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--compare', type=Path, metavar='EARLIER_EXPORT', help='Compare the research and chronological review history privately.')
    args = parser.parse_args()
    try:
        current = read_export(args.report)
        result = compare_exports(read_export(args.compare), current) if args.compare else inspect_export(current)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.exit(2, 'Report could not be checked: ' + str(exc) + '\n')
    print(json.dumps(result, indent=2))
    return 1 if result.get('issues') or result.get('comparison') in ('INCONSISTENT_EXPORT','MISMATCHED_BENCHMARK','STRESS_SOURCE_NOT_IN_VALIDATION') else 0


if __name__ == '__main__':
    raise SystemExit(main())
