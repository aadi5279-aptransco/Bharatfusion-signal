"""Read-only, cash-first Analyse view and batched gainers/losers choices."""
from __future__ import annotations
import logging
import re
from pathlib import Path
import pandas as pd
from datetime import datetime
from insights import holidays as holidays_
from insights.config import IST, is_market_session
from insights.brokers.dhan import BrokerUnavailable
from insights import analyse_engine,atm_recommendation,renko,renko_signals,smc_expert
from insights import chart_layers, zones as zone_finder
from insights.scanner_quality import NSE_CANDLES
from insights.strategies import options


log=logging.getLogger(__name__)
CRUDE='CRUDE OIL'
CRUDE_NAMES=('CRUDEOIL','CRUDE')
CRUDE_HOURS=(9*60,23*60+55)            # MCX energy contracts. From March to November they stop at 23:30.
CRUDE_CANDLES=((9,0),(23,50))
NO_PATTERNS='Chart patterns are checked for NSE trading hours only, not for Crude Oil'


def crude_item(now,expiry=None,master=None):
    """The crude oil future behind the chosen options: the first one that expires on or after them."""
    if master is None:
        import data as legacy
        master=getattr(legacy,'_MASTER',None)
    if master is None or not len(master):return None
    oil=master[(master.UNDERLYING_SYMBOL=='CRUDEOIL')&(master.EXCH_ID=='MCX')&master.INSTRUMENT.isin(['OPTFUT','FUTCOM'])]
    ends=oil.SM_EXPIRY_DATE.astype(str).str[:10]
    options=sorted(e for e in ends[oil.INSTRUMENT=='OPTFUT'].unique() if e>=now.date().isoformat())
    first=expiry or (options[0] if options else now.date().isoformat())
    futures=oil[(oil.INSTRUMENT=='FUTCOM')&(ends>=first)].assign(end=ends).sort_values('end')
    if not len(futures):return None
    row=futures.iloc[0]
    return dict(id=str(row.SECURITY_ID).removesuffix('.0'),segment='MCX_COMM',instrument='FUTCOM',symbol=CRUDE,ticker='CRUDEOIL',kind='commodity',expiry=row.end)


def find(service,name,now,expiry=None):
    """A mapped stock or index, or the crude oil future."""
    if ''.join(c for c in name.upper() if c.isalnum()) in CRUDE_NAMES:
        service.instruments()                  # Loads today's contract list.
        return crude_item(now,expiry)
    return service._lookup(name)


def market_open(item,now,calendar):
    """MCX also trades in the evening and on some NSE holidays, so crude oil is open on any weekday in its hours, but for the sessions MCX closes."""
    if item.get('kind')!='commodity':return is_market_session(now,calendar)
    m=now.hour*60+now.minute;morning,evening=holidays_.mcx_sessions(now.date())
    return now.weekday()<5 and CRUDE_HOURS[0]<=m<=CRUDE_HOURS[1] and (evening if m>=holidays_.EVENING else morning)


def _mapped_fno_ticker(item):
    """Search hint from the same Dhan-mapped future alias as service._lookup."""
    ticker=str(item.get('ticker') or '').strip()
    if ticker:return ticker
    future=item.get('future') or {}
    name=str(future.get('symbol') or '')
    return name.split('-')[0] if '-FUT' in name.upper() else ''


def choices(service, now, calendar):
    now=now.astimezone(IST)
    all_items=service.instruments()
    stocks=[x for x in all_items if x.get('kind')=='stock']
    indices=[dict(symbol=x['symbol'],kind='index') for x in all_items if x.get('kind')=='index']
    if crude_item(now):indices.append(dict(symbol=CRUDE,kind='commodity'))
    quotes={};rows=[];closed=not is_market_session(now,calendar);basis=None
    if closed and calendar is not None:
        # After hours Dhan's quote compares today's close with itself. NSE's own end-of-day file gives the real move.
        try:
            from insights import official_close
            from insights.premarket_followthrough import completed_session
            day=completed_session(now,calendar);nse=official_close.day_rows(day,'stocks')
        except Exception:
            nse=None
        for item in stocks if nse else []:
            bar=nse.get(official_close.key(item.get('ticker') or item.get('symbol')))
            try:close,prev=float(bar['close']),float(bar['previous'])
            except (TypeError,KeyError,ValueError):continue
            if close>0 and prev>0 and abs(close/prev-1)<.4:
                rows.append(dict(symbol=item['symbol'],change_pct=round(100*(close/prev-1),3),last_price=round(close,2),volume=bar.get('volume'),
                                 baseline_type='NSE_PREVIOUS_CLOSE',fetched_at=day.isoformat()))
        if rows:basis='Last completed session '+day.strftime('%d %b %Y')+', NSE official close against the previous close.'
    if not rows and hasattr(service.broker,'market_quotes'):
        try:quotes=service.broker.market_quotes(stocks[:500],now)
        except (BrokerUnavailable,ValueError,KeyError,TypeError):quotes={}
    for item in stocks:
        info=quotes.get(str(item.get('id')))
        if info is None:continue
        rows.append(dict(symbol=item['symbol'],change_pct=info['change_pct'],
            last_price=info.get('last_price'),volume=info.get('volume'),
            baseline_type=info.get('baseline_type','SESSION_OPEN'),
            fetched_at=info.get('fetched_at')))
    return dict(status='QUOTE MOVERS — NOT TRADE SIGNALS' if rows
                else 'MOVERS UNAVAILABLE; INDEX LIST STILL ACCESSIBLE',
        gainers=sorted((x for x in rows if x['change_pct']>0),
                       key=lambda x:-x['change_pct'])[:20],
        losers=sorted((x for x in rows if x['change_pct']<0),
                      key=lambda x:x['change_pct'])[:20],
        indices=indices,
        fno_symbols=[dict(symbol=x['symbol'],ticker=_mapped_fno_ticker(x),
                          instrument_id=str(x.get('id','')))
                     for x in sorted(stocks,key=lambda v:v['symbol'])],
        coverage=len(rows),universe=len(stocks),
        asof=now.isoformat(),stale=not is_market_session(now,calendar),
        basis=basis,
        note=(basis+' ' if basis else '')+'Only Dhan-mapped instruments. Previous-close percentage change when supplied; otherwise a labelled session-open change. Not a complete NSE/BSE ranking.')


def analyse(service,symbol,now,expiry,calendar,normalize,record=True):
    """`record` False is a live refresh of a chart already open: nothing new is written to the track record."""
    now=now.astimezone(IST)
    if not symbol or len(symbol)>64 or not symbol.strip():
        raise ValueError('Invalid symbol')
    match=re.fullmatch(r'(.+?)\s+(\d+(?:\.\d+)?)\s+(CE|PE)',symbol.strip(),re.I)
    underlying=match.group(1) if match else symbol.strip()
    strike=float(match.group(2)) if match else None
    requested_side=match.group(3).upper() if match else None
    item=find(service,underlying,now,expiry)
    if item is None:raise ValueError('Symbol not found in Dhan instrument master')
    from insights import tab_evidence as te
    crude=item.get('kind')=='commodity';is_open=market_open(item,now,calendar);hours=CRUDE_CANDLES if crude else NSE_CANDLES
    frames={};candles=[];history_errors=[];forming=None
    for period,days in ((5,10),(15,15),(60,40)):
        try:
            f=service.broker.history(item,now,minutes=period,lookback_days=days)
            if not isinstance(f.index,pd.DatetimeIndex) or f.index.tz is None or f.index.has_duplicates or not f.index.is_monotonic_increasing:
                raise ValueError('Invalid chart timestamps')
            if period==5 and is_open and len(f) and f.index[-1]<=now<f.index[-1]+pd.Timedelta(minutes=period):
                b=f.iloc[-1]          # Drawn on the chart only, marked as forming; every reading uses completed candles.
                forming=dict(time=int(f.index[-1].timestamp()),open=float(b.open),high=float(b.high),low=float(b.low),close=float(b.close))
            f=f[f.index+pd.Timedelta(minutes=period)<=now]
            if f.empty:raise ValueError('No completed chart bars')
            frames[period]=f
            if period==5:
                candles=[dict(time=int(t.timestamp()),open=float(row.open),
                    high=float(row.high),low=float(row.low),close=float(row.close))
                    for t,row in f.tail(120).iterrows()]
        except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
            history_errors.append(str(period)+'m')
    depth=None
    if is_open and hasattr(service.broker,'depth_snapshots'):
        try:depth=service.broker.depth_snapshots([item],now).get(str(item['id']))
        except (BrokerUnavailable,ValueError,KeyError,TypeError):depth=None
    selected=None;expiries=[];chain=None;metrics=None;plan=None
    chain_status='UNAVAILABLE — NO VERIFIED DERIVATIVE DATA'
    note='Cash/index analysis works without an option chain.'
    try:
        expiries=[x for x in sorted(service.broker.expiry_list(item))
                  if x>=now.date().isoformat()]
        if expiry and expiry not in expiries:raise ValueError('Expiry is not available')
        selected=expiry or (expiries[0] if expiries else None)
        if selected:
            chain=service.broker.option_chain(item,selected)
            if crude and 5 in frames:
                # Dhan names one price for every crude expiry. The options follow their own month's future.
                chain=dict(chain,last_price=float(frames[5].close.iloc[-1]))
            # An OI/PCR computation may be unavailable while the Dhan
            # contract/strike map and two-sided quotes still exist. Keep
            # that contract map for the independent ATM research layer.
            try:
                metrics=options.chain_metrics(chain)
                chain_status='AVAILABLE — CONTRACT QUOTE AGE NOT VERIFIED'
            except ValueError:
                metrics=None
                chain_status='CONTRACT MAP AVAILABLE — OI/PCR INCOMPLETE'
        else:chain_status='NO FUTURE EXPIRY'
    except ValueError as exc:
        if expiry or requested_side:raise
        chain_status='UNAVAILABLE — '+str(exc)[:90]
    except (BrokerUnavailable,KeyError,TypeError):
        chain_status='UNAVAILABLE — OPTIONAL CHAIN FAILED'
    evidence=analyse_engine.evaluate(frames.get(5),frames.get(15),frames.get(60),
                   now,depth=depth,option_metrics=metrics)
    bias=evidence['bias']
    if crude and evidence.get('gann_wave'):
        evidence['gann_wave']=dict(evidence['gann_wave'],time_cycle=dict(near_cycle_minutes=[],note='Counted from the NSE opening, so not used for Crude Oil'))
    atm=atm_recommendation.evaluate(chain,selected,item['symbol'],now,calendar,
          bias=bias,five=None if crude else frames.get(5),requested_side=requested_side,is_open=is_open)
    model=smc_expert.evaluate(frames,chain,metrics,item,selected,now,calendar,requested_side,is_open=is_open,hours=hours)
    if model['status']=='AWAITING OPTION CANDLES':
        try:
            contract=model['recommendation']['contract']
            option_item=dict(symbol=contract['symbol'],id=contract['security_id'],kind='option',
                segment='MCX_COMM' if crude else 'BSE_FNO' if item.get('segment')=='BSE_EQ' or normalize(item['symbol'])=='SENSEX' else 'NSE_FNO',
                instrument='OPTFUT' if crude else 'OPTIDX' if item.get('kind')=='index' else 'OPTSTK')
            premium=service.broker.history(option_item,now,minutes=5,lookback_days=8)
            model=smc_expert.premium_levels(model,premium,now,hours)
        except (BrokerUnavailable,ValueError,TypeError,KeyError,IndexError):
            model['status']='WATCH';model['blockers'].append('ATM premium candle history missing, stale or unsuitable for structural SL')
    model_quote=model.get('recommendation') or dict(atm,contract=None,bid=None,ask=None,spread_pct=None)
    smc_atm=dict(model_quote,entry=None,sl=None,t1=None,t2=None,rr=None,status=model['status'],
                 direction=model['direction'],signal_source=smc_expert.VERSION,
                 reason='; '.join(model['blockers']) or '; '.join(model['reasons']))
    if model['status']=='RESEARCH SCENARIO':smc_atm=model['recommendation']
    if chain and metrics is not None and (bias in ('BULLISH','BEARISH') or requested_side):
        direction=('Uptrend' if bias=='BULLISH' else
                   'Downtrend' if bias=='BEARISH' else 'Sideways')
        try:
            plan=options.option_plan(chain,item['symbol'],direction,selected,now,
                        side_override=requested_side,requested_strike=strike)
        except ValueError as exc:note=str(exc)
    five=frames.get(5)
    chart_sets=[dict(timeframe=tf,status=NO_PATTERNS,patterns=[],asof=None) for tf in ('5m','15m','1h')] if crude else [te.chart(frames.get(n),tf,item,now,calendar) for n,tf in ((5,'5m'),(15,'15m'),(60,'1h'))]
    evidence_rows=[]
    layer=getattr(service,'tab_integration',None)
    if layer and not crude and isinstance(getattr(service,'root',None),(str,Path)):
        underlying=dict(evidence.get('entry_plan') or {},symbol=item['symbol'],strategy='Underlying structure',direction='SELL' if bias=='BEARISH' else 'BUY',
                        reasons=evidence.get('reasons') or [],tick_size=item.get('tick_size'),status=evidence['status'])
        te.attach(underlying,item,chart_sets)
        evidence_rows.extend(_publish(layer,underlying,now,calendar,record))
        if smc_atm.get('entry') and smc_atm.get('contract'):
            contract=smc_atm['contract']
            premium=dict(smc_atm,symbol=contract.get('symbol',item['symbol']),strategy='ATM premium structure',direction=contract.get('side') or smc_atm['direction'],
                         instrument_id=str(contract['security_id']),segment=option_item['segment'],instrument_type=option_item['instrument'])
            te.attach(premium,item,chart_sets)
            evidence_rows.extend(_publish(layer,premium,now,calendar,record))
    return dict(symbol=item['symbol'],asset_type=item.get('kind'),charts=chart_sets,evidence_rows=evidence_rows,
       model_identity=str(item['segment'])+':'+str(item['id']),
       expiry=selected,expiries=expiries[:15],metrics=metrics,plan=plan,
       atm_recommendation=atm,smc_model=model,smc_atm=smc_atm,
       spot=chain.get('last_price') if chain else (
           float(five.close.iloc[-1]) if five is not None else None),
       candles=candles,forming=forming,
       zones=_zones(five),
       live=bool(is_open),refresh_seconds=30 if is_open else None,
       price_asof=five.index[-1].isoformat() if five is not None else None,
       chain_status=chain_status,analysis=evidence,
       market_depth=evidence.get('order_flow',{}),mtf=evidence.get('mtf',{}),
       gann_wave=evidence.get('gann_wave',{}),
       entry_plan=evidence.get('entry_plan'),
       bias=bias,probability_of_win=None,
       probability_status='UNAVAILABLE — NO CALIBRATED WALK-FORWARD MODEL',
       # The top-level endpoint is still RESEARCH ONLY when option-chain
       # metrics are present but the independent MTF price gate cannot
       # establish a fresh trade. Never promote UNAVAILABLE to a signal.
       status=('RESEARCH ONLY — NO VERIFIED PRICE ENTRY'
               if metrics is not None and evidence['status'].startswith('UNAVAILABLE')
               else evidence['status']),
       history_errors=history_errors,
       note=note,
       recommendation_status=smc_atm['status'])



BOXES=(.5,1,2,4)                       # Smaller and larger choices beside the automatic box size.
FIXED=(25,)                            # Fixed boxes in points, asked for by the user. Offered where 25 points is under 2% of the price.


def _publish(layer,row,now,calendar,record):
    if record:return layer.publish('analyse',[row],now,calendar)
    from insights.tab_integration import model_state
    return [layer.prepare('analyse',row,now,calendar,model_state(layer.root,now),record=False)]


def _zones(frame,rule='5-minute'):
    """Buy and sell zones of a chart; the page must stay readable without them."""
    if frame is None or len(frame)<30:return []
    try:return [dict(z,timeframe=rule) for z in zone_finder.current(frame.tail(600))]
    except Exception as exc:
        log.warning('Zones failed (%s)',type(exc).__name__);return []


def five_minutes(f):
    """Five-minute candles from one-minute ones, on the session's own grid."""
    g=f.resample('5min',label='left',closed='left').agg(dict(open='first',high='max',low='min',close='last',volume='sum'))
    return g.dropna(subset=['open','close'])


def renko_chart(service,symbol,now,expiry,calendar,box=None):
    """One-minute Renko bricks of the selected instrument, with the prices where they turned."""
    now=now.astimezone(IST)
    if not symbol or len(symbol)>64 or not symbol.strip():raise ValueError('Invalid symbol')
    item=find(service,re.sub(r'\s+\d+(\.\d+)?\s+(CE|PE)$','',symbol.strip(),flags=re.I),now,expiry)
    if item is None:raise ValueError('Symbol not found in Dhan instrument master')
    f=service.broker.history(item,now,minutes=1,lookback_days=2*renko.SESSIONS+6)      # Signals of three days need thirteen sessions.
    minute=f.index.hour*60+f.index.minute;opens,closes=(540,1435) if item.get('kind')=='commodity' else (555,930)
    whole=f=f[(minute>=opens)&(minute<closes)]
    if f.empty:raise ValueError('No one-minute candles for this symbol')
    days=sorted(set(f.index.date))[-renko.SESSIONS-1:]
    f=f[f.index.date>=days[0]]
    before=f[f.index.date<days[-1]]
    usual=renko.auto_box(before[before.index.date>=days[-renko.MEMORY-1:][0]] if len(days)>1 else f)      # Today's own moves do not change today's size.
    multiple={round(usual*k,4):k for k in BOXES}
    price=float(f.close.iloc[-1])
    fixed=[float(v) for v in FIXED if round(float(v),4) not in multiple and (item.get('kind')=='index' or v<=.02*price)]
    choices=sorted(set(multiple)|set(fixed))
    try:size=usual if box is None else float(box)
    except ValueError:size=None
    if size not in choices:raise ValueError('Choose one of the offered box sizes')
    close=f.close.to_numpy(float);found=renko.bricks(close,size);last=float(close[-1])
    if not found:raise ValueError('Price has not moved one full box yet')
    epoch=f.index.tz_convert('UTC').as_unit('s').asi8;rows=[];at=0
    for i,side,low,high in found:
        at=max(at+1,int(epoch[i]))             # Several bricks can form in one minute; each needs its own place.
        rows.append(dict(time=at,minute=int(epoch[i]),open=round(low if side>0 else high,2),close=round(high if side>0 else low,2),low=round(low,2),high=round(high,2)))
    lines=[dict(x,last=rows[x['last']]['minute']) for x in renko.levels(found,size,last)]
    past=[dict(name=name,price=round(float(v),2)) for name,v in (('Previous day high',before.high[before.index.date==days[-2]].max()),('Previous day low',before.low[before.index.date==days[-2]].min()))] if len(days)>1 else []
    is_open=market_open(item,now,calendar);five=five_minutes(f)
    try:calls=renko_signals.recent(whole,item.get('kind'),multiple.get(size,1),is_open and f.index[-1].date()==now.date(),fixed=None if size in multiple else size)
    except Exception as exc:                        # The chart must stay readable without them.
        log.warning('Renko signals failed (%s)',type(exc).__name__);calls=None
    ended=f.index[-1]+pd.Timedelta(minutes=1);today=sum(f.index[i].date()==days[-1] for i,*_ in found)
    return dict(symbol=item['symbol'],contract=item.get('expiry'),box=size,usual=usual,choices=choices,bricks=rows[-600:],levels=lines,previous=past,last=round(last,2),
        trend='Up' if found[-1][1]>0 else 'Down',run=next((n for n,b in enumerate(reversed(found)) if b[1]!=found[-1][1]),len(found)),bricks_today=today,
        day=days[-1].isoformat(),sessions=len(days),asof=ended.isoformat(),calls=calls,live=is_open and (pd.Timestamp(now)-ended).total_seconds()<240,
        reverses_at=round((found[-1][2]-size) if found[-1][1]>0 else (found[-1][3]+size),2),source='Dhan one-minute candles',
        fixed=[v for v in choices if v not in multiple],zones=_zones(five),layers=chart_layers.read(five,'5m',item.get('kind')=='stock'),refresh_seconds=20 if is_open else None)


# ---------------------------------------------------------------- price chart of any timeframe

FRAMES={'1m':(1,8),'3m':(1,8),'5m':(5,20),'15m':(15,40),'60m':(60,120),'1d':(None,450)}   # Dhan candle size and days of history.
STEP={'1m':1,'3m':3,'5m':5,'15m':15,'60m':60}
SHOW={'1m':300,'3m':250,'5m':250,'15m':200,'60m':200,'1d':250}
REFRESH={'1m':15,'3m':15,'5m':20,'15m':30,'60m':60}
_charts={}


def _candles(service,item,tf,now,crude):
    minutes,days=FRAMES[tf]
    if minutes is None:
        f=service.broker.daily(item,now,days=days)
    else:
        f=service.broker.history(item,now,minutes=minutes,lookback_days=days)
    if not isinstance(f.index,pd.DatetimeIndex) or f.index.tz is None:
        raise ValueError('Invalid chart timestamps')
    f=f[~f.index.duplicated(keep='last')].sort_index()
    f=f[[k for k in ('open','high','low','close','volume') if k in f]].astype(float)
    if 'volume' not in f:f['volume']=0.
    if tf in ('3m','60m'):
        if crude:
            f=f.resample(f'{STEP[tf]}min',label='left',closed='left').agg(dict(open='first',high='max',low='min',close='last',volume='sum')).dropna(subset=['open','close'])
        elif tf=='3m':
            from insights.ai_dashboard.signal_study import joined
            f=joined(f,3)
    return f


def price_chart(service,symbol,tf,now,calendar):
    """Candles of the chosen timeframe with BUY and SELL signals, fake-breakout marks and buy and sell zones.
    Signals use completed candles only; the forming candle is drawn but never read."""
    from insights.ai_dashboard import signals
    now=now.astimezone(IST)
    if tf not in FRAMES:raise ValueError('Choose 1m, 3m, 5m, 15m, 60m or 1d')
    if not symbol or len(symbol)>64 or not symbol.strip():raise ValueError('Invalid symbol')
    item=find(service,re.sub(r'\s+\d+(\.\d+)?\s+(CE|PE)$','',symbol.strip(),flags=re.I),now,None)
    if item is None:raise ValueError('Symbol not found in Dhan instrument master')
    key=(str(item.get('segment')),str(item.get('id')),tf)
    import time
    hit=_charts.get(key)
    if hit and 0<=time.monotonic()-hit[0]<10:return hit[1]
    crude=item.get('kind')=='commodity';is_open=market_open(item,now,calendar)
    f=_candles(service,item,tf,now,crude)
    forming=None
    if tf!='1d':
        step=pd.Timedelta(minutes=STEP[tf])
        if len(f) and f.index[-1]+step>now:
            b=f.iloc[-1];forming=dict(time=int(f.index[-1].timestamp()),open=float(b.open),high=float(b.high),low=float(b.low),close=float(b.close))
        f=f[f.index+step<=now]
    if f.empty:raise ValueError('No completed candles for this timeframe')
    if is_open and tf!='1d' and hasattr(service.broker,'market_quotes'):
        try:
            got=service.broker.market_quotes([item],now).get(str(item.get('id'))) or {}
            last=float(got.get('last_price'))
            if forming is None:
                begin=f.index[-1]+pd.Timedelta(minutes=STEP[tf])
                if begin<=now:
                    prev=float(f.close.iloc[-1]);forming=dict(time=int(begin.timestamp()),open=prev,high=max(prev,last),low=min(prev,last),close=last)
            else:
                forming.update(close=last,high=max(forming['high'],last),low=min(forming['low'],last))
        except (BrokerUnavailable,ValueError,KeyError,TypeError):
            pass
    calls=None;note=None
    if crude:
        note='BUY and SELL signals are worked out for NSE trading hours only, not for Crude Oil'
    else:
        share=item.get('kind')!='index';market=None
        if share and tf in signals.DAY:
            try:
                nifty=find(service,'NIFTY',now,None)
                market=_candles(service,nifty,tf,now,False) if nifty else None
                if market is not None:market=market[market.index+pd.Timedelta(minutes=STEP[tf])<=now]
            except (BrokerUnavailable,ValueError,KeyError,TypeError):
                market=None
        try:calls=signals.read(f,tf,share,market)
        except Exception as exc:                       # The chart must stay readable without them.
            log.warning('Analyse chart signals failed (%s)',type(exc).__name__)
            calls=signals.empty(tf,share,'Signals could not be worked out for this chart.')
    shown=f.tail(SHOW[tf])
    result=dict(symbol=item['symbol'],timeframe=tf,
        candles=[dict(time=int(t.timestamp()),open=round(float(b.open),2),high=round(float(b.high),2),low=round(float(b.low),2),close=round(float(b.close),2)) for t,b in shown.iterrows()],
        forming=forming,calls=calls,zones=_zones(f,{'1d':'daily','60m':'1-hour'}.get(tf,tf.replace('m','-minute'))),layers=chart_layers.read(f,tf,item.get('kind')=='stock'),
        live=bool(is_open),refresh_seconds=REFRESH.get(tf) if is_open else None,
        asof=(f.index[-1]+pd.Timedelta(minutes=STEP.get(tf,0))).isoformat(),note=note,source='Dhan candles')
    _charts[key]=(time.monotonic(),result)
    if len(_charts)>64:_charts.pop(next(iter(_charts)))
    return result
