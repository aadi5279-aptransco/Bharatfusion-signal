"""Save independent, reproducible simulations alongside the immutable research report."""
from datetime import date
from fractions import Fraction

from insights.alpha.cash_costs import TARIFF
from insights.alpha.datasets import DatasetStore
from insights.alpha.nse_evidence import download
from insights.alpha.outcome_replay import VERSION, replay_bars, settings, simulate
from insights.alpha.price_basis import compare_session, research_days
from insights.alpha.readiness import timestamp
from insights.alpha.replay_eligibility import eligibility
from insights.alpha.session_evidence import EvidenceStore, verify_day
from insights.alpha.workbench import WorkbenchStore
from insights.config import ROOT


def replay_store():
    return EvidenceStore(ROOT/'research'/'cash_outcomes.sqlite')


def saved(report_id):
    WorkbenchStore().read(report_id)
    return dict(export_type='HISTORICAL_REPLAYS',sessions=replay_store().latest(report_id))


def run_day(report_id, day, *, reports=None, datasets=None, sessions=None, output=None, fetch=None):
    reports = reports or WorkbenchStore()
    datasets = datasets or DatasetStore()
    sessions = sessions or EvidenceStore()
    output = output or replay_store()
    fetch = fetch or download
    report = reports.read(report_id)
    if not isinstance(day, str) or day not in research_days(report):
        raise ValueError('Choose an observed cash-equity session strictly before the holdout.')
    session = date.fromisoformat(day)
    dataset_id = report['dataset_id']
    data = datasets.read(dataset_id)
    manifest = data['manifest']
    if report['instrument'] != manifest['instrument'] or manifest['timeframe'] != '5m':
        raise ValueError('The report and saved five-minute snapshot identify different inputs.')
    result = dict(version=VERSION, report_id=report_id, dataset_id=dataset_id, session_date=day,
                  holdout_start=report['holdout_start'], config=settings(), issues=[],
                  status='REPLAY_BLOCKED', holdout_evaluated=False, training_allowed=False)
    if not TARIFF.valid_from <= session <= TARIFF.valid_until:
        result['issues'].append('The dated Dhan cash tariff does not cover this session.')
        return output.save(result)
    receipts = [r for r in sessions.latest(report_id) if r['session_date']==day and r['dataset_id']==dataset_id]
    receipt = receipts[0] if receipts else None
    grid = receipt.get('cas_master',{}).get('grid',{}) if receipt else {}
    # Earlier receipts measured only the 72-bar common window on some 75-bar days.
    old_short_window = (grid.get('regular_close_ist')=='15:30' and grid.get('present')==75
                        and receipt['bars']['count']==72)
    if not receipt or old_short_window or any(receipt.get(k,{}).get('status')=='UNAVAILABLE'
                                               for k in ('cash','cas_master','corporate_actions')):
        receipt = verify_day(report_id, day, reports=reports, datasets=datasets, evidence=sessions, fetch=fetch)
    result['session_receipt'] = receipt['receipt_id']
    cash = receipt['cash']
    if cash.get('status') != 'BOUNDS_AGREE' or cash.get('series') != 'EQ' or not cash.get('isin','').startswith('INE'):
        result['issues'].append('The saved prices, volume and ordinary NSE cash identity need a matching dated session check.')
    else:
        comparison = compare_session(receipt, Fraction(1))
        if comparison['status'] != 'EXCHANGE_RANGE_MATCH' or comparison['volume_conflict']:
            result['issues'].append('This replay needs a complete grid and matching unadjusted NSE daily extremes.')
    if receipt['corporate_actions']['status'] != 'NO_RECORD_RETURNED':
        result['issues'].append('Review the corporate-action evidence for this session.')
    if result['issues']:
        return output.save(result)
    result['ticker'] = cash['ticker']
    sources = eligibility(session, cash, report['instrument']['id'], fetch)
    result['eligibility'] = sources
    if sources['issues']:
        result['issues'].extend(sources['issues'])
        return output.save(result)
    rows = [r for r in data['rows'] if timestamp(r['time']).date()==session]
    rules = sources['master']
    try:
        bars = replay_bars(rows, day, rules, receipt['cas_master']['grid']['regular_close_ist'])
        result.update(simulate(bars, rules))
    except ValueError as exc:
        result['issues'].append(str(exc))
    return output.save(result)
