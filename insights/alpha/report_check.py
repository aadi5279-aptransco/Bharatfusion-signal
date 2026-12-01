"""Print a private, read-only consistency check for a downloaded Phase 3 report."""
from collections import Counter
from datetime import timedelta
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


def compare_exports(previous, current):
    first, last = inspect_report(previous), inspect_report(current)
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
        result = compare_exports(read_export(args.compare), current) if args.compare else inspect_report(current)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.exit(2, 'Report could not be checked: ' + str(exc) + '\n')
    print(json.dumps(result, indent=2))
    return 1 if result.get('issues') or result.get('comparison') == 'INCONSISTENT_EXPORT' else 0


if __name__ == '__main__':
    raise SystemExit(main())
