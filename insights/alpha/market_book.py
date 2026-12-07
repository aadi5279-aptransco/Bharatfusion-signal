"""One decision clock and one paper balance across cash, fixed contracts and completed chart intervals."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from math import floor, isclose, isfinite, sqrt
from statistics import mean

from insights.alpha.lab_data import Example, Signal, WINDOW, structure
from insights.alpha.outcome_replay import LABELS, PATTERNS
from insights.alpha.portfolio import returns
from insights.alpha.readiness import timestamp
from insights.alpha.research import Candidate, label, money
from insights.config import IST
from patterns import Bar, Context, scan
from patterns.math import atr_series

STEP=timedelta(minutes=5)
FRAMES=('5m','15m','1h','daily','weekly','monthly')
VERSION='shared-cash-contract-book-v1'
SCOPE='NSE cash and fixed contracts · intraday paper execution'
LIMIT=260


def sleeve(item):
    if item['instrument']=='EQUITY':
        return item['isin']
    return '/'.join([item['ticker'],item['instrument'],item.get('side','FUT')])


def identity(item):
    return (item['segment'],str(item['id']),item.get('expiry'),item.get('strike'),item.get('side'))


def descriptor(item):
    return {k:item[k] for k in ('ticker','segment','instrument','side','underlying','isin') if k in item}


def merge(group,start=None,end=None):
    return Bar(start or group[0].time,end or group[-1].closed_at,group[0].open,max(b.high for b in group),
               min(b.low for b in group),group[-1].close,sum(b.volume for b in group),
               any(b.circuit_locked for b in group),all(b.eligible for b in group))


def chunks(bars,width):
    output=[]
    for i in range(0,len(bars)-width+1,width):
        group=bars[i:i+width]
        if group[-1].closed_at-group[0].time==STEP*width and group[-1].closed_at.time()<=time(15,30):
            output.append(merge(group))
    return output


def packed(b):
    return [b.time.isoformat(),b.closed_at.isoformat(),b.open,b.high,b.low,b.close,b.volume,b.circuit_locked,b.eligible]


def unpack(row):
    return Bar(timestamp(row[0]),timestamp(row[1]),*row[2:])


def weekdays(first,last,calendars):
    while first<=last:
        if first.weekday()<5 and first.isoformat() not in calendars.get(first.year,()):
            yield first
        first+=timedelta(days=1)


def history_summary(session):
    bars=session.bars
    # The daily research price is the completed continuous session. An auction print is a different price series.
    cutoff=datetime.combine(bars[0].time.date(),time(16),IST)
    return dict(day=session.day,identity=list(identity(session.instrument)),
                daily=packed(merge(bars,bars[0].time,cutoff)),
                intraday={frame:[packed(b) for b in chunks(bars,w)] for frame,w in [('15m',3),('1h',12)]})


def prior_charts(summaries,day,item,calendars):
    """Keep a contiguous suffix for this exact security. A missing session or a roll resets the series."""
    by_day={r['day']:r for r in summaries if r['day']<day and tuple(r['identity'])==identity(item)}
    out={k:[] for k in FRAMES}
    if not by_day:
        return out
    selected=[]
    for d in weekdays(date.fromisoformat(min(by_day)),date.fromisoformat(day)-timedelta(days=1),calendars):
        if d.isoformat() in by_day:
            selected.append(by_day[d.isoformat()])
        else:
            selected=[]
    for frame in ('15m','1h'):
        out[frame]=[unpack(b) for r in selected[-55:] for b in r['intraday'][frame]][-LIMIT:]
    all_daily=[unpack(r['daily']) for r in selected]
    out['daily']=all_daily[-LIMIT:]
    for frame in ('weekly','monthly'):
        buckets=defaultdict(list)
        for b in all_daily:
            d=b.time.date()
            start=d-timedelta(days=d.weekday()) if frame=='weekly' else d.replace(day=1)
            buckets[start].append(b)
        for start,bars in sorted(buckets.items()):
            end=start+timedelta(days=7) if frame=='weekly' else (start.replace(day=28)+timedelta(days=4)).replace(day=1)
            if end.isoformat()>day or {b.time.date() for b in bars}!=set(weekdays(start,end-timedelta(days=1),calendars)):
                continue
            out[frame].append(merge(bars,datetime.combine(start,time(),IST),datetime.combine(end,time(),IST)))
    return out


@dataclass
class Session:
    day: str
    instrument: dict
    rules: dict
    bars: tuple
    fees: object
    cutoff: datetime
    oi: tuple = ()


def contract_bars(rows,item,rules,day,*,complete):
    from insights.alpha.contract_replay import reviewed
    opening,close,cutoff,fees=reviewed(rules,date.fromisoformat(day),item)
    if opening.time()!=time(9,15) or close.time()>time(16):
        raise ValueError('The portfolio uses dated regular sessions anchored at 09:15 IST.')
    bars=[]
    oi=[]
    for r in rows:
        t=timestamp(r['time'])
        if t.date().isoformat()!=day:
            continue
        prices=[r[k] for k in ('open','high','low','close')]
        volume=r['volume']*(rules['lot'] if rules['volume_unit']=='LOTS' else 1)
        if (t!=opening+len(bars)*STEP or t+STEP>close or not all(isfinite(p) and p>0 and
                isclose(p/rules['tick'],round(p/rules['tick']),rel_tol=0,abs_tol=1e-4) for p in prices)
                or prices[2]>min(prices[0],prices[3]) or prices[1]<max(prices[0],prices[3]) or not isfinite(volume) or volume<0):
            raise ValueError('Contract candles disagree with the dated grid, tick or OHLCV bounds.')
        bars.append(Bar(t,t+STEP,*prices,volume,prices[2]<=rules['lower'] or prices[1]>=rules['upper'],rules['eligible']))
        oi.append(r.get('open_interest'))
    if complete and (not bars or bars[-1].closed_at!=close):
        raise ValueError('The entire dated fixed-contract session is needed.')
    return Session(day,item,rules,tuple(bars),fees,cutoff,tuple(oi))


def evidence_at(prefix,prior,frames,tick,first_slot):
    slot=prefix[-1].closed_at
    found=[]
    for frame in frames:
        if frame=='5m':
            chart=list(prefix)
        elif frame in ('15m','1h'):
            width=3 if frame=='15m' else 12
            if len(prefix)%width:
                continue
            chart=(prior[frame]+chunks(prefix,width))[-LIMIT:]
        else:
            if not first_slot or not prior[frame]:
                continue
            chart=prior[frame]
            if frame in ('weekly','monthly'):
                d=slot.date()
                boundary=d-timedelta(days=d.weekday()) if frame=='weekly' else d.replace(day=1)
                if chart[-1].closed_at.date()!=boundary or any(b.time.date()>=boundary for b in prior['daily']):
                    continue
        if len(chart)<WINDOW or chart[-1].closed_at>slot:
            continue
        found.extend((frame,p,chart) for p in scan(tuple(chart),frame,slot,PATTERNS,Context(tick_size=tick))
                     if p.confirmed and p.direction in ('BUY','SELL') and p.available_at==chart[-1].closed_at)
    return found


def decision_input(session,i,prior,frames,context):
    prefix=session.bars[:i+1]
    bar=prefix[-1]
    slot=bar.closed_at
    if (i<WINDOW or not time(11)<=slot.time()<=time(14,55) or slot+2*STEP>session.cutoff or
            bar.circuit_locked or not bar.eligible or bar.volume<=0 or sum(b.volume for b in prefix[-WINDOW-1:-1])<=0):
        return None
    found=evidence_at(prefix,prior,frames,session.rules['tick'],slot.time()==time(11))
    if len({p.direction for _,p,_ in found})!=1:
        return None
    primary,best,chart=max(found,key=lambda e:e[1].score)
    raw=dict(known_at=slot.isoformat(),direction=best.direction,patterns=sorted({p.pattern for _,p,_ in found}),
             rule_score=best.score,timeframes=[f for f in frames if any(k==f for k,_,_ in found)],primary_chart=primary,
             product=session.instrument['instrument'])
    ctx=dict(context)
    if session.instrument['instrument'] in ('FUTIDX','OPTIDX'):
        ctx.update(sector='Index',cap_group='Index')
    if session.oi and i>0 and session.oi[i] is not None and session.oi[i-1] and session.oi[i-1]>0:
        ctx['oi_change']=session.oi[i]/session.oi[i-1]-1
    atr=atr_series(prefix,PATTERNS.atr_period)[-1]
    if not atr or atr<=0:
        return None
    features,regime,window=structure(prefix,raw,ctx)
    if primary!='5m':
        from insights.alpha.geometry_models import candles
        window=candles(chart,atr_series(chart,PATTERNS.atr_period)[-1])
    names=tuple(sorted({p.pattern for frame,p,_ in found if frame==primary}))
    s=Signal(Example(sleeve(session.instrument),session.day,slot,window,names,()),
             features,regime,raw,{},i,ctx.get('sector','Unverified'),ctx.get('cap_group','Unverified'))
    return s


def reservation(session,s,quantity):
    price=session.bars[s.bar].close
    rules=session.rules
    item=session.instrument
    # Reserve enough for any valid gap up to the pre-open band at the future fill.
    margin=rules['upper']*quantity
    if item['instrument']!='EQUITY':
        buy=s.raw['direction']=='BUY'
        margin=quantity/rules['lot']*rules['margin_buy_per_lot' if buy else 'margin_sell_per_lot']
        if buy and item['instrument'].startswith('OPT'):
            margin=max(margin,rules['upper']*quantity)
    return dict(isin=item['ticker'],sector=s.sector,quantity=quantity,price=price,
                atr=s.features[3]*price,margin=margin,returns=returns(session.bars[:s.bar+1]))


def quantity_for(session,s,p,model,capital,policy):
    if not p['take'] or p['score_r']<=0 or model['win']<=0 or model['loss']>=0:
        return 0
    lot=session.rules['lot']
    one=reservation(session,s,lot)
    lower=min(p['probability'],p['probability_band'][0])
    fraction=max(0.,lower-(1-lower)*abs(model['loss'])/model['win'])*.25
    risk_budget=capital*min(fraction,policy.trade_risk_pct)
    vol=mean(b.volume for b in session.bars[s.bar-WINDOW+1:s.bar+1])
    return lot*floor(max(0,min(capital/one['margin'],risk_budget/(lot*one['atr']),vol*LABELS.max_participation/lot)))


def estimated_friction(session,s,quantity):
    """Forecast the round trip from the known premium/price, dated fees, ATR and prior traded units."""
    b=session.bars[s.bar]
    side=1 if s.raw['direction']=='BUY' else -1
    fees=sum(session.fees.leg(b.close,quantity,sign,b.time.date())['total'] for sign in (side,-side))
    vol=mean(bar.volume for bar in session.bars[s.bar-WINDOW+1:s.bar+1])
    impact=(LABELS.base_slippage_bps+LABELS.impact_bps*sqrt(quantity/vol))/10000
    return (fees/quantity+2*b.close*impact)/(s.features[3]*b.close)


def priced_decision(session,s,estimate,model,capital,policy):
    qty=quantity_for(session,s,estimate,model,capital,policy)
    if not qty:
        return estimate,0
    projected=estimated_friction(session,s,qty)
    extra=max(0.,projected-model.get('embedded_friction_r',0.))
    updated=dict(estimate,score_r=estimate['score_r']-extra,
                 expected_net_r=estimate.get('expected_net_r',estimate['score_r'])-extra,
                 projected_friction_r=projected,additional_friction_r=extra)
    if estimate.get('interval_r'):
        updated['interval_r']=[v-extra for v in estimate['interval_r']]
    updated['take']=updated['score_r']>0
    return updated,qty if updated['take'] else 0


def resolve(session,s,quantity,*,stress=None,capital,config=LABELS):
    bar=session.bars[s.bar]
    fill=bar.closed_at+STEP*(2 if stress=='delay' else 1)
    remaining=(session.cutoff-fill)//STEP
    if not quantity or remaining<1:
        return dict(status='ABSTAIN',net_r=0)
    if reservation(session,s,quantity)['margin']>capital:
        return dict(status='REJECTED_CAPACITY')
    mult=2 if stress=='cost_x2' else 1
    cfg=replace(config,horizon=min(remaining,config.horizon),base_slippage_bps=mult*config.base_slippage_bps,
                impact_bps=mult*config.impact_bps)
    sign=1 if s.raw['direction']=='BUY' else -1
    tick=session.rules['tick']
    candidate=Candidate(s.raw['known_at'],fill,sign,s.features[3]*bar.close,quantity,tick,
                        mean(b.volume for b in session.bars[s.bar-WINDOW+1:s.bar+1]),True,session.rules['lot'])
    i=s.bar+(fill-bar.time)//STEP
    result=label(candidate,session.bars[i:i+cfg.horizon],session.fees,session.cutoff,cfg)
    if result['status']=='RESOLVED':
        if not all(session.rules['lower']<result[k]<session.rules['upper'] for k in ('entry','exit')):
            return dict(status='OPERATING_RANGE_REVIEW')
        if (session.instrument['instrument']=='EQUITY' or (session.instrument['instrument'].startswith('OPT') and sign==1)) and result['entry']*quantity>capital:
            return dict(status='REJECTED_CAPACITY')
        costs=mult*sum(v['total'] for v in result['fees'].values())
        gross=quantity*sign*(result['exit']-result['entry'])
        risk=quantity*abs(result['entry']-result['stop'])
        result.update(quantity=quantity,fees_inr=money(costs),net_inr=money(gross-costs),net_r=(gross-costs)/risk,
                      costs_r=costs/risk,success=gross>costs,entry_friction_r=estimated_friction(session,s,quantity))
    return result
