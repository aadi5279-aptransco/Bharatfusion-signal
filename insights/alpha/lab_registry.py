"""Transactional local model registry and immutable forward observations."""
from contextlib import closing, contextmanager
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

from insights.alpha.workbench import digest
from insights.config import ROOT


class Registry:
    def __init__(self, root=None):
        self.path=Path(root or ROOT)/'research'/'alpha_registry.sqlite'

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=15)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY, id TEXT UNIQUE, kind TEXT, model TEXT, day TEXT, body TEXT, hash TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS model_day ON ledger(model,day,kind)')
            for action in ('UPDATE','DELETE'):
                db.execute(f"CREATE TRIGGER IF NOT EXISTS deny_{action} BEFORE {action} ON ledger BEGIN SELECT RAISE(ABORT,'append only'); END")
            yield db

    @staticmethod
    def append(db,key,kind,model,day,payload):
        encoded=json.dumps(payload,sort_keys=True,allow_nan=False,separators=(',',':'))
        prior=db.execute('SELECT body FROM ledger WHERE id=?',(key,)).fetchone()
        if prior:
            if prior[0]!=encoded:
                raise ValueError('Conflicting immutable research event.')
            return False
        head=db.execute('SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1').fetchone()
        link=digest([head[0] if head else '',key,kind,model,day,encoded])
        db.execute('INSERT INTO ledger(id,kind,model,day,body,hash) VALUES(?,?,?,?,?,?)',(key,kind,model,day,encoded,link))
        return True

    def records(self, kinds, *, model=None,day=None,limit=None):
        if not self.path.is_file():
            return []
        sql='SELECT id,kind,model,day,body FROM ledger WHERE kind IN ('+','.join('?' for _ in kinds)+')'
        args=list(kinds)
        for column,value in [('model',model),('day',day)]:
            if value is not None:
                sql+=' AND '+column+'=?'
                args.append(value)
        sql+=' ORDER BY seq'+(' DESC LIMIT ?' if limit is not None else '')
        if limit is not None:
            args.append(limit)
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as db:
            return [dict(id=k,kind=t,model=m,day=d,body=json.loads(s)) for k,t,m,d,s in db.execute(sql,args)]

    def audit(self):
        if not self.path.is_file():
            return True
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            prev=''
            for key,kind,model,day,body,link in db.execute('SELECT id,kind,model,day,body,hash FROM ledger ORDER BY seq'):
                if digest([prev,key,kind,model,day,body])!=link:
                    return False
                prev=link
        return True

    def calendars(self,year,current=None,*,remember=False):
        from insights.alpha.calendar import HOLIDAYS
        periods={2026:set(HOLIDAYS)}
        attributed=set()
        for e in self.records(('CALENDAR',)):
            body=e['body']
            if body.get('source_hash'):
                attributed.add(body['year'])
            elif body['year'] in attributed:
                continue
            periods[body['year']]=set(body['holidays'])
        if current is not None and year not in attributed:
            days={str(d) for d in current if str(d).startswith(str(year)+'-')}
            if year==2026:
                days.update(HOLIDAYS)
            if remember and days!=periods.get(year):
                body=dict(year=year,holidays=sorted(days))
                with self.transaction() as db:
                    self.append(db,digest(['calendar',body]),'CALENDAR','exchange',str(year),body)
            periods[year]=days
        return periods

    def freeze(self,report,now):
        from insights.alpha.model_lab import code_hash
        if (report['code_hash']!=code_hash() or report['status']!='READY_FOR_FORWARD' or not report['model']
                or not report['gates'] or not all(report['gates'].values())):
            raise ValueError('Only a current model that passed every historical gate can enter forward observation.')
        if not self.audit():
            raise ValueError('Registry audit failed.')
        key=report['receipt_id']
        start=now.date()+timedelta(days=1)
        record=dict(receipt=key,study=report['report_id'],created=now.isoformat(),
                    holdout_start=start.isoformat(),paper_start=(start+timedelta(days=42)).isoformat(),
                    paper_end=(start+timedelta(days=105)).isoformat(),code_hash=report['code_hash'],
                    data_hash=report['data_hash'],policy=report['policy'],securities=report['securities'])
        if report.get('book_version'):
            record.update(book_version=report['book_version'],frames=report['frames'],tenor_days=report.get('tenor_days',{}))
        with self.transaction() as db:
            existing=db.execute("SELECT body FROM ledger WHERE kind='FROZEN' AND model=?",(key,)).fetchone()
            if existing:
                return json.loads(existing[0])
            previous=db.execute("SELECT body FROM ledger WHERE kind='FROZEN' ORDER BY seq DESC LIMIT 1").fetchone()
            if previous:
                active=json.loads(previous[0])
                if active['paper_end']>now.date().isoformat():
                    if active['code_hash']==report['code_hash']:
                        raise ValueError('A frozen forward experiment already owns this evaluation period.')
                    self.append(db,'superseded/'+active['receipt'],'SUPERSEDED',active['receipt'],now.date().isoformat(),
                                dict(replaced_by=key,reason='Earlier executable model version',at=now.isoformat()))
            record['incumbent']=self.champion_at(db)
            self.append(db,'freeze/'+key,'FROZEN',key,now.date().isoformat(),record)
        return record

    @staticmethod
    def champion_at(db):
        row=db.execute("SELECT body FROM ledger WHERE kind IN ('PROMOTED','ROLLBACK') ORDER BY seq DESC LIMIT 1").fetchone()
        return json.loads(row[0])['to'] if row else None

    def change(self, key, now, *, rollback=False, reason='Manual rollback'):
        from insights.alpha.forward_lab import decision
        if not self.audit():
            raise ValueError('Registry audit failed.')
        with self.transaction() as db:
            previous=self.champion_at(db)
            if rollback:
                if previous!=key:
                    raise ValueError('The selected model is no longer the champion.')
                earlier=db.execute("SELECT body FROM ledger WHERE kind='PROMOTED' AND model=? ORDER BY seq DESC LIMIT 1",(key,)).fetchone()
                target=json.loads(earlier[0])['from'] if earlier else None
                if target and db.execute("SELECT 1 FROM ledger WHERE kind='ROLLBACK' AND model=?",(target,)).fetchone():
                    target=None
                action='ROLLBACK'
            else:
                if previous==key:
                    return previous
                if db.execute("SELECT 1 FROM ledger WHERE kind='ROLLBACK' AND model=?",(key,)).fetchone():
                    raise ValueError('This model was withdrawn. Evaluate a new version.')
                judged=decision(self,key,now)
                if not judged['eligible'] or judged['incumbent']!=previous:
                    raise ValueError('Forward evidence or the incumbent comparison is incomplete.')
                target=key
                action='PROMOTED'
                reason='Historical, frozen holdout and paper gates passed.'
            payload={'from':previous,'to':target,'at':now.isoformat(),'reason':reason}
            self.append(db,digest([action,key,now.isoformat()]),action,key,now.date().isoformat(),payload)
            return target

    def status(self):
        changes=self.records(('PROMOTED','ROLLBACK'),limit=10)
        frozen=self.records(('FROZEN',),limit=1)
        # Keep future holdout outcomes sealed while selecting/developing other models.
        latest=[]
        for r in self.records(('CLOSE','WEEKLY','ISSUED'),limit=12):
            body=r['body']
            if r['kind']=='CLOSE':
                body={k:body[k] for k in ('phase','observed','expected','complete')}
            elif r['kind']=='ISSUED' and body['phase']=='HOLDOUT':
                body={k:body[k] for k in ('phase','slot','observed','isin')}
            latest.append(dict(r,body=body))
        return dict(champion=changes[0]['body']['to'] if changes else None, latest_freeze=frozen[0]['body'] if frozen else None,
                    changes=changes,observations=latest)

    def track_record(self):
        rows=[]
        for event in self.records(('CLOSE',),limit=25):
            if event['body']['phase']=='HOLDOUT':
                continue
            for r in event['body']['outcomes']:
                outcome=r['model']
                if outcome['status']=='RESOLVED':
                    rows.append(dict(day=event['day'],isin=r['isin'],ticker=r.get('ticker',r['isin']),
                                     direction=r.get('direction'),model=event['model'],phase=event['body']['phase'],
                                     instrument=r.get('instrument'),timeframes=r.get('timeframes',['5m']),
                                     slot=r['slot'],entry=outcome['entry'],stop=outcome['stop'],target=outcome['target'],
                                     exit=outcome['exit'],outcome=outcome['outcome'],net_r=outcome['net_r']))
        return sorted(rows,key=lambda r:(r['slot'],r['isin']),reverse=True)[:200]

    def opportunities(self,now):
        """Only display an issued paper decision until its scheduled entry opens."""
        from insights.alpha.model_lab import code_hash
        from insights.alpha.readiness import timestamp
        from insights.alpha.outcome_replay import LABELS
        from patterns.math import rounded
        changes=self.records(('PROMOTED','ROLLBACK'),limit=1)
        key=changes[0]['body']['to'] if changes else None
        result=dict(status='RULES_ONLY',model=key,items=[])
        if not key:
            return result
        freeze=self.records(('FROZEN',),model=key,limit=1)
        if not freeze:
            return dict(result,status='MODEL_EVIDENCE_UNAVAILABLE')
        f=freeze[0]['body']
        if (f['code_hash']!=code_hash() or now.date().isoformat()<f['paper_end']
                or (now-timestamp(f['created'])).days>f['policy']['max_model_age_days']):
            return dict(result,status='MODEL_REVIEW_REQUIRED')
        rows=self.records(('ISSUED',),model=key,day=now.date().isoformat())
        seen=False
        for r in rows:
            b=r['body']
            if b['incumbent']!=key or b['phase']!='MONITOR' or not timestamp(b['observed'])<=now<timestamp(b['fill']):
                continue
            seen=True
            d=b['decision']
            if not d or d['quantity']<=0 or not d['estimate']['take'] or d['estimate']['score_r']<=0:
                continue
            item=b['instrument']
            derivative=item.get('instrument','EQUITY')!='EQUITY'
            levels=None
            rules=b.get('notice',{}).get('rules') or b.get('notice',{}).get('master',{})
            tick=rules.get('tick')
            if tick and d.get('close'):
                sign=1 if d['raw']['direction']=='BUY' else -1
                price=d['close']
                stop=rounded(price-sign*d['atr']*LABELS.stop_atr,tick,sign<0)
                t1=rounded(price+sign*d['atr']*LABELS.target_atr,tick,sign>0)
                t2=rounded(price+sign*2*d['atr'],tick,sign>0)
                if min(stop,t1,t2)>0:
                    levels=dict(reference=price,stop=stop,target1=t1,target2=t2)
            result['items'].append(dict(symbol=item['symbol'] if derivative else item['ticker'],isin=b['isin'],direction=d['raw']['direction'],
                instrument=item,tab=('index-options' if item['instrument'].endswith('IDX') else 'fo-stocks') if derivative else 'intraday',
                known=b['slot'],fill=b['fill'],timeframe=' + '.join(d['raw'].get('timeframes',['5m'])),patterns=d['raw']['patterns'],rule_score=d['raw']['rule_score'],
                quantity=d['quantity'],indicative_levels=levels,size_reason=d.get('size_reason','Risk and liquidity limits'),
                stop_distance=d['atr']*LABELS.stop_atr,target_distance=d['atr']*LABELS.target_atr,estimate=d['estimate']))
        result['items'].sort(key=lambda r:(-r['estimate']['score_r'],r['isin']))
        result['status']='RANKED' if result['items'] else 'NO_QUALIFYING_SETUP' if seen else 'AWAITING_FRESH_OBSERVATION'
        return result



def experiment_store(root=None):
    from insights.alpha.session_evidence import EvidenceStore
    return EvidenceStore(Path(root or ROOT)/'research'/'alpha_experiments.sqlite')
