"""Opt-in after-close collection and weekly challenger proposals for a chosen local cohort."""
from datetime import datetime, time, timedelta
import json
from pathlib import Path
import zlib

from insights.alpha.corpus import Corpus
from insights.alpha.lab_registry import Registry
from insights.alpha.readiness import timestamp
from insights.alpha.workbench import digest
from insights.config import IST, is_market_session


class Program:
    def __init__(self,service,root):
        self.root=Path(root)
        self.registry=Registry(root)
        self.corpus=Corpus(service,root)
        self.next_attempt=None
        self.retries={}

    def enabled(self):
        row=self.registry.records(('ENROLLED','PAUSED'),limit=1)
        return row[0]['body'] if row and row[0]['kind']=='ENROLLED' else None

    def note_delay(self,name,now,exc):
        import sqlite3
        if not self.registry.path.is_file():
            return
        why=str(exc)[:250] if type(exc) is ValueError else type(exc).__name__
        day=now.date().isoformat()
        try:
            with self.registry.transaction() as db:
                self.registry.append(db,digest([name,day,why]),'DELAYED','scheduler',day,dict(stage=name,reason=why))
        except (OSError,ValueError,sqlite3.Error):
            pass  # The scheduler has already logged the failure, even if its store is unavailable.

    def switch(self,report,now,enable):
        key=report['receipt_id']
        current=self.enabled()
        if enable and current and current['receipt']==key:
            return current
        if not enable and (not current or current['receipt']!=key):
            raise ValueError('Choose the currently enrolled study.')
        body=dict(study=report['report_id'],receipt=key,at=now.isoformat(),securities=report['securities'],
                  reports=[dict(report_id=m['report_id'],stress_id=m['stress_id']) for m in report['lineage']])
        if report.get('book_version'):
            body.update(book_version=report['book_version'],selection_request=report['selection_request'])
        kind='ENROLLED' if enable else 'PAUSED'
        with self.registry.transaction() as db:
            self.registry.append(db,digest([kind,key,body['at']]),kind,key,now.date().isoformat(),body)
        return body

    def archive(self,item,a,b,minutes,prepare_cash):
        from contextlib import closing
        data=self.corpus.collect(item,a,b,minutes,prepare_cash=prepare_cash)
        receipt=digest(data)
        with closing(self.corpus.connect()) as db,db:
            db.execute('INSERT OR IGNORE INTO chunks VALUES(?,?)',(receipt,zlib.compress(json.dumps(data).encode())))
        return receipt,data['report_id']

    def tick(self,now,holidays):
        if not self.registry.path.exists() or self.next_attempt and now<self.next_attempt:
            return
        self.next_attempt=now+timedelta(minutes=5)
        program=self.enabled()
        if not program:
            return
        calendars=self.registry.calendars(now.year,holidays,remember=True)
        close=time(16) if program.get('book_version') else time(15,45)
        last=now.date()-timedelta(days=int(now.time()<close))
        key=program['receipt']
        start=timestamp(program['at']).date()
        done={r['day'] for r in self.registry.records(('INGEST',),model=key)}
        complete_weeks={r['day'] for r in self.registry.records(('RETRAIN',),model=key)}
        for i in reversed(range((last-start).days+1)):
            d=start+timedelta(days=i)
            if not is_market_session(datetime.combine(d,time(10),IST),calendars.get(d.year)):
                continue
            if d.isoformat() not in done:
                attempt=(key,d)
                if attempt in self.retries and now<self.retries[attempt]:
                    continue
                try:
                    if program.get('book_version'):
                        evidence=self.archive_book(program,d)
                    else:
                        evidence={}
                        for isin,item in program['securities'].items():
                            evidence[isin]={str(m):self.archive(item,d,d,m,False)[0] for m in (5,1440)}
                except (ValueError,RuntimeError,OSError) as exc:
                    self.retries[attempt]=now+timedelta(minutes=30)
                    self.note_delay('Dhan archive '+str(d),now,exc)
                    return
                self.retries.pop(attempt,None)
                with self.registry.transaction() as db:
                    self.registry.append(db,'ingest/'+key+'/'+str(d),'INGEST',key,str(d),dict(chunks=evidence))
                return
        # Only completed weeks after enrollment. Weekend/restart can catch up a missed Friday.
        friday=start+timedelta(days=(4-start.weekday())%7)
        while friday<=last:
            if str(friday) not in complete_weeks:
                self.retrain(program,friday)
                return
            friday+=timedelta(days=7)

    def archive_book(self,program,day):
        from insights.alpha import book_forward, market_book as mb
        from insights.alpha.forward_lab import Forward
        from insights.alpha.lab_api import Lab
        from insights.alpha.session_evidence import EvidenceStore
        from insights.alpha.validation_reports import reserved_dates
        lab=Lab(self.root)
        protected=lambda: reserved_dates([str(day)],lab.validation.reports,lab.validation.datasets,registry=self.registry)
        if protected():
            return dict(status='PROTECTED_FORWARD_PERIOD')
        worker=Forward(self.corpus.service,self.root)
        mapping=book_forward.assignment(worker,program,str(day))
        if set(mapping)!=set(program['securities']):
            return dict(status='MISSING_PREOPEN_MAPPING',missing=sorted(set(program['securities'])-set(mapping)))
        sessions=[]
        for key,record in mapping.items():
            session,evidence=book_forward.observe_session(worker,record,datetime.combine(day,time(16),IST),True)
            sessions.append(dict(instrument=session.instrument,rules=session.rules,source=evidence,mapping=record,
                                 bars=[mb.packed(b) for b in session.bars],oi=list(session.oi),cutoff=session.cutoff.isoformat()))
        if protected():
            return dict(status='PROTECTED_FORWARD_PERIOD')
        store=EvidenceStore(self.root/'research'/'portfolio_sessions.sqlite')
        r=store.save(dict(report_id=program['study'],session_date=str(day),sessions=sessions))
        return dict(status='VERIFIED_PORTFOLIO_SESSION',receipt=r['receipt_id'])

    def retrain(self,program,friday):
        from insights.alpha import report_benchmarks, report_stress, session_replay
        from insights.alpha.lab_api import Lab
        from insights.alpha.validation_reports import reserved_dates
        lab=Lab(self.root)
        if program.get('book_version'):
            from insights.alpha.book_sources import PortfolioLab
            key=program['receipt']
            fresh=[e for e in self.registry.records(('INGEST',),model=key)
                   if str(friday-timedelta(days=4))<=e['day']<=str(friday) and
                   e['body']['chunks'].get('status')=='VERIFIED_PORTFOLIO_SESSION']
            body=dict(status='NO_NEW_VERIFIED_HISTORY')
            if fresh:
                result=PortfolioLab(lab,self.corpus,self.root).run(program['selection_request'],lambda _:None)
                body.update(status=result['status'],study=result['report_id'],receipt=result['receipt_id'],failed_gates=result['blockers'])
            with self.registry.transaction() as db:
                self.registry.append(db,'weekly-fit/'+key+'/'+str(friday),'RETRAIN',key,str(friday),body)
            return
        selection={r['report_id']:r['stress_id'] for r in program['reports']}
        key=program['receipt']
        for old in self.registry.records(('RETRAIN',),model=key):
            selection.update(old['body'].get('added',{}))
        monday=friday-timedelta(days=4)
        dates=[str(monday+timedelta(days=i)) for i in range(5)]
        # Entire prospective holdout and paper windows are excluded across instruments.
        frozen=self.registry.records(('FROZEN',))
        reserved=any(f['body']['holdout_start']<=d<f['body']['paper_end'] for f in frozen for d in dates)
        added={}
        if not reserved:
            for item in program['securities'].values():
                _,rid=self.archive(item,monday,friday,5,True)
                if not rid:
                    continue
                window=report_benchmarks.load_window(rid,lab.validation.reports,lab.validation.datasets)
                if reserved_dates(window.days,lab.validation.reports,lab.validation.datasets):
                    continue
                for day in window.days:
                    replay=session_replay.run_day(rid,day)
                    if replay['status']!='REPLAY_COMPLETE':
                        raise ValueError('Weekly replay needs source review for '+str(day))
                benchmark=report_benchmarks.run(rid)
                if benchmark['status']!='COMPARISON_SAVED':
                    raise ValueError('Weekly benchmark data is incomplete.')
                stress=report_stress.run(rid,benchmark['receipt_id'])
                added[rid]=stress['receipt_id']
        selection.update(added)
        body=dict(added=added,status='PROTECTED_FORWARD_PERIOD' if reserved else 'NO_NEW_VERIFIED_HISTORY')
        if added:
            result=lab.run([dict(report_id=r,stress_id=s) for r,s in sorted(selection.items())],lambda _:None)
            body.update(status=result['status'],study=result['report_id'],receipt=result['receipt_id'],
                        failed_gates=result['blockers'])
        with self.registry.transaction() as db:
            self.registry.append(db,'weekly-fit/'+key+'/'+str(friday),'RETRAIN',key,str(friday),body)
