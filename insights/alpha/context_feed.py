"""As-of joins of explicitly dated, attributed market context. An absent observation has a separate mask."""
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit
from insights.alpha.readiness import timestamp
from insights.alpha.workbench import digest
from insights.config import ROOT

NUMERIC=('delivery_ratio','sector_relative_strength','nifty_relative_strength','higher_tf_alignment','india_vix',
         'opening_gap_atr','oi_change','pcr','iv_percentile','fii_net','dii_net')
CATEGORIES=('sector','cap_group')


class ContextTape:
    def __init__(self,rows=()):
        self.dates=defaultdict(list)
        self.values=defaultdict(list)
        for r in sorted(rows,key=lambda item:timestamp(item['published_at'])):
            for field,value in r['fields'].items():
                key=r['isin'],field
                self.dates[key].append(timestamp(r['published_at']))
                self.values[key].append((timestamp(r['expires_at']),value))
        self.receipt=digest(sorted(rows,key=lambda r:(r['isin'],r['published_at'],r['source_hash'])))

    def at(self,isin,clock):
        known={}
        for name in NUMERIC+CATEGORIES:
            key=isin,name
            pos=bisect_right(self.dates.get(key,()),clock)-1
            if pos>=0:
                end,value=self.values[key][pos]
                if clock<end:
                    known[name]=value
        return known


class ContextStore:
    def __init__(self,root=None):
        self.path=Path(root or ROOT)/'research'/'market_context.sqlite'

    def save(self,rows):
        if not isinstance(rows,list) or not 1<=len(rows)<=5000:
            raise ValueError('Provide 1 to 5,000 attributed context records in a JSON list.')
        plan=[]
        for r in rows:
            if not isinstance(r,dict) or set(r)!={'isin','as_of','published_at','expires_at','source','source_hash','fields'}:
                raise ValueError('Each context record needs identity, observation, publication, expiry, values and a source receipt.')
            if not isinstance(r['isin'],str) or not 1<=len(r['isin'])<=32 or not isinstance(r['fields'],dict) or not r['fields']:
                raise ValueError('Invalid context identity or feature values.')
            a,p,e=(timestamp(r[k]) for k in ('as_of','published_at','expires_at'))
            source=urlsplit(r['source'])
            if a>p or p>=e or source.scheme!='https' or not source.hostname or len(r['source_hash'])!=64 or any(ch not in '0123456789abcdef' for ch in r['source_hash']):
                raise ValueError('Check context publication time, expiry and source hash.')
            for k,v in r['fields'].items():
                if k in NUMERIC:
                    if isinstance(v,bool) or not isinstance(v,(float,int)) or not isfinite(v):
                        raise ValueError('A numeric context field is invalid.')
                elif k=='cap_group' and v in ('Large','Mid','Small'):
                    pass
                elif k=='sector' and isinstance(v,str) and 0<len(v)<=100:
                    pass
                else:
                    raise ValueError('Unknown context field or classification.')
                # Reject conflicting values for the same published observation, across all batches.
                plan.append((r['isin'],k,p.isoformat(),digest([a.isoformat(),e.isoformat(),v,r['source_hash']])))
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=10)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS packets(id TEXT PRIMARY KEY, body TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS seen(isin TEXT,field TEXT,stamp TEXT,value TEXT,PRIMARY KEY(isin,field,stamp))')
            for isin,k,p,receipt in plan:
                existing=db.execute('SELECT value FROM seen WHERE isin=? AND field=? AND stamp=?',(isin,k,p)).fetchone()
                if existing and existing[0]!=receipt:
                    raise ValueError('Conflicting same-publication context. Use its actual later revision time.')
                db.execute('INSERT OR IGNORE INTO seen VALUES(?,?,?,?)',(isin,k,p,receipt))
            for r in rows:
                db.execute('INSERT OR IGNORE INTO packets VALUES(?,?)',(digest(r),json.dumps(r)))
        return digest(rows)

    def load(self, securities=None, latest=None):
        if not self.path.exists():
            return ContextTape()
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            rows=[]
            for key,body in db.execute('SELECT id,body FROM packets'):
                r=json.loads(body)
                if digest(r)!=key:
                    raise ValueError('Context receipt does not match the stored values.')
                if (securities is None or r['isin'] in securities) and (latest is None or timestamp(r['published_at'])<=latest):
                    rows.append(r)
        return ContextTape(rows)
