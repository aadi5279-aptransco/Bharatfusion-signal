"""Run local stress scenarios against the exact comparison and replay receipts selected."""
from math import isclose

from insights.alpha.benchmark_strategies import VERSION as BENCHMARK_VERSION
from insights.alpha.datasets import DatasetStore
from insights.alpha.replay_stress import SCENARIOS, VERSION, run_scenarios
from insights.alpha.report_benchmarks import benchmark_store, collect, inputs_changed, load_window
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.session_replay import replay_store
from insights.alpha.workbench import WorkbenchStore
from insights.config import ROOT


def stress_store():
    return EvidenceStore(ROOT/'research'/'replay_stress.sqlite')


def current_comparison(report_id, store):
    records = store.latest(report_id)
    return records[-1] if records else None


def matches_account(actual, expected):
    for field in ('trades', 'unresolved', 'observed_net_inr', 'net_inr', 'fees_inr', 'mean_net_r'):
        a, b = actual[field], expected[field]
        if a != b and (a is None or b is None or not isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)):
            return False
    return True


def run(report_id, benchmark_id, *, reports=None, datasets=None, sessions=None, replays=None,
        comparisons=None, output=None):
    reports = reports or WorkbenchStore()
    datasets = datasets or DatasetStore()
    sessions = sessions or EvidenceStore()
    replays = replays or replay_store()
    comparisons = comparisons or benchmark_store()
    output = output or stress_store()
    benchmark = current_comparison(report_id, comparisons)
    if not benchmark or benchmark['receipt_id'] != benchmark_id:
        raise ValueError('Open the current saved benchmark comparison for this report.')
    if (benchmark['version'] != BENCHMARK_VERSION or benchmark['holdout_evaluated'] is not False
            or benchmark['promotion_allowed'] is not False or benchmark['training_allowed'] is not False):
        raise ValueError('This benchmark version or research period is unsupported.')
    window = load_window(report_id, reports, datasets)
    if (window.days != benchmark['days'] or window.report['dataset_id'] != benchmark['dataset_id']
            or window.report['holdout_start'] != benchmark['holdout_start']
            or inputs_changed(benchmark, window.report['instrument'], reports, datasets, sessions, replays)):
        raise ValueError('The saved benchmark inputs changed. Run Compare benchmarks again.')
    needed, issues = [], []
    periods, receipts, identity = collect(window, sessions, replays, needed, issues)
    if (needed or issues or receipts != benchmark['input_receipts'].get(report_id)
            or identity != (benchmark['ticker'], benchmark['isin'])):
        raise ValueError('The complete dated replay evidence must match the saved benchmark.')
    results = run_scenarios(periods)
    base = results['scenarios'][0]
    recorded_days = {row['date']: row for row in benchmark['sessions']}
    if (base['key'] != 'base' or base['status'] == 'LOT_INCOMPATIBLE'
            or not matches_account(base, benchmark['rule']) or set(recorded_days) != set(window.days)
            or any(not matches_account(day, recorded_days[day['date']]) for day in results['sessions'])):
        raise ValueError('The original rules must reproduce the benchmark totals and each session before saving.')
    # The calculation may run while another process prepares new evidence or reserves a holdout.
    latest = current_comparison(report_id, comparisons)
    if (not latest or latest['receipt_id'] != benchmark_id
            or inputs_changed(benchmark, window.report['instrument'], reports, datasets, sessions, replays)):
        raise ValueError('The benchmark changed during the calculation. Reopen it and retry.')
    return output.save(dict(version=VERSION, status='STRESS_TEST_SAVED', report_id=report_id,
                            dataset_id=window.report['dataset_id'], benchmark_id=benchmark_id,
                            ticker=benchmark['ticker'], isin=benchmark['isin'], days=window.days,
                            session_date=window.days[-1], holdout_start=window.report['holdout_start'],
                            input_receipts=receipts, preset_count=len(SCENARIOS), optimisation_trials=0,
                            training_allowed=False, promotion_allowed=False, holdout_evaluated=False, **results))


def saved(report_id, receipt_id=None, *, reports=None, datasets=None, sessions=None, replays=None,
          comparisons=None, output=None):
    reports = reports or WorkbenchStore()
    report = reports.read(report_id)
    output = output or stress_store()
    if receipt_id is None:
        rows = output.latest(report_id)
        result = rows[-1] if rows else None
    else:
        result = output.read_receipt(report_id, receipt_id)
    changed = False
    if result:
        benchmark = current_comparison(report_id, comparisons or benchmark_store())
        changed = (not benchmark or benchmark['receipt_id'] != result['benchmark_id']
                   or result['version'] != VERSION or inputs_changed(benchmark, report['instrument'], reports,
                       datasets or DatasetStore(), sessions or EvidenceStore(), replays or replay_store()))
    return dict(export_type='REPLAY_STRESS_TEST', stress_report=result, inputs_changed=changed)
