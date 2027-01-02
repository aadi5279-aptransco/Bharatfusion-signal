"""Only application adapter for /patterns. No pattern formulas belong in tabs."""
from __future__ import annotations
from dataclasses import replace
from datetime import datetime, timedelta
import math
import json
import os
from pathlib import Path
import pandas as pd
from patterns import Bar, Context, PatternConfig, scan, CANDLE_NAMES, CHART_NAMES
from insights.config import IST
from insights.exchange_calendar import session_kind,special_sessions
from insights.pattern_policy import record

INTERVALS={'5m':5,'15m':15,'1h':60}
TIMEFRAMES=tuple(INTERVALS)+('daily','weekly','monthly')


def session_grid(f, minutes):
    """Align Dhan candles with complete 09:15-15:30 intervals.

    Dhan stamps a day's first candle at its first traded minute, however late that is,
    ends every hourly series with a 15-minute 15:15 candle, and continues F&O
    after the cash close. Anything else off the grid is left for the engine to reject.
    """
    start=f.index.hour*60+f.index.minute
    f=f[(start<555)|(start+minutes<=930)|((start-555)%minutes!=0)]
    if f.empty:return f
    start=f.index.hour*60+f.index.minute
    days=f.index.date
    first=[i==0 or days[i]!=days[i-1] for i in range(len(f))]
    stamps=[t-pd.Timedelta(minutes=(m-555)%minutes) if head and m>555 and not(t.second or t.microsecond) else t
            for t,m,head in zip(f.index,(int(m) for m in start),first)]
    f=f.copy();f.index=pd.DatetimeIndex(stamps)
    return f


def last_price_break(f):
    """First candle after an overnight move no regular cash session allows.

    Cash stocks trade inside 20% bands; across the saved NSE panel every larger
    gap was an unadjusted bonus, split or demerger, so shapes must not span it.
    """
    days=pd.Series(f.index.date,index=f.index)
    ratio=(f.open/f.close.shift()).where((days!=days.shift())&(f.close.shift()>0))
    broken=f.index[(ratio<.75)|(ratio>1.34)]
    return broken[-1] if len(broken) else None


def bars_from_frame(frame, timeframe, now, holidays, continuous=True):
    if timeframe not in TIMEFRAMES:raise ValueError('Unsupported pattern timeframe')
    if not isinstance(frame,pd.DataFrame) or not isinstance(frame.index,pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError('Timezone-aware dated OHLCV required')
    f=frame.copy();f.index=f.index.tz_convert(IST)
    if f.index.has_duplicates or not f.index.is_monotonic_increasing:raise ValueError('Duplicate or unordered candles')
    if not {'open','high','low','close','volume'}.issubset(f):raise ValueError('OHLCV columns missing')
    if holidays is None:raise ValueError('Configured exchange calendar required')
    broken=last_price_break(f[f.index<=now]) if continuous else None
    if broken is not None:f=f[f.index>=broken]
    # One-hour Muhurat and disaster-recovery sessions would look like false NR7, Doji
    # and Inside Bars, so they stay out of intraday and daily geometry. Their prices
    # are real trades and therefore still count towards weekly and monthly candles.
    special=special_sessions()
    kinds={d:session_kind(d,holidays,special) for d in set(f.index.date)}
    if timeframe in INTERVALS:
        minutes=INTERVALS[timeframe]
        f=session_grid(f,minutes)
        closed=f.index+pd.Timedelta(minutes=minutes)
        f=f[closed<=now]
        if any(kinds[d]=='CLOSED' for d in f.index.date):raise ValueError('Non-regular session requires reviewed session data')
        f=f[[kinds[d]!='SHORT' for d in f.index.date]]
        result=[]
        for r in f.itertuples():
            t=r.Index
            result.append(Bar(t.to_pydatetime(),(t+pd.Timedelta(minutes=minutes)).to_pydatetime(),
                float(r.open),float(r.high),float(r.low),float(r.close),float(r.volume),
                circuit_locked=bool(getattr(r,'circuit_locked',False)),eligible=bool(getattr(r,'eligible',True))))
        return tuple(result)
    f=f[f.index.normalize()+pd.Timedelta(hours=15,minutes=40)<=now]
    f.index=f.index.normalize()
    if f.index.has_duplicates:raise ValueError('Duplicate daily sessions')
    if any(kinds[d]=='CLOSED' for d in f.index.date):raise ValueError('Unreviewed special-session daily candle')
    if timeframe=='daily':
        f=f[[kinds[d]!='SHORT' for d in f.index.date]]
        # One price all day means the share was locked at its band; a shape on it cannot be bought.
        return tuple(Bar(t.to_pydatetime(),(t+pd.Timedelta(hours=15,minutes=40)).to_pydatetime(),
            float(r.open),float(r.high),float(r.low),float(r.close),float(r.volume),
            circuit_locked=bool(getattr(r,'circuit_locked',False)) or r.high==r.low,eligible=bool(getattr(r,'eligible',True))) for r in f.itertuples() for t in (r.Index,))
    # Explicit start/end buckets. A weekly bar is released only after Sunday,
    # a monthly bar only after calendar month-end. This conservatively avoids
    # guessing a special session during the remainder of the period.
    groups={}
    for r in f.itertuples():
        t=r.Index
        start=t-pd.Timedelta(days=t.weekday()) if timeframe=='weekly' else t.replace(day=1)
        groups.setdefault(start,[]).append((t,r))
    result=[]
    for start,rows in sorted(groups.items()):
        end=start+pd.Timedelta(days=7) if timeframe=='weekly' else start+pd.offsets.MonthBegin(1)
        if end>now:continue
        expected=[d.date() for d in pd.date_range(start,end-pd.Timedelta(days=1),freq='D')
                  if session_kind(d.date(),holidays,special) in ('REGULAR','FULL')]
        # Never aggregate incomplete periods. Brokers may omit a one-hour session.
        if [t.date() for t,r in rows if kinds[t.date()]!='SHORT']!=expected:continue
        rs=[r for t,r in rows]
        result.append(Bar(start.to_pydatetime(),end.to_pydatetime(),float(rs[0].open),
            max(float(r.high) for r in rs),min(float(r.low) for r in rs),float(rs[-1].close),
            sum(float(r.volume) for r in rs),any(bool(getattr(r,'circuit_locked',False)) for r in rs),all(bool(getattr(r,'eligible',True)) for r in rs)))
    return tuple(result)


def evidence(frame,timeframe,now,holidays,*,tick_size=None,eligibility_verified=False,all_time_history=False,config=None,continuous=True):
    """Morphology can be shown without inventing executable metadata.

    Confirmation describes closed geometry + volume. Unknown exchange eligibility
    or tick size suppresses plans at the adapter boundary, with explicit reasons.
    """
    empty=dict(engine='patterns-v1',timeframe=timeframe,patterns=[],confirmed=0,
               entry_ready=0,score_type='RULE SCORE — NOT PROBABILITY',research_only=True)
    try:
        b=bars_from_frame(frame,timeframe,now,holidays,continuous)
        broken=last_price_break(frame[frame.index<=now]) if continuous else None
        empty['price_break']=broken.tz_convert(IST).date().isoformat() if broken is not None else None
        if not b:return dict(empty,status='INSUFFICIENT COMPLETED HISTORY')
        known_tick=isinstance(tick_size,(int,float)) and math.isfinite(tick_size) and tick_size>0
        # Placeholder only for internal geometry; every computed plan is stripped
        # when tick metadata is absent. Never display an assumed tick-based entry.
        ctx=Context(tick_size=tick_size if known_tick else .01,all_time_history=all_time_history and broken is None)
        result=scan(b,timeframe,now,config=config,context=ctx)
        rows=[]
        for item in result:
            row=item.to_dict();reasons=[]
            if not known_tick:reasons.append('Instrument tick size unverified')
            if not eligibility_verified:reasons.append('Dated circuit/ban/surveillance eligibility unverified')
            row['geometry_confirmed']=row['confirmed']
            row['tested']=record(row['pattern'],row['direction'],timeframe)
            if not row['tested']['enabled']:reasons.append('Past tests: '+row['tested']['label'])
            row['entry_ready']=bool(row['confirmed'] and not reasons)
            if reasons:
                row.update(confirmed=False,status='forming',entry=None,stop=None,target=None)
                row['context']+=reasons
            rows.append(row)
        return dict(empty,status='READY — PATTERN RESEARCH',patterns=rows,
                    confirmed=sum(r['geometry_confirmed'] for r in rows),entry_ready=sum(r['entry_ready'] for r in rows),
                    asof=b[-1].closed_at.isoformat(),bars=len(b),
                    note='Closed pattern evidence is not a fill. Unknown eligibility suppresses entry levels. Scores are not win probabilities.')
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        return dict(empty,status='UNAVAILABLE',reason=str(exc)[:180])


def inspect(service,symbol,timeframe,now,holidays):
    if not isinstance(symbol,str) or not 0<len(symbol.strip())<=64:raise ValueError('Choose a mapped stock or index')
    if timeframe not in TIMEFRAMES:raise ValueError('Choose 5m, 15m, 1h, daily, weekly or monthly')
    if not service._job_lock.acquire(blocking=False):
        return dict(status='BUSY — background scan in progress; retry shortly',patterns=[])
    try:
        item=service._lookup(symbol.strip())
        if item is None and getattr(service,'nifty500',None) is not None:
            normalize=lambda v:''.join(c for c in str(v).upper() if c.isalnum())
            members,_=service.nifty500.resolve(now)
            matches=[x for x in members if normalize(symbol) in (normalize(x.get('symbol','')),normalize(x.get('ticker','')))]
            identities={(x['segment'],str(x['id'])) for x in matches}
            if len(identities)==1:item=matches[0]
        if item is None:raise ValueError('Symbol not found unambiguously in Dhan/NIFTY 500 mapping')
        if timeframe in INTERVALS:
            frame=service.broker.history(item,now,minutes=INTERVALS[timeframe],lookback_days=30)
        else:frame=service.broker.daily(item,now,days=1600 if timeframe=='monthly' else 800 if timeframe=='weekly' else 450)
        config=load_config()
        result=evidence(frame,timeframe,now,holidays,tick_size=item.get('tick_size'),config=config)
        return dict(result,symbol=item['symbol'],catalogue=list(CANDLE_NAMES+CHART_NAMES))
    finally:service._job_lock.release()


def load_config():
    path=os.getenv('INSIGHTS_PATTERNS_CONFIG')
    if not path:return PatternConfig()
    raw=Path(path).read_text(encoding='utf-8')
    if len(raw)>64000:raise ValueError('Pattern config too large')
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('Pattern config must be an object')
    try:return PatternConfig(**value)
    except (TypeError,ValueError) as exc:raise ValueError('Invalid pattern config: '+str(exc)) from None
