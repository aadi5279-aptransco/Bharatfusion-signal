"""Prospective cash observations: append before the attainable open, resolve after close."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from statistics import mean

from insights.alpha import challengers
from insights.alpha.context_feed import ContextStore
from insights.alpha.portfolio import conflict, returns, attention, risk_size
from insights.alpha.datasets import prepare
from insights.alpha.lab_data import Example, Signal, structure
from insights.alpha.lab_registry import Registry, experiment_store
from insights.alpha.model_lab import CAPITAL, POLICY, code_hash
from insights.alpha.action_archives import action_evidence
from insights.alpha.nse_evidence import archive_url, cash_result, download, master_result, master_url, source_result
from insights.alpha.outcome_replay import EXIT_BY, LABELS, PATTERNS
from insights.alpha.readiness import timestamp
from insights.alpha.replay_eligibility import eligibility
from insights.alpha.research import Candidate, label
from insights.alpha.session_evidence import session_grid
from insights.alpha.sessions import cash_session_bounds
from insights.alpha.tariff_book import dated
from insights.alpha.workbench import digest
from insights.config import IST, is_market_session
from patterns import Bar, Context, scan
from patterns.math import atr_series

STEP=timedelta(minutes=5)
FIRST=time(11,0)
LAST=time(14,55)


def expected_slots(day):
    at=datetime.combine(date.fromisoformat(day),FIRST,IST)
    last=datetime.combine(at.date(),LAST,IST)
    while at<=last:
        yield at
        at+=STEP


def phase(frozen,day):
    if frozen['holdout_start']<=day<frozen['paper_start']:
        return 'HOLDOUT'
    if frozen['paper_start']<=day<frozen['paper_end']:
        return 'PAPER'
    return 'MONITOR' if day>=frozen['paper_end'] else None


def position(model,p,price,atr,volume,lot):
    return risk_size(model,p,price,atr,volume,lot,CAPITAL,POLICY.trade_risk_pct,LABELS.max_participation)


def make_bars(rows,day,rules):
    bars=[]
    for r in rows:
        start=timestamp(r['time'])
        if start.date().isoformat()!=day:
            continue
        if start!=datetime.combine(start.date(),time(9,15),IST)+STEP*len(bars):
            raise ValueError('Coverage gap in forward candles.')
        if any(abs(r[k]/rules['tick']-round(r[k]/rules['tick']))>1e-4 for k in ('open','high','low','close')):
            raise ValueError('Forward prices disagree with the dated tick.')
        bars.append(Bar(start,timestamp(r['closed_at']),r['open'],r['high'],r['low'],r['close'],r['volume'],
                        circuit_locked=r['low']<=rules['lower'] or r['high']>=rules['upper']))
    return tuple(bars)


def snapshot(broker,item,now):
    frame=broker.history(item,now,minutes=5,lookback_days=2)
    data=prepare(frame,item,now,2)
    if any(q['time'][:10]==now.date().isoformat() for q in data['quarantine']):
        raise ValueError('Dhan returned quarantined bars for the forward session.')
    return data


def live_decision(bars,isin,day,model,rules,context=None, *, asof=None):
    if asof is not None:
        if asof.tzinfo is None or asof.utcoffset() is None:
            raise ValueError('Forward decisions require a timezone-aware clock')
        bars=tuple(b for b in bars if b.closed_at<=asof)
        if not bars or bars[-1].closed_at!=asof:
            return None
    context=context or {}
    latest=bars[-1]
    patterns=[p for p in scan(bars,'5m',latest.closed_at,PATTERNS,Context(tick_size=rules['tick']))
              if p.available_at==latest.closed_at and p.confirmed and p.direction in ('BUY','SELL')]
    if len({p.direction for p in patterns})!=1 or latest.circuit_locked:
        return None
    raw=dict(known_at=latest.closed_at.isoformat(),direction=patterns[0].direction,
             patterns=sorted({p.pattern for p in patterns}),rule_score=max(p.score for p in patterns))
    f,regime,window=structure(bars,raw,context)
    s=Signal(Example(isin,day,latest.closed_at,window,tuple(raw['patterns']),()),f,regime,raw,{},len(bars)-1)
    p=challengers.score(model,[s],explain=True)[0]
    atr=atr_series(bars,PATTERNS.atr_period)[-1]
    vol=mean(b.volume for b in bars[-PATTERNS.volume_period:])
    return dict(raw=raw,estimate=p,atr=atr,prior_volume=vol,close=latest.close,
                quantity=position(model,p,latest.close,atr,vol,rules['lot']),sector=context.get('sector','Unverified'),returns=returns(bars))


def closing_cash_evidence(item,isin,bars,rows,closing,fetch):
    day=closing.date().isoformat()
    if not bars:
        raise ValueError('Dhan closing history is unavailable for '+day)
    bounds=dict(low=min(b.low for b in bars),high=max(b.high for b in bars),volume=sum(b.volume for b in bars))
    d=closing.date()
    cm=source_result(archive_url('CM',d),lambda raw:cash_result(raw,d,item,bounds),fetch)
    ca=action_evidence(d,item['ticker'],isin,fetch)
    if cm['status']!='BOUNDS_AGREE' or cm.get('isin')!=isin or ca['status']!='NO_RECORD_RETURNED':
        raise ValueError('Closing exchange evidence is incomplete for '+day)
    early,late,_,_=cash_session_bounds(item,d)
    master={}
    if early!=late:
        master=source_result(master_url(d),lambda raw:master_result(raw,cm,item['id']),fetch)
        if 'eligible' not in master:
            raise ValueError('Dated closing-auction eligibility is unavailable for '+day)
    close_minute=early if early==late or master['eligible'] else late
    grid=session_grid(d,close_minute,{b.time for b in bars},
                      {'as_of':closing.isoformat(),'requested_days':1},closing)
    if grid['missing'] or grid['outside_grid']:
        raise ValueError('Closing history does not cover the verified continuous session on '+day)
    if bounds['low']!=cm['daily_low'] or bounds['high']!=cm['daily_high']:
        raise ValueError('Continuous candles and exchange price extremes require review on '+day)
    return dict(isin=isin,dhan=digest(rows),nse=cm.get('sha256'),actions=ca.get('sha256'),
                        grid=grid,session_master=master.get('sha256'))


class Forward:
    def __init__(self, service,root=None,clock=None,fetch=download):
        self.service=service
        self.root=root or service.root
        self.registry=Registry(self.root)
        self.store=experiment_store(self.root)
        self.clock=clock or (lambda:datetime.now(IST))
        self.fetch=fetch
        self.notices={}
        self.last_slot={}
        self.last_close={}
        self.close_retry={}

    def artifact(self,frozen):
        report=self.store.read_receipt(frozen['study'],frozen['receipt'])
        if frozen['code_hash']!=code_hash() or report['data_hash']!=frozen['data_hash']:
            raise ValueError('Model version or source evidence changed.')
        return report['model']

    def observe(self,frozen,now,slot,incumbent):
        if frozen.get('book_version'):
            from insights.alpha.book_forward import observe
            return observe(self,frozen,now,slot,incumbent)
        key,day=frozen['receipt'],now.date().isoformat()
        model=self.artifact(frozen)
        tape=ContextStore(self.root).load(frozen['securities'],slot)
        proposals=[]
        for isin,item in sorted(frozen['securities'].items()):
            identity=(day,isin)
            if identity not in self.notices:
                self.notices={k:v for k,v in self.notices.items() if k[0]==day}
                result=eligibility(now.date(),dict(ticker=item['ticker'],isin=isin),item['id'],self.fetch)
                if result['issues']:
                    raise ValueError(result['issues'][0])
                self.notices[identity]=result
            notice=self.notices[identity]
            rules=notice['master']
            history=snapshot(self.service.broker,item,self.clock())
            bars=make_bars(history['rows'],day,rules)
            if not bars or bars[-1].closed_at!=slot:
                continue
            decision=live_decision(bars,isin,day,model,rules,tape.at(isin,slot),asof=slot)
            observed=self.clock()
            if not slot<=observed<slot+STEP:
                continue
            prefix=[r for r in history['rows'] if r['time'][:10]==day]
            body=dict(observed=observed.isoformat(),slot=slot.isoformat(),fill=(slot+STEP).isoformat(),
                      phase=phase(frozen,day),isin=isin,incumbent=incumbent,decision=decision,
                      prefix_hash=digest(prefix),notice=notice,instrument=item)
            proposals.append(body)
        proposals.sort(key=lambda b:(-(b['decision'] or {}).get('estimate',{}).get('score_r',0),b['isin']))
        with self.registry.transaction() as db:
            if self.clock()>=slot+STEP:
                return
            import json
            prior=[json.loads(row[0]) for row in db.execute(
                "SELECT body FROM ledger WHERE model=? AND day=? AND kind='ISSUED'",(key,day))]
            held=[]
            for old in prior:
                d=old['decision']
                if d and d['quantity'] and timestamp(old['fill'])+STEP*LABELS.horizon>slot+STEP:
                    held.append(dict(d,isin=old['isin'],price=d['close']))
            for body in proposals:
                event='slot/'+key+'/'+body['isin']+'/'+slot.isoformat()
                if db.execute('SELECT 1 FROM ledger WHERE id=?',(event,)).fetchone():
                    continue
                d=body['decision']
                if d and d['quantity']:
                    item=dict(d,isin=body['isin'],price=d['close'])
                    why=conflict(item,held,CAPITAL,POLICY)
                    if why:
                        d.update(quantity=0,size_reason=why)
                    else:
                        d['size_reason']='Quarter Kelly, ATR, available capital and volume limits'
                        held.append(item)
                if self.clock()>=slot+STEP:
                    break
                self.registry.append(db,event,'ISSUED',key,day,body)

    def close_day(self,frozen,day,holidays):
        if frozen.get('book_version'):
            from insights.alpha.book_forward import close_day
            return close_day(self,frozen,day)
        key=frozen['receipt']
        closing=datetime.combine(date.fromisoformat(day),time(15,45),IST)
        issued=self.registry.records(('ISSUED',),model=key,day=day)
        by_isin=defaultdict(list)
        for event in issued:
            by_isin[event['body']['isin']].append(event)
        need=len(list(expected_slots(day)))*len(frozen['securities'])
        resolved=[]
        quality=[]
        for isin,events in by_isin.items():
            item=frozen['securities'][isin]
            rules=events[0]['body']['notice']['master']
            data=snapshot(self.service.broker,item,closing)
            rows=[r for r in data['rows'] if r['time'][:10]==day]
            bars=make_bars(rows,day,rules)
            quality.append(closing_cash_evidence(item,isin,bars,rows,closing,self.fetch))
            d=closing.date()
            for event in events:
                body=event['body']
                slot=timestamp(body['slot'])
                if digest([r for r in rows if timestamp(r['closed_at'])<=slot])!=body['prefix_hash']:
                    raise ValueError('A forward input was revised after the recorded decision.')
                if not body['decision']:
                    continue
                signal=body['decision']
                fill=timestamp(body['fill'])
                future=[b for b in bars if b.time>=fill]
                horizon=min(LABELS.horizon,(datetime.combine(d,EXIT_BY,IST)-fill)//STEP)
                from dataclasses import replace
                estimates={}
                for name,size in [('rules',100),('model',signal['quantity'])]:
                    if not size:
                        estimates[name]=dict(status='ABSTAIN',net_r=0)
                        continue
                    c=Candidate(event['id'],fill,1 if signal['raw']['direction']=='BUY' else -1,signal['atr'],
                                size,rules['tick'],signal['prior_volume'],True,rules['lot'])
                    result=label(c,future,dated(d),closing,replace(LABELS,horizon=horizon))
                    if result['status']=='RESOLVED' and not all(rules['lower']<result[k]<rules['upper'] for k in ('entry','exit')):
                        result=dict(status='OPERATING_RANGE_REVIEW')
                    estimates[name]=result
                resolved.append(dict(slot=body['slot'],isin=isin,ticker=item['ticker'],direction=signal['raw']['direction'],
                                     probability=signal['estimate']['probability'],
                                     score_r=signal['estimate']['score_r'],patterns=signal['raw']['patterns'],
                                     regime=signal['estimate']['regime'],**estimates))
        coverage=len(issued)==need and bool(need)
        included=all(r[k]['status'] in ('ABSTAIN','RESOLVED') for r in resolved for k in ('model','rules'))
        payload=dict(phase=phase(frozen,day),expected=need,observed=len(issued),complete=coverage and included,
                     outcomes=resolved,source_evidence=quality)
        with self.registry.transaction() as db:
            self.registry.append(db,'close/'+key+'/'+day,'CLOSE',key,day,payload)
        return payload

    def tick(self,holidays):
        if not self.registry.path.is_file():
            return
        state=self.registry.status()
        now=self.clock()
        latest=state['latest_freeze']
        if state['champion']:
            champion=self.registry.records(('FROZEN',),model=state['champion'],limit=1)[0]['body']
            if (champion['code_hash']!=code_hash() or (now-timestamp(champion['created'])).days>champion['policy']['max_model_age_days']):
                self.registry.change(state['champion'],now,rollback=True,reason='Frozen model is stale or its code changed.')
                state=self.registry.status()
        if not latest:
            return
        calendars=self.registry.calendars(now.year,holidays,remember=True)
        holidays=calendars.get(now.year)
        previous={e['model']:e['body'] for e in self.registry.records(('FROZEN',))}
        active=[previous[k] for k in dict.fromkeys((state['champion'],latest['receipt'])) if k in previous]
        day=now.date().isoformat()
        for f in active:
            if f['code_hash']!=code_hash():
                continue
            stage=phase(f,day)
            if not stage:
                continue
            if (stage!='MONITOR' or f['receipt']==state['champion']) and is_market_session(now,holidays) and FIRST<=now.time()<=time(14,59,59):
                slot=now.replace(minute=now.minute//5*5,second=0,microsecond=0)
                if self.last_slot.get(f['receipt'])!=slot:
                    self.observe(f,now,slot,state['champion'])
                    self.last_slot[f['receipt']]=slot
            if now.time()>=time(15,45) and self.last_close.get(f['receipt'])!=day:
                done={r['day'] for r in self.registry.records(('CLOSE',),model=f['receipt'])}
                start=date.fromisoformat(f['holdout_start'])
                pending=False
                for offset in reversed(range((now.date()-start).days+1)):
                    d=start+timedelta(days=offset)
                    if d.isoformat()>=f['paper_end'] and f['receipt']!=state['champion']:
                        continue
                    if d.isoformat() in done:
                        continue
                    if d.year not in calendars:
                        pending=True
                        continue
                    if not is_market_session(datetime.combine(d,time(10),IST),calendars[d.year]):
                        continue
                    attempt=(f['receipt'],d.isoformat())
                    if attempt in self.close_retry and now<self.close_retry[attempt]:
                        pending=True
                        continue
                    try:
                        self.close_day(f,d.isoformat(),calendars[d.year])
                        self.close_retry.pop(attempt,None)
                    except (ValueError,RuntimeError,OSError) as exc:
                        pending=True
                        self.close_retry[attempt]=now+timedelta(minutes=15)
                        reason=str(exc)[:220] if type(exc) is ValueError else type(exc).__name__
                        with self.registry.transaction() as db:
                            self.registry.append(db,digest(['close-review',attempt,reason]),'DELAYED',f['receipt'],str(d),
                                                 dict(stage='Paper close',reason=reason))
                if not pending:
                    self.last_close[f['receipt']]=day
                stats=decision(self.registry,f['receipt'],now)
                if state['champion']==f['receipt'] and stats['breach']:
                    self.registry.change(f['receipt'],now,rollback=True,reason='Paper calibration or drawdown limit reached.')
                if now.weekday()>=4 and not pending:
                    closed=[r for e in self.registry.records(('CLOSE',),model=f['receipt']) if e['body']['phase']!='HOLDOUT'
                            for r in e['body']['outcomes']]
                    priorities={regime:attention(closed,regime,day) for regime in ('TREND','RANGE','HIGH_VOL')}
                    with self.registry.transaction() as db:
                        self.registry.append(db,'weekly/'+f['receipt']+'/'+day,'WEEKLY',f['receipt'],day,
                                             dict(paper=stats['paper'],attention=priorities,breach=stats['breach']))


def metrics(events):
    trades=[r for e in events for r in e['body']['outcomes']]
    observed=[r for r in trades if r['model']['status']=='RESOLVED']
    capital=peak=drawdown=0.
    for r in sorted(observed,key=lambda r:(r['model']['end'],r['isin'])):
        capital+=r['model']['net_r']
        peak=max(peak,capital)
        drawdown=max(drawdown,peak-capital)
    bins=defaultdict(list)
    patterns=defaultdict(list)
    for r in trades:
        if r['rules']['status']=='RESOLVED':
            p,net=r['probability'],r['rules']['net_r']
            bins[min(4,int(p*5))].append((p,net>0))
            for pattern in r.get('patterns',()):
                patterns[pattern,r['regime'],r.get('direction','Unspecified')].append(net)
    n=sum(map(len,bins.values()))
    calibration=[dict(bin=k,trades=len(values),predicted=mean(p for p,_ in values),realised=mean(y for _,y in values))
                 for k,values in sorted(bins.items())]
    failures=[dict(pattern=k[0],regime=k[1],direction=k[2],trades=len(v),losses=sum(x<=0 for x in v),
                   mean_r=mean(v)) for k,v in patterns.items() if len(v)>=5 and mean(v)<0]
    failures.sort(key=lambda row:(row['mean_r'],-row['trades'],row['pattern']))
    return dict(dates=len(events),complete_dates=sum(e['body']['complete'] for e in events),trades=len(observed),
                net_r=capital,rule_net_r=sum(r['rules'].get('net_r',0.) for r in trades),
                drawdown_r=drawdown,calibration=calibration,failure_groups=failures[:20],
                ece=sum(abs(b['predicted']-b['realised'])*b['trades'] for b in calibration)/n if n else None)


def public_decision(registry,frozen,now):
    result=decision(registry,frozen['receipt'],now)
    if now.date().isoformat()<frozen['paper_end']:
        result['holdout']={k:result['holdout'][k] for k in ('dates','complete_dates')}
        result['holdout']['sealed']=True
    return result


def matched_champion(challenger,incumbent):
    from insights.alpha.selection_risk import reality_check,sharpe
    def daily(rows):
        return [sum(r['model']['net_r'] for r in e['body']['outcomes'] if r['model']['status']=='RESOLVED') for e in rows]
    candidate=daily(challenger)
    old=daily(incumbent)
    sr,previous=sharpe(candidate),sharpe(old)
    test=reality_check([[v] for v in candidate],old)
    return dict(candidate_sharpe=sr,incumbent_sharpe=previous,paired_p=test['p'] if test else None,
                better_risk_adjusted=sr is not None and previous is not None and sr>previous)


def decision(registry,key,now):
    frozen=registry.records(('FROZEN',),model=key,limit=1)
    if not frozen:
        raise ValueError('Unknown frozen candidate.')
    f=frozen[0]['body']
    if f['code_hash']!=code_hash():
        raise ValueError('Model source version changed. Re-run historical research.')
    rows=registry.records(('CLOSE',),model=key)
    h=metrics([e for e in rows if e['body']['phase']=='HOLDOUT'])
    p=metrics([e for e in rows if e['body']['phase']=='PAPER'])
    monitor=[e for e in rows if e['body']['phase']=='MONITOR']
    recent=metrics(monitor[-30:])
    limit=f['policy']
    def qualified(m,minimum):
        return (m['complete_dates']==m['dates'] and m['dates']>=minimum and m['trades']>=limit['min_paper_trades']
                and m['net_r']>max(0,m['rule_net_r']) and m['ece'] is not None and m['ece']<=limit['max_ece']
                and m['drawdown_r']<limit['max_live_drawdown_r'])
    incumbent=registry.status()['champion']
    wins=True
    paired=None
    if incumbent and incumbent!=key:
        other={e['day']:e for e in registry.records(('CLOSE',),model=incumbent)}
        dates=[e['day'] for e in rows if e['body']['phase']=='PAPER']
        wins=bool(dates) and all(d in other and other[d]['body']['complete'] for d in dates)
        if wins:
            prior_rows=[other[d] for d in dates]
            old=metrics(prior_rows)
            wins=p['net_r']>old['net_r'] and p['drawdown_r']<=old['drawdown_r']
            if f.get('book_version'):
                paired=matched_champion([e for e in rows if e['body']['phase']=='PAPER'],prior_rows)
                wins=wins and paired['better_risk_adjusted'] and paired['paired_p'] is not None and paired['paired_p']<=limit['max_p']
    # End-of-period catch-up creates an explicit record even for entirely missed sessions.
    # The published/installation holiday list is also used independently at promotion.
    from insights.service import _holiday_set
    calendars=registry.calendars(now.year,_holiday_set())
    start,finish=date.fromisoformat(f['holdout_start']),date.fromisoformat(f['paper_end'])
    expected={d.isoformat() for i in range((finish-start).days) for d in (start+timedelta(days=i),)
              if is_market_session(datetime.combine(d,time(10),IST),calendars.get(d.year))}
    calendar_complete=all(y in calendars for y in range(start.year,(finish-timedelta(days=1)).year+1))
    all_dates=calendar_complete and bool(expected) and expected=={r['day'] for r in rows if r['body']['phase'] in ('HOLDOUT','PAPER')}
    eligible=(incumbent==f['incumbent'] and all_dates and (now-timestamp(f['created'])).days<=limit['max_model_age_days']
              and now.date().isoformat()>=f['paper_end'] and qualified(h,limit['min_holdout_dates'])
              and qualified(p,limit['min_paper_dates']) and wins)
    if f.get('book_version'):
        # A profitable cash subset cannot qualify an unobserved contract product or chart interval.
        for stage in ('HOLDOUT','PAPER'):
            trades=[r for e in rows if e['body']['phase']==stage for r in e['body']['outcomes'] if r['model']['status']=='RESOLVED']
            for field,groups in [('product',{i['instrument'] for i in f['securities'].values()}),('frame',f['frames'])]:
                for g in groups:
                    nets=[r['model']['net_r'] for r in trades if (r['instrument']['instrument']==g if field=='product' else g in r['timeframes'])]
                    eligible=eligible and len(nets)>=limit['min_pattern_trades'] and sum(nets)>0
    return dict(holdout=h,paper=p,monitor=recent,calendar_complete=calendar_complete,eligible=eligible,incumbent=incumbent,incumbent_comparison=paired,
                breach=bool(monitor and (recent['drawdown_r']>=limit['max_live_drawdown_r'] or
                     (recent['trades']>=limit['min_paper_trades'] and recent['ece'] is not None and recent['ece']>limit['max_ece']))))
