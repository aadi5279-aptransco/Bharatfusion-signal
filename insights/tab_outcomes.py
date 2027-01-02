"""Conservative replay of published conditional plans on subsequent tradable five-minute bars."""
from datetime import date, datetime, time, timedelta
from math import sqrt
import pandas as pd

from insights.alpha.research import adverse_fill
from insights.alpha.tariff_book import dated
from insights.config import IST,is_market_session
from insights.tab_evidence import number,ts
from insights.tab_store import fees_record

STEP=timedelta(minutes=5)


def replay(row,issued,frame,now,calendar,cas_by_day=None):
    if calendar is None or not isinstance(frame,pd.DataFrame) or not isinstance(frame.index,pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError('Reviewed calendar and timezone-aware five-minute candles required')
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError('Repeated or unordered execution candles')
    product=row['execution_instrument']
    cash=product['segment'] in ('NSE_EQ','BSE_EQ')
    delivery=row['source_tab'] in ('btst','swing-trades','positional')
    if delivery and row['direction']=='SELL' and cash:
        return {'status':'NO FILL','reason':'Overnight cash short requires a separate borrow arrangement'}
    end=date.fromisoformat(row['horizon'])
    start=issued.astimezone(IST)
    d=start.date()
    # Intraday positions use a conservative paper time-exit; BTST/longer ideas can carry.
    exit_clock=time(15,5) if cash else time(15,20)
    decision=start.replace(second=0,microsecond=0,minute=start.minute//5*5)+STEP
    next_open=(row['source_tab'] in ('swing-trades','positional') and start.time()>=time(15,15))
    plan=row['levels']
    sign=-1 if row['direction']=='SELL' else 1
    tick=number(row.get('tick'))
    qty=row.get('lot_size',1)
    if not tick or tick<=0 or type(qty) is not int or qty<1:raise ValueError('Dated tick and simulation quantity required')
    fill=None;entry_day=None;first=None
    while d<=end:
        if is_market_session(datetime.combine(d,time(10),IST),calendar) and not (next_open and d==start.date()):
            clock=max(decision,datetime.combine(d,time(9,15),IST))
            cas=(cas_by_day or {}).get(d.isoformat()) if cash else None
            limit=(time(15,25) if cas is False else time(15,15)) if row['source_tab']=='btst' else time(14,45)
            last=(time(15,25) if cas is False else time(15,10)) if cash else time(15,35)
            if not delivery or d==end:last=exit_clock
            while clock.time()<=last and clock.date()==d:
                if clock+STEP>now:return None
                if fill is None:
                    if first is None:first=clock
                    if clock.time()>=limit or clock-first>=timedelta(minutes=15):
                        return {'status':'NO FILL','reason':'Conditional entry expired','exit_at':clock.isoformat()}
                if clock not in frame.index:raise ValueError('Missing execution candle at '+clock.isoformat())
                bar=frame.loc[clock]
                o,h,l,c,v=(number(bar.get(k)) for k in ('open','high','low','close','volume'))
                if None in (o,h,l,c,v) or min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or v<0:
                    raise ValueError('Invalid execution candle')
                if fill is None:
                    if v<=0 or (h<plan['entry'] if sign>0 else l>plan['entry']):
                        clock+=STEP;continue
                    if sign*(o-plan['stop'])<=0 or sign*(o-plan['target1'])>=0:
                        return {'status':'NO FILL','reason':'Open crossed invalidation or target','exit_at':clock.isoformat()}
                    basis=max(o,plan['entry']) if sign>0 else min(o,plan['entry'])
                    if qty>.01*v:raise ValueError('Insufficient observed volume for the paper size')
                    fill=adverse_fill(basis,sign,(2+20*sqrt(qty/v))/10000,tick)
                    entry_day=d;entry_at=clock
                    if sign*(plan['target1']-fill)<=0:
                        return {'status':'NO FILL','reason':'Adverse entry exhausted target distance','exit_at':clock.isoformat()}
                stop=(l<=plan['stop']) if sign>0 else (h>=plan['stop'])
                target=(h>=plan['target1']) if sign>0 else (l<=plan['target1'])
                timeout=(not delivery or d==end) and clock.time()==exit_clock
                if v>0 and (stop or target or timeout):
                    # On the trigger candle the intrabar order is unknown. A stop takes precedence.
                    reason='SL' if stop else 'T1' if target else 'TIME EXIT'
                    if stop:basis=min(o,plan['stop']) if sign>0 else max(o,plan['stop'])
                    elif target:basis=plan['target1']
                    else:basis=c
                    if qty>.01*v:raise ValueError('Insufficient observed exit liquidity')
                    exit_price=adverse_fill(basis,-sign,(2+20*sqrt(qty/v))/10000,tick)
                    if row.get('fees'):
                        buy_fee=sell_fee=fees_record(row['fees'])
                    elif product['segment']=='NSE_EQ':
                        buy_fee,sell_fee=dated(entry_day,delivery),dated(d,delivery)
                    else:raise ValueError('Dated fees for the exact product are required')
                    costs=buy_fee.leg(fill,qty,sign,entry_day)['total']+sell_fee.leg(exit_price,qty,-sign,d)['total']
                    risk=sign*(fill-plan['stop'])*qty
                    return dict(status=reason,entry_at=entry_at.isoformat(),exit_at=(clock+STEP).isoformat(),entry=fill,
                                exit_price=exit_price,quantity=qty,costs_inr=round(costs,2),net_r=round(((exit_price-fill)*sign*qty-costs)/risk,6),
                                fee_versions=[buy_fee.version,sell_fee.version])
                clock+=STEP
            if delivery and d<end and cash and cas is None and now>=datetime.combine(d,time(15,15),IST):
                raise ValueError('Dated closing-auction eligibility required to replay the continuous session tail')
            if delivery and fill is None and d==start.date() and not next_open:
                if now>=datetime.combine(d,limit,IST):
                    return {'status':'NO FILL','reason':'Conditional entry window expired'}
                return None
            if fill is not None and (not delivery or d==end) and now>=datetime.combine(d,exit_clock,IST)+STEP:
                raise ValueError('Paper time exit lacks a tradable completed candle')
        d+=timedelta(days=1)
    if end<now.date() and fill is None:return {'status':'NO FILL','reason':'Entry window elapsed'}
    return None


def reconcile(service,now,calendar,limit=20):
    # 20 a cycle (was 4): the pre-market live check alone issues about 100 a day, so 4 every five minutes never caught up.
    store=service.tab_integration.store
    for key,issued,row in store.pending(limit):
        if row.get('source_tab')=='model':continue
        breathe=getattr(service,'_breathe',None)
        if callable(breathe):breathe('outcomes')          # one Dhan read a signal: let waiting batches in between
        moment=ts(issued)
        if not moment or moment>=now:continue
        status='Waiting for completed execution bars'
        try:
            inst=row['execution_instrument']
            frame=service.broker.history(inst,now,minutes=5,lookback_days=min(75,max(5,(now.date()-moment.date()).days+2)))
            if not row.get('fees'):
                facts=store.observations(str(inst['segment'])+':'+str(inst['id']),moment)
                row['fees']=facts.get('fees',{}).get('value')
            cas={}
            if row['source_tab'] in ('btst','swing-trades','positional'):
                end=min(now.date(),date.fromisoformat(row['horizon']))
                for delta in range((end-moment.date()).days+1):
                    day=moment.date()+timedelta(days=delta)
                    close=datetime.combine(day,time(15,15),IST)
                    obs=store.observations(str(inst['segment'])+':'+str(inst['id']),min(close,now)).get('cas_eligible')
                    if obs and ts(obs['asof']).date()==day:cas[day.isoformat()]=obs['value']
            result=replay(row,moment,frame,now,calendar,cas)
            if result:
                store.settle(key,now,result);status=result['status']
        except (ValueError,TypeError,KeyError,OSError,RuntimeError,IndexError) as exc:
            status=str(exc)[:150] if isinstance(exc,ValueError) else 'Execution history or dated terms unavailable'
        store.checked(key,now,status)
