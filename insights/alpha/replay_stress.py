"""Fixed stress tests for verified historical NSE cash replays."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace

from insights.alpha.benchmark_strategies import account
from insights.alpha.outcome_replay import LABELS, QUANTITY, candidates, simulate
from insights.alpha.research import money

VERSION = 'cash-replay-stress-v1'


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    fee_multiplier: int = 1
    slippage_multiplier: int = 1
    delay_bars: int = 0
    stop_atr: float = LABELS.stop_atr
    target_atr: float = LABELS.target_atr
    shares: int = QUANTITY


SCENARIOS = (
    Scenario('base', 'Original rules'),
    Scenario('double_fees', 'Double charges', fee_multiplier=2),
    Scenario('double_slippage', 'Double slippage', slippage_multiplier=2),
    Scenario('double_both', 'Double charges and slippage', fee_multiplier=2, slippage_multiplier=2),
    Scenario('delay', 'Entry five minutes later', delay_bars=1),
    Scenario('tight_stop', 'Stop at 0.8 ATR', stop_atr=.8),
    Scenario('wide_stop', 'Stop at 1.2 ATR', stop_atr=1.2),
    Scenario('near_target', 'Target at 1.2 ATR', target_atr=1.2),
    Scenario('far_target', 'Target at 1.8 ATR', target_atr=1.8),
    Scenario('shares_50', '50 shares', shares=50),
    Scenario('shares_200', '200 shares', shares=200),
    Scenario('shares_500', '500 shares', shares=500),
)


def charged(row, multiplier):
    if multiplier == 1 or row['status'] != 'RESOLVED':
        return row
    # Scale the actual rounded charges on these simulated fills, including capped brokerage.
    fees = money(row['fees_inr'] * multiplier)
    risk = abs(row['entry'] - row['stop']) * row['quantity']
    return dict(row, fees_inr=fees, net_inr=money(row['gross_inr'] - fees),
                net_r=row['gross_r'] - fees / risk)


def metrics(rows):
    result = account(rows)
    filled = [r for r in rows if r['status'] == 'RESOLVED']
    running = peak = drawdown = 0.0
    for row in filled:
        running = money(running + row['net_inr'])
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    result.update(gross_inr=money(sum(r['gross_inr'] for r in filled)) if not result['unresolved'] else None,
                  max_drawdown_inr=money(drawdown) if filled and not result['unresolved'] else None,
                  counts=dict(Counter(r['status'] for r in rows)),
                  wins=sum(r['net_inr'] > 0 for r in filled))
    return result


def remove_top(rows):
    summary = account(rows)
    if summary['unresolved'] or not summary['trades']:
        return dict(status='UNAVAILABLE', reason='Ranking needs completed fills for the full sample.',
                    removed=0, net_inr=None, mean_net_r=None)
    filled = [r for r in rows if r['status'] == 'RESOLVED']
    count = (len(filled) + 19) // 20
    ranked = sorted(filled, key=lambda r: (-r['net_r'], r['known_at']))
    removed = {r['known_at'] for r in ranked[:count]}
    retained = [r for r in filled if r['known_at'] not in removed]
    return dict(status='CALCULATED', removed=count, removed_times=sorted(removed), **metrics(retained))


def groups(rows, key):
    buckets = defaultdict(list)
    for row in rows:
        buckets[key(row)].append(row)
    return [dict(group=name, **metrics(items)) for name, items in sorted(buckets.items())]


def run_scenarios(sessions):
    """Regenerate past-only decisions once per session. Every preset sees the same decisions."""
    if not sessions or any(left.day >= right.day for left, right in zip(sessions, sessions[1:])):
        raise ValueError('Stress testing requires distinct research sessions in chronological order.')
    decisions = [list(candidates(s.bars, s.rules['tick'])) for s in sessions]
    estimates = []
    base_rows = []
    for scenario in SCENARIOS:
        metadata = asdict(scenario)
        incompatible = [s.day for s in sessions if scenario.shares % s.rules['lot']]
        if incompatible:
            estimates.append(dict(metadata, status='LOT_INCOMPATIBLE', affected_dates=incompatible))
            continue
        config = replace(LABELS, stop_atr=scenario.stop_atr, target_atr=scenario.target_atr,
                         base_slippage_bps=LABELS.base_slippage_bps * scenario.slippage_multiplier,
                         impact_bps=LABELS.impact_bps * scenario.slippage_multiplier)
        rows = []
        for session, signals in zip(sessions, decisions):
            result = simulate(session.bars, session.rules, signals=signals, quantity=scenario.shares,
                              config=config, entry_delay_bars=scenario.delay_bars)
            if scenario.key == 'base' and result['outcomes'] != session.replay['outcomes']:
                raise ValueError('Original simulated trades differ from the saved replay for '+session.day+
                                 '. Recheck that session and its benchmark.')
            rows.extend(charged(r, scenario.fee_multiplier) for r in result['outcomes'])
        summary = metrics(rows)
        estimates.append(dict(metadata, status='PARTIAL' if summary['unresolved'] else 'COMPLETE', **summary))
        if scenario.key == 'base':
            base_rows = rows

    # Decision times are IST. One merged pattern combination identifies one candidate.
    by_day = {s.day: s.replay['outcomes'] for s in sessions}
    daily = []
    for day, rows in by_day.items():
        other = [r for other_day, day_rows in by_day.items() if other_day != day for r in day_rows]
        remainder = account(other)
        daily.append(dict(date=day, **metrics(rows),
                          net_without_day_inr=remainder['net_inr'] if len(by_day) > 1 else None))
    attributable = [r for r in base_rows if r['status'] == 'RESOLVED']
    return dict(scenarios=estimates, top_five_percent=remove_top(base_rows), sessions=daily,
                resolved_breakdowns=dict(
                    direction=groups(attributable, lambda r: r['direction']),
                    exit=groups(attributable, lambda r: r['outcome']),
                    patterns=groups(attributable, lambda r: ' + '.join(sorted(r['patterns']))),
                    year=groups(attributable, lambda r: r['known_at'][:4])))
