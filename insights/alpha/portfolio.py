"""Point-in-time concentration limits and bounded Thompson sampling for research attention."""
from collections import defaultdict
from hashlib import sha256
from random import Random
from math import isfinite
import numpy as np


def risk_size(model,p,price,atr,volume,lot,capital,risk_cap,max_participation):
    if not p['take'] or model['win']<=0 or model['loss']>=0 or min(price,atr,volume,lot)<=0:
        return 0
    probability=min(p['probability'],p['probability_band'][0])
    kelly=max(0.,probability-(1-probability)*abs(model['loss'])/model['win'])*.25
    bound=min(100,capital*min(risk_cap,kelly)/atr,capital/price,volume*max_participation)
    return int(bound//lot)*lot


def conflict(item,open_positions,capital,policy):
    notional=item.get('margin',item['price']*item['quantity'])
    risk=item['atr']*item['quantity']
    if item['quantity']<1 or risk>capital*policy.trade_risk_pct:
        return 'Per-trade risk or capacity limit'
    if len(open_positions)>=policy.max_positions:
        return 'Concurrent position limit'
    if sum(p.get('margin',p['price']*p['quantity']) for p in open_positions)+notional>capital:
        return 'Capital allocated'
    sector=item.get('sector') or 'Unverified'
    group=[p for p in open_positions if (p.get('sector') or 'Unverified')==sector]
    if (sector=='Unverified' and group) or sum(p['atr']*p['quantity'] for p in group)+risk>capital*policy.sector_risk_pct:
        return 'Sector exposure limit'
    for p in open_positions:
        if p['isin']==item['isin']:
            return 'Existing position'
        # Align actual 5m timestamps, avoiding cross-day or shifted correlation.
        common=sorted(set(p['returns'])&set(item['returns']))[-20:]
        if len(common)<12:
            return 'Insufficient overlapping price history'
        a,b=(np.array([x['returns'][k] for k in common]) for x in (p,item))
        if a.std()<1e-12 or b.std()<1e-12 or abs(float(np.corrcoef(a,b)[0,1]))>=.80:
            return 'Correlated or unmeasurable exposure'
    return None


def returns(bars):
    window=bars[-21:]
    return {b.closed_at.isoformat():b.close/a.close-1 for a,b in zip(window,window[1:])}


def attention(observations,context,date_key):
    """Rank review arms from closed paper outcomes; exploration never changes an issued trade."""
    arms=defaultdict(lambda:[0,0])
    for r in observations:
        if r['regime']!=context or r['rules']['status']!='RESOLVED':
            continue
        for name in r['patterns']:
            net=r['rules']['net_r']
            if isfinite(net):
                arms[name][int(net<=0)]+=1
    if not arms:
        return []
    rng=Random(int.from_bytes(sha256((date_key+'|'+context).encode()).digest()[:8],'big'))
    explore=rng.random()<.10
    result=[]
    for name,(wins,losses) in sorted(arms.items()):
        posterior=(wins+1)/(wins+losses+2)
        score=rng.betavariate(wins+1,losses+1) if explore else posterior
        result.append(dict(pattern=name,observations=wins+losses,success_mean=posterior,priority=score,
                           exploration=explore,regime=context))
    return sorted(result,key=lambda o:(-o['priority'],o['pattern']))
