"""Dated external observations and immutable, versioned tab research issues and paper results."""
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import fields
from datetime import date, timedelta
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from insights.alpha.research import Fees
from insights.alpha.workbench import digest
from insights.tab_evidence import number, ts
from insights.config import IST

MARKET = ('india_vix','gift_nifty','fii_net_cr','dii_net_cr','global_cue','news')
NUMERIC = ('india_vix','gift_nifty','fii_net_cr','dii_net_cr','iv_percentile','lot_size','margin_per_lot',
           'front_oi','next_oi','tick_size')
FLAGS = ('asm','gsm','circuit_locked','fo_ban','result_in_window','corporate_action_in_window','cas_eligible')
TEXT = ('global_cue','news','sector','coverage_through','fees')
SCHEMA = """
CREATE TABLE IF NOT EXISTS inputs(subject TEXT,field TEXT,published TEXT,asof TEXT,expires TEXT,source TEXT,value TEXT,
  PRIMARY KEY(subject,field,published));
CREATE TABLE IF NOT EXISTS issues(id TEXT PRIMARY KEY, tab TEXT, symbol TEXT, known TEXT, issued TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS tab_issue_time ON issues(issued);
CREATE TABLE IF NOT EXISTS checks(id TEXT PRIMARY KEY, checked TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS settlements(id TEXT PRIMARY KEY REFERENCES issues(id), settled TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS option_iv(subject TEXT, day TEXT, observed TEXT, iv REAL,
  PRIMARY KEY(subject,day));
CREATE TABLE IF NOT EXISTS daily_patterns(symbol TEXT,session TEXT,body TEXT, PRIMARY KEY(symbol,session));
"""


def validated(k,v):
    if k in FLAGS and type(v) is bool:
        return v
    if k in NUMERIC:
        n=number(v)
        if n is None or isinstance(v,(str,bool)):
            raise ValueError('Expected a finite number for '+k)
        if k=='iv_percentile' and not 0<=n<=100: raise ValueError('IV percentile must be between 0 and 100')
        if k in ('india_vix','gift_nifty','margin_per_lot','tick_size') and n<=0: raise ValueError(k+' must be positive')
        if k=='lot_size' and (type(v) is not int or v<1):raise ValueError('Invalid board lot')
        if k in ('front_oi','next_oi') and n<0:raise ValueError('Negative open interest')
        return v
    if k=='coverage_through':
        return date.fromisoformat(v).isoformat()
    if k=='fees' and isinstance(v,dict) and set(v)=={f.name for f in fields(Fees)}:
        fees_record(v)
        return v
    if k in ('global_cue','news','sector') and isinstance(v,str) and 0<len(v.strip())<=240:
        return v.strip()
    raise ValueError('Invalid field or value for '+str(k))


def fees_record(obj):
    return Fees(**dict(obj,valid_from=date.fromisoformat(obj['valid_from']),valid_until=date.fromisoformat(obj['valid_until'])))


class TabStore:
    def __init__(self,root):
        self.path=Path(root)/'tab_evidence.sqlite'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)
            for table in ('issues','settlements','inputs'):
                for change in ('UPDATE','DELETE'):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{change} BEFORE {change} ON {table} BEGIN SELECT RAISE(ABORT,'Append-only evidence'); END")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path,timeout=10)) as db,db:
            yield db

    def import_records(self,records):
        if not isinstance(records,list) or not 1<=len(records)<=5000:
            raise ValueError('Provide 1–5,000 dated observations.')
        count=0
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for r in records:
                if not isinstance(r,dict) or set(r)!={'subject','asof','published_at','expires_at','source','fields'}:
                    raise ValueError('Each observation needs subject, asof, published_at, expires_at, source and fields.')
                a,p,e=(ts(r[k]) for k in ('asof','published_at','expires_at'))
                site=urlsplit(r['source'])
                subject=r['subject']
                if not isinstance(subject,str) or not 0<len(subject)<=64 or site.scheme!='https' or not site.hostname or not a or not p or not e or not a<=p<e:
                    raise ValueError('Supply an exact instrument or MARKET, an HTTPS source and ordered timezone-aware times.')
                if not isinstance(r['fields'],dict) or not r['fields'] or len(r['fields'])>32:
                    raise ValueError('Invalid observation fields.')
                for k,v in r['fields'].items():
                    if subject=='MARKET' and k not in MARKET:
                        raise ValueError('Security-specific evidence requires its segment and security ID.')
                    value=json.dumps(validated(k,v),allow_nan=False,sort_keys=True)
                    row=(subject,k,p.isoformat(),a.isoformat(),e.isoformat(),r['source'],value)
                    prev=db.execute('SELECT * FROM inputs WHERE subject=? AND field=? AND published=?',row[:3]).fetchone()
                    if prev and prev!=row:raise ValueError('Conflicting observation at the same publication time.')
                    count+=db.execute('INSERT OR IGNORE INTO inputs VALUES(?,?,?,?,?,?,?)',row).rowcount
        return count

    def observations(self,subject,now):
        clock=now.astimezone(IST).isoformat()
        with self.db() as db:
            values=db.execute('SELECT field,asof,published,expires,source,value FROM inputs WHERE subject=? AND published<=? ORDER BY published',(subject,clock)).fetchall()
        return {k:{'value':json.loads(v),'asof':a,'published_at':p,'expires_at':e,'source':s}
                for k,(a,p,e,s,v) in {x[0]:x[1:] for x in values}.items() if e>clock}

    def observed_iv(self,subject,stamp,iv):
        """Use one final observed sample from each prior day for this exact option contract."""
        with self.db() as db:
            prior=[r[0] for r in db.execute('SELECT iv FROM option_iv WHERE subject=? AND day<? ORDER BY day DESC LIMIT 252',
                                            (subject,stamp.date().isoformat()))]
            db.execute('INSERT INTO option_iv VALUES(?,?,?,?) ON CONFLICT(subject,day) DO UPDATE SET observed=excluded.observed,iv=excluded.iv WHERE excluded.observed>option_iv.observed',
                       (subject,stamp.date().isoformat(),stamp.isoformat(),iv))
        if len(prior)<20:return None,len(prior)
        rank=sum(1 if v<iv else .5 if v==iv else 0 for v in prior)
        return round(100*rank/len(prior),2),len(prior)

    def save_day(self,ticker,session,charts):
        if ticker and session and charts:
            with self.db() as db:
                db.execute('INSERT OR IGNORE INTO daily_patterns VALUES(?,?,?)',(ticker.upper(),session,json.dumps(charts,allow_nan=False)))

    def day(self,ticker,session):
        with self.db() as db:
            r=db.execute('SELECT body FROM daily_patterns WHERE symbol=? AND session=?',(ticker.upper(),session)).fetchone()
        return json.loads(r[0]) if r else None

    def issue(self,row,issued):
        if not row.get('levels') or not row.get('known_at'):
            return
        known=ts(row['known_at'])
        if not known or known > issued:
            return
        ident=row.get('execution_instrument') or row.get('instrument') or {}
        key=digest([row['source_tab'],ident.get('segment'),ident.get('id'),row['symbol'],row['direction'],
                    row['strategy'],row.get('strategy_version'),row['known_at'],row['timeframe'],row['ai'].get('model')])
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO issues VALUES(?,?,?,?,?,?)',
                       (key,row['source_tab'],row['symbol'],known.isoformat(),issued.isoformat(),json.dumps(row,allow_nan=False)))

    def checked(self,key,now,status):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO checks VALUES(?,?,?)',(key,now.isoformat(),status))

    def pending(self,limit=40):
        with self.db() as db:
            return [(k,t,json.loads(b)) for k,t,b in db.execute('SELECT i.id,i.issued,i.body FROM issues i LEFT JOIN settlements s ON i.id=s.id LEFT JOIN checks c ON i.id=c.id WHERE s.id IS NULL ORDER BY c.checked,i.issued,i.id LIMIT ?', (limit,))]

    def settle(self,key,when,result):
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO settlements SELECT id,?,? FROM issues WHERE id=?',
                       (when.isoformat(),json.dumps(result,allow_nan=False),key))

    def track(self):
        with self.db() as db:
            records=db.execute('SELECT i.issued,i.body,s.body,c.status FROM issues i LEFT JOIN settlements s ON s.id=i.id LEFT JOIN checks c ON i.id=c.id ORDER BY i.issued DESC,i.id').fetchall()
        groups=defaultdict(list);latest=[]
        for when,data,res,review in records:
            row=json.loads(data);out=json.loads(res) if res else {}
            if len(latest)<100:
                latest.append(dict(row,issued_at=when,outcome=out,review=review))
            names=set(row.get('patterns') or [row.get('pattern') or 'Strategy only'])
            groups['tab',row['source_tab']].append(out)
            groups['model',row['ai']['model'] or 'Deterministic'].append(out)
            for name in names:groups['pattern',name].append(out)
        return dict(rows=latest,total=len(records),groups=[dict(category=c,name=n,**performance(g)) for (c,n),g in sorted(groups.items())])


def performance(rows):
    resolved=sorted((r for r in rows if number(r.get('net_r')) is not None),key=lambda r:r['exit_at'])
    returns=[r['net_r'] for r in resolved]
    wealth=peak=dd=0.
    for r in returns:
        wealth+=r;peak=max(peak,wealth);dd=max(dd,peak-wealth)
    carried=sum(1 for r in resolved if any(str(v).endswith('+carried-forward') for v in r.get('fee_versions') or []))
    return dict(issued=len(rows),net_resolved=len(returns),pending_or_unpriced=len(rows)-len(returns),fees_carried_forward=carried,
                win_rate_pct=round(100*sum(r>0 for r in returns)/len(returns),2) if returns else None,
                expectancy_r=round(sum(returns)/len(returns),4) if returns else None,
                avg_r=round(sum(returns)/len(returns),4) if returns else None,
                max_drawdown_r=round(dd,4) if returns else None)


def guard_risk(values,day,horizon,flags):
    blockers=[]
    for k in flags:
        fact=values.get(k,{})
        if fact.get('value') is not False or (ts(fact.get('asof')) is None or ts(fact['asof']).date()!=day):
            blockers.append(k.replace('_',' ') + (' reported' if fact.get('value') is True else ' needs dated clearance'))
    if 'result_in_window' in flags:
        through=values.get('coverage_through',{}).get('value')
        if not through or date.fromisoformat(through)<horizon:
            blockers.append('Event coverage must extend through '+str(horizon))
    return blockers
