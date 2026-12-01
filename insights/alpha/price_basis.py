"""Retrospective comparison of Dhan research ranges with dated NSE equity records."""
from collections import Counter
from datetime import date, datetime
from fractions import Fraction
import re

from insights.alpha.nse_evidence import actions_result, actions_url, download, source_result
from insights.alpha.readiness import timestamp
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import WorkbenchStore
from insights.config import IST, ROOT


def review_store():
    return EvidenceStore(ROOT / 'research' / 'price_basis.sqlite')


def research_days(report):
    cutoff = timestamp(report['holdout_start']).date().isoformat()
    if (report['instrument'].get('segment'), report['instrument'].get('instrument')) != ('NSE_EQ', 'EQUITY'):
        raise ValueError('Select an NSE cash equity research report.')
    return sorted(s['date'] for s in report['audit']['sessions'] if s['present']
                  and s['date'] < cutoff and s['classification'] != 'HOLIDAY_DATA_CONFLICT')


def session_inputs(report_id, report, store):
    days = research_days(report)
    receipts = {r['session_date']: r for r in store.latest(report_id)
                if r['report_id'] == report_id and r['dataset_id'] == report['dataset_id']}
    return days, {day: receipts[day] for day in days if day in receipts}


def share_factor(purpose):
    """New shares per old share. Only an entire, unambiguous description qualifies."""
    bonus = re.fullmatch(r'bonus(?:\s+issue)?\s*[-:]?\s*(\d{1,7})\s*:\s*(\d{1,7})', purpose.strip(), re.I)
    if bonus:
        extra, held = map(int, bonus.groups())
        if extra and held:
            return Fraction(held + extra, held)
        return None
    amount = r'(?:rs\.?|re\.?|inr|₹)\s*(\d{1,7}(?:\.\d{1,4})?)(?:\s*/-)?(?:\s+per\s+(?:equity\s+)?share)?'
    split = re.fullmatch(r'(?:face\s+value\s+split(?:\s*\(sub[- ]division\))?|stock\s+split)'
                         r'\s*[-:]?\s*from\s+' + amount + r'\s+to\s+' + amount, purpose.strip(), re.I)
    if split:
        old, new = map(Fraction, split.groups())
        if old > new > 0:
            return old / new
    return None


def compare_session(receipt, factor):
    cash, bars = receipt['cash'], receipt['bars']
    raw = tuple(Fraction(str(cash[k])) for k in ('daily_low', 'daily_high'))
    saved = tuple(Fraction(str(bars[k])) for k in ('low', 'high'))
    scaled = tuple(price / factor for price in raw)
    grid = receipt.get('cas_master', {}).get('grid', {})
    close = grid.get('regular_close_ist')
    slots = {'15:15': 72, '15:30': 75}.get(close)
    complete = bool(slots and grid['present'] == grid['expected'] == bars['count'] == slots
                    and not grid['missing'] and not grid['outside_grid'])
    if not complete:
        status = 'COVERAGE_REVIEW'
    elif saved == raw:
        status = 'EXCHANGE_RANGE_MATCH'
    elif factor != 1 and saved == scaled:
        status = 'ADJUSTED_RANGE_MATCH'
    elif any(low <= saved[0] <= saved[1] <= high for low, high in (raw, scaled)):
        status = 'WITHIN_RANGE_ONLY'
    else:
        status = 'PRICE_RANGE_CONFLICT'
    # Dhan may scale volume with prices or retain original share units.
    max_volume = cash['daily_volume'] * (max(1, factor) if factor != 1 else 1)
    volume_conflict = bars['volume'] > max_volume
    return dict(date=receipt['session_date'], share_factor=str(factor), status=status,
                saved_low=bars['low'], saved_high=bars['high'], exchange_low=float(raw[0]),
                exchange_high=float(raw[1]), volume_conflict=volume_conflict, bars=bars['count'])


def build_review(report_id, *, reports=None, sessions=None, output=None, fetch=None):
    report = (reports or WorkbenchStore()).read(report_id)
    days, receipts = session_inputs(report_id, report, sessions or EvidenceStore())
    if not days:
        raise ValueError('This report has no observed equity sessions before its holdout.')
    first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    if (last - first).days > 30:
        raise ValueError('Select a research window of up to 30 calendar days.')
    result = dict(version='nse-price-basis-v1', report_id=report_id, dataset_id=report['dataset_id'],
                  from_date=days[0], session_date=days[-1], holdout_start=report['holdout_start'],
                  checked_at=datetime.now(IST).isoformat(), training_allowed=False,
                  holdout_evaluated=False, status='REVIEW_REQUIRED', sessions=[], issues=[],
                  input_receipts={day: r['receipt_id'] for day, r in receipts.items()})
    missing = [day for day in days if not receipts.get(day, {}).get('cash', {}).get('identity_match')]
    if missing:
        result['status'] = 'SESSION_CHECKS_NEEDED'
        result['issues'].append('Run Check NSE records for ' + ', '.join(missing) + '.')
        return result
    identities = {(r['cash']['ticker'], r['cash']['isin'], r['cash']['series']) for r in receipts.values()}
    if len(identities) != 1 or next(iter(identities))[2] != 'EQ':
        result['issues'].append('Ticker, EQ series or ISIN changes across the dated records. Verify instrument continuity.')
        return (output or review_store()).save(result)
    ticker, isin, _ = identities.pop()
    result.update(ticker=ticker, isin=isin)
    action_window = source_result(actions_url(first, ticker, end=last),
        lambda raw: actions_result(raw, first, ticker, isin, end=last), fetch or download)
    result['action_window'] = action_window
    if action_window['status'] == 'UNAVAILABLE':
        result['issues'].append(action_window['reason'])
        return (output or review_store()).save(result)

    events = action_window['events']
    counts = Counter(e['ex_date'] for e in events)
    factors = {}
    for event in events:
        day = event['ex_date']
        factor = share_factor(event['purpose'])
        if counts[day] != 1 or factor is None:
            result['issues'].append('Review the filing on ' + day + ' before applying any adjustment.')
        else:
            factors[day] = factor
            event['share_factor'] = str(factor)
    for day, receipt in receipts.items():
        daily = receipt['corporate_actions']
        previous = Counter(e['purpose'] for e in daily.get('events', ()))
        window = Counter(e['purpose'] for e in events if e['ex_date'] == day)
        if daily['status'] not in ('EX_DATE_REVIEW', 'NO_RECORD_RETURNED') or previous != window:
            result['issues'].append('Daily and range corporate-action evidence needs reconciliation on ' + day + '.')
    if result['issues']:
        return (output or review_store()).save(result)
    for gap in report['audit']['sessions']:
        if days[0] <= gap['date'] <= days[-1] and gap['classification'] in ('NO_ROWS_CALENDAR_UNVERIFIED', 'HOLIDAY_DATA_CONFLICT'):
            result['issues'].append('Calendar or coverage requires review on ' + gap['date'] + '.')
    before_action = set()
    for day in days:
        factor = Fraction(1)
        for ex_date, multiplier in factors.items():
            if day < ex_date:
                factor *= multiplier
        row = compare_session(receipts[day], factor)
        result['sessions'].append(row)
        if row['volume_conflict'] or row['status'] not in ('EXCHANGE_RANGE_MATCH', 'ADJUSTED_RANGE_MATCH'):
            result['issues'].append('Check price, volume or session coverage on ' + day + '.')
        if factor != 1:
            before_action.add(row['status'])
    if len(before_action) > 1:
        result['issues'].append('The pre-action sessions do not share one consistent price basis.')
    if not result['issues']:
        if before_action == {'ADJUSTED_RANGE_MATCH'}:
            result['status'] = 'SPLIT_BONUS_ADJUSTED_RANGES_MATCH'
        elif before_action == {'EXCHANGE_RANGE_MATCH'}:
            result['status'] = 'RAW_RANGES_ACROSS_ACTION'
        else:
            result['status'] = 'EXCHANGE_RANGES_MATCH'
    return (output or review_store()).save(result)


def saved_review(report_id):
    report = WorkbenchStore().read(report_id)
    previous = review_store().latest(report_id)
    review = previous[-1] if previous else None
    _, current = session_inputs(report_id, report, EvidenceStore())
    changed = bool(review and review['input_receipts'] != {d: r['receipt_id'] for d, r in current.items()})
    return dict(review=review, session_checks_changed=changed)
