"""Evaluate a common-calendar portfolio using the same allocation and resolution as prospective paper trading."""
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from math import sqrt
from statistics import mean

from insights.alpha import market_book as mb
from insights.alpha.lab_data import Example, Signal, WINDOW
from insights.alpha.model_lab import CAPITAL, POLICY
from insights.alpha.outcome_replay import LABELS, QUANTITY
from insights.alpha.portfolio import conflict
from insights.alpha.research import adverse_fill, money
from insights.alpha.workbench import digest
from insights.config import IST
from patterns.math import atr_series


def reference(session):
    lot=session.rules['lot']
    return max(1,QUANTITY//lot)*lot if session.instrument['instrument']=='EQUITY' else lot


def passive(session):
    """One funded long lot from the first attainable open after warm-up to the product cutoff."""
    qty=reference(session)
    end=next((i for i,b in enumerate(session.bars) if b.closed_at==session.cutoff),None)
    if end is None or end<=WINDOW+1:
        return None
    bars=session.bars
    fills=[]
    for i,side in ((WINDOW+1,1),(end,-1)):
        b=bars[i]
        vol=mean(x.volume for x in bars[i-WINDOW:i])
        if min(vol,b.volume)*LABELS.max_participation<qty or b.circuit_locked:
            return None
        slip=(LABELS.base_slippage_bps+LABELS.impact_bps*sqrt(qty/vol))/10000
        px=adverse_fill(b.open if side==1 else b.close,side,slip,session.rules['tick'])
        if not b.low<=px<=b.high or not session.rules['lower']<px<session.rules['upper']:
            return None
        fills.append((px,session.fees.leg(px,qty,side,b.time.date())['total']))
    return (fills[1][0]-fills[0][0])*qty-sum(f[1] for f in fills)


class Book:
    scope=mb.SCOPE

    def __init__(self,sessions,securities,frames,calendars,tape,progress,issues=(),reviews=None):
        self.sessions=sessions
        self.securities=securities
        self.frames=frames
        self.calendars=calendars
        self.tape=tape
        self.progress=progress
        self.issues=list(issues)
        self.reviews=reviews or {}
        self.signals=[]
        self.examples=[]
        self.seed={}
        self.random=[]
        self.extra_benchmarks={}
        self.budget=CAPITAL
        self.summaries=defaultdict(list)

    def data(self):
        if self.issues:
            return self.sessions,self.securities,[],[]
        for (day,key),session in sorted(self.sessions.items()):
            self.progress('Reading verified portfolio candles · '+day+' · '+key)
            prior=mb.prior_charts(self.summaries[key],day,session.instrument,self.calendars)
            slots=[i for i,b in enumerate(session.bars) if time(11)<=b.closed_at.time()<=time(14,55) and b.closed_at+2*mb.STEP<=session.cutoff]
            ordering=sorted(slots,key=lambda i:digest([mb.VERSION,day,key,i]))
            random_ids=set(ordering[:2])
            for i in slots:
                bar=session.bars[i]
                ctx=self.tape.at(session.instrument.get('isin') or session.instrument['ticker'],bar.closed_at)
                signal=mb.decision_input(session,i,prior,self.frames,ctx)
                if signal:
                    signal.outcome=mb.resolve(session,signal,reference(session),capital=self.budget)
                    signal.example.reviews=tuple(self.reviews.get(key,{}).get(bar.closed_at.isoformat(),()))
                    self.signals.append(signal)
                    self.examples.append(signal.example)
                else:
                    from insights.alpha.geometry_models import candles
                    prefix=session.bars[:i+1]
                    atr=atr_series(prefix,mb.PATTERNS.atr_period)[-1]
                    if atr and i>=WINDOW and not bar.circuit_locked:
                        self.examples.append(Example(key,day,bar.closed_at,candles(prefix,atr),(),()))
                if i in random_ids and not bar.circuit_locked and bar.volume>0:
                    prefix=session.bars[:i+1]
                    atr=atr_series(prefix,mb.PATTERNS.atr_period)[-1]
                    if atr and sum(b.volume for b in prefix[-WINDOW:])>0:
                        raw=dict(patterns=[],direction='BUY' if int(digest([day,key,i])[-1],16)%2 else 'SELL',
                                 known_at=bar.closed_at.isoformat(),rule_score=0,timeframes=[],product=session.instrument['instrument'])
                        self.random.append(Signal(Example(key,day,bar.closed_at,None,(),()),(0,0,0,atr/bar.close),'control',raw,{},i,
                                                  ctx.get('sector','Unverified'),ctx.get('cap_group','Unverified')))
            summary=mb.history_summary(session)
            if self.summaries[key] and self.summaries[key][-1]['identity']!=summary['identity']:
                self.summaries[key].clear()
            self.summaries[key].append(summary)
        return self.sessions,self.securities,self.examples,self.signals

    def execute(self,rows,estimates,sessions,model,*,policy='net',stress=None,config=LABELS):
        daily=defaultdict(float)
        trades=[]
        reserved=[]
        ranked=[]
        for s,p in zip(rows,estimates):
            sess=sessions[s.day,s.example.isin]
            p,qty=mb.priced_decision(sess,s,p,model,self.budget,POLICY) if policy=='net' else (p,reference(sess))
            ranked.append((s,p,qty))
        for s,p,qty in sorted(ranked,key=lambda v:(v[0].example.known,-v[1]['score_r'],v[0].example.isin)):
            key=s.example.isin
            sess=sessions[s.day,key]
            if policy=='logistic' and p['probability']<.5:
                continue
            held=[(t,v) for t,v in reserved if t>s.example.known+mb.STEP]
            h=mb.reservation(sess,s,qty)
            if conflict(h,[v for _,v in held],self.budget,POLICY):
                reserved=held
                continue
            outcome=mb.resolve(sess,s,qty,stress=stress,capital=self.budget,config=config)
            if outcome['status']!='REJECTED_CAPACITY':
                end=min(sess.cutoff,s.example.known+mb.STEP*(1+int(stress=='delay')+config.horizon))
                held.append((end,h))
            reserved=held
            if outcome['status']=='RESOLVED':
                if daily[s.day] is not None:
                    daily[s.day]+=outcome['net_inr']/self.budget
                trades.append(dict(day=s.day,isin=key,sector=s.sector,cap_group=s.cap_group,regime=s.regime,
                    direction=s.raw['direction'],patterns=s.raw['patterns'],timeframes=s.raw['timeframes'],
                    product=sess.instrument['instrument'],p=p['probability'],net_r=outcome['net_r'],net_inr=outcome['net_inr']))
            elif outcome['status'] not in ('ABSTAIN','REJECTED_CAPACITY'):
                daily[s.day]=None
        return daily,trades

    def controls(self,used,fetch):
        from insights.alpha.index_benchmark import index_url,nifty_row
        from insights.alpha.nse_evidence import source_result
        shared={}
        for key,rows in [('rules',self.signals),('random_entry',self.random)]:
            rows=[s for s in rows if s.day in used]
            estimates=[dict(score_r=s.raw['rule_score'],probability=.5) for s in rows]
            shared[key]=self.execute(rows,estimates,self.sessions,{},policy=key)[0]
        out,index={},{}
        for day in sorted(used):
            d=date.fromisoformat(day)
            record=source_result(index_url(d),lambda b:nifty_row(b,d),fetch)
            index[day]=record
            prior=(list(mb.weekdays(previous_day+timedelta(days=1),d,self.calendars))==[d]) if out else False
            start=(index[str(previous_day)].get('close') if prior else record.get('open'))
            nifty=record['close']/start-1 if record['status']=='VERIFIED' and start else None
            # A capital-weighted passive instrument basket and the investable-universe index are separate hurdles.
            passive_net=0.
            for (date_key,_),session in self.sessions.items():
                if date_key!=day:
                    continue
                lot=reference(session)
                rules=session.rules
                margin=rules['upper']*lot if session.instrument['instrument']=='EQUITY' else rules['margin_buy_per_lot']*lot/rules['lot']
                if session.instrument['instrument'].startswith('OPT'):
                    margin=max(margin,rules['upper']*lot)
                if margin>self.budget/len(self.securities):
                    continue
                r=passive(session)
                if r is None:
                    passive_net=None
                    break
                passive_net+=r/self.budget
            intraday=record['close']/record['open']-1 if record['status']=='VERIFIED' else None
            out[day]=dict(rules=shared['rules'][day],random_entry=shared['random_entry'][day],
                          buy_hold=nifty,nifty=intraday,passive_contract_basket=passive_net)
            previous_day=d
        self.extra_benchmarks=out
        return out,index

    def exits(self,days):
        # Compare fixed ATR/time settings, preselect only on earlier sessions, retain frozen exits for paper.
        opts={'original':LABELS,'shorter_time':replace(LABELS,horizon=6),'wider_target':replace(LABELS,target_atr=2)}
        daily={}
        for name,cfg in opts.items():
            weights=[dict(score_r=s.raw['rule_score'],probability=.5) for s in self.signals]
            daily[name]=self.execute(self.signals,weights,self.sessions,{},policy='rules',config=cfg)[0]
        folds=[]
        for i in range(10,len(days),5):
            test=days[i:i+5]
            train=[d for d in days[:i] if date.fromisoformat(d)+timedelta(days=1)<date.fromisoformat(test[0])]
            eligible=[name for name in opts if all(daily[name][d] is not None for d in train)]
            if train and eligible:
                winner=max(eligible,key=lambda n:sum(daily[n][d] for d in train))
                later=[daily[winner][d] for d in test]
                folds.append(dict(train_end=train[-1],test=test,arm=winner,net_return=sum(later) if None not in later else None))
        return dict(scope='SIMULATION_ONLY',trials=list(opts),folds=folds)

    def support(self,trades,policy):
        gates={}
        for field,labels in [('product',{x['instrument'] for x in self.securities.values()}),('timeframe',self.frames)]:
            for k in labels:
                matched=[t for t in trades if (t['product']==k if field=='product' else k in t['timeframes'])]
                gates[field+'_'+k]=len(matched)>=policy.min_pattern_trades and mean(t['net_r'] for t in matched)>0
        return gates
