"""Print a private, read-only consistency check for a downloaded Phase 3 report."""
from collections import Counter
from datetime import timedelta
import json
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
    for row in export['detections']:
        when = timestamp(row['available_at'])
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
        if not times or times != sorted(set(times)) or times[-1]+timedelta(minutes=5) > when:
            issues['Chart context is unordered, empty or extends beyond the detection'] += 1
        if row.get('confirmed') is not False or any(row.get(k) is not None for k in ('entry','stop','target')):
            issues['Research geometry has unexpected trade fields'] += 1
    if dict(patterns) != export.get('pattern_counts'):
        issues['Pattern totals differ from the detection list'] += 1
    reviews = export.get('reviews', [])
    last = {}
    for row in reviews:
        if row['review_id'] not in ids or row['verdict'] not in ('CONFIRM', 'REJECT', 'UNSURE'):
            issues['Review refers to an unknown detection or verdict'] += 1
        else:
            last[row['review_id']] = row['verdict']
    return dict(report_id=export['report_id'], symbol=export['instrument']['symbol'], status=export['status'],
                research_bars=total, holdout_start=cutoff.isoformat(), holdout_evaluated=export['holdout_evaluated'],
                detections=sum(patterns.values()), pattern_counts=dict(patterns), review_events=len(reviews),
                reviewed_detections=len(last), latest_verdicts=dict(Counter(last.values())),
                issues=dict(issues), result='REVIEW' if issues else 'CONSISTENT_EXPORT')


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    path = parser.parse_args().report
    try:
        if path.stat().st_size > 64*1024*1024:
            raise ValueError('Report exceeds the supported 64 MiB limit.')
        result = inspect_report(json.loads(path.read_text(encoding='utf-8-sig')))
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.exit(2, 'Report could not be checked: ' + str(exc) + '\n')
    print(json.dumps(result, indent=2))
    return 1 if result['issues'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
