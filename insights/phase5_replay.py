"""Replay hash-checked research exports using only their pre-holdout chart excerpts."""
from collections import defaultdict
from datetime import datetime, timedelta
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

from insights.alpha import challengers
from insights.alpha.lab_data import NAMES, WINDOW, structure
from insights.alpha.readiness import timestamp
from insights.alpha.report_check import inspect_report
from insights.indicators import add_features
from insights.config import IST
from insights.phase5_gold import read_gold
from patterns import Bar, Context, scan


def reference_parity(frame):
    try:
        import talib
    except ImportError:
        return dict(status='BLOCKED', reason='TA-Lib reference dependency missing')
    if len(frame)<201:
        return dict(status='BLOCKED', reason='EMA200 comparison requires at least 201 completed candles')
    high, low, close = (frame[k].to_numpy(dtype=float) for k in ('high','low','close'))
    references = {f'ema{period}':talib.EMA(close,period) for period in (9,20,21,50,200)}
    references.update(atr=talib.ATR(high,low,close,14),adx=talib.ADX(high,low,close,14))
    calculated = add_features(frame)
    results = {}
    for name, expected in references.items():
        actual = calculated[name].to_numpy()
        results[name] = dict(equal=bool(np.allclose(actual,expected,rtol=1e-11,atol=1e-10,equal_nan=True)),
                             max_absolute_error=float(np.nanmax(np.abs(actual-expected))))
    return dict(status='PASS' if all(x['equal'] for x in results.values()) else 'FAIL',
                reference='TA-Lib '+talib.__version__,indicators=results)


def replay(export, gold=None):
    summary = inspect_report(export)
    if summary['issues']:
        raise ValueError('Research export failed integrity or chronology checks')
    cutoff = timestamp(export['holdout_start'])
    unique = {}
    for detection in export['detections']:
        for row in detection['chart_bars']:
            start = timestamp(row['time'])
            close = start+timedelta(minutes=5)
            if close >= cutoff or close > timestamp(detection['available_at']):
                raise ValueError('Candle unavailable at decision time or reserved for holdout')
            unique[start] = Bar(start,close,*(row[k] for k in ('open','high','low','close','volume')),eligible=False)
    bars = tuple(unique[key] for key in sorted(unique))
    if len(bars)!=summary['research_bars']:
        return dict(status='BLOCKED',reason='Chart excerpts do not reconstruct the complete research window',
                    recovered_bars=len(bars),expected_bars=summary['research_bars'])
    # Nonzero fixed coefficients exercise the deployed logistic scoring code without
    # fitting anything to the evaluated chart. Its numbers have no trading meaning.
    d = len(NAMES)
    witness = dict(kind='logistic',linear=dict(centre=np.zeros(d),scale=np.ones(d),
                                                beta=np.linspace(-.012,.018,d),bias=-.1))
    group = defaultdict(list)
    for bar in bars:
        group[bar.time.date()].append(bar)
    mismatch = defaultdict(list)
    clocks = evidence = probes = 0
    score_values = set()
    elapsed = []
    ctx = Context(source='Immutable Dhan snapshot; research geometry only')
    at_closes={}
    for i,bar in enumerate(bars):
        cutoff_time=bar.closed_at
        prefix=bars[:i+1]
        left=scan(prefix,'5m',cutoff_time,context=ctx)
        right=scan(bars,'5m',cutoff_time,context=ctx)
        clocks+=1
        if gold is not None:
            at_closes[cutoff_time]={item.pattern for item in left if item.available_at==cutoff_time}
        evidence+=len(left)
        if left!=right:
            mismatch['rules'].append(cutoff_time.isoformat())
    for session in group.values():
        for i in range(WINDOW,len(session)):
            bar=session[i]
            raw=dict(known_at=bar.closed_at.isoformat(),direction='BUY',patterns=[],rule_score=50.)
            start=perf_counter()
            a=structure(session[:i+1],raw)
            b=structure(session,raw)
            if a[:2]!=b[:2] or not np.array_equal(a[2],b[2]):
                mismatch['model_inputs'].append(raw['known_at'])
            pred_a=challengers.raw_scores(witness,np.asarray([a[0]]))[0]
            pred_b=challengers.raw_scores(witness,np.asarray([b[0]]))[0]
            if not np.array_equal(pred_a,pred_b) or not np.isfinite(pred_a).all():
                mismatch['model_output'].append(raw['known_at'])
            score_values.add(float(pred_a[0]))
            elapsed.append((perf_counter()-start)*1000)
            probes+=1
    df=pd.DataFrame([{k:getattr(b,k) for k in ('open','high','low','close','volume')} for b in bars],
                    index=pd.DatetimeIndex([b.time for b in bars]))
    parity=reference_parity(df)
    exercised=clocks>0 and evidence>0 and probes>0 and len(score_values)>1
    status='FAIL' if mismatch or parity['status']=='FAIL' else 'BLOCKED' if not exercised or parity['status']=='BLOCKED' else 'PASS'
    gold_result=read_gold(gold,at_closes,summary['report_id'],datetime.now(IST)) if gold else dict(status='BLOCKED',reason='Independent labelled panel not supplied')
    return dict(status=status,gold=gold_result,report_id=summary['report_id'],symbol=summary['symbol'],source='Saved Dhan research export',
                research_bars=len(bars),bars_per_session={str(k):len(v) for k,v in group.items()},
                rule_clocks=clocks,rule_outputs_compared=evidence,model_comparisons=probes,
                distinct_witness_scores=len(score_values),model_kind='Fixed logistic diagnostic, no fit or champion evaluation',
                mismatch=dict(mismatch),reference_parity=parity,gold_reviews=summary['reviewed_detections'],
                holdout_start=cutoff.isoformat(),holdout_evaluated=False,optimisation_trials=0,
                p95_paired_feature_and_score_ms=float(np.percentile(elapsed,95)) if elapsed else None)


def load_replay(path,gold=None):
    return replay(json.loads(Path(path).read_text(encoding='utf-8-sig')),gold)
