"""Month-by-month replay of the self-correction loop on real historical signals.

Nothing is fitted, promoted or withdrawn with information from after the review
date. Limits come from the application's own promotion policy: three positions,
withdrawal after a 6 R drawdown, poor calibration or 180 days, and paired evidence
against the incumbent. Separate fault-injection runs plant an edge, remove it, feed
deliberately bad challengers and force losses, to prove each safety action fires.
"""
from collections import Counter, defaultdict
import contextlib
from dataclasses import replace
from datetime import date, timedelta
import sqlite3
from tempfile import TemporaryDirectory

import numpy as np

from insights.alpha import challengers
from insights.alpha.lab_data import NAMES
from insights.alpha.lab_registry import Registry
from insights.alpha.model_lab import POLICY
from insights import phase5_daily_lab as lab

START,END='2022-12-01','2025-12-01'   # 36 reviews, entirely before the sealed hold-out.
VALIDATION_DAYS=183
MIN_TRADES=POLICY.min_paper_trades
MONITOR_SESSIONS=30     # The live monitor judges the last thirty sessions.
SIGNAL_FEATURE=NAMES.index('signed_3_bar_move_atr')


def months(start=START,end=END):
    d,last=date.fromisoformat(start),date.fromisoformat(end)
    while d<last:
        following=(d.replace(day=28)+timedelta(days=4)).replace(day=1)
        yield d.isoformat(),following.isoformat()
        d=following


def accepted(model, rows):
    """Signals this model would take with its estimates, best first within a day."""
    if model is None or not rows:
        return []
    if model.get('take_all'):
        return [(s,.5,0.) for s in rows]
    return [(s,p['probability'],p['expected_net_r']) for s,p in zip(rows,challengers.score(model,rows))
            if p['expected_net_r']>0 and not p['suppressed_patterns']]


def signals(chosen):
    return [s for s,_,_ in chosen]


class Book:
    """At most three positions at once, as the live paper portfolio holds."""
    def __init__(self): self.open,self.taken=[],[]
    def close(self, day):
        done=[t for t in self.open if t[0].outcome['end'][:10]<day]
        self.open=[t for t in self.open if t[0].outcome['end'][:10]>=day]
        return done
    def offer(self, chosen):
        for s,p,rank in sorted(chosen,key=lambda c:(-c[2],c[0].example.isin)):
            if len(self.open)>=POLICY.max_positions:
                break
            if all(s.example.isin!=t[0].example.isin for t in self.open):
                self.open.append((s,p));self.taken.append(s)


def breach(finished_trades, sessions):
    """The live monitor's rule on the last thirty sessions of this champion."""
    recent=[(s,p) for s,p in finished_trades if s.outcome['end'][:10]>=sessions[0]]
    total=peak=drawdown=0.
    for s,_ in sorted(recent,key=lambda t:(t[0].outcome['end'],t[0].example.isin)):
        total+=s.outcome['net_r'];peak=max(peak,total);drawdown=max(drawdown,peak-total)
    if drawdown>=POLICY.max_live_drawdown_r:
        return f'Drawdown {drawdown:.1f} R'
    if len(recent)>=MIN_TRADES:
        bins=defaultdict(list)
        for s,p in recent:
            bins[min(4,int(p*5))].append((p,s.outcome['net_r']>0))
        ece=sum(abs(sum(a for a,_ in v)-sum(b for _,b in v)) for v in bins.values())/len(recent)
        if ece>POLICY.max_ece:
            return f'Calibration error {ece:.2f}'
    return None


def performance(rows):
    r=[s.outcome['net_r'] for s in rows]
    return dict(trades=len(r),expectancy_r=round(float(np.mean(r)),4) if r else None,total_r=round(float(np.sum(r)),3))


def finished(rows, before):
    return [s for s in rows if s.outcome['end'][:10]<before]


def bad_challengers(models, rows, examples, days, boundary):
    """Three ways a challenger can be wrong: reversed, trained on shuffled results, or indiscriminate."""
    worst=dict(models['tree_7'],slope=-models['tree_7']['slope'],intercept=-models['tree_7']['intercept'])
    rng=np.random.default_rng(int(boundary.replace('-','')))
    order=rng.permutation(len(rows))
    mixed=[replace(s,outcome=dict(s.outcome,net_r=rows[j].outcome['net_r'])) for s,j in zip(rows,order)]
    wrong=lab.fit(mixed,examples,days,[boundary])
    result={'reversed':worst,'takes_everything':dict(take_all=True)}
    if wrong:
        result['shuffled_labels']=wrong['tree_7']
    return result


def excess(challenger, incumbent, days):
    """Daily difference in net R; a date without trades contributes zero."""
    totals=defaultdict(float)
    for rows,sign in ((challenger,1),(incumbent,-1)):
        for s in rows:
            totals[s.day]+=sign*s.outcome['net_r']
    return [totals[d] for d in days]


def replay(rows, examples, sessions, *, transform=None, saboteurs=False, root=None, progress=None):
    """Returns the loop, the frozen comparison and the append-only decision record."""
    state=dict(champion=None,key=None,previous=[],since=None)
    def outcome(s,month):
        return s if transform is None else replace(s,outcome=dict(s.outcome,net_r=transform(s,month,state)))
    history=[outcome(s,s.day[:7]) for s in rows if s.day<START]
    book=Registry(root)
    log=[]
    def record(kind,key,day,payload):
        body=dict(payload,day=day,**{'from':state['key']})
        with book.transaction() as db:
            book.append(db,f'{len(log)}/{kind}/{day}',kind,str(key),day,body)
        log.append(dict(kind=kind,key=key,day=day,**payload))
    initial=lab.fit(finished(history,START),examples,[d for d in sessions if d<START and lab.ps.day_gap(d,START)>lab.PURGE_DAYS],[START])
    if not initial:
        raise ValueError('Not enough history before the first review')
    frozen=initial['tree_7']
    state.update(champion=frozen,key='initial',since=START)
    record('STARTED','initial',START,{})
    loop,static=Book(),Book()
    own=[]              # Finished trades of the current champion with the probability it stated.
    withdrawn=set()
    tested=rejected=bad_tested=bad_promoted=0
    def old(since,day):
        return lab.ps.day_gap(since,day)>POLICY.max_model_age_days
    def withdraw(day,reason):
        """Return to the newest earlier champion that was never withdrawn and is still young enough."""
        withdrawn.add(state['key'])
        target=None
        while state['previous'] and target is None:
            key,model,since=state['previous'].pop()
            if key not in withdrawn and not old(since,day):
                target=(key,model,since)
        record('ROLLBACK' if target else 'DEMOTED',state['key'],day,dict(reason=reason,to=target[0] if target else None))
        state.update(champion=target[1] if target else None,key=target[0] if target else None,since=target[2] if target else None)
        own.clear()
    position={d:i for i,d in enumerate(sessions)}
    for first,nextone in months():
        current=[outcome(s,first[:7]) for s in rows if first<=s.day<nextone]
        offers=defaultdict(list)
        for c in accepted(frozen,current):
            offers[c[0].day].append(c)
        decided={}
        for day in [d for d in sessions if first<=d<nextone]:
            static.close(day);static.offer(offers.get(day,()))
            # Only results known before this session can withdraw the champion.
            own+=[(s,p) for s,p in loop.close(day) if s.day>=(state['since'] or day)]
            if state['champion'] is not None:
                reason='Older than 180 days' if old(state['since'],day) else breach(own,sessions[max(0,position[day]-MONITOR_SESSIONS):position[day]])
                if reason:
                    withdraw(day,reason)
            if state['champion'] is not None:
                if state['key'] not in decided:
                    by_day=defaultdict(list)
                    for c in accepted(state['champion'],current):
                        by_day[c[0].day].append(c)
                    decided[state['key']]=by_day
                loop.offer(decided[state['key']].get(day,()))
        history+=current
        known=finished(history,nextone)
        # Train only on results that finished before the validation window, then judge on that window.
        boundary=(date.fromisoformat(nextone)-timedelta(days=VALIDATION_DAYS)).isoformat()
        train_days=[d for d in sessions if d<boundary and lab.ps.day_gap(d,boundary)>lab.PURGE_DAYS]
        base=finished(history,boundary)
        models=lab.fit(base,examples,train_days,[boundary])
        window=[s for s in known if s.day>=boundary]
        window_days=[d for d in sessions if boundary<=d<nextone]
        candidates={k:(m,False) for k,m in models.items()}
        if saboteurs and models:
            inside=set(train_days)
            candidates.update({k:(m,True) for k,m in bad_challengers(models,[s for s in base if s.day in inside],examples,train_days,boundary).items()})
        incumbent=signals(accepted(state['champion'],window))
        passed=[]
        for name,(model,bad) in candidates.items():
            chosen=signals(accepted(model,window))
            tested+=1;bad_tested+=bad
            measured=performance(chosen)
            ok=False
            if measured['trades']>=MIN_TRADES and measured['expectancy_r']>0:
                p=lab.block_test([s.outcome['net_r'] for s in chosen],[s.day for s in chosen],window_days)[3]
                gain=excess(chosen,incumbent,window_days)
                better=lab.block_test(gain,window_days,window_days)[3]
                ok=p*len(candidates)<=POLICY.max_p and (not incumbent or sum(gain)>0 and better<=POLICY.max_p)
            if ok:
                passed.append((measured['expectancy_r'],name,model,bad,measured))
            else:
                rejected+=1
        if passed:
            _,name,model,bad,measured=max(passed,key=lambda v:v[:2])
            key=f'{name}@{nextone}'
            bad_promoted+=bad
            record('PROMOTED',key,nextone,dict(measured,to=key))
            if state['champion'] is not None:
                state['previous'].append((state['key'],state['champion'],state['since']))
            state.update(champion=model,key=key,since=nextone)
            own.clear()
        record('REVIEW',state['key'],nextone,dict(champion=state['key'],candidates=len(candidates),passed=len(passed)))
        if progress:
            progress(f'Self-correction {nextone}: champion {state["key"]}')
    counts=Counter(e['kind'] for e in log)
    verified=book.audit()
    stored=book.records(('STARTED','REVIEW','PROMOTED','DEMOTED','ROLLBACK'))
    stored=sorted(stored,key=lambda r:r['seq']) if stored and 'seq' in stored[0] else stored
    edited=False
    try:
        with contextlib.closing(sqlite3.connect(book.path)) as db:
            db.execute("UPDATE ledger SET body='{}' WHERE seq=1")
            edited=True
    except sqlite3.DatabaseError:
        pass
    # Rebuild who was champion from the saved record alone.
    rebuilt,consistent='initial',True
    for e in stored:
        if e['kind'] in ('PROMOTED','DEMOTED','ROLLBACK'):
            rebuilt=e['body']['to']
        elif e['kind']=='REVIEW':
            consistent&=e['body']['champion']==rebuilt
    by_month=lambda chosen:{m:round(sum(s.outcome['net_r'] for s in chosen if s.day[:7]==m),3) for m,_ in ((a[:7],b) for a,b in months())}
    return dict(reviews=counts['REVIEW'],events=dict(counts),loop=performance(loop.taken),frozen=performance(static.taken),
                loop_by_month=by_month(loop.taken),frozen_by_month=by_month(static.taken),challengers_tested=tested,challengers_rejected=rejected,
                bad_challengers_tested=bad_tested,bad_challengers_promoted=bad_promoted,
                changes=[e for e in log if e['kind']!='REVIEW'],
                audit=dict(hash_chain=verified,events_saved=len(stored),events_expected=len(log),champion_history_rebuilt=consistent,edit_blocked=not edited))


def scenarios(median=1.):
    def decay(s,month,state):
        good=month<'2024-06'
        sign=s.features[SIGNAL_FEATURE]>median
        return s.outcome['net_r']+(.9 if sign==good else -.6)
    def fails_after_promotion(s,month,state):
        good=state['key'] in (None,'initial')
        sign=s.features[SIGNAL_FEATURE]>median
        return s.outcome['net_r']+(.9 if sign==good else -.9)
    def crash(s,month,state):
        return -1.2 if '2023-03'<=month<='2023-06' else s.outcome['net_r']+.4
    return dict(decay=decay,fails_after_promotion=fails_after_promotion,crash=crash)


def run(data, *, progress=None):
    rows,_=lab.usable(data['rows'])
    if max(s.day for s in rows)>=lab.HOLDOUT_START:
        raise AssertionError('Hold-out signals reached the replay')
    sessions,examples=data['days'],data['examples']
    out={}
    plans=dict(real=dict(),bad_challengers=dict(saboteurs=True),**{k:dict(transform=f) for k,f in scenarios().items()})
    for name,options in plans.items():
        with TemporaryDirectory() as folder:
            out[name]=replay(rows,examples,sessions,root=folder,progress=(lambda m,name=name:progress(f'{name} · {m}')) if progress else None,**options)
    real=out['real']
    withdrawals=lambda name:[e for e in out[name]['changes'] if e['kind'] in ('DEMOTED','ROLLBACK')]
    checks={'24 months or longer':real['reviews']>=24,
        'loop at least as good as the frozen model over the same sessions':real['loop']['total_r']>=real['frozen']['total_r'],
        'bad challengers rejected':out['bad_challengers']['bad_challengers_tested']>0 and out['bad_challengers']['bad_challengers_promoted']==0,
        'edge loss withdraws the model within six months':bool(out['decay']['events'].get('PROMOTED')) and
            any('2024-06'<e['day']<='2024-12-31' and not e['reason'].startswith('Older') for e in withdrawals('decay')),
        'rollback works':any(e['kind']=='ROLLBACK' for name in ('decay','fails_after_promotion','crash') for e in withdrawals(name)),
        'drawdown limit stops the model':any(e['reason'].startswith('Drawdown') for e in withdrawals('crash')) and
            out['crash']['loop']['total_r']>out['crash']['frozen']['total_r'],
        'audit record complete':all(r['audit']['hash_chain'] and r['audit']['edit_blocked'] and r['audit']['champion_history_rebuilt'] and
            r['audit']['events_saved']==r['audit']['events_expected'] for r in out.values())}
    return dict(status='PASS' if all(checks.values()) else 'FAIL',checks=checks,first=START,end=END,scenarios=out,
                note='The last three scenarios add artificial results to real signals to test the safety actions. They say nothing about profitability.')