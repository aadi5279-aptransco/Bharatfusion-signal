"""Pre-holdout diagnostics on distinct NSE equity sessions, grouped by market date."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean

from insights.alpha.baselines import fit_logistic
from insights.alpha.benchmark_strategies import (EMBARGO, MIN_CLASS, MIN_FIT, UNKNOWN, account,
    filtered_outcomes, labelled_events)
from insights.alpha.probability_validation import diagnose, observations
from insights.alpha.replay_stress import SCENARIOS, run_scenarios
from insights.alpha.research import money

LEGACY_VERSION = 'cash-multi-validation-v1'
VERSION = 'cash-multi-validation-v2'
TEST_DATES = 5


@dataclass
class Member:
    stress: dict
    periods: list


def same_session(left, right):
    keys = ('tick','lot','lower','upper')
    return (left.bars == right.bars and all(left.rules[k] == right.rules[k] for k in keys)
            and left.replay['config'] == right.replay['config']
            and left.replay['outcomes'] == right.replay['outcomes'])


def combine(arms):
    """Combine independent simulations. Use trade counts to weight mean net R."""
    trades = sum(a.get('trades',0) for a in arms)
    unresolved = sum(a.get('unresolved',0) for a in arms)
    unsupported = sum(a.get('status') == 'LOT_INCOMPATIBLE' for a in arms)
    complete = bool(arms) and not (unresolved or unsupported)
    weighted = sum(a['mean_net_r']*a['trades'] for a in arms if a.get('mean_net_r') is not None)
    return dict(trades=trades, unresolved=unresolved, incompatible_stocks=unsupported,
                fees_on_resolved_inr=money(sum(a.get('fees_inr',0) for a in arms)),
                net_inr=money(sum(a['net_inr'] for a in arms)) if complete else None,
                mean_net_r=weighted/trades if complete and trades else None)


def forward_validation(by_day, progress):
    days = sorted(by_day)
    folds, warmup, used_rules, used_filter = [], [], [], []
    train, train_stocks = [], set()
    positives = unknown = prior = i = 0
    while i < len(days):
        first = days[i]
        start = min(s.bars[0].time for _,s in by_day[first])
        boundary = start - EMBARGO
        # An entire earlier trading day must have ended before the embargo.
        while prior < i and max(s.bars[-1].closed_at for _,s in by_day[days[prior]]) < boundary:
            for isin,s in by_day[days[prior]]:
                events = list(labelled_events(s,security=isin,end_before=boundary))
                if events:
                    train_stocks.add(isin)
                train.extend(events)
                positives += sum(e.net_r > 0 for e in events)
                unknown += sum(r['status'] in UNKNOWN for r in s.replay['outcomes'])
            prior += 1
        history = dict(resolved=len(train), profitable=positives, nonprofitable=len(train)-positives,
                       unresolved_excluded=unknown, securities=len(train_stocks))
        if len(train) < MIN_FIT or min(positives,len(train)-positives) < MIN_CLASS:
            warmup.append(dict(date=first,**history))
            i += 1
            continue
        test = days[i:i+TEST_DATES]
        progress('Walk-forward test from '+first)
        predict = fit_logistic(sorted(train,key=lambda e:(e.known_at,e.signal_id)))
        baseline, filtered = [], []
        for day in test:
            for _,session in by_day[day]:
                baseline.extend(session.replay['outcomes'])
                filtered.extend(filtered_outcomes(session,predict))
        folds.append(dict(test_days=test, earlier=history, train_last_end=max(e.end for e in train).isoformat(),
                          test_start=start.isoformat(), rules=account(baseline), logistic=account(filtered)))
        used_rules.extend(baseline)
        used_filter.extend(filtered)
        i += len(test)
    return dict(status='HISTORICAL_FOLDS' if folds else 'INSUFFICIENT_EARLIER_LABELS', folds=folds,
                warmup=warmup, tested_dates=sum(len(f['test_days']) for f in folds), min_labels=MIN_FIT,
                min_per_class=MIN_CLASS, embargo_hours=24, test_block_dates=TEST_DATES,
                rules=account(used_rules) if folds else None, logistic=account(used_filter) if folds else None)


def analyse(members, progress=lambda stage: None):
    unique = defaultdict(dict)
    copies = 0
    provenance = defaultdict(list)
    cached = {}
    names = defaultdict(set)
    for member in members:
        record = member.stress
        isin, ticker = record['isin'], record['ticker']
        if len(member.periods) == len(record['days']):
            cached[(isin,tuple(record['days']))] = record['scenarios']
        for session in member.periods:
            previous = unique[isin].get(session.day)
            if previous is not None:
                if not same_session(previous,session):
                    raise ValueError('Conflicting candles, execution rules or outcomes for '+ticker+' on '+session.day+'. Review the two source reports.')
                copies += 1
            else:
                unique[isin][session.day] = session
            names[isin].add(ticker)
            provenance[(isin,session.day)].append(record['report_id'])
    if not unique:
        raise ValueError('All selected sessions overlap reserved holdout dates. Choose an earlier research period.')
    by_day = defaultdict(list)
    by_scenario = defaultdict(list)
    stocks = []
    for isin, periods in sorted(unique.items()):
        days = sorted(periods)
        ticker = ' / '.join(sorted(names[isin]))
        ordered = [periods[d] for d in days]
        progress('Checking sessions for '+ticker)
        scenarios = cached.get((isin,tuple(days)))
        if scenarios is None:
            # Overlap or a reserved date can make a full-report summary inapplicable.
            scenarios = run_scenarios(ordered)['scenarios']
        for arm in scenarios:
            by_scenario[arm['key']].append(arm)
        for s in ordered:
            by_day[s.day].append((isin,s))
        result = account(r for s in ordered for r in s.replay['outcomes'])
        stocks.append(dict(isin=isin,ticker=ticker,first=days[0],last=days[-1],dates=len(days),**result))
    for stock in stocks:
        rest = [s for s in stocks if s['isin'] != stock['isin']]
        stock['net_without_stock_inr'] = combine(rest)['net_inr']
    daily = []
    equity = peak = drawdown = 0.0
    for day, rows in sorted(by_day.items()):
        stats = account(r for _,s in rows for r in s.replay['outcomes'])
        daily.append(dict(date=day,securities=len(rows),**stats))
        if stats['net_inr'] is not None:
            equity = money(equity+stats['net_inr'])
            peak = max(equity,peak)
            drawdown = max(drawdown,peak-equity)
    pooled = combine(stocks)
    stock_means = [s['mean_net_r'] for s in stocks if s['mean_net_r'] is not None]
    pooled.update(equal_stock_mean_r=mean(stock_means) if stock_means and not pooled['unresolved'] else None,
                  stocks_with_trades=len(stock_means) if not pooled['unresolved'] else None,
                  end_of_day_drawdown_inr=money(drawdown) if not pooled['unresolved'] and pooled['trades'] else None)
    return dict(scope='MULTIPLE_STOCKS' if len(stocks)>1 else 'SINGLE_STOCK',
                securities=len(stocks), unique_dates=len(daily), stock_sessions=len(provenance),
                duplicate_stock_sessions_removed=copies, pooled=pooled, by_stock=stocks, by_date=daily,
                session_sources=[dict(isin=k[0],date=k[1],reports=sorted(v)) for k,v in sorted(provenance.items())],
                scenarios=[dict(key=s.key,title=s.title,**combine(by_scenario[s.key])) for s in SCENARIOS],
                walk_forward=forward_validation(by_day,progress),
                probability_check=diagnose(observations(by_day,{s['isin']:s['ticker'] for s in stocks}),progress))
