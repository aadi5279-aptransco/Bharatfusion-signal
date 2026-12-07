"""Research selection on verified equity sessions. Model fitting never opens a reserved holdout."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import mean


from insights.alpha import challengers
from insights.alpha.benchmark_strategies import (UNKNOWN, account, passive_leg, random_entries, random_slots)
from insights.alpha.exit_lab import walk as exit_walk
from insights.alpha.index_benchmark import index_url, nifty_row
from insights.alpha.lab_data import history
from insights.alpha.nse_evidence import download, source_result
from insights.alpha.outcome_replay import LABELS, PATTERNS, QUANTITY, simulate
from insights.alpha.portfolio import conflict, returns, risk_size
from insights.alpha.replay_stress import charged
from insights.alpha.selection_risk import partitions, selection_metrics

VERSION='equity-alpha-lab-v1'
CAPITAL=1_000_000.
BENCHMARKS=('rules','random_entry','buy_hold','nifty','logistic_filter')


@dataclass(frozen=True)
class Policy:
    # Whole trading dates and independent OOS evidence, fixed before seeing the final period.
    min_history_dates: int = 60
    min_oos_dates: int = 30
    min_pattern_trades: int = 20
    min_holdout_dates: int = 20
    min_paper_dates: int = 30
    min_paper_trades: int = 30
    min_dsr: float = .95
    max_pbo: float = .20
    max_p: float = .05
    max_ece: float = .10
    max_live_drawdown_r: float = 6.
    max_model_age_days: int = 180
    max_positions: int = 3
    trade_risk_pct: float = .005
    sector_risk_pct: float = .01


POLICY=Policy()


def code_hash():
    directory=Path(__file__).parent
    paths=sorted(directory.glob('*.py'))+sorted((directory.parents[1]/'patterns').glob('*.py'))
    return sha256(b''.join(p.name.encode()+b'\0'+p.read_bytes().replace(b'\r\n',b'\n') for p in paths)).hexdigest()


def profile(trades):
    buckets=defaultdict(list)
    for t in trades:
        loss=t['net_r']
        for group in ('year:'+t['day'][:4], 'regime:'+t['regime'], 'direction:'+t['direction'],
                      'stock:'+t['isin'], 'sector:'+t['sector'],'size:'+t['cap_group'], *('pattern:'+p for p in t['patterns'])):
            buckets[group].append(loss)
    return sorted((dict(group=key,trades=len(values),wins=sum(r>0 for r in values),
                        mean_net_r=mean(values),net_sum_r=sum(values)) for key,values in buckets.items()),
                  key=lambda a:(a['mean_net_r'],a['group']))


def compare_day_baselines(sessions, fetch):
    """Passive legs are scaled to the same frozen portfolio capital. Each contiguous run buys once."""
    from insights.alpha.calendar import published_holiday
    by_stock=defaultdict(list)
    by_day=defaultdict(dict)
    for (day,isin),s in sessions.items():
        by_stock[isin].append(s)
        by_day[day][isin]=s
    days=sorted(by_day)
    sums={d:dict(rules=0.,random_entry=0.,buy_hold=0.,nifty=None) for d in days}
    index={}
    def next_regular(first,second):
        d=date.fromisoformat(first)+timedelta(days=1)
        while d.weekday()>4 or published_holiday({'segment':'NSE_EQ'},d):
            d+=timedelta(days=1)
        return d.isoformat()==second
    for d in days:
        day=date.fromisoformat(d)
        index[d]=source_result(index_url(day),lambda b:nifty_row(b,day),fetch)
    # At missing dates a new investable segment starts. Deposited capital is equally allocated.
    for i,d in enumerate(days):
        record=index[d]
        if record['status']=='VERIFIED':
            prev=index[days[i-1]] if i and next_regular(days[i-1],d) else record
            if prev['status']=='VERIFIED':
                opening=prev['close'] if prev is not record else record['open']
                sums[d]['nifty']=record['close']/opening-1
    for isin,rows in by_stock.items():
        rows.sort(key=lambda s:s.day)
        for i,s in enumerate(rows):
            d=s.day
            rand=simulate(s.bars,s.rules,signals=random_entries(s,random_slots(isin,d,0)))
            for k,values in [('rules',s.replay['outcomes']),('random_entry',rand['outcomes'])]:
                net=account(values)['net_inr']
                if net is None or sums[d][k] is None:
                    sums[d][k]=None
                else:
                    sums[d][k]+=net/CAPITAL
            first=i==0 or not next_regular(rows[i-1].day,d)
            last=i+1==len(rows) or not next_regular(d,rows[i+1].day)
            from insights.alpha.tariff_book import dated
            try:
                tariff=dated(date.fromisoformat(d),not(first and last))
                entry=passive_leg(s,1,1,tariff) if first else None
                close=s.bars[-1].close
                end=passive_leg(s,len(s.bars)-1,-1,tariff) if last else None
                p0=entry['price'] if first else rows[i-1].bars[-1].close
                p1=end['price'] if last else close
                fees=sum(leg['charges']['total'] for leg in (entry,end) if leg)
                if sums[d]['buy_hold'] is not None:
                    sums[d]['buy_hold']+=((p1-p0)*QUANTITY-fees)/CAPITAL
            except ValueError:
                sums[d]['buy_hold']=None
    return sums,index


def portfolio(rows, estimates, sessions, model, *, policy='net', stress=None):
    daily=defaultdict(float)
    trades=[]
    locked={}
    # At simultaneous closes rank by conservative expectancy. At each decision only
    # positions already opened can consume capital. Each symbol has at most one.
    pairs=sorted(zip(rows,estimates),key=lambda pair:(pair[0].example.known,-pair[1]['score_r'],pair[0].example.isin))
    for s,p in pairs:
        if not (p['probability']>=.5 if policy=='logistic' else p['take']):
            continue
        known,isin=s.example.known,s.example.isin
        locked={k:v for k,v in locked.items() if v[0]>known}
        ses=sessions[s.day,isin]
        prefix=ses.bars[:s.bar+1]
        price=prefix[-1].close
        atr=s.features[3]*price
        quantity=QUANTITY if policy=='logistic' else risk_size(model,p,price,atr,
            mean(b.volume for b in prefix[-PATTERNS.volume_period:]),ses.rules['lot'],CAPITAL,
            POLICY.trade_risk_pct,LABELS.max_participation)
        holding=dict(isin=isin,sector=s.sector,quantity=quantity,price=price,atr=atr,returns=returns(prefix))
        if conflict(holding,[v[1] for v in locked.values()],CAPITAL,POLICY):
            continue
        outcome=s.outcome
        if stress or quantity!=QUANTITY:
            cfg=replace(LABELS,base_slippage_bps=LABELS.base_slippage_bps*(2 if stress=='cost_x2' else 1),
                        impact_bps=LABELS.impact_bps*(2 if stress=='cost_x2' else 1))
            ran=simulate(ses.bars,ses.rules,signals=[(s.bar,s.raw)],quantity=quantity,config=cfg,entry_delay_bars=int(stress=='delay'))
            outcome=charged(ran['outcomes'][0],2 if stress=='cost_x2' else 1)
        if outcome['status']!='RESOLVED':
            if outcome['status'] in UNKNOWN:
                daily[s.day]=None
                locked[isin]=(ses.bars[-1].closed_at,holding)
            continue
        from insights.alpha.readiness import timestamp
        locked[isin]=(timestamp(outcome['end']),holding)
        if daily[s.day] is not None:
            daily[s.day]+=outcome['net_inr']/CAPITAL
        trades.append(dict(isin=isin,day=s.day,regime=s.regime,direction=s.raw['direction'],patterns=s.raw['patterns'],
                           sector=s.sector,cap_group=s.cap_group,net_r=outcome['net_r'],net_inr=outcome['net_inr'],p=p['probability']))
    return daily,trades


def evaluate_fold(train,test,signals,examples,sessions, *, stress=False,execute=portfolio):
    models=challengers.fit_suite(signals,examples,train)
    if not models:
        return None
    test_days=set(test)
    rows=[s for s in signals if s.day in test_days]
    output={d:{} for d in test}
    trades={}
    for key,model in models.items():
        estimates=challengers.score(model,rows)
        per_day,filled=execute(rows,estimates,sessions,model)
        for day in test:
            output[day][key]=per_day[day]
        trades[key]=filled
        if key=='logistic':
            ordinary,_=execute(rows,estimates,sessions,model,policy='logistic')
            for d in test:
                output[d]['logistic_filter']=ordinary[d]
        if stress:
            for scenario in ('cost_x2','delay'):
                stressed,_=execute(rows,estimates,sessions,model,stress=scenario)
                for day in test:
                    output[day][key+'_'+scenario]=stressed[day]
    geometry=None
    if stress and 'geometry_blend' in models:
        held=[e for e in examples if e.day in test_days]
        if held:
            geometry=challengers.pattern_test(models['geometry_blend'],held)
    return output,trades,geometry


def research(members,views,progress, *, fetch=download, policy=POLICY, tape=None, book=None):
    sessions,identities,examples,signals=book.data() if book else history(members,views,progress,tape)
    runner={'execute':book.execute} if book else {}
    benchmarks=BENCHMARKS+('passive_contract_basket',) if book else BENCHMARKS
    days=sorted({d for d,_ in sessions})
    filled=[s for s in signals if s.outcome['status']=='RESOLVED']
    families=Counter(name for s in filled for name in s.raw['patterns'])
    result=dict(version=VERSION,code_hash=code_hash(),policy=asdict(policy),research_dates=days,securities=identities,
                scope=book.scope if book else 'NSE_EQ / 5m',resolved_labels=len(filled),unresolved_labels=len(signals)-len(filled),
                profitable=sum(s.outcome['net_r']>0 for s in filled),pattern_counts=dict(families),
                trials=list(challengers.TRIALS),folds=[],cpcv=[],daily=[],selection=None,failures=[],
                gates={},blockers=[],status='MORE_HISTORY',model=None,promotion_allowed=False,holdout_evaluated=False)
    if book and book.issues:
        return dict(result,status='SOURCE_REVIEW',blockers=book.issues)
    if len(days)<policy.min_history_dates or len(filled)<challengers.MIN_TRAIN+challengers.MIN_CAL+challengers.MIN_REF:
        result['blockers']=[f'{len(days)} of {policy.min_history_dates} development dates; {len(filled)} resolved candidate labels. '
                            'Earlier, separate fitting, calibration and uncertainty samples are required.']
        return result
    if challengers.tree_library() is None:
        return dict(result,status='DEPENDENCY_REQUIRED',blockers=['Install requirements-phase3.txt in the application environment.'])
    progress('Testing exits on later trading dates')
    result['exit_research']=book.exits(days) if book else exit_walk(sessions,signals,days)
    models=list(challengers.TRIALS)
    all_fills=defaultdict(list)
    # Expanding walk-forward; embargo before each five-date evaluation block.
    for i in range(0,len(days),5):
        test=days[i:i+5]
        train=[d for d in days[:i] if (date.fromisoformat(test[0])-date.fromisoformat(d)).days>1]
        if len(train)<15:
            continue
        progress('Walk-forward · '+test[0])
        fold=evaluate_fold(train,test,signals,examples,sessions,stress=True,**runner)
        if fold is None:
            continue
        scored,executions,pattern_metrics=fold
        result['folds'].append(dict(train_end=train[-1],test=test,pattern_validation=pattern_metrics))
        result['daily'].extend(dict(date=d,**scored[d]) for d in test)
        for key,rows in executions.items():
            all_fills[key].extend(rows)
    rolling=challengers.ROLLING
    eligible=[r for r in result['daily'] if rolling in r]
    if eligible:
        result['trials'].append(rolling)
        # Every searched candidate is included in the multiple-testing adjustment on common dates.
        result['warmup_only_dates']=[r['date'] for r in result['daily'] if rolling not in r]
        result['daily']=eligible
        models.append(rolling)
        on_dates={r['date'] for r in eligible}
        all_fills={k:[t for t in ts if t['day'] in on_dates] for k,ts in all_fills.items()}
    progress('Checking benchmarks on the same out-of-sample dates')
    used={r['date'] for r in result['daily']}
    controls,index=(book.controls(used,fetch) if book else
                    compare_day_baselines({k:v for k,v in sessions.items() if k[0] in used},fetch))
    for r in result['daily']:
        r.update(controls[r['date']])
    result['nifty_sources']=index
    result['selection']=selection_metrics(result['daily'],models,benchmarks)
    if result['selection']['status']!='MEASURED':
        return dict(result,status='INCOMPLETE_COMPARISON',blockers=['More independent folds or complete matched Nifty, random, passive and model outcomes are required.'])
    winner=result['selection']['winner']
    result['failures']=profile(all_fills[winner])
    for pair,train,test in partitions(days):
        progress('Purged validation · groups '+str(pair))
        fold=evaluate_fold(train,test,signals,examples,sessions,**runner)
        report=dict(test_groups=list(pair),test=test,train_dates=len(train),status='INSUFFICIENT_FIT')
        if fold:
            observed=[fold[0][d].get(winner) for d in test]
            report.update(status='COMPLETE' if None not in observed else 'UNRESOLVED',
                          mean_daily_return=mean(observed) if None not in observed else None)
        result['cpcv'].append(report)
    sel=result['selection']
    ev=sel['mean_daily_return']
    chosen=all_fills[winner]
    kept=sorted(chosen,key=lambda t:-t['net_r'])[(len(chosen)+19)//20:]
    confidence=[(t['p'],t['net_r']>0) for t in chosen]
    buckets=defaultdict(list)
    for p,y in confidence:
        buckets[min(4,int(p*5))].append((p,y))
    ece=sum(abs(sum(p-y for p,y in group)) for group in buckets.values())/len(confidence) if confidence else None
    result['ece_selected']=ece
    gates={
        'walk_forward_dates':len(result['daily'])>=policy.min_oos_dates,
        'positive_net_expectancy':bool(chosen) and mean(t['net_r'] for t in chosen)>0,
        'beats_all_baselines':all(ev[winner]>ev[b] for b in benchmarks),
        'deflated_sharpe':sel['deflated_sharpe'] is not None and sel['deflated_sharpe']>=policy.min_dsr,
        'pbo':sel['pbo'] is not None and sel['pbo']['probability']<=policy.max_pbo,
        'significance':all(v and v['p']<=policy.max_p for v in sel['reality_checks'].values()),
        'drawdown':sel['drawdowns'][winner]<=sel['drawdowns']['rules'],
        'calibration':ece is not None and ece<=policy.max_ece,
        'cpcv':len(result['cpcv'])==15 and all(f['status']=='COMPLETE' and f['mean_daily_return']>0 for f in result['cpcv']),
        'cost_and_delay':all(all(r.get(winner+'_'+s) is not None for r in result['daily']) and
                             sum(r[winner+'_'+s] for r in result['daily'])>0 for s in ('cost_x2','delay')),
        'remove_best_5pct':bool(kept) and sum(t['net_r'] for t in kept)>0,
        'pattern_support':bool(chosen) and all(r['trades']>=policy.min_pattern_trades for r in result['failures'] if r['group'].startswith('pattern:')),
        'dated_sector_size':bool(chosen) and all(t['sector']!='Unverified' and t['cap_group']!='Unverified' for t in chosen),
        'sector_size_stability':bool(chosen) and all(r['mean_net_r']>0 for r in result['failures'] if r['group'].startswith(('sector:','size:'))),
        'regime_year_stability':len({t['day'][:4] for t in chosen})>=2 and len({t['regime'] for t in chosen})>=2 and
                                all(r['mean_net_r']>0 for r in result['failures'] if r['group'].startswith(('year:','regime:'))),
    }
    if book:
        gates.update(book.support(chosen,policy))
    result.update(gates=gates,blockers=[name for name,ok in gates.items() if not ok],status='REJECTED')
    # A losing candidate is never marked approved or installed for live inference.
    if all(gates.values()):
        result.update(status='READY_FOR_FORWARD',model=challengers.fit_suite(signals,examples,days)[winner])
    return result
