"""Leakage boundaries and normalized signal windows for historical and prospective scoring."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from math import log
from statistics import mean

import numpy as np

from insights.alpha.benchmark_strategies import FEATURES, UNKNOWN, features
from insights.alpha.context_feed import NUMERIC, ContextTape
from insights.alpha.geometry_models import candles
from insights.alpha.multi_validation import same_session
from insights.alpha.outcome_replay import PATTERNS, candidates, simulate
from insights.alpha.readiness import timestamp
from patterns import CANDLE_NAMES, CHART_NAMES
from patterns.math import atr_series

PATTERN_FLAGS=tuple(dict.fromkeys((*CANDLE_NAMES,*CHART_NAMES)))
NAMES = FEATURES + ('vwap_distance_atr','session_move_atr','recent_range_atr','fractional_log_close',
                    'efficiency','volatility_change','upward_change','downward_change') + tuple(n for field in NUMERIC for n in (field,field+'_available'))+PATTERN_FLAGS
WINDOW = 20
FRAME_FLAGS=('5m','15m','1h','daily','weekly','monthly')
PRODUCT_FLAGS=('EQUITY','FUTIDX','FUTSTK','OPTIDX','OPTSTK')
NAMES += tuple('chart_'+v for v in FRAME_FLAGS)+tuple('product_'+v for v in PRODUCT_FLAGS)


@dataclass
class Example:
    isin: str
    day: str
    known: datetime
    window: object
    patterns: tuple
    reviews: tuple


@dataclass
class Signal:
    example: Example
    features: tuple
    regime: str
    raw: dict
    outcome: dict
    bar: int
    sector: str = 'Unverified'
    cap_group: str = 'Unverified'

    @property
    def day(self):
        return self.example.day


def structure(bars, raw, context=None):
    # Older callers supply a pre-sliced window. A dated signal also enforces its
    # own decision boundary when the loader supplies a longer replay.
    if 'known_at' in raw:
        decision = timestamp(raw['known_at'])
        bars = tuple(bar for bar in bars if bar.closed_at <= decision)
        if not bars or bars[-1].closed_at != decision:
            raise ValueError('Signal decision requires its completed candle')
    context=context or {}
    atr = atr_series(bars,PATTERNS.atr_period)[-1]
    base = features(bars,raw)
    recent = bars[-WINDOW:]
    prices = np.array([b.close for b in recent])
    changes = np.diff(prices)
    efficiency = float(abs(prices[-1]-prices[0])/max(np.abs(changes).sum(),1e-9))
    # Two-sided Page CUSUM of close changes relative to the preceding local scale.
    plus = minus = 0.
    for i in range(5,len(changes)):
        z = changes[i]/max(float(np.mean(np.abs(changes[i-5:i]))),.05*atr)
        plus,minus = max(0.,plus+z-.5),max(0.,minus-z-.5)
    volume = sum(b.volume for b in bars)
    vwap = sum((b.high+b.low+b.close)*b.volume/3 for b in bars)/volume
    fast = mean(b.high-b.low for b in recent[-4:])
    slow = max(mean(b.high-b.low for b in recent[:-4]),atr*.05)
    # Fixed finite-width fractional difference. Center by the decision-time log price
    # to remove the truncation's residual sensitivity to an arbitrary currency scale.
    weights = [1.]
    for k in range(1,WINDOW):
        weights.append(weights[-1]*(k-1-.4)/k)
    frac = sum(w*log(p/prices[-1]) for w,p in zip(weights,prices[::-1]))
    regime = 'HIGH_VOL' if fast/slow>1.6 else 'TREND' if efficiency>.45 or max(plus,minus)>6 else 'RANGE'
    values = base + ((prices[-1]-vwap)/atr,(prices[-1]-bars[0].open)/atr,fast/atr,frac,
                     efficiency,fast/slow,min(plus,20.),min(minus,20.))
    features_at_close=tuple(float(v) for v in values)+tuple(v for name in NUMERIC for v in (float(context.get(name,0)),float(name in context)))
    known_patterns=set(raw['patterns'])
    flags=tuple(float(name in known_patterns) for name in PATTERN_FLAGS)
    frames=tuple(float(f in raw.get('timeframes',('5m',))) for f in FRAME_FLAGS)
    product=tuple(float(k==raw.get('product','EQUITY')) for k in PRODUCT_FLAGS)
    return features_at_close+flags+frames+product,regime,candles(bars,atr)


def human_labels(view):
    known = {r['review_id']:r for r in view.get('detections',[])}
    result = defaultdict(list)
    for review in view.get('reviews',[]):
        label = known[review['review_id']]
        result[label['available_at']].append((review['created_at'],label['pattern'],review['verdict']))
    return result


def labels_as_of(example, cutoff):
    labels = set(example.patterns)
    for when,pattern,verdict in sorted(example.reviews,key=lambda r:r[0]):
        if timestamp(when) >= cutoff:
            continue
        if verdict=='CONFIRM':
            labels.add(pattern)
        elif verdict=='REJECT':
            labels.discard(pattern)
    return labels


def history(members, views, progress, tape=None):
    tape=tape or ContextTape()
    forms=defaultdict(lambda:defaultdict(set))
    unique, reviews, identities = {},defaultdict(lambda:defaultdict(set)),{}
    for member in members:
        record = member.stress
        isin = record['isin']
        view = views[record['report_id']]
        identities[isin] = dict(view['instrument'],isin=isin,ticker=record['ticker'])
        for entry in view.get('detections',[]):
            forms[isin][entry['available_at']].add(entry['pattern'])
        for clock,items in human_labels(view).items():
            reviews[isin][clock].update(items)
        for s in member.periods:
            key = (s.day,isin)
            if key in unique and not same_session(unique[key],s):
                raise ValueError('Conflicting verified replays for '+isin+' on '+s.day)
            unique[key] = s
    examples, signals = [],[]
    for (day,isin),s in sorted(unique.items()):
        progress('Reading '+identities[isin]['ticker']+' · '+day)
        decisions = dict(candidates(s.bars,s.rules['tick']))
        for i,b in enumerate(s.bars):
            if i<WINDOW or b.circuit_locked or not b.eligible or b.volume<=0:
                continue
            prefix = s.bars[:i+1]
            clock = b.closed_at.isoformat()
            raw = decisions.get(i)
            atr = atr_series(prefix,PATTERNS.atr_period)[-1]
            if not atr:
                continue
            names = forms[isin][clock] | set(raw['patterns'] if raw else [])
            example = Example(isin,day,b.closed_at,candles(prefix,atr),tuple(sorted(names)),tuple(reviews[isin][clock]))
            examples.append(example)
            if not raw or raw['direction']=='CONFLICT':
                continue
            row = simulate(s.bars,s.rules,signals=[(i,raw)])['outcomes'][0]
            if row['status'] not in UNKNOWN and row['status']!='RESOLVED':
                continue
            context=tape.at(isin,b.closed_at)
            vector,regime,_ = structure(prefix,raw,context)
            signals.append(Signal(example,vector,regime,raw,row,i,context.get('sector','Unverified'),context.get('cap_group','Unverified')))
    return unique,identities,examples,signals
