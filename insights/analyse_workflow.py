"""Read-only, cash-first Analyse view and batched gainers/losers choices."""
from __future__ import annotations
import re
from pathlib import Path
import pandas as pd
from datetime import datetime
from insights.config import IST, is_market_session
from insights.brokers.dhan import BrokerUnavailable
from insights import analyse_engine,atm_recommendation,smc_expert
from insights.strategies import options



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
    quotes={}
    if hasattr(service.broker,'market_quotes'):
        try:quotes=service.broker.market_quotes(stocks[:500],now)
        except (BrokerUnavailable,ValueError,KeyError,TypeError):quotes={}
    rows=[]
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
        note='Only Dhan-mapped instruments. Previous-close percentage change when supplied; otherwise a labelled session-open change. Not a complete NSE/BSE ranking.')


def analyse(service,symbol,now,expiry,calendar,normalize):
    now=now.astimezone(IST)
    if not symbol or len(symbol)>64 or not symbol.strip():
        raise ValueError('Invalid symbol')
    match=re.fullmatch(r'(.+?)\s+(\d+(?:\.\d+)?)\s+(CE|PE)',symbol.strip(),re.I)
    underlying=match.group(1) if match else symbol.strip()
    strike=float(match.group(2)) if match else None
    requested_side=match.group(3).upper() if match else None
    item=service._lookup(underlying)
    if item is None:raise ValueError('Symbol not found in Dhan instrument master')
    from insights import tab_evidence as te
    frames={};candles=[];history_errors=[]
    for period,days in ((5,10),(15,15),(60,40)):
        try:
            f=service.broker.history(item,now,minutes=period,lookback_days=days)
            if not isinstance(f.index,pd.DatetimeIndex) or f.index.tz is None or f.index.has_duplicates or not f.index.is_monotonic_increasing:
                raise ValueError('Invalid chart timestamps')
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
    if is_market_session(now,calendar) and hasattr(service.broker,'depth_snapshots'):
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
    atm=atm_recommendation.evaluate(chain,selected,item['symbol'],now,calendar,
          bias=bias,five=frames.get(5),requested_side=requested_side)
    model=smc_expert.evaluate(frames,chain,metrics,item,selected,now,calendar,requested_side)
    if model['status']=='AWAITING OPTION CANDLES':
        try:
            contract=model['recommendation']['contract']
            option_item=dict(symbol=contract['symbol'],id=contract['security_id'],kind='option',
                segment='BSE_FNO' if item.get('segment')=='BSE_EQ' or normalize(item['symbol'])=='SENSEX' else 'NSE_FNO',
                instrument='OPTIDX' if item.get('kind')=='index' else 'OPTSTK')
            premium=service.broker.history(option_item,now,minutes=5,lookback_days=8)
            model=smc_expert.premium_levels(model,premium,now)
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
    chart_sets=[te.chart(frames.get(n),tf,item,now,calendar) for n,tf in ((5,'5m'),(15,'15m'),(60,'1h'))]
    evidence_rows=[]
    layer=getattr(service,'tab_integration',None)
    if layer and isinstance(getattr(service,'root',None),(str,Path)):
        underlying=dict(evidence.get('entry_plan') or {},symbol=item['symbol'],strategy='Underlying structure',direction='SELL' if bias=='BEARISH' else 'BUY',
                        reasons=evidence.get('reasons') or [],tick_size=item.get('tick_size'),status=evidence['status'])
        te.attach(underlying,item,chart_sets)
        evidence_rows.extend(layer.publish('analyse',[underlying],now,calendar))
        if smc_atm.get('entry') and smc_atm.get('contract'):
            contract=smc_atm['contract']
            premium=dict(smc_atm,symbol=contract.get('symbol',item['symbol']),strategy='ATM premium structure',direction=contract.get('side') or smc_atm['direction'],
                         instrument_id=str(contract['security_id']),segment=option_item['segment'],instrument_type=option_item['instrument'])
            te.attach(premium,item,chart_sets)
            evidence_rows.extend(layer.publish('analyse',[premium],now,calendar))
    return dict(symbol=item['symbol'],asset_type=item.get('kind'),charts=chart_sets,evidence_rows=evidence_rows,
       model_identity=str(item['segment'])+':'+str(item['id']),
       expiry=selected,expiries=expiries[:15],metrics=metrics,plan=plan,
       atm_recommendation=atm,smc_model=model,smc_atm=smc_atm,
       spot=chain.get('last_price') if chain else (
           float(five.close.iloc[-1]) if five is not None else None),
       candles=candles,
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

