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


def inspect_export(export):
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
    return 1 if result.get('issues') or result.get('comparison') in ('INCONSISTENT_EXPORT','MISMATCHED_BENCHMARK') else 0


if __name__ == '__main__':
    raise SystemExit(main())
