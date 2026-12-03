"""Walk-forward alternatives to the original exit, evaluated only inside the simulator."""
from collections import defaultdict
from datetime import date, timedelta
from math import sqrt
from statistics import mean

from insights.alpha.outcome_replay import EXIT_BY, LABELS, QUANTITY
from insights.alpha.readiness import timestamp
from insights.alpha.research import adverse_fill, money
from insights.alpha.tariff_book import dated
from patterns.math import rounded

ARMS=('original','atr_trail','partial_breakeven','early_time_exit')


def simulate(s,session,arm):
    if arm=='original':
        return s.outcome
    bars=session.bars
    start=s.bar+1
    direction=1 if s.raw['direction']=='BUY' else -1
    rules=session.rules
    atr=s.features[3]*bars[s.bar].close
    prior=bars[s.bar-19:s.bar+1]
    share=QUANTITY/mean(b.volume for b in prior)
    if share>LABELS.max_participation:
        return dict(status='REJECTED_CAPACITY')
    if arm=='partial_breakeven' and QUANTITY%(2*rules['lot']):
        return dict(status='LOT_INCOMPATIBLE')
    slip=(LABELS.base_slippage_bps+LABELS.impact_bps*sqrt(share))/10000
    step=rules['tick']
    future=[b for b in bars[start:start+LABELS.horizon] if b.closed_at.time()<=EXIT_BY]
    if arm=='early_time_exit':
        future=future[:max(1,LABELS.horizon//2)]
    if not future:
        return dict(status='AFTER_ENTRY_WINDOW')
    fees=dated(date.fromisoformat(s.day))
    entry=adverse_fill(future[0].open,direction,slip,step)
    if not future[0].low<=entry<=future[0].high or not rules['lower']<entry<rules['upper']:
        return dict(status='UNSUPPORTED_FILL')
    stop=rounded(entry-direction*atr*LABELS.stop_atr,step,direction<0)
    target=rounded(entry+direction*atr*LABELS.target_atr,step,direction>0)
    risk=abs(entry-stop)
    if risk<=0:
        return dict(status='UNSUPPORTED_FILL')
    partial=rounded(entry+direction*risk,step,direction>0)
    quantity=QUANTITY
    net=-fees.leg(entry,quantity,direction,future[0].time.date())['total']
    for i,b in enumerate(future):
        if b.circuit_locked or not b.eligible or quantity>b.volume*LABELS.max_participation:
            return dict(status='QUARANTINED_LIQUIDITY')
        stop_hit=b.low<=stop if direction==1 else b.high>=stop
        touch=lambda p: b.high>=p if direction==1 else b.low<=p
        exits=[]
        if stop_hit:
            price=min(stop,b.open) if direction==1 else max(stop,b.open)
            exits=[(price,quantity)]
        else:
            if arm=='partial_breakeven' and quantity==QUANTITY and touch(partial):
                exits.append((partial,QUANTITY//2))
                stop=entry  # Effective from the next bar.
            left=quantity-sum(n for _,n in exits)
            if touch(target):
                exits.append((target,left))
            elif i==len(future)-1:
                exits.append((b.close,left))
            if arm=='atr_trail':
                new=rounded(b.close-direction*atr,step,direction<0)
                stop=max(stop,new) if direction==1 else min(stop,new)
        for price,n in exits:
            fill=adverse_fill(price,-direction,slip,step)
            if not b.low<=fill<=b.high or not rules['lower']<fill<rules['upper']:
                return dict(status='UNSUPPORTED_FILL')
            net+=direction*(fill-entry)*n-fees.leg(fill,n,-direction,b.time.date())['total']
            quantity-=n
        if quantity==0:
            return dict(status='RESOLVED',end=b.closed_at.isoformat(),net_r=net/(risk*QUANTITY),net_inr=money(net))
    return dict(status='PENDING')


def walk(sessions,signals,days):
    by_day=defaultdict(list)
    for s in signals:
        by_day[s.day].append(s)
    daily={}
    for d in days:
        result={}
        for arm in ARMS:
            net=0.
            locked={}
            unknown=False
            for s in sorted(by_day[d],key=lambda x:x.example.known):
                isin=s.example.isin
                if isin in locked and s.example.known<locked[isin]:
                    continue
                r=simulate(s,sessions[d,isin],arm)
                if r['status']=='RESOLVED':
                    net+=r['net_inr']
                    locked[isin]=timestamp(r['end'])
                elif r['status'] not in ('AFTER_ENTRY_WINDOW','REJECTED_CAPACITY'):
                    unknown=True
                    break
            result[arm]=None if unknown else money(net)
        daily[d]=result
    folds=[]
    for i in range(10,len(days),5):
        test=days[i:i+5]
        train=[d for d in days[:i] if date.fromisoformat(d)+timedelta(days=1)<date.fromisoformat(test[0])]
        eligible=[arm for arm in ARMS if all(daily[d][arm] is not None for d in train)]
        if not train or not eligible:
            continue
        arm=max(eligible,key=lambda k:sum(daily[d][k] for d in train))
        def total(k):
            return money(sum(daily[d][k] for d in test)) if all(daily[d][k] is not None for d in test) else None
        folds.append(dict(arm=arm,train_end=train[-1],test=test,chosen_net_inr=total(arm),original_net_inr=total('original')))
    return dict(scope='SIMULATION_ONLY',trials=list(ARMS),folds=folds)
