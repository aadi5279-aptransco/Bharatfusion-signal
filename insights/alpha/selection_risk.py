"""Selection risk on aligned out-of-sample daily portfolio returns."""
from itertools import combinations
from math import e, sqrt
from statistics import NormalDist

import numpy as np

NORMAL = NormalDist()
GAMMA = .5772156649015329
GROUPS = 6
BOOTSTRAPS = 999


def partitions(days,purge_days=1):
    """All 15 pairs of six chronological groups. Purge the whole date either side.

    Intraday labels cannot cross their verified session close. A further 24-hour
    embargo is applied on both sides of each test group. Multi-day labels need a
    purge longer than their holding period.
    """
    from datetime import date
    groups=[list(g) for g in np.array_split(sorted(set(days)),GROUPS)]
    if any(not g for g in groups):
        return
    for a,b in combinations(range(GROUPS),2):
        test=groups[a]+groups[b]
        test_dates=[date.fromisoformat(str(d)) for d in test]
        train=[d for group in groups for d in group
               if all(abs((date.fromisoformat(str(d))-t).days)>purge_days for t in test_dates)]
        yield (a,b),train,sorted(test)


def sharpe(values):
    if len(values)<2:
        return None
    vol=float(np.std(values,ddof=1))
    return float(np.mean(values)/vol) if vol>1e-12 else None


def deflated(returns,trials):
    x=np.asarray(returns,float)
    sr=sharpe(x)
    if sr is None or len(trials)<2 or len(x)<4:
        return None
    n=len(trials)
    dispersion=float(np.std(trials,ddof=1))
    threshold=dispersion*((1-GAMMA)*NORMAL.inv_cdf(1-1/n)+GAMMA*NORMAL.inv_cdf(1-1/(n*e)))
    z=(x-x.mean())/x.std()
    denom=1-float(np.mean(z**3))*sr+(float(np.mean(z**4))-1)*sr*sr/4
    return NORMAL.cdf((sr-threshold)*sqrt((len(x)-1)/denom)) if denom>0 else None


def overfit(matrix):
    """CSCV on independent strategy columns. Tied IS winners use the worst tied OOS rank."""
    if len(matrix)<2*GROUPS or matrix.shape[1]<2:
        return None
    groups=np.array_split(np.arange(len(matrix)),GROUPS)
    logits=[]
    for selected in combinations(range(GROUPS),GROUPS//2):
        inside=np.concatenate([g for i,g in enumerate(groups) if i in selected])
        outside=np.concatenate([g for i,g in enumerate(groups) if i not in selected])
        r1=[sharpe(v) for v in matrix[inside].T]
        r2=[sharpe(v) for v in matrix[outside].T]
        if None in r1 or None in r2:
            return None
        best=max(r1)
        winners=[i for i,x in enumerate(r1) if abs(x-best)<1e-12]
        # Ties receive the lower rank, including the all-equal case.
        rank=min(1+sum(other<r2[i]-1e-12 for other in r2) for i in winners)
        frac=rank/(len(r2)+1)
        logits.append(float(np.log(frac/(1-frac))))
    return dict(probability=sum(v<=0 for v in logits)/len(logits),splits=len(logits))


def reality_check(matrix,baseline,seed=837):
    """White-style centered moving-block bootstrap of the best mean excess return."""
    diff=np.asarray(matrix)-np.asarray(baseline)[:,None]
    n=len(diff)
    if n<12:
        return None
    observed=float(np.max(diff.mean(axis=0)))
    centred=diff-diff.mean(axis=0)
    block=max(2,round(n**(1/3)))
    rng=np.random.default_rng(seed)
    exceed=0
    for _ in range(BOOTSTRAPS):
        start=rng.integers(n,size=(n+block-1)//block)
        idx=((start[:,None]+np.arange(block))%n).ravel()[:n]
        exceed+=float(np.max(centred[idx].mean(axis=0)))>=observed
    return dict(p=(exceed+1)/(BOOTSTRAPS+1),draws=BOOTSTRAPS,block_dates=block)


def drawdown(values):
    curve=np.r_[0.,np.cumsum(values)]
    return float(np.max(np.maximum.accumulate(curve)-curve))


def selection_metrics(rows,strategies,benchmarks):
    if not rows or not strategies or any(r.get(k) is None for r in rows for k in (*strategies,*benchmarks)):
        return dict(status='INCOMPLETE_COMMON_RETURNS',winner=None)
    matrix=np.array([[r[k] for k in strategies] for r in rows],float)
    # The predeclared order chooses the simpler candidate on equal net return.
    best=int(np.argmax(matrix.mean(axis=0)))
    trial_srs=[sharpe(v) for v in matrix.T]
    reality={k:reality_check(matrix,[r[k] for r in rows]) for k in benchmarks}
    pbo=overfit(matrix)
    return dict(status='MEASURED',winner=strategies[best],dates=len(rows),trial_count=len(strategies),
                mean_daily_return={k:float(np.mean([r[k] for r in rows])) for k in (*strategies,*benchmarks)},
                deflated_sharpe=deflated(matrix[:,best],trial_srs) if None not in trial_srs else None,
                pbo=pbo,reality_checks=reality,drawdowns={k:drawdown([r[k] for r in rows]) for k in (*strategies,*benchmarks)})
