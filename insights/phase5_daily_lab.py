"""Walk-forward, CPCV and a sealed hold-out on real daily history.

The existing challenger models, calibration and selection statistics are reused
unchanged. Development runs hold only candles dated before HOLDOUT_START; the
hold-out is opened by a separate call that is recorded in an append-only ledger.
"""
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
from statistics import mean

import numpy as np

from insights.alpha import challengers
from insights.alpha.lab_data import Example, Signal, structure
from insights.alpha.lab_registry import Registry
from insights.alpha.model_lab import BENCHMARKS, POLICY
from insights.alpha.selection_risk import deflated, drawdown, overfit, partitions, reality_check, sharpe
from insights.alpha.geometry_models import candles
from insights.alpha.workbench import digest
from insights.config import IST, ROOT
from insights.phase5_corpus import index_series
from insights import phase5_swing as ps

VERSION='phase5-daily-lab-1'
HOLDOUT_START='2025-12-01'   # Twelve months, reserved before any outcome was computed.
HOLDOUT_END='2026-12-08'     # Exclusive. Later sessions belong to the next study.
FIRST_TEST='2018-07-01'
PURGE_DAYS=21                # Longer than ten sessions including holiday weeks.
RANDOM_PATHS=20
DRAWS=999
BLOCK=10                     # Sessions; matches the longest overlapping holding period.
KINDS=(*challengers.TRIALS,challengers.ROLLING)
POLICIES=('cautious','expected')
STRATEGIES=tuple(f'{k}/{p}' for k in KINDS for p in POLICIES)
PATTERN_MIN_TRADES,PATTERN_MIN_DATES,PATTERN_MIN_HOLDOUT=100,50,20


USED=('challengers','lab_data','selection_risk','geometry_models','benchmark_strategies','research','probability_validation','cash_costs')


def code_hash():
    """Only the code that can change a research result, so unrelated application edits do not reopen the hold-out."""
    folder=Path(__file__).resolve().parent
    paths=[folder/n for n in ('phase5_daily_lab.py','phase5_swing.py')]+[folder/'alpha'/(n+'.py') for n in USED]
    return sha256(ps.rules_hash().encode()+b''.join(p.name.encode()+p.read_bytes().replace(b'\r\n',b'\n') for p in paths)).hexdigest()


def ledger(root=None):
    return Registry(Path(root or ROOT)/'research'/'phase5')


def fraction(*parts):
    return int.from_bytes(sha256('|'.join(map(str,parts)).encode()).digest()[:6],'big')/2**48


def signal_rows(panel, found, results, *, start=None, progress=None):
    """Executable cash candidates: confirmed BUY patterns with no opposite confirmation on the same close."""
    rows,examples=[],[]
    for n,(isin,s) in enumerate(sorted(panel.items())):
        r=results[isin]
        flagged={i:(buy,sell,score) for i,buy,sell,score in found[isin]}
        for i in range(ps.WARMUP,len(s.bars)):
            day=s.days[i]
            if start and day<start:
                continue
            buy,sell,score=flagged.get(i,((),(),0))
            candidate=bool(buy) and not sell
            if not candidate and fraction(isin,day,'example')>.04:
                continue
            window=s.bars[max(0,i-ps.LOOKBACK+1):i+1]
            if not np.isfinite(s.atr[i]) or s.atr[i]<=0:
                continue
            example=Example(isin,day,s.bars[i].closed_at,candles(window,s.atr[i]),tuple(sorted((*buy,*sell))),())
            examples.append(example)
            if not candidate:
                continue
            raw=dict(known_at=s.bars[i].closed_at.isoformat(),patterns=list(buy),direction='BUY',rule_score=score,timeframes=['daily'])
            vector,regime,_=structure(window,raw)
            status=int(r['status'][i])
            outcome=dict(status='RESOLVED' if status==ps.RESOLVED else 'PENDING' if status==ps.PENDING else 'REJECTED',code=status)
            if status==ps.RESOLVED:
                outcome.update(net_r=float(r['net_r'][i]),end=s.bars[int(r['exit_at'][i])].closed_at.isoformat())
            rows.append(Signal(example,vector,regime,raw,outcome,i))
        if progress and n%40==0:
            progress(f'Features: {n+1} of {len(panel)} stocks')
    return rows,examples


def usable(rows):
    """Finished labels short enough for the embargo. Long suspensions are dropped and counted."""
    keep=[s for s in rows if s.outcome['status']=='RESOLVED'
          and ps.day_gap(s.day,s.outcome['end'][:10])<PURGE_DAYS]
    return keep,len(rows)-len(keep)


def assert_no_leak(train_rows, test_days):
    """Every training label must have ended before testing starts, or begun after it has fully finished."""
    blocks=[]
    for d in sorted(test_days):
        if blocks and ps.day_gap(blocks[-1][1],d)<=14:
            blocks[-1][1]=d
        else:
            blocks.append([d,d])
    for s in train_rows:
        begin,end=s.day,s.outcome['end'][:10]
        for a,b in blocks:
            if begin<=b and end>=a:
                raise AssertionError(f'Training label {begin}..{end} overlaps test block {a}..{b}')


def fit(rows, examples, days, test_days):
    chosen=set(days)
    train=[s for s in rows if s.day in chosen]
    assert_no_leak(train,test_days)
    return challengers.fit_suite(train,examples,sorted(chosen),gap_days=PURGE_DAYS)


def choose(models, rows):
    """Decisions by strategy: (day, rank, isin, bar, probability, net R)."""
    picks=defaultdict(list)
    estimates={}
    for kind,model in models.items():
        scored=challengers.score(model,rows)
        estimates[kind]=scored
        for s,p in zip(rows,scored):
            entry=(s.day,p['expected_net_r'],s.example.isin,s.bar)
            if p['take']:
                picks[kind+'/cautious'].append((s.day,p['score_r'],*entry[2:]))
            if p['expected_net_r']>0 and not p['suppressed_patterns']:
                picks[kind+'/expected'].append(entry)
            if kind=='logistic' and p['probability']>=.5:
                picks['logistic_filter'].append(entry)
    return picks,estimates


def by_day(entries):
    result=defaultdict(list)
    for day,rank,isin,bar in entries:
        result[day].append((rank,isin,bar))
    return result


def rule_entries(rows):
    # Equal scores are ordered by a fixed hash, not alphabetically.
    return [(s.day,s.raw['rule_score']+fraction(s.example.isin,s.day,'tie'),s.example.isin,s.bar) for s in rows]


def random_entries(panel, results, trades, path):
    """Same dates and number of purchases as the rules, in randomly chosen stocks."""
    need=Counter(t['day'] for t in trades)
    entries=[]
    for day,n in need.items():
        options=[(fraction(isin,day,path,'random'),isin,s.index[day]) for isin,s in panel.items()
                 if day in s.index and results[isin]['status'][s.index[day]]==ps.RESOLVED]
        entries+=[(day,r,isin,i) for r,isin,i in sorted(options)[:n]]
    return entries


def passive_returns(panel, days):
    """Equal-weight holding of the same stocks, bought once, close to close."""
    sums,counts=defaultdict(float),Counter()
    for s in panel.values():
        for j in range(1,len(s.days)):
            sums[s.days[j]]+=s.close[j]/s.close[j-1]-1
            counts[s.days[j]]+=1
    out={d:sums[d]/counts[d] if counts[d] else 0. for d in days}
    if days:
        out[days[0]]-=.0012   # One delivery purchase: transaction tax, stamp duty and slippage.
    return out


def index_returns(series, days):
    index=index_series(series)
    if index is None:
        return {}
    closes={t.date().isoformat():float(v) for t,v in zip(index.frame.index,index.frame.close)}
    out={}
    previous=None
    for d in days:
        if d in closes:
            if previous is not None:
                out[d]=closes[d]/previous-1
            previous=closes[d]
        else:
            previous=None
    return out


def summary(trades):
    if not trades:
        return dict(trades=0)
    r=np.array([t['net_r'] for t in trades])
    wins,losses=r[r>0],r[r<=0]
    ordered=[t['net_r'] for t in sorted(trades,key=lambda t:(t['exit_day'],t['isin']))]
    return dict(trades=len(r),win_rate=round(float((r>0).mean()),4),expectancy_r=round(float(r.mean()),4),
                average_win_r=round(float(wins.mean()),4) if len(wins) else None,
                average_loss_r=round(float(losses.mean()),4) if len(losses) else None,
                profit_factor=round(float(wins.sum()/-losses.sum()),4) if losses.sum()<0 else None,
                max_drawdown_r=round(drawdown(ordered),2))


def curve(daily, days):
    values=np.array([daily.get(d,0.) for d in days])
    s=sharpe(values)
    return dict(total_return=round(float(values.sum()),5),mean_daily=float(values.mean()) if len(values) else 0.,
                annual_sharpe=round(s*sqrt(252),3) if s is not None else None,max_drawdown=round(drawdown(values),5))


def calibration(pairs):
    """Expected calibration error on later trades only."""
    if len(pairs)<50:
        return dict(status='INSUFFICIENT',trades=len(pairs))
    p=np.array([a for a,_ in pairs]);y=np.array([b>0 for _,b in pairs],float)
    order=np.argsort(p,kind='stable')
    table=[]
    for part in np.array_split(order,10):
        table.append(dict(trades=len(part),predicted=round(float(p[part].mean()),4),observed=round(float(y[part].mean()),4)))
    ece=sum(b['trades']*abs(b['predicted']-b['observed']) for b in table)/len(p)
    base=float(y.mean())
    return dict(status='MEASURED',trades=len(p),ece=round(ece,4),brier=round(float(((p-y)**2).mean()),5),
                climatology_brier=round(base*(1-base),5),reliability=table)


def compare(matrix_days, returns, benchmarks, strategies=STRATEGIES):
    """Selection statistics for every model against every simpler alternative."""
    days=[d for d in matrix_days if all(d in returns[b] for b in benchmarks if b=='nifty')]
    if len(days)<60:
        return dict(status='INSUFFICIENT',dates=len(days))
    matrix=np.array([[returns[k].get(d,0.) for k in strategies] for d in days])
    means=matrix.mean(axis=0)
    best=int(np.argmax(means))
    # A strategy that never traded is still a trial; its Sharpe ratio is zero.
    ratios=[sharpe(v) or 0. for v in matrix.T]
    moving=[i for i in range(len(strategies)) if matrix[:,i].std()>1e-12]
    base={b:np.array([returns[b].get(d,0.) for d in days]) for b in benchmarks}
    checks={b:reality_check(matrix,v) for b,v in base.items()}
    table=[]
    for i,name in enumerate(strategies):
        row=dict(strategy=name,mean_daily=float(means[i]))
        for b,v in base.items():
            row[b]=dict(excess_daily=float(means[i]-v.mean()),p=reality_check(matrix[:,[i]],v)['p'])
        table.append(row)
    active=max(moving,key=lambda i:means[i]) if moving else None
    return dict(status='MEASURED',first=days[0],last=days[-1],dates=len(days),winner=strategies[best],winner_mean_daily=float(means[best]),
                best_that_trades=None if active is None else dict(strategy=strategies[active],mean_daily=float(means[active]),
                                                                  deflated_sharpe=deflated(matrix[:,active],ratios)),
                trial_count=len(strategies),traded_strategies=[strategies[i] for i in moving],
                deflated_sharpe=deflated(matrix[:,best],ratios) if best in moving else None,
                pbo=overfit(matrix[:,moving]) if len(moving)>1 else None,
                best_of_all_vs_benchmark=checks,benchmark_mean_daily={b:float(v.mean()) for b,v in base.items()},table=table)


def block_test(values, days, sessions, seed=837):
    """Mean of date-clustered observations with a moving-block bootstrap over exchange sessions."""
    at={d:i for i,d in enumerate(sessions)}
    total=np.zeros(len(sessions));count=np.zeros(len(sessions))
    for v,d in zip(values,days):
        total[at[d]]+=v;count[at[d]]+=1
    observed=total.sum()/count.sum()
    rng=np.random.default_rng(seed)
    n=len(sessions);starts=rng.integers(n,size=(DRAWS,(n+BLOCK-1)//BLOCK))
    index=((starts[:,:,None]+np.arange(BLOCK))%n).reshape(DRAWS,-1)[:,:n]
    c=count[index].sum(axis=1);keep=c>0
    draws=total[index].sum(axis=1)[keep]/c[keep]
    p=(1+int(((draws-observed)>=observed).sum()))/(len(draws)+1)
    return float(observed),float(np.quantile(draws,.05)),float(np.quantile(draws,.95)),p


def holm(rows, key):
    """Family-wise correction across every pattern tested."""
    tested=sorted((r for r in rows if r.get(key) is not None),key=lambda r:r[key])
    running=0.
    for i,r in enumerate(tested):
        running=max(running,min(1.,r[key]*(len(tested)-i)))
        r[key+'_adjusted']=round(running,5)


def market_regime(panel, days):
    """Equal-weight index of the panel against its own prior 200-session average. Uses completed days only."""
    level,levels,out=100.,[],{}
    passive=passive_returns(panel,days)
    for d in days:
        level*=1+passive[d]
        levels.append(level)
        out[d]='BULL' if len(levels)<200 or level>=mean(levels[-200:]) else 'BEAR'
    return out


def pattern_table(panel, found, results, *, start=None, sessions=None):
    """Every confirmed detection, each side separately, against all stocks entered on the same date."""
    sessions=[d for d in (sessions or ps.sessions_of(panel)) if not start or d>=start]
    regime=market_regime(panel,ps.sessions_of(panel))
    averages={}
    for side in (1,-1):
        pool=defaultdict(list)
        for isin,s in panel.items():
            r=results[side][isin]
            for i in np.flatnonzero(r['status']==ps.RESOLVED):
                pool[s.days[i]].append(r['net_r'][i])
        averages[side]={d:float(np.mean(v)) for d,v in pool.items()}
    groups=defaultdict(list)
    waiting=Counter()
    for isin,rows in found.items():
        s=panel[isin]
        for i,buy,sell,_ in rows:
            day=s.days[i]
            if start and day<start:
                continue
            for side,names in ((1,buy),(-1,sell)):
                r=results[side][isin]
                for name in names:
                    key=(name,'BUY' if side==1 else 'SELL')
                    if r['status'][i]!=ps.RESOLVED:
                        waiting[key]+=1
                        continue
                    groups[key].append(dict(isin=isin,day=day,exit_day=s.days[r['exit_at'][i]],net_r=float(r['net_r'][i]),
                        excess=float(r['net_r'][i])-averages[side][day],regime=regime[day]))
    table=[]
    for name in ps.catalogue():
        for direction in ('BUY','SELL'):
            rows=groups.get((name,direction),[])
            if not rows:
                if direction=='BUY' and not groups.get((name,'SELL')):
                    table.append(dict(pattern=name,direction='ANY',trades=0,not_filled=waiting[(name,'BUY')]+waiting[(name,'SELL')]))
                continue
            row=dict(pattern=name,direction=direction,not_filled=waiting[(name,direction)],dates=len({r['day'] for r in rows}),**summary(rows))
            if len(rows)>=20:
                days=[r['day'] for r in rows]
                value,low,high,p=block_test([r['net_r'] for r in rows],days,sessions)
                row.update(expectancy_90=[round(low,4),round(high,4)],p=p)
                value,low,high,p=block_test([r['excess'] for r in rows],days,sessions)
                row.update(excess_r=round(value,4),excess_90=[round(low,4),round(high,4)],excess_p=p)
            row['regimes']={k:summary([r for r in rows if r['regime']==k]) for k in ('BULL','BEAR')}
            table.append(row)
    holm(table,'p');holm(table,'excess_p')
    return table


def weekly_table(series, *, before, start=None, progress=None, root=None):
    """The same entry, stop, target and ten-candle limit on completed weekly candles."""
    panel=ps.build_panel(series,before=before,timeframe='weekly')
    found,_=ps.detections(panel,timeframe='weekly',progress=progress,root=root)
    results={side:{isin:ps.outcomes(s,side) for isin,s in panel.items()} for side in (1,-1)}
    return pattern_table(panel,found,results,start=start)


def intraday_tables(series, *, before, progress=None, root=None):
    """A few weeks of saved intraday candles. All of them lie inside the sealed year, so they are read only with it."""
    out={}
    for period,name in ps.INTRADAY.items():
        cut=[replace(s,frame=s.frame[s.frame.index<ps.pd.Timestamp(before,tz=IST)]) for s in series if s.period==period]
        panel=ps.intraday_panel([s for s in cut if len(s.frame)],period)
        if not panel:
            out[name]=dict(status='NO_HISTORY')
            continue
        found,_=ps.detections(panel,timeframe=name,progress=progress,root=root)
        results={side:{isin:ps.outcomes(s,side) for isin,s in panel.items()} for side in (1,-1)}
        days=ps.sessions_of(panel)
        out[name]=dict(status='TOO SHORT TO APPROVE',stocks=len(panel),sessions=len(days),first=days[0],last=days[-1],
                       patterns=pattern_table(panel,found,results))
    return out


def folds(days):
    """Six-month evaluation blocks with all earlier history for fitting."""
    starts=[f'{y}-{m}-01' for y in range(2018,2030) for m in ('01','07') if FIRST_TEST<=f'{y}-{m}-01'<=days[-1]]
    for a,b in zip(starts,starts[1:]+['9999']):
        test=[d for d in days if a<=d<b]
        if test:
            yield [d for d in days if ps.day_gap(d,test[0])>PURGE_DAYS],test


def lookahead_check(panel, rows, models, samples=400):
    """The same decision from a series that ends at the signal and from the complete series."""
    from insights.pattern_engine import evidence
    import pandas as pd
    chosen=sorted(rows,key=lambda s:fraction(s.example.isin,s.day,'lookahead'))[:samples]
    mismatches=[]
    for s in chosen:
        stock=panel[s.example.isin]
        i=s.bar
        begin=max(0,i-ps.LOOKBACK+1)
        later=stock.bars[begin:min(len(stock.bars),i+60)]
        def frame(bars):
            return pd.DataFrame([(b.open,b.high,b.low,b.close,b.volume) for b in bars],columns=['open','high','low','close','volume'],
                                index=pd.DatetimeIndex([b.time for b in bars]))
        now=stock.bars[i].closed_at
        whole,cut=(evidence(frame(b),'daily',now,set(),tick_size=stock.tick) for b in (later,stock.bars[begin:i+1]))
        vector=structure(later,s.raw)[0]
        shown=sorted(p['pattern'] for p in cut['patterns'] if p['geometry_confirmed'] and p['direction']=='BUY')
        if whole!=cut or shown!=sorted(s.raw['patterns']):
            mismatches.append(dict(kind='rules',isin=s.example.isin,day=s.day))
        if vector!=s.features:
            mismatches.append(dict(kind='features',isin=s.example.isin,day=s.day))
    for name,model in models.items():
        full=[structure(panel[s.example.isin].bars[max(0,s.bar-ps.LOOKBACK+1):s.bar+60],s.raw)[0] for s in chosen]
        a=challengers.score(model,chosen)
        b=challengers.score(model,[replace_features(s,v) for s,v in zip(chosen,full)])
        if a!=b:
            mismatches.append(dict(kind='model',model=name))
    return dict(status='FAIL' if mismatches or not chosen or not models else 'PASS',signals=len(chosen),models=list(models),mismatches=mismatches[:10])


def replace_features(signal, values):
    return replace(signal,features=values)


def prepare(series, *, before, spec=ps.SPEC, progress=print, root=None, start=None):
    panel=ps.build_panel(series,before=before)
    found,key=ps.detections(panel,progress=progress,root=root)
    results={side:{isin:ps.outcomes(s,side,spec) for isin,s in panel.items()} for side in (1,-1)}
    rows,examples=signal_rows(panel,found,results[1],start=start,progress=progress)
    return dict(panel=panel,found=found,results=results,rows=rows,examples=examples,signals_key=key,
                days=ps.sessions_of(panel),data_hash=ps.panel_hash(panel))


def develop(series, *, progress=print, root=None, cpcv=True):
    """Everything that may influence a choice. Never receives a candle dated on or after HOLDOUT_START."""
    data=prepare(series,before=HOLDOUT_START,progress=progress,root=root)
    panel,results=data['panel'],data['results'][1]
    if max(data['days'])>=HOLDOUT_START:
        raise AssertionError('Hold-out candles reached development')
    rows,dropped=usable(data['rows'])
    entries=defaultdict(list)
    estimates=defaultdict(list)
    fold_log=[]
    tested=[]
    for train,test in folds(data['days']):
        inside=set(test)
        # A label that finishes after the fold starts may not train it.
        models=fit([s for s in rows if s.outcome['end'][:10]<test[0]],data['examples'],train,test)
        held=[s for s in data['rows'] if s.day in inside]
        tested+=test
        entries['rules']+=rule_entries(held)
        if not models:
            fold_log.append(dict(test=[test[0],test[-1]],models=[],reason='Not enough independent labels'))
            continue
        picks,scored=choose(models,held)
        for k,v in picks.items():
            entries[k]+=v
        for kind,values in scored.items():
            estimates[kind]+=[(p['probability'],s.outcome['net_r']) for s,p in zip(held,values) if s.outcome['status']=='RESOLVED']
        fold_log.append(dict(test=[test[0],test[-1]],train_labels=models['logistic']['train_labels'],signals=len(held),models=sorted(models)))
        progress(f'Walk-forward {test[0]}: {len(held)} signals, {models["logistic"]["train_labels"]} training labels')
    returns,trades=simulate_all(panel,results,entries,tested,series)
    data.update(entries=entries,tested=tested,trades=trades)
    out=dict(version=VERSION,code_hash=code_hash(),data_hash=data['data_hash'],spec=asdict(ps.SPEC),holdout_start=HOLDOUT_START,
             stocks=len(panel),first=data['days'][0],last=data['days'][-1],signals=len(data['rows']),dropped_labels=dropped,folds=fold_log,
             strategies={k:dict(portfolio=curve(returns[k],tested),trades=summary(trades[k])) for k in returns if k!='nifty'},
             calibration={k:calibration(v) for k,v in estimates.items()},
             full_period=compare(tested,returns,[b for b in BENCHMARKS if b!='nifty']),
             nifty_period=compare(tested,returns,BENCHMARKS),
             exposure={k:round(exposure(trades[k],tested)/(RANDOM_PATHS if k=='random_entry' else 1),4) for k in trades if k!='buy_hold'},
             weekly_patterns=weekly_table(series,before=HOLDOUT_START,progress=progress,root=root))
    if returns['nifty']:
        out['strategies']['nifty']=dict(portfolio=curve(returns['nifty'],[d for d in tested if d in returns['nifty']]))
    out['patterns']=pattern_table(panel,data['found'],data['results'])
    if cpcv:
        out['cpcv']=combinatorial(data,rows,progress)
    return out,data


def simulate_all(panel, results, entries, tested, series):
    returns,trades={},{}
    for k in ('rules','logistic_filter',*STRATEGIES):
        returns[k],trades[k]=ps.portfolio(panel,results,by_day(entries.get(k,())))
    paths=[ps.portfolio(panel,results,by_day(random_entries(panel,results,trades['rules'],n))) for n in range(RANDOM_PATHS)]
    combined=defaultdict(float)
    for daily,_ in paths:
        for d,v in daily.items():
            combined[d]+=v/len(paths)
    returns['random_entry']=dict(combined)
    trades['random_entry']=[t for _,rows in paths for t in rows]
    returns['buy_hold']=passive_returns(panel,tested)
    trades['buy_hold']=[]
    returns['nifty']=index_returns(series,tested)
    return returns,trades


def exposure(trades, days):
    """Average share of capital invested."""
    at={d:i for i,d in enumerate(days)}
    held=np.zeros(len(days)+1)
    for t in trades:
        if t['day'] in at:
            held[at[t['day']]]+=1
            held[at.get(t['exit_day'],len(days))]-=1
    return float(np.cumsum(held)[:-1].mean()/ps.SPEC.slots) if days else 0.


def combinatorial(data, rows, progress):
    """Fifteen purged train/test combinations. Reported per split, never used to pick a threshold."""
    result=[]
    panel,results=data['panel'],data['results'][1]
    for groups,train,test in partitions(data['days'],purge_days=PURGE_DAYS):
        inside=set(test)
        allowed=set(train)
        fitted=[s for s in rows if s.day in allowed and not any(s.day<=d<=s.outcome['end'][:10] for d in (min(inside),max(inside)))]
        models=fit(fitted,data['examples'],train,test)
        held=[s for s in data['rows'] if s.day in inside]
        picks,_=choose(models,held) if models else ({},{})
        row=dict(groups=list(groups),train_days=len(train),test_days=len(test),signals=len(held),
                 rules=float(np.mean([s.outcome['net_r'] for s in held if s.outcome['status']=='RESOLVED'])))
        for k in STRATEGIES:
            daily,trades=ps.portfolio(panel,results,by_day(picks.get(k,())))
            row[k]=dict(trades=len(trades),expectancy_r=round(float(np.mean([t['net_r'] for t in trades])),4) if trades else None,
                        total_return=round(sum(daily.values()),5))
        result.append(row)
        progress(f'CPCV {len(result)}/15')
    ranking={k:dict(splits_traded=sum(r[k]['trades']>0 for r in result),
                    positive_splits=sum((r[k]['expectancy_r'] or 0)>0 for r in result),
                    mean_expectancy_r=round(float(np.mean([r[k]['expectancy_r'] for r in result if r[k]['trades']])),4) if any(r[k]['trades'] for r in result) else None)
             for k in STRATEGIES}
    return dict(splits=result,summary=ranking)

SCENARIOS={'double_costs':dict(cost_multiple=2.),'triple_costs':dict(cost_multiple=3.),'one_session_late':dict(entry_delay=1),
           'half_holding_time':dict(horizon=5),'longer_holding_time':dict(horizon=15),
           'tighter_stop':dict(stop_atr=.75),'wider_stop':dict(stop_atr=1.5)}


def stress(data, names):
    """Unchanged decisions under worse execution, plus removal of the luckiest trades and dates."""
    panel=data['panel']
    out={k:{} for k in names}
    specs={k:replace(ps.SPEC,**v) for k,v in SCENARIOS.items()}
    changed={k:{isin:ps.outcomes(s,1,spec) for isin,s in panel.items()} for k,spec in specs.items()}
    regime=market_regime(panel,data['days'])
    for name in names:
        picks=by_day(data['entries'].get(name,()))
        for scenario,results in changed.items():
            _,trades=ps.portfolio(panel,results,picks)
            out[name][scenario]=summary(trades)
        base=data['trades'].get(name,[])
        ranked=sorted(base,key=lambda t:-t['net_r'])
        out[name]['without_best_5_percent']=summary(ranked[max(1,len(ranked)//20):]) if ranked else dict(trades=0)
        dates=defaultdict(float)
        for t in base:
            dates[t['day']]+=t['net_r']
        best=set(sorted(dates,key=lambda d:-dates[d])[:10])
        out[name]['without_best_10_dates']=summary([t for t in base if t['day'] not in best])
        out[name]['falling_market_only']=summary([t for t in base if regime[t['day']]=='BEAR'])
        out[name]={k:dict(v,passed=bool(v.get('trades',0)>=30 and v['expectancy_r']>0)) for k,v in out[name].items()}
        out[name]['all_passed']=all(v['passed'] for v in out[name].values())
    return out


def pattern_stress(data, *, start=None):
    """Mean net R of every pattern when costs double or the entry is a session late."""
    out={}
    for scenario in ('double_costs','one_session_late'):
        spec=replace(ps.SPEC,**SCENARIOS[scenario])
        results={side:{isin:ps.outcomes(s,side,spec) for isin,s in data['panel'].items()} for side in (1,-1)}
        groups=defaultdict(list)
        for isin,rows in data['found'].items():
            s=data['panel'][isin]
            for i,buy,sell,_ in rows:
                if start and s.days[i]<start:
                    continue
                for side,names in ((1,buy),(-1,sell)):
                    r=results[side][isin]
                    if r['status'][i]==ps.RESOLVED:
                        for n in names:
                            groups[n+'|'+('BUY' if side==1 else 'SELL')].append(float(r['net_r'][i]))
        out[scenario]={k:dict(trades=len(v),expectancy_r=round(mean(v),4)) for k,v in groups.items()}
    return out


def gates(report):
    """The application's existing promotion limits, applied to the best development model."""
    full,nifty=report['full_period'],report['nifty_period']
    if full['status']!='MEASURED' or nifty['status']!='MEASURED':
        return dict(passed=False,checks={},reason='Too few independent dates')
    winner=full['winner']
    row=next(r for r in full['table'] if r['strategy']==winner)
    recent=next(r for r in nifty['table'] if r['strategy']==winner)
    cal=report['calibration'].get(winner.split('/')[0],{})
    checks={'trades at least 30':report['strategies'][winner]['trades']['trades']>=30,
            'net expectancy above zero':(report['strategies'][winner]['trades'].get('expectancy_r') or 0)>0,
            'beats rules':row['rules']['excess_daily']>0 and row['rules']['p']<=POLICY.max_p,
            'beats random entry':row['random_entry']['excess_daily']>0 and row['random_entry']['p']<=POLICY.max_p,
            'beats buy and hold':row['buy_hold']['excess_daily']>0 and row['buy_hold']['p']<=POLICY.max_p,
            'beats logistic filter':row['logistic_filter']['excess_daily']>0 and row['logistic_filter']['p']<=POLICY.max_p,
            'beats Nifty':recent['nifty']['excess_daily']>0 and recent['nifty']['p']<=POLICY.max_p,
            'deflated Sharpe at least 0.95':(full['deflated_sharpe'] or 0)>=POLICY.min_dsr,
            'probability of overfitting at most 0.20':bool(full['pbo']) and full['pbo']['probability']<=POLICY.max_pbo,
            'calibration error at most 0.10':cal.get('ece',1)<=POLICY.max_ece,
            'every stress test positive':bool(report.get('stress',{}).get(winner,{}).get('all_passed'))}
    return dict(passed=all(checks.values()),winner=winner,checks=checks)


def record_development(report, root=None):
    book=ledger(root)
    body={k:report[k] for k in ('version','code_hash','data_hash','spec','holdout_start')}
    body.update(strategies_compared=len(STRATEGIES),pattern_hypotheses=sum(1 for r in report['patterns']+report['weekly_patterns'] if r['trades']),
                benchmarks=len(BENCHMARKS),cpcv_splits=15)
    key=digest(['development',body])
    with book.transaction() as db:
        book.append(db,key,'DEVELOPMENT','study',report['last'],body)
    return key


def experiment_count(root=None):
    """Every distinct study, strategy and pattern ever compared here, including unsuccessful ones."""
    rows=ledger(root).records(('DEVELOPMENT','HOLDOUT_OPENED'))
    studies=[r['body'] for r in rows if r['kind']=='DEVELOPMENT']
    return dict(studies=len(studies),model_trials=sum(b['strategies_compared'] for b in studies),
                pattern_tests=sum(b['pattern_hypotheses'] for b in studies),holdout_openings=sum(r['kind']=='HOLDOUT_OPENED' for r in rows),
                total=sum(b['strategies_compared']+b['pattern_hypotheses'] for b in studies),ledger_verified=ledger(root).audit())


def saved_holdout(root=None):
    rows=ledger(root).records(('HOLDOUT_RESULT',),limit=1)
    return rows[0]['body'] if rows else None


def holdout(series, report, data, *, progress=print, root=None):
    """One recorded evaluation. Frozen models are fitted on development data before later candles are read."""
    if report['code_hash']!=code_hash():
        raise ValueError('Research code changed after development. Run development again before opening the hold-out.')
    book=ledger(root)
    identity=dict(code_hash=report['code_hash'],data_hash=report['data_hash'],start=HOLDOUT_START,end=HOLDOUT_END)
    key=digest(['holdout',identity])
    earlier=saved_holdout(root)
    if earlier and earlier['identity']==identity:
        return earlier
    rows,_=usable(data['rows'])
    days=[d for d in data['days'] if ps.day_gap(d,HOLDOUT_START)>PURGE_DAYS]
    models=fit([s for s in rows if s.outcome['end'][:10]<HOLDOUT_START],data['examples'],days,[HOLDOUT_START])
    with book.transaction() as db:
        number=db.execute("SELECT COUNT(*) FROM ledger WHERE kind='HOLDOUT_OPENED'").fetchone()[0]+1
        book.append(db,key+'/opened','HOLDOUT_OPENED','study',HOLDOUT_START,dict(identity,evaluation=number,models=digest(models)))
    later=prepare(series,before=HOLDOUT_END,progress=progress,root=root,start=HOLDOUT_START)
    panel,results=later['panel'],later['results'][1]
    tested=[d for d in later['days'] if d>=HOLDOUT_START]
    picks,scored=choose(models,later['rows'])
    entries={**picks,'rules':rule_entries(later['rows'])}
    returns,trades=simulate_all(panel,results,entries,tested,series)
    body=dict(identity=identity,evaluation=number,first=tested[0],last=tested[-1],signals=len(later['rows']),
              strategies={k:dict(portfolio=curve(v,[d for d in tested if k!='nifty' or d in v]),trades=summary(trades.get(k,[]))) for k,v in returns.items() if v or k!='nifty'},
              comparison=compare(tested,returns,BENCHMARKS),
              calibration={k:calibration([(p['probability'],s.outcome['net_r']) for s,p in zip(later['rows'],v)
                                          if s.outcome['status']=='RESOLVED']) for k,v in scored.items()},
              patterns=pattern_table(panel,later['found'],later['results'],start=HOLDOUT_START,sessions=tested),
              pattern_stress=pattern_stress(later,start=HOLDOUT_START),
              weekly_patterns=weekly_table(series,before=HOLDOUT_END,start=HOLDOUT_START,progress=progress,root=root),
              intraday_patterns=intraday_tables(series,before=HOLDOUT_END,progress=progress,root=root),
              lookahead=lookahead_check(panel,later['rows'],models))
    body=json.loads(json.dumps(body))
    with book.transaction() as db:
        book.append(db,key+'/result','HOLDOUT_RESULT','study',HOLDOUT_START,body)
    return body


def approve_patterns(development, dev_stress, held, paper=None):
    """A pattern may create an entry only after every independent check. Absence of evidence is a refusal."""
    later={(r['pattern'],r['direction']):r for r in held['patterns']}
    forward=paper or {}
    rows=[]
    for name in ps.catalogue():
        for r in [r for r in development if r['pattern']==name]:
            h=later.get((name,r['direction']),dict(trades=0))
            key=name+'|'+r['direction']
            reasons=[]
            if r['direction']!='BUY':
                reasons.append('Shares cannot be sold short for delivery' if r['direction']=='SELL' else 'Never confirmed in history')
            if r['trades']<PATTERN_MIN_TRADES or r.get('dates',0)<PATTERN_MIN_DATES:
                reasons.append('Too few past trades')
            if not r['trades'] or r['expectancy_r']<=0:
                reasons.append('Loses money after costs')
            elif r.get('p_adjusted',1)>POLICY.max_p:
                reasons.append('Profit could be chance')
            if r.get('excess_p_adjusted',1)>POLICY.max_p:
                reasons.append('No better than buying other stocks on the same day')
            if any((dev_stress[k].get(key) or dict(expectancy_r=-1))['expectancy_r']<=0 for k in dev_stress):
                reasons.append('Fails higher costs or a late entry')
            if h['trades']<PATTERN_MIN_HOLDOUT:
                reasons.append('Too few hold-out trades')
            elif h['expectancy_r']<=0:
                reasons.append('Lost money in the hold-out year')
            historical=not reasons
            if not (forward.get(key,{}).get('trades',0)>=POLICY.min_paper_trades and forward[key]['expectancy_r']>0):
                reasons.append('No completed paper-forward record')
            rows.append(dict(pattern=name,direction=r['direction'],trades=r['trades'],win_rate=r.get('win_rate'),expectancy_r=r.get('expectancy_r'),
                             profit_factor=r.get('profit_factor'),excess_r=r.get('excess_r'),holdout_trades=h['trades'],
                             holdout_expectancy_r=h.get('expectancy_r'),historical_pass=historical,enabled=not reasons,reasons=reasons))
    return rows
