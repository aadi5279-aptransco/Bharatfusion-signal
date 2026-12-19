"""Read dated Phase 3 benchmark and stress receipts without opening holdout prices."""
import json
from pathlib import Path

from insights.alpha.report_check import inspect_export


def receipt(path, expected, report_id):
    raw=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    inspected=inspect_export(raw)
    if (inspected.get('issues') or inspected.get('result')!='CONSISTENT_RECEIPTS'
            or not report_id or inspected.get('report_id')!=report_id or expected not in raw):
        raise ValueError('A verified receipt for the selected research report is required')
    return raw[expected]


def benchmark(path, report_id):
    row=receipt(path,'comparison',report_id)
    select=lambda group,keys:{k:row[group].get(k) for k in keys}
    return dict(status='PASS',scope='Archived development-period comparison only',days=row['days'],
        receipt_id=row['receipt_id'],holdout_evaluated=False,rule=row['rule'],
        passive=select('passive',('status','net_inr','return_pct','fees_inr')),
        nifty=select('nifty',('status','return_pct')),
        random=select('random',('paths','complete_paths','median_net_inr','median_net_bounds_inr','median_return_bounds_pct')),
        logistic=select('logistic',('status','fit_performed','usable_labels','return_pct')))


def stress(path, report_id, benchmark_id):
    row=receipt(path,'stress_report',report_id)
    if not benchmark_id or row['benchmark_id']!=benchmark_id:
        raise ValueError('Stress receipt references another benchmark')
    keys=('key','status','trades','unresolved','mean_net_r','net_inr','max_drawdown_inr')
    return dict(status='PASS',scope='Archived scenario receipt integrity only',receipt_id=row['receipt_id'],
        preset_count=row['preset_count'],optimisation_trials=row['optimisation_trials'],
        scenarios=[{k:v.get(k) for k in keys} for v in row['scenarios']],holdout_evaluated=False)
