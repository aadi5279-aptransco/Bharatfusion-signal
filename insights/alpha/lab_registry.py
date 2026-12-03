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

    def freeze(self,report,now):
        from insights.alpha.model_lab import code_hash
        if (report['code_hash']!=code_hash() or report['status']!='READY_FOR_FORWARD' or not report['model']
                or not report['gates'] or not all(report['gates'].values())):
            raise ValueError('Only a current model that passed every historical gate can enter forward observation.')
        key=report['receipt_id']
        start=now.date()+timedelta(days=1)
        record=dict(receipt=key,study=report['report_id'],created=now.isoformat(),
                    holdout_start=start.isoformat(),paper_start=(start+timedelta(days=42)).isoformat(),
                    paper_end=(start+timedelta(days=105)).isoformat(),code_hash=report['code_hash'],
                    data_hash=report['data_hash'],policy=report['policy'],securities=report['securities'])
        with self.transaction() as db:
            existing=db.execute("SELECT body FROM ledger WHERE kind='FROZEN' AND model=?",(key,)).fetchone()
            if existing:
                return json.loads(existing[0])
            previous=db.execute("SELECT body FROM ledger WHERE kind='FROZEN' ORDER BY seq DESC LIMIT 1").fetchone()
            if previous:
                active=json.loads(previous[0])
                if active['paper_end']>now.date().isoformat():
                    raise ValueError('A frozen forward experiment already owns this evaluation period.')
            self.append(db,'freeze/'+key,'FROZEN',key,now.date().isoformat(),record)
        return record

    @staticmethod
    def champion_at(db):
        row=db.execute("SELECT body FROM ledger WHERE kind IN ('PROMOTED','ROLLBACK') ORDER BY seq DESC LIMIT 1").fetchone()
        return json.loads(row[0])['to'] if row else None

    def change(self, key, now, *, rollback=False, reason='Manual rollback'):
        from insights.alpha.forward_lab import decision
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
        return dict(champion=changes[0]['body']['to'] if changes else None, latest_freeze=frozen[0]['body'] if frozen else None,
                    changes=changes,observations=self.records(('CLOSE','WEEKLY','ISSUED'),limit=12))


def experiment_store(root=None):
    from insights.alpha.session_evidence import EvidenceStore
    return EvidenceStore(Path(root or ROOT)/'research'/'alpha_experiments.sqlite')
