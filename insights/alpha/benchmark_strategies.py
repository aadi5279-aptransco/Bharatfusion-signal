"""Fixed cash-equity research comparators. P&L is computed on the same 100 shares."""
from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
from math import log1p, sqrt
from statistics import mean, median

from insights.alpha.baselines import Event, fit_logistic
from insights.alpha.cash_costs import TARIFF
from insights.alpha.outcome_replay import EXIT_BY, LABELS, PATTERNS, QUANTITY, candidates, simulate
from insights.alpha.readiness import timestamp
from insights.alpha.research import adverse_fill, money
from patterns.math import atr_series

VERSION = 'cash-benchmarks-v1'
PATHS = 64
ATTEMPTS = 2
MIN_FIT = 40
MIN_CLASS = 5
EMBARGO = timedelta(days=1)
UNKNOWN = {'PENDING','QUARANTINED_LIQUIDITY','UNSUPPORTED_FILL','OPERATING_RANGE_REVIEW'}
FEATURES = ('direction','rule_score','pattern_count','atr_fraction','relative_volume','signed_3_bar_move_atr','session_progress')
DELIVERY = replace(TARIFF, version='dhan-nse-equity-delivery-reviewed-2026-12-02',
                   brokerage_rate=0,brokerage_cap=0,stt_buy=.001,stt_sell=.001,
                   stamp_buy=.00015,delivery_sell_fee=12.50)


@dataclass(frozen=True)
class Session:
    day: str
    bars: tuple
    rules: dict
    replay: dict


def account(rows):
    rows = list(rows)
    filled = [r for r in rows if r['status']=='RESOLVED']
    uncertain = sum(r['status'] in UNKNOWN for r in rows)
    observed = money(sum(r['net_inr'] for r in filled))
    return dict(trades=len(filled), unresolved=uncertain, observed_net_inr=observed,
                net_inr=None if uncertain else observed,
                mean_net_r=mean(r['net_r'] for r in filled) if filled and not uncertain else None,
                fees_inr=money(sum(r['fees_inr'] for r in filled)))


def random_slots(isin, day, path):
    """Precommit two time slots and their directions using only the calendar and path ID."""
    first = max(PATTERNS.atr_period,PATTERNS.volume_period,PATTERNS.trend_period)+2
    last = ((EXIT_BY.hour*60+EXIT_BY.minute)-(9*60+15))//5-2
    choices = []
    for i in range(first,last+1):
        key = f'{VERSION}|{isin}|{day}|{path}|{i}'.encode('ascii')
        bits = sha256(key).digest()
        choices.append((bits[:16],i,'BUY' if bits[-1]&1 else 'SELL'))
    return sorted((i,side) for _,i,side in sorted(choices)[:ATTEMPTS])


def random_entries(session, slots):
    bars=session.bars
    for i,side in slots:
        b=bars[i]
        atr=atr_series(bars[:i+1],PATTERNS.atr_period)[-1]
        if (atr and b.eligible and not b.circuit_locked and b.volume>=PATTERNS.min_volume
                and b.volume*b.close>=PATTERNS.min_turnover):
            yield i, dict(known_at=b.closed_at.isoformat(),direction=side,patterns=[],rule_score=0)


def middle_bounds(complete, total):
    """Bounds on the median if missing path P&L can take any value."""
    count=len(complete)
    if not count or count<=total//2:
        return [None,None]
    ranked=sorted(complete)
    left,right=(total-1)//2,total//2
    missing=total-count
    return [money((ranked[left-missing]+ranked[right-missing])/2),
            money((ranked[left]+ranked[right])/2)]


def random_benchmark(sessions, isin):
    nets, counts = [], []
    unknown = Counter()
    observed_r = []
    for path in range(PATHS):
        totals=[]
        for s in sessions:
            entries=random_entries(s,random_slots(isin,s.day,path))
            totals.extend(simulate(s.bars,s.rules,signals=entries)['outcomes'])
        summary=account(totals)
        counts.append(summary['trades'])
        unknown.update(r['status'] for r in totals if r['status'] in UNKNOWN)
        observed_r.extend(r['net_r'] for r in totals if r['status']=='RESOLVED')
        if summary['net_inr'] is not None:
            nets.append(summary['net_inr'])
    low,high=middle_bounds(nets,PATHS)
    return dict(paths=PATHS, complete_paths=len(nets), attempts_per_session=ATTEMPTS,
                median_trades=median(counts), unresolved_outcomes=sum(unknown.values()),
                unresolved_reasons=dict(unknown),resolved_trade_observations=len(observed_r),
                resolved_only_mean_net_r=mean(observed_r) if observed_r else None,
                median_net_bounds_inr=[low,high],
                median_net_inr=money(median(nets)) if len(nets)==PATHS else None)


def passive_leg(session, index, side, fees):
    bars,rules=session.bars,session.rules
    bar=bars[index]
    # The execution itself can be validated only after the candle closes.
    prior=bars[max(0,index-PATTERNS.volume_period):index]
    participation=QUANTITY/mean(b.volume for b in prior)
    if participation>LABELS.max_participation or QUANTITY>bar.volume*LABELS.max_participation or bar.circuit_locked:
        raise ValueError('The passive entry or exit exceeds the volume or price limit.')
    slip=(LABELS.base_slippage_bps+LABELS.impact_bps*sqrt(participation))/10000
    price=adverse_fill(bar.open if side==1 else bar.close,side,slip,rules['tick'])
    if not bar.low<=price<=bar.high or not rules['lower']<price<rules['upper']:
        raise ValueError('The passive fill is outside its observed candle or opening price range.')
    instant=bar.time if side==1 else bar.closed_at
    return dict(time=instant.isoformat(),price=price,slippage_bps=slip*10000,
                charges=fees.leg(price,QUANTITY,side,instant.date()))


def buy_and_hold(sessions, action_window):
    if action_window.get('status')!='NO_RECORD_RETURNED':
        return dict(status='UNAVAILABLE',reason='The full-period NSE corporate-action check requires review.',net_inr=None)
    first,last=sessions[0],sessions[-1]
    from datetime import date
    from insights.alpha.tariff_book import dated
    last_index=next(i for i,b in enumerate(last.bars) if b.closed_at.time()==EXIT_BY)
    try:
        fees=dated(date.fromisoformat(first.day),first.day!=last.day)
        sell_fees=dated(date.fromisoformat(last.day),first.day!=last.day)
        entry=passive_leg(first,1,1,fees)
        exit_leg=passive_leg(last,last_index,-1,sell_fees)
    except ValueError as exc:
        return dict(status='UNAVAILABLE',reason=str(exc),net_inr=None)
    charges=money(entry['charges']['total']+exit_leg['charges']['total'])
    gross=money((exit_leg['price']-entry['price'])*QUANTITY)
    return dict(status='SIMULATED',quantity=QUANTITY,entry=entry,exit=exit_leg,tariff=fees.version if fees.version==sell_fees.version else [fees.version,sell_fees.version],
                gross_inr=gross,fees_inr=charges,net_inr=money(gross-charges))


def features(prefix, signal):
    latest=prefix[-1]
    direction=1 if signal['direction']=='BUY' else -1
    atr=atr_series(prefix,PATTERNS.atr_period)[-1]
    prior=mean(b.volume for b in prefix[-PATTERNS.volume_period-1:-1])
    return (direction, signal['rule_score']/100, len(signal['patterns']),atr/latest.close,
            log1p(latest.volume/prior), direction*(latest.close-prefix[-4].close)/atr,
            (latest.closed_at.hour*60+latest.closed_at.minute-555)/375)


def labelled_events(session, *, security='', end_before=None):
    index = {b.closed_at.isoformat():i for i,b in enumerate(session.bars)}
    for row in session.replay['outcomes']:
        if row['status'] != 'RESOLVED':
            continue
        end = timestamp(row['end'])
        if end_before is not None and end >= end_before:
            continue
        i = index[row['known_at']]
        known = session.bars[i].closed_at
        key = security+'|'+row['known_at'] if security else row['known_at']
        yield Event(key, known, known, end, features(session.bars[:i+1],row),row['net_r'])


def filtered_outcomes(session, predict):
    # Filter before allocating a position. A skipped candidate frees capacity.
    signals = ((i, r) for i, r in candidates(session.bars,session.rules['tick']) if
               r['direction'] != 'CONFLICT' and predict(features(session.bars[:i+1],r)) >= .5)
    return simulate(session.bars,session.rules,signals=signals)['outcomes']


def logistic_benchmark(reference, evaluation):
    message = dict(min_labels=MIN_FIT,min_per_class=MIN_CLASS,features=list(FEATURES),threshold=.5,
                   embargo_hours=24,fit_performed=False)
    if not reference:
        return dict(message,status='EARLIER_REPORT_REQUIRED',usable_labels=0)
    if any(r['status'] in UNKNOWN for s in reference for r in s.replay['outcomes']):
        return dict(message,status='INCOMPLETE_REFERENCE_OUTCOMES',usable_labels=None)
    limit=evaluation[0].bars[0].time-EMBARGO
    events=[event for s in reference for event in labelled_events(s,end_before=limit)]
    classes=Counter(e.net_r>0 for e in events)
    message.update(usable_labels=len(events),positive=classes[True],nonpositive=classes[False])
    if len(events)<MIN_FIT or min(classes[True],classes[False])<MIN_CLASS:
        return dict(message,status='MORE_REFERENCE_OUTCOMES_NEEDED')
    predict=fit_logistic(events)
    result=[row for s in evaluation for row in filtered_outcomes(s,predict)]
    return dict(message,status='RESEARCH_FIT',fit_performed=True,train_last_end=max(e.end for e in events).isoformat(),
                **account(result))
