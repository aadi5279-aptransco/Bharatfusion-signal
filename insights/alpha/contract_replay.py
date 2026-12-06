"""Fixed-contract research from dated Dhan candles, NSE contract evidence and account costs."""
from dataclasses import fields, replace
from datetime import date, datetime, time, timedelta
from math import isclose, isfinite
from pathlib import Path
from statistics import mean

from insights.alpha.lab_data import WINDOW, structure
from insights.alpha.lab_registry import Registry
from insights.alpha.nse_evidence import SourceError, archive_rows, archive_url, download, number, source_result
from insights.alpha.outcome_replay import LABELS, PATTERNS, candidates
from insights.alpha.readiness import timestamp
from insights.alpha.research import Candidate, Fees, label, money
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import digest
from insights.config import IST
from patterns import Bar
from patterns.math import atr_series

PRODUCTS={'FUTIDX':'IDF','FUTSTK':'STF','OPTIDX':'IDO','OPTSTK':'STO'}
CHARGES={f.name for f in fields(Fees)}-{'version','source','valid_from','valid_until'}
STEP=timedelta(minutes=5)


def contract_row(raw,day,item):
    required={'XpryDt','FininstrmActlXpryDt','NewBrdLotQty','HghPric','LwPric','TtlTradgVol','OptnTp','StrkPric','OpnIntrst'}
    rows=[r for r in archive_rows(raw,'FO',day,required) if r['FinInstrmId']==item['id']]
    if len(rows)!=1:
        raise SourceError('The exchange contract token has no unique dated record.')
    r=rows[0]
    if (r['FinInstrmTp']!=PRODUCTS[item['instrument']] or r['TckrSymb']!=item.get('ticker')
            or item['expiry']!=(r['FininstrmActlXpryDt'] or r['XpryDt'])):
        raise SourceError('The contract token, underlying ticker, type or actual expiry differs.')
    if item['instrument'].startswith('OPT') and (r['OptnTp']!=item['side'] or number(r['StrkPric'])!=float(item['strike'])):
        raise SourceError('The dated strike or option side differs.')
    lot=number(r['NewBrdLotQty'])
    low,high,vol=(number(r[k]) for k in ('LwPric','HghPric','TtlTradgVol'))
    if not (lot.is_integer() and lot>0 and 0<low<=high and vol>0):
        raise SourceError('A traded contract, a positive board lot and a dated price range are required.')
    return dict(status='MATCHED',lot=int(lot),low=low,high=high,closing_oi=number(r['OpnIntrst']) if r['OpnIntrst'] else None)


def reviewed(r,day,item):
    from urllib.parse import urlsplit
    required={'product','published_at','source','source_hash','tick','lot','volume_unit','opening','session_close',
              'exit_by','lower','upper','margin_buy_per_lot','margin_sell_per_lot','capital','eligible','fees'}
    if not isinstance(r,dict) or set(r)!=required or r['product']!=item['instrument']:
        raise ValueError('Supply the dated rules and fees for this exact contract product.')
    if not isinstance(r['source'],str) or urlsplit(r['source']).scheme!='https' or not urlsplit(r['source']).hostname:
        raise ValueError('A dated HTTPS source is required.')
    if not isinstance(r['source_hash'],str) or len(r['source_hash'])!=64 or any(c not in '0123456789abcdef' for c in r['source_hash']):
        raise ValueError('The reviewed source needs its SHA-256 digest.')
    if any(not isinstance(r[k],str) or len(r[k])!=5 for k in ('opening','session_close','exit_by')):
        raise ValueError('Use HH:MM for session and exit times.')
    opening,close,end=(datetime.combine(day,time.fromisoformat(r[k]),IST) for k in ('opening','session_close','exit_by'))
    if not opening<end<=close or (close-opening)%STEP or timestamp(r['published_at'])>=opening:
        raise ValueError('Use pre-open rules, a whole five-minute session and a confirmed exit cutoff.')
    if r['volume_unit'] not in ('UNITS','LOTS') or type(r['eligible']) is not bool or type(r['lot']) is not int or r['lot']<1:
        raise ValueError('Check the dated lot, volume units and entry eligibility.')
    for k in ('capital','tick','lower','upper','margin_buy_per_lot','margin_sell_per_lot'):
        if type(r[k]) not in (float,int) or not isfinite(r[k]) or r[k]<=0:
            raise ValueError('Supply positive finite prices, capital and buy/sell margin requirements.')
    if r['lower']>=r['upper'] or not isinstance(r['fees'],dict) or set(r['fees'])!=CHARGES:
        raise ValueError('The price limits or complete product fee schedule need review.')
    fee=Fees(digest(r),r['source'],day,day,**r['fees'])
    return opening,close,end,fee


def replay(chunk,day,rules,*,fetch=download):
    item=chunk['instrument']
    if chunk['minutes']!=5 or chunk['series_type']!='MAPPED_HISTORY' or item['segment']!='NSE_FNO' or item['instrument'] not in PRODUCTS:
        raise ValueError('Select five-minute history for a single fixed NSE futures or options contract.')
    if not item.get('ticker') or not (chunk['first']<=str(day)<=chunk['through'] and str(day)<=item['expiry']):
        raise ValueError('Choose a date inside the saved contract and include its underlying exchange ticker.')
    opening,close,end,fees=reviewed(rules,day,item)
    result=dict(session_date=str(day),contract=item,scope='FIXED_CONTRACT_INTRADAY',training_allowed=False,
                promotion_allowed=False,holdout_evaluated=False,rules_hash=digest(rules),
                rules=rules,eligibility_basis='OPERATOR_DATED_SOURCE',status='REVIEW',issues=[],outcomes=[])
    if not rules['eligible'] or str(day)==item['expiry']:
        return dict(result,status='ENTRY_RESTRICTED',issues=['Entry eligibility or expiry-day settlement precludes this replay.'])
    official=source_result(archive_url('FO',day),lambda b:contract_row(b,day,item),fetch)
    result['exchange']=official
    if official['status']!='MATCHED' or rules['lot']!=official.get('lot'):
        return dict(result,issues=[official.get('reason','Pre-open and closing lot evidence disagree.')])
    rows=[r for r in chunk['rows'] if r['time'][:10]==str(day)]
    expected=[opening+STEP*i for i in range((close-opening)//STEP)]
    if [timestamp(r['time']) for r in rows]!=expected or not rows:
        return dict(result,issues=['The fixed-contract session has missing, partial or extra five-minute bars.'])
    bars=[]
    factor=rules['lot'] if rules['volume_unit']=='LOTS' else 1
    for t,r in zip(expected,rows):
        prices=[r[k] for k in ('open','high','low','close')]
        if any(not isclose(p/rules['tick'],round(p/rules['tick']),rel_tol=0,abs_tol=1e-4) for p in prices):
            return dict(result,issues=['A contract price falls off the dated tick.'])
        bars.append(Bar(t,t+STEP,*prices,r['volume']*factor,circuit_locked=r['low']<=rules['lower'] or r['high']>=rules['upper']))
    if min(b.low for b in bars)!=official['low'] or max(b.high for b in bars)!=official['high']:
        return dict(result,issues=['Saved contract prices and whole-session exchange extremes differ.'])
    busy_until=opening
    for i,raw in candidates(tuple(bars),rules['tick']):
        bar=bars[i]
        horizon=min(LABELS.horizon,(end-bar.closed_at)//STEP)
        if i<PATTERNS.volume_period or bar.closed_at<busy_until or horizon<1 or raw['direction']=='CONFLICT' or bar.circuit_locked:
            continue
        side=1 if raw['direction']=='BUY' else -1
        quantities=rules['lot']
        margin=rules['margin_buy_per_lot'] if side==1 else rules['margin_sell_per_lot']
        option_premium=item['instrument'].startswith('OPT') and side==1
        required=max(margin,bar.close*quantities) if option_premium else margin
        avg_volume=mean(b.volume for b in bars[i-PATTERNS.volume_period+1:i+1])
        atr=atr_series(bars[:i+1],PATTERNS.atr_period)[-1]
        if not atr or avg_volume<=0:
            continue
        event=dict(raw,quantity=quantities,margin_inr=required,open_interest=rows[i].get('open_interest'))
        if required>rules['capital']:
            result['outcomes'].append(dict(event,status='INSUFFICIENT_MARGIN'))
            continue
        candidate=Candidate(raw['known_at'],bar.closed_at,side,atr,quantities,rules['tick'],avg_volume,True,quantities)
        try:
            observed=label(candidate,bars[i+1:i+1+horizon],fees,close,replace(LABELS,horizon=horizon))
        except ValueError as exc:
            observed=dict(status='BARRIER_REVIEW',issue=str(exc))
        if observed['status']=='RESOLVED':
            if option_premium and observed['entry']*quantities>rules['capital']:
                observed=dict(status='INSUFFICIENT_MARGIN_AT_FILL')
            elif not all(rules['lower']<observed[k]<rules['upper'] for k in ('entry','exit')):
                observed=dict(status='OPERATING_RANGE_REVIEW')
            else:
                observed['net_inr']=money(side*(observed['exit']-observed['entry'])*quantities-
                    observed['fees']['entry']['total']-observed['fees']['exit']['total'])
                busy_until=timestamp(observed['end'])
                if i>=WINDOW and sum(b.volume for b in bars[i-PATTERNS.volume_period:i])>0:
                    oi,previous=rows[i].get('open_interest'),rows[i-1].get('open_interest')
                    context={'oi_change':oi/previous-1} if oi is not None and previous and previous>0 else {}
                    features,regime,window=structure(bars[:i+1],raw,context)
                    event['model_input']=dict(features=features,regime=regime,window=window.tolist())
        if observed['status'] not in ('REJECTED_CAPACITY','INSUFFICIENT_MARGIN_AT_FILL','RESOLVED'):
            busy_until=bar.closed_at+horizon*STEP
        result['outcomes'].append(dict(event,**observed))
    resolved=[o for o in result['outcomes'] if o['status']=='RESOLVED']
    uncertain=sum(o['status'] not in ('RESOLVED','REJECTED_CAPACITY','INSUFFICIENT_MARGIN','INSUFFICIENT_MARGIN_AT_FILL') for o in result['outcomes'])
    return dict(result,status='PARTIAL' if uncertain else 'REPLAY_SAVED',resolved=len(resolved),unresolved=uncertain,
                observed_net_inr=money(sum(o['net_inr'] for o in resolved)),bars=len(bars))


def store(root,plan_id):
    from insights.alpha.validation_reports import is_id
    if not is_id(plan_id):
        raise ValueError('Choose a saved historical plan.')
    return EvidenceStore(Path(root)/'research'/'contracts'/(plan_id+'.sqlite'))


def save(corpus,plan_id,input_data,root,now,*,fetch=download):
    from insights.alpha.validation_reports import is_id, reserved_dates
    from insights.alpha.workbench import WorkbenchStore
    from insights.alpha.datasets import DatasetStore
    if not isinstance(input_data,dict) or set(input_data)!={'chunk','date','rules'} or not is_id(input_data['chunk']):
        raise ValueError('Provide the saved candle receipt, date and prior contract rules.')
    day=date.fromisoformat(input_data['date'])
    if day>=now.date() or reserved_dates([str(day)],WorkbenchStore(),DatasetStore(),registry=Registry(root)):
        raise ValueError('Choose completed development history outside all reserved evaluation windows.')
    chunk=corpus.read(plan_id,input_data['chunk'])
    rec=replay(chunk,day,input_data['rules'],fetch=fetch)
    if reserved_dates([str(day)],WorkbenchStore(),DatasetStore(),registry=Registry(root)):
        raise ValueError('The session became reserved during the replay.')
    contract_id=digest([chunk['instrument'][k] for k in ('segment','id','expiry','instrument')])
    return store(root,plan_id).save(dict(rec,report_id=contract_id,plan_id=plan_id,
        source_chunk=input_data['chunk'],version='contract-replay-1'))


def funded_return(signals,estimates,capital,max_positions,policy):
    decisions=list(zip(signals,estimates))
    if policy=='rules':
        decisions.sort(key=lambda v:(v[0].example.known,-v[0].raw['rule_score'],v[0].example.isin))
    else:
        decisions.sort(key=lambda v:(v[0].example.known,-v[1]['score_r'],v[0].example.isin))
    held=[]
    total=0.
    for s,p in decisions:
        if policy=='model' and not p['take'] or policy=='logistic' and p['probability']<.5:
            continue
        held=[v for v in held if v[0]>s.example.known]
        margin=s.outcome['margin_inr']
        if (len(held)>=max_positions or sum(v[1] for v in held)+margin>capital
                or any(v[2]==s.example.isin for v in held)):
            continue
        held.append((timestamp(s.outcome['end']),margin,s.example.isin))
        total+=s.outcome['net_inr']
    return total/capital


def study(root,plan_id,progress=lambda message:None):
    """Evaluate exactly the saved session cohort. Contract models cannot enter the cash registry."""
    from collections import defaultdict
    import numpy as np
    from insights.alpha import challengers
    from insights.alpha.datasets import DatasetStore
    from insights.alpha.lab_data import Example, Signal
    from insights.alpha.model_lab import POLICY, code_hash
    from insights.alpha.selection_risk import selection_metrics
    from insights.alpha.validation_reports import reserved_dates
    from insights.alpha.workbench import WorkbenchStore
    ledger=store(root,plan_id)
    manifest=ledger.current_index()
    if not manifest:
        raise ValueError('Save at least one contract replay for this plan.')
    dates={r['session_date'] for r in manifest}
    protected=reserved_dates(dates,WorkbenchStore(),DatasetStore(),registry=Registry(root))
    manifest=[r for r in manifest if r['session_date'] not in protected]
    result=dict(scope='FIXED_NSE_CONTRACTS / 5m',status='MORE_HISTORY',promotion_allowed=False,
                holdout_evaluated=False,code_hash=code_hash(),reserved_dates=sorted(protected),
                plan_id=plan_id,sources=manifest,cohort='Sessions with supplied pre-open eligibility, product costs and margin.',
                dates=[],resolved=0,missing=[],folds=[],selection=None)
    examples,signals,base,capital=[],[],defaultdict(float),set()
    out_by_day=defaultdict(list)
    for r in manifest:
        key,day=r['report_id'],r['session_date']
        progress('Reading fixed contract · '+day)
        row=ledger.read_receipt(key,r['receipt_id'])
        if row['status']!='REPLAY_SAVED':
            result['missing'].append({'contract':key,'day':day,'status':row['status']})
            continue
        capital.add(row['rules']['capital'])
        base[day]+=row['observed_net_inr']
        for o in row['outcomes']:
            if o['status']!='RESOLVED':
                continue
            z=o.get('model_input')
            if not z:
                result['missing'].append({'contract':key,'day':day,'status':'MISSING_DECISION_FEATURES'})
                continue
            e=Example(key,day,timestamp(o['known_at']),np.asarray(z['window']),tuple(o['patterns']),())
            s=Signal(e,tuple(z['features']),z['regime'],o,o,0)
            examples.append(e)
            signals.append(s)
            out_by_day[day].append(s)
    days=sorted(base)
    result.update(dates=days,resolved=len(signals))
    if len(capital)>1 or result['missing']:
        result['status']='SOURCE_REVIEW'
    elif len(days)>=POLICY.min_history_dates:
        if challengers.tree_library() is None:
            result['status']='DEPENDENCY_REQUIRED'
        else:
            comparison=[]
            budget=next(iter(capital))
            for offset in range(0,len(days),5):
                test=days[offset:offset+5]
                progress('Testing later contract sessions · '+test[0])
                train=[d for d in days[:offset] if (date.fromisoformat(test[0])-date.fromisoformat(d)).days>1]
                fits=challengers.fit_suite(signals,examples,train)
                if not all(k in fits for k in challengers.TRIALS):
                    continue
                result['folds'].append(dict(train_end=train[-1],test=test))
                for day in test:
                    observed=out_by_day[day]
                    daily={}
                    for name,model in fits.items():
                        estimates=challengers.score(model,observed)
                        daily[name]=funded_return(observed,estimates,budget,POLICY.max_positions,'model')
                        if name=='logistic':
                            daily['rules']=funded_return(observed,estimates,budget,POLICY.max_positions,'rules')
                            daily['logistic_filter']=funded_return(observed,estimates,budget,POLICY.max_positions,'logistic')
                    comparison.append(dict(date=day,**daily))
            result['selection']=selection_metrics(comparison,challengers.TRIALS,('rules','logistic_filter'))
            result['status']='HISTORICAL_COMPARISON' if result['selection']['status']=='MEASURED' else 'MORE_HISTORY'
    if manifest!=[r for r in ledger.current_index() if r['session_date'] not in protected] or reserved_dates(dates,WorkbenchStore(),DatasetStore(),registry=Registry(root))!=protected:
        raise ValueError('Contract evidence or a reserved date changed during evaluation.')
    result['report_id']=plan_id
    result['session_date']=max(dates)
    return EvidenceStore(Path(root)/'research'/'contract_experiments.sqlite').save(result)
