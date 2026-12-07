"""Prospective shared-portfolio observations. Mapping, decision, and settlement are separate immutable events."""
from collections import defaultdict
from datetime import date, datetime, time
import json

from insights.alpha import challengers, market_book as mb
from insights.alpha.book_study import reference
from insights.alpha.context_feed import ContextStore
from insights.alpha.corpus import Corpus
from insights.alpha.forward_lab import closing_cash_evidence, expected_slots, make_bars, phase, snapshot
from insights.alpha.lab_data import Example, Signal
from insights.alpha.model_lab import CAPITAL, POLICY, code_hash
from insights.alpha.nse_evidence import archive_url, contract_row, source_result
from insights.alpha.outcome_replay import EXIT_BY, LABELS
from insights.alpha.portfolio import conflict
from insights.alpha.readiness import timestamp
from insights.alpha.replay_eligibility import eligibility
from insights.alpha.tariff_book import dated
from insights.alpha.workbench import digest
from insights.config import IST


def assignment(worker,frozen,day):
    mapped={r['body']['slot']:r['body'] for r in worker.registry.records(('CONTRACT_MAPPING',),model=frozen['receipt'],day=day)}
    out={}
    for k,item in frozen['securities'].items():
        if item['instrument']!='EQUITY':
            if k in mapped:
                out[k]=mapped[k]
            continue
        ident=(day,k)
        if ident not in worker.notices:
            worker.notices={k:v for k,v in worker.notices.items() if k[0]==day}
            notice=eligibility(date.fromisoformat(day),dict(ticker=item['ticker'],isin=k),item['id'],worker.fetch)
            if notice['issues']:
                raise ValueError(notice['issues'][0])
            worker.notices[ident]=notice
        notice=worker.notices[ident]
        out[k]=dict(instrument=item,rules=notice['master'],source=notice)
    return out


def observe_session(worker,record,clock,complete):
    item,rules=record['instrument'],record['rules']
    d=clock.date()
    day=str(d)
    if item['instrument']=='EQUITY':
        data=snapshot(worker.service.broker,item,clock)
        rows=[r for r in data['rows'] if r['time'][:10]==day]
        bars=make_bars(rows,day,rules)
        sess=mb.Session(day,item,rules,bars,dated(d),datetime.combine(d,EXIT_BY,IST))
        source=closing_cash_evidence(item,item['isin'],bars,rows,clock,worker.fetch) if complete else {}
    else:
        corpus=Corpus(worker.service,worker.root)
        chunk=corpus.collect(item,d,d,5,prepare_cash=False)
        rows=[r for r in chunk['rows'] if timestamp(r['time'])+mb.STEP<=clock]
        sess=mb.contract_bars(rows,item,rules,day,complete=complete)
        source={}
        if complete:
            source=source_result(archive_url('FO',d),lambda b:contract_row(b,d,item),worker.fetch)
            if (source['status']!='MATCHED' or source['lot']!=rules['lot'] or
                    min(b.low for b in sess.bars)!=source['low'] or max(b.high for b in sess.bars)!=source['high']):
                raise ValueError('NSE and the closing Dhan contract identity, lot or extrema disagree for '+item['symbol']+'.')
    return sess,source


def prefix_hash(session,i):
    rows=[[mb.packed(b),session.oi[j] if session.oi else None] for j,b in enumerate(session.bars[:i+1])]
    return digest([session.instrument,session.rules,rows])


def prior_for(worker,frozen,report,day,assign):
    ident=(frozen['receipt'],day)
    cache=getattr(worker,'book_priors',{})
    if ident not in cache:
        prior=defaultdict(list,{k:list(v) for k,v in report['history_seed'].items()})
        for event in worker.registry.records(('CLOSE',),model=frozen['receipt']):
            if event['day']<day:
                for k,r in event['body'].get('chart_history',{}).items():
                    prior[k].append(r)
        calendars=worker.registry.calendars(date.fromisoformat(day).year)
        cache={key:v for key,v in cache.items() if key[1]==day}
        cache[ident]={k:mb.prior_charts(prior[k],day,v['instrument'],calendars) for k,v in assign.items()}
        worker.book_priors=cache
    return cache[ident]


def observe(worker,frozen,now,slot,incumbent):
    key,day=frozen['receipt'],str(now.date())
    records=assignment(worker,frozen,day)
    # A partially available universe must never get a better capital allocation by omission.
    if set(records)!=set(frozen['securities']):
        return
    report=worker.store.read_receipt(frozen['study'],key)
    if frozen['code_hash']!=code_hash() or report['data_hash']!=frozen['data_hash']:
        raise ValueError('The frozen portfolio version or evidence changed.')
    model=report['model']
    priors=prior_for(worker,frozen,report,day,records)
    tape=ContextStore(worker.root).load({v['instrument'].get('isin') or v['instrument']['ticker'] for v in records.values()},slot)
    proposals=[]
    for k,record in sorted(records.items()):
        if worker.clock()>=slot+mb.STEP:
            return
        sess,_=observe_session(worker,record,slot,False)
        if not sess.bars or sess.bars[-1].closed_at!=slot:
            return
        i=len(sess.bars)-1
        item=sess.instrument
        s=mb.decision_input(sess,i,priors[k],frozen['frames'],tape.at(item.get('isin') or item['ticker'],slot))
        decision=None
        if s:
            est=challengers.score(model,[s],explain=True)[0]
            est,qty=mb.priced_decision(sess,s,est,model,CAPITAL,POLICY)
            h=mb.reservation(sess,s,qty)
            decision=dict(raw=s.raw,estimate=est,quantity=qty,close=h['price'],atr=h['atr'],sector=s.sector,
                          cap_group=s.cap_group,reference_quantity=reference(sess),holding=h,features=list(s.features),
                          reserved_until=min(sess.cutoff,slot+mb.STEP*(1+LABELS.horizon)).isoformat())
        observed=worker.clock()
        if not slot<=observed<slot+mb.STEP:
            return
        proposals.append(dict(slot=slot.isoformat(),fill=(slot+mb.STEP).isoformat(),phase=phase(frozen,day),isin=k,
            observed=observed.isoformat(),incumbent=incumbent,decision=decision,bar=i,instrument=item,notice=record,
            prefix_hash=prefix_hash(sess,i)))
    proposals.sort(key=lambda b:(-(b['decision'] or {}).get('estimate',{}).get('score_r',0),b['isin']))
    with worker.registry.transaction() as db:
        if worker.clock()>=slot+mb.STEP:
            return
        held=[]
        for (raw,) in db.execute("SELECT body FROM ledger WHERE kind='ISSUED' AND model=? AND day=?",(key,day)):
            b=json.loads(raw)
            if b['slot']==slot.isoformat():
                return
            d=b['decision']
            if d and d['quantity'] and timestamp(d['reserved_until'])>slot+mb.STEP:
                held.append(d['holding'])
        for b in proposals:
            d=b['decision']
            if d and d['quantity']:
                why=conflict(d['holding'],held,CAPITAL,POLICY)
                if why:
                    d.update(quantity=0,size_reason=why)
                else:
                    d['size_reason']='Quarter Kelly, ATR risk, dated lot, margin and traded volume'
                    held.append(d['holding'])
            worker.registry.append(db,'slot/'+key+'/'+b['isin']+'/'+b['slot'],'ISSUED',key,day,b)
        if worker.clock()>=slot+mb.STEP:
            raise ValueError('The portfolio decision missed its attainable opening price.')


def close_day(worker,frozen,day):
    key=frozen['receipt']
    issued=worker.registry.records(('ISSUED',),model=key,day=day)
    records=assignment(worker,frozen,day)
    clock=datetime.combine(date.fromisoformat(day),time(16),IST)
    if worker.clock()<clock:
        raise ValueError('The final portfolio session evidence is available from 16:00 IST.')
    source,history,outcomes={}, {}, []
    sessions={}
    for k,rec in records.items():
        sess,src=observe_session(worker,rec,clock,True)
        sessions[k]=sess
        source[k]=dict(exchange=src,prices=prefix_hash(sess,len(sess.bars)-1),mapping=digest(rec))
        history[k]=mb.history_summary(sess)
    # Rules have their own independently funded balance, as in the walk-forward study.
    by_slot=defaultdict(list)
    for e in issued:
        by_slot[e['body']['slot']].append(e['body'])
    held=[]
    for slot,events in sorted(by_slot.items()):
        held=[(t,h) for t,h in held if t>timestamp(slot)+mb.STEP]
        for body in sorted(events,key=lambda b:(-(b['decision'] or {}).get('raw',{}).get('rule_score',0),b['isin'])):
            k=body['isin']
            sess=sessions[k]
            i=body['bar']
            if prefix_hash(sess,i)!=body['prefix_hash'] or sess.bars[i].closed_at.isoformat()!=slot:
                raise ValueError('A decision-time candle, OI value or mapping changed before settlement.')
            d=body['decision']
            if not d:
                continue
            raw,est=d['raw'],d['estimate']
            s=Signal(Example(k,day,timestamp(slot),None,tuple(raw['patterns']),()),tuple(d['features']),est['regime'],
                     raw,{},i,d['sector'],d['cap_group'])
            size=d['reference_quantity']
            h=mb.reservation(sess,s,size)
            allowed=not conflict(h,[v for _,v in held],CAPITAL,POLICY)
            rules=mb.resolve(sess,s,size if allowed else 0,capital=CAPITAL)
            if allowed and rules['status']!='REJECTED_CAPACITY':
                held.append((timestamp(d['reserved_until']),h))
            model=mb.resolve(sess,s,d['quantity'],capital=CAPITAL)
            for r in (rules,model):
                if r['status']=='REJECTED_CAPACITY':
                    r.update(status='ABSTAIN',net_r=0)
            outcomes.append(dict(slot=slot,isin=k,ticker=sess.instrument['symbol'],instrument=sess.instrument,
                direction=raw['direction'],timeframes=raw['timeframes'],probability=est['probability'],regime=est['regime'],
                score_r=est['score_r'],patterns=raw['patterns'],model=model,rules=rules))
    expected=len(list(expected_slots(day)))*len(frozen['securities'])
    done=len(issued)==expected and all(r[m]['status'] in ('ABSTAIN','RESOLVED') for r in outcomes for m in ('rules','model'))
    body=dict(phase=phase(frozen,day),expected=expected,observed=len(issued),complete=done,outcomes=outcomes,
              source_evidence=source,chart_history=history,unmapped=sorted(set(frozen['securities'])-set(records)))
    with worker.registry.transaction() as db:
        worker.registry.append(db,'close/'+key+'/'+day,'CLOSE',key,day,body)
    return body
