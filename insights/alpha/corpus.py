"""Resumable Dhan history for point-in-time instrument lists, including inactive names supplied by date."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
from math import isfinite
import re
import json
from pathlib import Path
import sqlite3
from threading import Thread
from urllib.parse import urlsplit
from uuid import uuid4
import zlib

import pandas as pd

from insights.alpha.datasets import DatasetStore, prepare
from insights.alpha.readiness import timestamp
from insights.alpha.workbench import digest, prepare_saved
from insights.config import IST

SEGMENTS={'EQUITY':{'NSE_EQ','BSE_EQ'},'INDEX':{'IDX_I'},'FUTSTK':{'NSE_FNO','BSE_FNO'},
          'FUTIDX':{'NSE_FNO','BSE_FNO'},'OPTSTK':{'NSE_FNO','BSE_FNO'},'OPTIDX':{'NSE_FNO','BSE_FNO'}}
INTERVALS={1,5,15,25,60,1440}


def plan(r,now):
    if not isinstance(r,dict) or set(r)!={'from','through','instruments','intervals'}:
        raise ValueError('A history plan needs from, through, instruments and intervals.')
    first,last=(date.fromisoformat(r[k]) for k in ('from','through'))
    if last<first or last>=now.date() or (last-first).days>5*366:
        raise ValueError('Choose completed dates spanning at most five years.')
    if not isinstance(r['intervals'],list) or not r['intervals'] or any(type(m)!=int or m not in INTERVALS for m in r['intervals']):
        raise ValueError('Select supported native historical intervals.')
    if not isinstance(r['instruments'],list) or not 1<=len(r['instruments'])<=550:
        raise ValueError('Supply a dated list of 1 to 550 instruments.')
    instruments=[]
    seen=set()
    for item in r['instruments']:
        if not isinstance(item,dict):
            raise ValueError('Invalid historical instrument.')
        required={'id','symbol','segment','instrument','listed_from','listed_until','known_at','source','source_hash'}
        optional={'isin','ticker','strike','expiry','side','underlying','rolling'}
        if not required<=set(item)<=required|optional or item['segment'] not in SEGMENTS.get(item['instrument'],set()):
            raise ValueError('Unsupported instrument mapping or dated membership fields.')
        a,b=(date.fromisoformat(item[k]) for k in ('listed_from','listed_until'))
        if a>b or b<first or a>last or timestamp(item['known_at'])>datetime.combine(max(a,first),time(9,15),IST):
            raise ValueError('Instrument membership must be supported at the start of its requested period.')
        if not str(item['id']).isdigit() or not isinstance(item['symbol'],str) or not 0<len(item['symbol'])<=100:
            raise ValueError('Invalid Dhan instrument ID or symbol.')
        ref=urlsplit(item['source'])
        if ref.scheme!='https' or not ref.hostname or len(item['source_hash'])!=64 or any(x not in '0123456789abcdef' for x in item['source_hash']):
            raise ValueError('Each historical mapping needs a dated source and its SHA-256.')
        rolling=item.get('rolling')
        if rolling is not None:
            if (not isinstance(rolling,dict) or set(rolling)!={'expiry_flag','expiry_code','moneyness'}
                    or not item['instrument'].startswith('OPT') or item.get('side') not in ('CE','PE')
                    or not item.get('underlying') or 'expiry' in item or 'strike' in item or 1440 in r['intervals']
                    or rolling['expiry_flag'] not in ('WEEK','MONTH') or type(rolling['expiry_code']) is not int
                    or rolling['expiry_code'] not in (0,1,2,3) or not re.fullmatch(r'ATM(?:[+-](?:[1-9]|10))?',str(rolling['moneyness']))):
                raise ValueError('A rolling series needs an underlying ID, option side, native intraday interval and expiry selector.')
        if rolling is None and item['instrument'].startswith(('FUT','OPT')) and (not item.get('underlying') or not item.get('expiry') or date.fromisoformat(item['expiry'])<a):
            raise ValueError('Provide the fixed contract expiry and underlying.')
        if rolling is None and item['instrument'].startswith('OPT') and (item.get('side') not in ('CE','PE') or not 0<float(item.get('strike',0))<1e10):
            raise ValueError('Provide the fixed option side and strike.')
        key=(item['segment'],str(item['id']),item.get('expiry',''),item.get('side',''),digest(rolling),a,b)
        if key in seen:
            raise ValueError('Duplicate historical instrument interval.')
        seen.add(key)
        instruments.append(dict(item,id=str(item['id'])))
    return dict(r,instruments=sorted(instruments,key=lambda i:(i['segment'],i['id'],i['listed_from'])),intervals=sorted(set(r['intervals'])))


def chunks(request):
    for item in request['instruments']:
        first=max(date.fromisoformat(request['from']),date.fromisoformat(item['listed_from']))
        last=min(date.fromisoformat(request['through']),date.fromisoformat(item.get('expiry',item['listed_until'])),date.fromisoformat(item['listed_until']))
        cursor=first
        while cursor<=last:
            end=min(cursor+timedelta(days=11),last)
            for minutes in request['intervals']:
                yield item,cursor,end,minutes
            cursor=end+timedelta(days=1)


def closed_periods(daily,first,last,kind,now,segment='NSE_EQ'):
    """Aggregate only periods wholly inside the captured date span and already elapsed."""
    import calendar
    blocks={}
    for row in daily:
        d=date.fromisoformat(row['time'][:10])
        if kind=='weekly':
            a=d-timedelta(days=d.weekday())
            b=a+timedelta(days=6)
        elif kind=='monthly':
            a=d.replace(day=1)
            b=d.replace(day=calendar.monthrange(d.year,d.month)[1])
        else:
            raise ValueError('Unknown aggregation period.')
        if first<=a and b<=last and b<now.date():
            blocks.setdefault((a,b),[]).append(row)
    from insights.alpha.calendar import published_holiday
    output=[]
    for (a,b),rows in sorted(blocks.items()):
        expected={a+timedelta(days=i) for i in range((b-a).days+1) if (a+timedelta(days=i)).weekday()<5
                  and not published_holiday({'segment':segment},a+timedelta(days=i))}
        present={date.fromisoformat(r['time'][:10]) for r in rows}
        if not expected.issubset(present) or len(present)!=len(rows):
            continue
        rows.sort(key=lambda r:r['time'])
        output.append(dict(first=str(a),through=str(b),rows=len(rows),open=rows[0]['open'],close=rows[-1]['close'],
                           high=max(r['high'] for r in rows),low=min(r['low'] for r in rows),volume=sum(r['volume'] for r in rows),
                           coverage='OBSERVED_DAILY_ROWS',open_interest=rows[-1].get('open_interest')))
    return output


class Corpus:
    def __init__(self,service,root):
        self.service=service
        self.path=Path(root)/'research'/'market_history.sqlite'

    def connect(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.path,timeout=15)
        db.executescript('''
        CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, body TEXT, status TEXT, stage TEXT, lease TEXT, heartbeat REAL);
        CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY,body BLOB);
        CREATE TABLE IF NOT EXISTS runs(plan TEXT,chunk TEXT,receipt TEXT,error TEXT,PRIMARY KEY(plan,chunk));
        ''')
        return db

    def status(self,key=None):
        if not self.path.exists():
            return [] if key is None else None
        with closing(self.connect()) as db:
            rows=db.execute('SELECT id,status,stage,body FROM plans '+('WHERE id=?' if key else 'ORDER BY rowid DESC LIMIT 12'),(key,) if key else ()).fetchall()
            out=[]
            for i,state,stage,body in rows:
                ok,failed=db.execute('SELECT count(receipt),count(error) FROM runs WHERE plan=?',(i,)).fetchone()
                errors=db.execute('SELECT error FROM runs WHERE plan=? AND error IS NOT NULL LIMIT 5',(i,)).fetchall()
                plan_body=json.loads(body)
                fixed=5 in plan_body['intervals'] and any(item['segment']=='NSE_FNO' and not item.get('rolling') for item in plan_body['instruments'])
                out.append(dict(id=i,status=state,stage=stage,saved=ok,failed=failed,fixed_contracts=fixed,issues=[v[0] for v in errors]))
        return (out[0] if out else None) if key else out

    def submit(self,r,now):
        body=plan(r,now)
        key=digest(body)
        token=uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            active=db.execute("SELECT id FROM plans WHERE status='RUNNING' AND heartbeat>? LIMIT 1",(now.timestamp()-300,)).fetchone()
            if active:
                if active[0]!=key:
                    raise ValueError('A historical collection is already active.')
                return dict(id=key,status='RUNNING')
            old=db.execute('SELECT status FROM plans WHERE id=?',(key,)).fetchone()
            if old and old[0]=='READY':
                return dict(id=key,status='READY')
            db.execute("INSERT INTO plans VALUES(?,?,'RUNNING','Starting',?,?) ON CONFLICT(id) DO UPDATE SET status='RUNNING',stage='Resuming',lease=excluded.lease,heartbeat=excluded.heartbeat",
                       (key,json.dumps(body),token,now.timestamp()))
        Thread(target=self.work,args=(key,body,token),daemon=True,name='DhanHistoryCollection').start()
        return dict(id=key,status='RUNNING')

    def collect(self,item,a,b,minutes,*,prepare_cash=True):
        end=b+timedelta(days=1)
        rolling=item.get('rolling')
        extras={}
        if rolling:
            fields=['open','high','low','close','volume','oi','iv','strike','spot']
            payload=dict(securityId=str(item.get('underlying') or item['id']),exchangeSegment=item['segment'],instrument=item['instrument'],
                         expiryFlag=rolling['expiry_flag'],expiryCode=rolling['expiry_code'],strike=rolling['moneyness'],
                         drvOptionType='CALL' if item['side']=='CE' else 'PUT',requiredData=fields,fromDate=str(a),toDate=str(end),interval=minutes)
            response=self.service.broker.transport.request('POST','/charts/rollingoption',payload)
            data=response.get('data',response).get(item['side'].lower())
            if not isinstance(data,dict) or not isinstance(data.get('timestamp'),list):
                raise ValueError('No rolling options data for this side.')
            if any(not isinstance(data.get(k),list) or len(data[k])!=len(data['timestamp']) for k in fields):
                raise ValueError('Incomplete rolling option fields.')
            for i,t in enumerate(data['timestamp']):
                details={k:float(data[k][i]) for k in ('iv','strike','spot')}
                if not all(isfinite(v) and v>=0 for v in details.values()) or min(details['strike'],details['spot'])<=0:
                    raise ValueError('Invalid rolling contract metadata.')
                if t in extras and extras[t]!=details:
                    raise ValueError('Conflicting rolling contract identities at one time.')
                extras[t]=details
            data=dict(data,open_interest=data['oi'])
        else:
            sdk=self.service.broker._sdk()
            args=dict(security_id=item['id'],exchange_segment=item['segment'],instrument_type=item['instrument'],
                      from_date=str(a),to_date=str(end),oi=item['instrument'].startswith(('FUT','OPT')) and minutes!=1440)
            res=sdk.historical_daily_data(**args) if minutes==1440 else sdk.intraday_minute_data(**args,interval=minutes)
            data=self.service.broker._check(res)
        from insights.data_layer.history import validate
        data,quality=validate(data,minutes,datetime.now(IST))
        rows=[]
        for i,t in enumerate(data['timestamp']):
            stamp=datetime.fromtimestamp(t,IST)
            if a<=stamp.date()<=b:
                rows.append(dict(time=stamp.isoformat(),**{k:v[i] for k,v in data.items() if k!='timestamp'},**extras.get(t,{})))
        if not rows:
            raise ValueError('No completed instrument candles for the requested interval.')
        research_id=report_id=review_issue=None
        if prepare_cash and minutes==5 and (item['segment'],item['instrument'])==('NSE_EQ','EQUITY') and b>a:
            cutoff=datetime.combine(end,time(0),IST)
            frame=pd.DataFrame(rows).set_index(pd.to_datetime([r['time'] for r in rows]))
            data=prepare(frame,item,cutoff,(end-a).days)
            if data['manifest']['valid_rows']:
                saved=DatasetStore().save(data)
                research_id=saved['dataset_id']
                try:
                    holdout=max(r['time'][:10] for r in data['rows'])+'T00:00:00+05:30'
                    prepared=prepare_saved(self.service,research_id,holdout)
                    report_id=prepared['report_id']
                except ValueError as exc:
                    review_issue=str(exc)

        return dict(source='Dhan historical API',instrument=item,first=str(a),through=str(b),minutes=minutes,rows=rows,
                    quality=quality,dataset_id=research_id,report_id=report_id,review_issue=review_issue,
                    series_type='ROLLING_MONEYNESS' if rolling else 'MAPPED_HISTORY',price_basis='AS_REPORTED',membership='SUPPLIED_DATED_SOURCE',
                    training_approved=False)

    def work(self,key,body,token):
        try:
            for item,a,b,minutes in chunks(body):
                piece=digest([item,str(a),str(b),minutes])
                with closing(self.connect()) as db,db:
                    stage=item['symbol']+' · '+str(a)+' · '+str(minutes)+'m'
                    if not db.execute('UPDATE plans SET stage=?,heartbeat=? WHERE id=? AND lease=?',(stage,datetime.now(IST).timestamp(),key,token)).rowcount:
                        return
                    if db.execute('SELECT receipt FROM runs WHERE plan=? AND chunk=? AND receipt IS NOT NULL',(key,piece)).fetchone():
                        continue
                try:
                    record=self.collect(item,a,b,minutes)
                    receipt=digest(record)
                    payload=zlib.compress(json.dumps(record,separators=(',',':')).encode())
                    error=None
                except Exception as exc:
                    receipt=None
                    error=stage+' · '+(str(exc)[:160] if isinstance(exc,ValueError) else type(exc).__name__)
                with closing(self.connect()) as db,db:
                    db.execute('BEGIN IMMEDIATE')
                    if not db.execute('SELECT 1 FROM plans WHERE id=? AND lease=?',(key,token)).fetchone():
                        return
                    if receipt:
                        db.execute('INSERT OR IGNORE INTO chunks VALUES(?,?)',(receipt,payload))
                    db.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?,?)',(key,piece,receipt,error))
            state='PARTIAL' if self.status(key)['failed'] else 'READY'
        except Exception:
            state='INTERRUPTED'
        with closing(self.connect()) as db,db:
            db.execute('UPDATE plans SET status=?,stage=?,lease=NULL WHERE id=? AND lease=?',(state,'Collection finished',key,token))

    def manifest(self,key):
        if not self.path.is_file():
            raise ValueError('Unknown history plan.')
        with closing(self.connect()) as db:
            r=db.execute('SELECT body FROM plans WHERE id=?',(key,)).fetchone()
            if not r:
                raise ValueError('Unknown history plan.')
            files={k:(receipt,error) for k,receipt,error in db.execute('SELECT chunk,receipt,error FROM runs WHERE plan=?',(key,))}
        body=json.loads(r[0])
        result=[]
        for item,a,b,minutes in chunks(body):
            receipt,error=files.get(digest([item,str(a),str(b),minutes]),(None,None))
            result.append(dict(symbol=item['symbol'],security_id=item['id'],segment=item['segment'],
                               first=str(a),through=str(b),minutes=minutes,receipt=receipt,error=error))
        return dict(id=key,plan=body,chunks=result)

    def read(self,key,chunk):
        with closing(self.connect()) as db:
            row=db.execute('SELECT c.body FROM chunks c JOIN runs r ON c.id=r.receipt WHERE r.plan=? AND c.id=?',(key,chunk)).fetchone()
        if not row:
            raise ValueError('Unknown historical chunk.')
        r=json.loads(zlib.decompress(row[0]))
        if digest(r)!=chunk:
            raise ValueError('Historical receipt failed its integrity check.')
        return r


    def aggregate(self,key,security_id,kind):
        manifest=self.manifest(key)
        items=[i for i in manifest['plan']['instruments'] if i['id']==security_id]
        if len(items)!=1:
            raise ValueError('Choose one distinct historical instrument.')
        daily=[]
        for info in manifest['chunks']:
            if info['receipt']:
                r=self.read(key,info['receipt'])
                if r['instrument']==items[0] and r['minutes']==1440:
                    daily.extend(r['rows'])
        return closed_periods(daily,date.fromisoformat(manifest['plan']['from']),date.fromisoformat(manifest['plan']['through']),
                              kind,datetime.now(IST),items[0]['segment'])
