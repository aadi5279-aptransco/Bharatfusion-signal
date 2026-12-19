"""Attach closed chart evidence to the instrument and holding period that produced a setup."""
from datetime import date, datetime, time
from math import isfinite

import pandas as pd

from insights.config import IST
from insights.ai_dashboard import traps
from insights.pattern_engine import bars_from_frame, evidence, load_config
from insights import pattern_policy


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError):
        return None
    return n if isfinite(n) else None


def as_date_set(calendar):
    return None if calendar is None else {date.fromisoformat(d) if isinstance(d, str) else d for d in calendar}


def chart(frame, timeframe, item, now, calendar, layered=True):
    """Use the actual fetched chart. A scan never downloads candles from a rendering path."""
    if frame is None:
        return {'timeframe': timeframe, 'status': 'Chart unavailable', 'patterns': [], 'asof': None}
    result = evidence(frame, timeframe, now, as_date_set(calendar), tick_size=number(item.get('tick_size')),
                      config=load_config(), continuous=item.get('instrument') not in ('OPTIDX', 'OPTSTK'))
    out = {k: result.get(k) for k in ('timeframe', 'status', 'reason', 'asof', 'bars', 'patterns', 'price_break')}
    if layered and result.get('asof'):
        # An extra layer beside the strategy. It never feeds back into a rule, a score or a level.
        bars = bars_from_frame(frame, timeframe, now, as_date_set(calendar), item.get('instrument') not in ('OPTIDX', 'OPTSTK'))
        out['layers'] = traps.layer(bars[-320:], timeframe)
    return out


def identity(item):
    return {'id': str(item.get('id') or item.get('security_id') or ''), 'segment': item.get('segment'),
            'symbol': item.get('ticker') or item.get('symbol'), 'instrument': item.get('instrument'),
            'expiry': item.get('expiry'), 'strike': item.get('strike'), 'side': item.get('side')}


def attach(row, item, charts):
    row['chart_instrument'] = identity(item)
    row['charts'] = charts
    return row


def ts(value):
    try:
        t = pd.Timestamp(value)
        if pd.isna(t) or t.tzinfo is None:
            return None
        return t.tz_convert(IST).to_pydatetime()
    except (ValueError, TypeError, OverflowError):
        return None


def side(row):
    return str(row.get('direction') or row.get('side') or 'BUY').upper()


def levels(row):
    vals = [number(next((row[k] for k in names if row.get(k) is not None), None)) for names in
            (('entry',), ('sl', 'stop'), ('t1', 'target'), ('t2', 'target_3r'))]
    entry, stop, t1, t2 = vals
    sign = -1 if side(row) == 'SELL' else 1  # CE and PE are long premium plans.
    if (not all(v is not None and v > 0 for v in vals) or
            not (sign*(entry-stop) > 0 and sign*(t1-entry) > 0 and sign*(t2-t1) >= 0)):
        return None
    return dict(entry=entry, stop=stop, target1=t1, target2=t2, rr=round((t1-entry)/(entry-stop), 3))


def patterns(charts, direction=None):
    return sorted((p for c in charts for p in c.get('patterns') or []
                   if direction is None or p['direction'] == direction),
                  key=lambda p: (not p['geometry_confirmed'], -p['score'], p['pattern'], p['timeframe']))


def model_state(root, now):
    from insights.alpha.lab_registry import Registry
    import sqlite3
    try:
        return Registry(root).opportunities(now)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        return {'status': 'MODEL_EVIDENCE_UNAVAILABLE', 'model': None, 'items': []}


def issued_card(r, model):
    p = r['estimate']
    vals = r.get('indicative_levels')
    plan = None
    if vals:
        plan = levels(dict(entry=vals['reference'], sl=vals['stop'], t1=vals['target1'],
                           t2=vals['target2'], direction=r['direction']))
    return dict(symbol=r['symbol'], instrument=identity(r['instrument']), strategy='Phase 3 paper portfolio',
                direction=r['direction'], timeframe=r['timeframe'], pattern=', '.join(r['patterns']),
                rule_score=r['rule_score'], geometry='Confirmed model candidate', state='Paper opportunity',
                ai=dict(probability=p['probability'], band=p['probability_band'], factors=p.get('factors') or [],
                        model=model, net_r=p['score_r'], status='Issued by promoted model'),
                levels=plan, known_at=r['known'], expires=r['fill'], reasons=[r['size_reason']],
                patterns=r['patterns'], source_tab=r.get('tab','intraday'), quantity=r['quantity'])


def asset_model(row, tab, now, state):
    """A probability describes its exact issued plan. Coincident geometry alone cannot transfer it."""
    fallback = dict(probability=None, band=None, model=None, factors=[], status=state.get('status','RULES_ONLY'))
    if tab not in ('intraday','fo-stocks','index-options','analyse','scanner'):
        fallback['status'] = 'No approved model for this holding period'
        return fallback
    item = row.get('chart_instrument') or {}
    for o in state.get('items', []):
        inst = o['instrument']
        if (str(inst.get('id')) != str(row.get('instrument_id') or item.get('id')) or
                inst.get('segment') != (row.get('segment') or item.get('segment'))):
            continue
        a, b = ts(o['known']), ts(o['fill'])
        if a and b and a <= now < b and row.get('issued_model') == state.get('model') and row.get('decision_slot') == o['known']:
            return issued_card(o,state['model'])['ai']
    if state.get('model'):
        fallback['status'] = 'No matching issued model decision for this strategy'
    return fallback


def card(row, tab, now, state, *, status=None, blockers=()):
    charts = row.get('charts') or []
    direction = side(row)
    chart_side = {'CE':'BUY','PE':'SELL'}.get(direction,direction)
    compatible = patterns(charts, chart_side)
    all_frames = [c['timeframe'] for c in charts]
    evidence = compatible[0] if compatible else None
    score = number(row.get('selection_score',row.get('confidence')))
    # Caller-specific scores can use a different scale. Only explicit 0–100 scores are displayed.
    score = evidence['score'] if evidence else score if score is not None and 0<=score<=100 else None
    reasons = [str(v) for v in (row.get('reasons') or [row.get('reason')]) if v]
    if evidence:
        reasons.extend(evidence['context'][:3])
    reasons.extend(blockers)
    if not reasons:
        reasons = [str(row.get('status') or 'Waiting for a qualifying completed-bar setup')]
    return dict(symbol=row.get('symbol') or row.get('underlying'), instrument=row.get('chart_instrument'),
                strategy=row.get('strategy') or row.get('setup') or 'Chart research', direction=direction,
                timeframe=' / '.join(all_frames) or row.get('timeframe'), pattern=evidence['pattern'] if evidence else None,
                patterns=[p['pattern'] for p in compatible], tested=evidence.get('tested') if evidence else None, geometry=('Confirmed' if evidence['geometry_confirmed'] else 'Forming') if evidence else 'No matching chart pattern',
                rule_score=score, ai=asset_model(row,tab,now,state), levels=None if blockers else levels(row),
                known_at=max((c['asof'] for c in charts if c.get('asof')),default=row.get('signal_at') or row.get('asof')),
                reasons=list(dict.fromkeys(reasons)), state=status or ('Watch' if blockers else row.get('status','Rule research')),
                layers=traps.notes(charts, chart_side), source_tab=tab, holding=row.get('exit_rule') or row.get('trail_rule'), risk=row.get('risk_context'))


def square_off(now):
    local = now.astimezone(IST)
    return time(15,0) <= local.time() < time(15,15)


def entry_closed(now):
    return now.astimezone(IST).time() >= time(14,45)


def relative_strength(frame, benchmark, now, calendar):
    from insights.stock_scanner import session_date
    end = session_date(now, calendar)
    if end is None or frame is None or benchmark is None:
        return None
    series = []
    for data in (frame, benchmark):
        if data.empty or not isinstance(data.index,pd.DatetimeIndex) or data.index.tz is None:
            return None
        s = data.close.copy()
        s.index = s.index.tz_convert(IST).date
        s = s[s.index <= end].tail(21)
        if len(s)!=21 or s.index[-1]!=end or not s.index.is_unique or not s.index.is_monotonic_increasing or (s<=0).any():
            return None
        series.append(s)
    a,b = series
    if not a.index.equals(b.index):
        return None
    return number(round(100*(a.iloc[-1]/a.iloc[0]-b.iloc[-1]/b.iloc[0]),3))


def overnight_risk(daily, now):
    if daily is None or not isinstance(daily.index,pd.DatetimeIndex) or daily.index.tz is None:
        return None
    d = daily[daily.index.tz_convert(IST).date < now.astimezone(IST).date()]
    if not d.index.is_unique or not d.index.is_monotonic_increasing:
        return None
    sample = (100*(d.open / d.close.shift() - 1)).dropna().tail(60)
    if len(sample)<20 or not all(isfinite(n) for n in sample):
        return None
    return dict(sessions=len(sample), downside_gap_pct=round(max(0,-float(sample.quantile(.05))),2),
                mean_abs_gap_pct=round(float(sample.abs().mean()),2))


def oi_state(frame):
    if frame is None or 'oi' not in frame or len(frame)<2:
        return None
    c,p = frame.iloc[-1],frame.iloc[-2]
    if any(number(v) is None or v<=0 for v in (c.close,p.close,c.oi,p.oi)):
        return None
    price,oi = c.close-p.close,c.oi-p.oi
    if price==0 or oi==0:
        return 'Unchanged price or OI'
    return ('Long buildup' if price>0 else 'Short buildup') if oi>0 else ('Short covering' if price>0 else 'Long unwinding')


def fifteen_from_five(five,now):
    if not isinstance(five,pd.DataFrame) or not isinstance(five.index,pd.DatetimeIndex) or five.index.tz is None:
        return None
    if five.index.has_duplicates or not five.index.is_monotonic_increasing:
        return None
    f=five.loc[five.index+pd.Timedelta(minutes=5)<=now,['open','high','low','close','volume']].copy()
    f.index=f.index.tz_convert(IST)
    offset=(f.index.hour*60+f.index.minute)-555
    f=f[(offset>=0)&(offset%5==0)&(f.index.second==0)&(f.index.microsecond==0)]
    g=f.resample('15min',origin='start_day')
    return g.agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'})[g.close.count()==3]


def pattern_plan(p,item,frame,now,*,vwap_filter=False):
    """Build a conditional trend setup only from identified geometry at the last closed bar."""
    tick=number(item.get('tick_size'))
    if not tick or tick<=0 or p['direction'] not in ('BUY','SELL') or not p['geometry_confirmed'] or frame is None:
        return None
    if not pattern_policy.enabled(p):  # Shown on the chart, but its past trades do not justify an entry.
        return None
    closed=frame.loc[frame.index <= pd.Timestamp(p['time'])]
    # Entry, stop and ATR must come from the detected candle, not an earlier one.
    if len(closed)<21 or closed.index[-1]!=pd.Timestamp(p['time']):return None
    sign=1 if p['direction']=='BUY' else -1
    from patterns.math import rounded
    close=closed.close
    tr=pd.concat([closed.high-closed.low,(closed.high-close.shift()).abs(),(closed.low-close.shift()).abs()],axis=1).max(axis=1)
    from insights.positional import wilder
    atr=number(wilder(tr,14).iloc[-1])
    if not atr or atr<=0:return None
    if vwap_filter:
        session=closed[closed.index.tz_convert(IST).date==now.date()]
        if session.empty or session.volume.sum()<=0:return None
        vwap=((session.high+session.low+session.close)/3*session.volume).sum()/session.volume.sum()
        if sign*(close.iloc[-1]-vwap)<=0:return None
    entry=rounded(float(close.iloc[-1])+sign*tick,tick,sign>0)
    stop=rounded(entry-sign*1.5*atr,tick,sign<0)
    risk=sign*(entry-stop)
    if not 0<risk/entry<=.15:return None
    target1=rounded(entry+sign*1.5*risk,tick,sign>0)
    target2=rounded(entry+sign*2.5*risk,tick,sign>0)
    if min(stop,target1,target2)<=0:return None
    return dict(symbol=item.get('ticker') or item['symbol'],strategy=p['pattern'],version='phase4-pattern-1',
                direction=p['direction'],confidence=p['score'],signal_at=p['available_at'],timeframe=p['timeframe'],
                entry=entry,sl=stop,t1=target1,t2=target2,rr=(target1-entry)/(entry-stop),atr_stop=stop,tick_size=tick,
                instrument_id=str(item['id']),segment=item['segment'],instrument_type=item['instrument'],
                status='Conditional pattern research',reasons=['Closed '+p['timeframe']+' '+p['pattern'],
                'Stop uses 1.5 ATR; targets use 1.5R and 2.5R']+(['Price confirms the session VWAP direction'] if vwap_filter else []))
