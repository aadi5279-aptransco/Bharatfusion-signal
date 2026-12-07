"""Pin development receipts and pre-open contract mappings for the shared model portfolio."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from urllib.parse import urlsplit

from insights.alpha import market_book as mb
from insights.alpha.book_study import Book
from insights.alpha.contract_replay import reviewed, store as contract_store
from insights.alpha.corpus import plan as history_plan
from insights.alpha.lab_data import human_labels
from insights.alpha.model_lab import CAPITAL, code_hash, research
from insights.alpha.outcome_replay import EXIT_BY
from insights.alpha.readiness import timestamp
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.tariff_book import dated
from insights.alpha.validation_reports import is_id, reserved_dates, selection
from insights.alpha.workbench import digest
from insights.config import IST


def choose(data):
    if not isinstance(data,dict) or set(data)!={'reports','plan','frames'} or not isinstance(data['reports'],list):
        raise ValueError('Choose cash reports, a fixed-contract history plan, or both, and chart intervals.')
    reports=selection(data['reports']) if data['reports'] else {}
    plan=data['plan']
    frames=data['frames']
    if (not reports and not plan or plan is not None and not is_id(plan) or not isinstance(frames,list)
            or not frames or any(f not in mb.FRAMES for f in frames) or len(set(frames))!=len(frames)):
        raise ValueError('Choose a saved portfolio and distinct supported chart intervals.')
    return dict(reports=[dict(report_id=k,stress_id=v) for k,v in reports.items()],plan=plan,
                frames=[f for f in mb.FRAMES if f in frames])


class PortfolioLab:
    def __init__(self,lab,corpus,root):
        self.lab=lab
        self.corpus=corpus
        self.root=root

    def inputs(self,request,progress,through=None):
        chosen=choose(request)
        reports=selection(chosen['reports']) if chosen['reports'] else {}
        members,lineage,requested,_=self.lab.validation.members(reports,progress) if reports else ([],[],[],{})
        sessions,securities,issues,reviews={},{},[],defaultdict(dict)
        manifest=[]
        proposed=set(requested)
        def add(s):
            k=mb.sleeve(s.instrument)
            securities[k]=s.instrument if s.instrument['instrument']=='EQUITY' else mb.descriptor(s.instrument)
            if (s.day,k) in sessions and sessions[s.day,k]!=s:
                raise ValueError('More than one contract or price series occupies '+k+' on '+s.day+'. Supply one dated mapping per slot.')
            sessions[s.day,k]=s
        gold={}
        for record in lineage:
            view=self.lab.validation.reports.view(record['report_id'])
            securities[record['isin']]=dict(view['instrument'],isin=record['isin'],ticker=record['ticker'])
        for m in members:
            s=m.stress
            view=self.lab.validation.reports.view(s['report_id'])
            gold[s['report_id']]=view['reviews']
            k=s['isin']
            for when,values in human_labels(view).items():
                reviews[k].setdefault(when,set()).update(values)
            item=dict(view['instrument'],isin=k,ticker=s['ticker'])
            for period in m.periods:
                d=date.fromisoformat(period.day)
                add(mb.Session(period.day,item,period.rules,period.bars,dated(d),datetime.combine(d,EXIT_BY,IST)))
        if chosen['plan']:
            plan_id=chosen['plan']
            spec=self.corpus.manifest(plan_id)['plan']
            specs=[i for i in spec['instruments'] if i['segment']=='NSE_FNO' and not i.get('rolling')]
            if not specs or 5 not in spec['intervals']:
                raise ValueError('Choose a plan with five-minute candles for fixed NSE contracts.')
            for item in specs:
                securities[mb.sleeve(item)]=mb.descriptor(item)
            start,end=(date.fromisoformat(spec[k]) for k in ('from','through'))
            proposed.update(str(start+timedelta(days=i)) for i in range((end-start).days+1))
        else:
            spec=None
        daily=EvidenceStore(Path(self.root)/'research'/'portfolio_sessions.sqlite')
        study=digest([mb.VERSION,chosen])
        additions=sorted((r for r in daily.current_index() if r['report_id']==study and
                          (through is None or r['session_date']<=through)),key=lambda r:r['session_date'])
        proposed.update(r['session_date'] for r in additions)
        if not proposed:
            raise ValueError('Choose an earlier verified development period.')
        cal=self.lab.registry.calendars(datetime.now(IST).year)
        first,last=map(date.fromisoformat,(min(proposed),max(proposed)))
        dates=list(mb.weekdays(first,last,cal))
        proposed.update(str(d) for d in dates)
        protected=reserved_dates(proposed,self.lab.validation.reports,self.lab.validation.datasets,registry=self.lab.registry)
        dates=[d for d in dates if str(d) not in protected]
        additions=[r for r in additions if r['session_date'] not in protected]
        for r in additions:
            archived=daily.read_receipt(study,r['receipt_id'])
            for entry in archived['sessions']:
                item,rules,day=entry['instrument'],entry['rules'],r['session_date']
                fee=(dated(date.fromisoformat(day)) if item['instrument']=='EQUITY' else
                     reviewed(rules,date.fromisoformat(day),item)[3])
                add(mb.Session(day,item,rules,tuple(mb.unpack(b) for b in entry['bars']),fee,
                               timestamp(entry['cutoff']),tuple(entry['oi'])))
        if spec:
            ledger=contract_store(self.root,plan_id)
            manifest=sorted((r for r in ledger.current_index() if r['session_date'] not in protected),
                            key=lambda r:(r['session_date'],r['report_id']))
            for r in manifest:
                day=r['session_date']
                row=ledger.read_receipt(r['report_id'],r['receipt_id'])
                item=row['contract']
                key=mb.sleeve(item)
                if item not in specs or not (item['listed_from']<=day<=item['listed_until']):
                    raise ValueError('The archived contract does not agree with the dated portfolio mapping.')
                if row['status']!='REPLAY_SAVED' or row['rules']['capital']!=CAPITAL:
                    issues.append(key+' on '+day+' needs a complete replay using the shared ₹10 lakh paper balance.')
                    continue
                chunk=self.corpus.read(plan_id,row['source_chunk'])
                if mb.identity(chunk['instrument'])!=mb.identity(item) or chunk['minutes']!=5:
                    raise ValueError('The saved candle receipt identifies a different contract or interval.')
                add(mb.contract_bars(chunk['rows'],item,row['rules'],day,complete=True))
        years=range(first.year,last.year+1)
        for y in years:
            if y not in cal:
                issues.append('Supply the dated regular-session holiday calendar for '+str(y)+'.')
        missing=[(str(d),k) for d in dates for k in sorted(securities) if (str(d),k) not in sessions]
        if missing:
            day,k=missing[0]
            issues.append(f'{len(missing)} uncovered instrument-sessions. First missing session: {k} on {day}.')
        if not sessions:
            issues.append('No verified development sessions are available in the selected interval.')
        ids={v.get('isin') or v['ticker'] for v in securities.values()}
        end=datetime.combine(last,time.max,IST)
        tape=self.lab.context.load(ids,end)
        inputs=dict(selection=chosen,lineage=lineage,contract_receipts=manifest,after_close=additions,reviews=digest(gold),
                    protected=protected,context=tape.receipt,calendars={str(y):sorted(cal[y]) for y in years if y in cal})
        book=Book(sessions,securities,chosen['frames'],cal,tape,progress,issues,reviews)
        return chosen,inputs,book,last

    def run(self,request,progress):
        chosen,inputs,book,last=self.inputs(request,progress)
        result=research([],{},progress,book=book)
        before=digest(inputs)
        _,after,_,_=self.inputs(request,lambda _:None)
        if before!=digest(after):
            raise ValueError('Portfolio inputs changed during the experiment. Run again to use the refreshed receipts.')
        seeds={}
        tenors=defaultdict(list)
        if result['model']:
            for k,rows in book.summaries.items():
                seeds[k]=[dict(r,intraday=r['intraday'] if i>=len(rows)-55 else {'15m':[],'1h':[]}) for i,r in enumerate(rows)]
            for (day,k),session in book.sessions.items():
                if session.instrument.get('expiry'):
                    tenors[k].append((date.fromisoformat(session.instrument['expiry'])-date.fromisoformat(day)).days)
        return self.lab.store.save(dict(result,report_id=digest([mb.VERSION,chosen]),session_date=str(last),data_hash=before,
            book_version=mb.VERSION,selection_request=chosen,frames=chosen['frames'],lineage=inputs['lineage'],
            input_evidence=inputs,history_seed=seeds,tenor_days={k:[min(v),max(v)] for k,v in tenors.items()},
            execution='One decision per instrument per slot. Entry at the subsequent five-minute open, with exits within the dated session.'))

    def current(self,r):
        if r['code_hash']!=code_hash() or r['book_version']!=mb.VERSION:
            raise ValueError('Run the shared portfolio on the current software version.')
        _,inputs,_,_=self.inputs(r['selection_request'],lambda _:None,r['session_date'])
        if r['data_hash']!=digest(inputs):
            raise ValueError('Portfolio data, calendar or protected dates changed. Re-run the experiment.')
        return r


def register_mapping(registry,model,data,now,*,clock=None):
    if not isinstance(data,dict) or set(data)!={'date','instrument','rules'} or not isinstance(data['instrument'],dict):
        raise ValueError('Provide a dated fixed contract with its reviewed rules.')
    frozen=registry.records(('FROZEN',),model=model,limit=1)
    enrolled=registry.records(('ENROLLED','PAUSED'),limit=1)
    f=frozen[0]['body'] if frozen else (enrolled[0]['body'] if enrolled and enrolled[0]['model']==model and enrolled[0]['kind']=='ENROLLED' else {})
    if f.get('book_version')!=mb.VERSION:
        raise ValueError('Choose the frozen or enrolled shared portfolio.')
    d=date.fromisoformat(data['date'])
    if d.isoformat()<f.get('holdout_start',str(now.date())) or d<now.date() or d.weekday()>=5:
        raise ValueError('Select an upcoming regular session in the frozen portfolio.')
    # Reuse the history plan instrument validator for the proposed session bounds.
    validated=history_plan(dict(instruments=[data['instrument']],intervals=[5],**{'from':str(d),'through':str(d)}),
                           datetime.combine(d+timedelta(days=1),time(),IST))
    item=validated['instruments'][0]
    if item['segment']!='NSE_FNO' or item.get('rolling') or not item.get('ticker'):
        raise ValueError('A dated, fixed NSE contract with its underlying ticker is required.')
    slot=mb.sleeve(item)
    if slot not in f['securities'] or mb.descriptor(item)!=f['securities'][slot]:
        raise ValueError('This product, underlying or option side is outside the frozen portfolio.')
    tenor=(date.fromisoformat(item['expiry'])-d).days
    bounds=f.get('tenor_days',{}).get(slot)
    if bounds and not bounds[0]<=tenor<=bounds[1]:
        raise ValueError('Contract days to expiry fall outside the frozen development range.')
    rules=data['rules']
    opening,close,_,_=reviewed(rules,d,item)
    if (now>=opening or timestamp(rules['published_at'])>now or timestamp(item['known_at'])>now or str(d)>=item['expiry']
            or opening.time()!=time(9,15) or close.time()>time(16) or rules['capital']!=CAPITAL):
        raise ValueError('File published evidence before 09:15 IST, for a non-expiry session and the frozen paper balance.')
    payload=dict(instrument=item,rules=rules,slot=slot)
    event='mapping/'+model+'/'+str(d)+'/'+slot
    with registry.transaction() as db:
        received=clock() if clock else now
        if received>=opening:
            raise ValueError('The pre-open mapping deadline passed before it could be recorded.')
        old=db.execute('SELECT body FROM ledger WHERE id=?',(event,)).fetchone()
        payload['recorded_at']=json.loads(old[0])['recorded_at'] if old else received.isoformat()
        registry.append(db,event,'CONTRACT_MAPPING',model,str(d),payload)
    return dict(date=str(d),sleeve=slot,security_id=item['id'],expiry=item['expiry'],recorded_at=payload['recorded_at'],status='MAPPING_RECORDED')


def register_calendar(registry,data,now):
    if not isinstance(data,dict) or set(data)!={'year','holidays','source','source_hash','published_at'}:
        raise ValueError('Supply a reviewed regular-session calendar with the exchange source and publication date.')
    y=data['year']
    if type(y) is not int or not 2000<=y<=now.year+2 or not isinstance(data['holidays'],list) or not data['holidays'] or len(data['holidays'])>100:
        raise ValueError('Check the calendar year and list of exchange closures.')
    dates=sorted({str(date.fromisoformat(d)) for d in data['holidays']})
    if (any(not d.startswith(str(y)+'-') for d in dates) or not is_id(data['source_hash'])
            or timestamp(data['published_at'])>now or urlsplit(data['source']).scheme!='https' or not urlsplit(data['source']).hostname):
        raise ValueError('Use the published calendar with a dated HTTPS source and SHA-256.')
    existing=registry.calendars(y)
    from insights.alpha.calendar import HOLIDAYS
    if y==2026 and not set(HOLIDAYS)<=set(dates):
        raise ValueError('The dated calendar omits published 2026 cash closures.')
    for row in registry.records(('FROZEN',)):
        f=row['body']
        if any(f['holdout_start']<=d<f['paper_end'] for d in (set(dates)^existing.get(y,set())) if d<=str(now.date())):
            raise ValueError('A calendar edit cannot reclassify elapsed protected evaluation dates.')
    with registry.transaction() as db:
        registry.append(db,digest(['dated-calendar',data]),'CALENDAR','exchange',str(y),dict(data,holidays=dates))
    return dict(status='CALENDAR_RECORDED',year=y,closures=len(dates))


def mapping_status(registry,program,frozen,now):
    calendars=registry.calendars(now.year)
    result={}
    for body in (program,frozen):
        if not body or not body.get('book_version'):
            continue
        keys={k for k,v in body['securities'].items() if v['segment']=='NSE_FNO'}
        if not keys:
            continue
        day=max(now.date(),date.fromisoformat(body.get('holdout_start',str(now.date()))))
        if day==now.date() and now.time()>=time(16):
            day+=timedelta(days=1)
        day=next(mb.weekdays(day,day+timedelta(days=31),calendars),None)
        if day is None:
            continue
        actual={e['body']['slot'] for e in registry.records(('CONTRACT_MAPPING',),model=body['receipt'],day=str(day))}
        result[body['receipt']]=dict(day=str(day),missing=sorted(keys-actual),recorded=sorted(keys&actual),
                                    deadline_passed=now>=datetime.combine(day,time(9,15),IST))
    return result
