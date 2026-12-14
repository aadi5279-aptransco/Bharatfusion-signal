"""Read the real Dhan history already stored on this PC. Never contacts a network.

The history cache identifies a partition by a hash of its request. This reader
rebuilds those hashes from the saved official instrument master, so every series
returned here is an exact, previously validated Dhan response. Anything that
cannot be matched to a master row is counted and left out.

Dhan's list changes daily: contracts expire, shares are delisted and a change of
trading series brings a new security ID. Instruments already read once are kept
in a small register, so yesterday's research data does not shrink with the list.
"""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, timedelta
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3

import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.history import chunk_key
from insights.data_layer.tab_terms import tick_rupees
from insights.pattern_engine import last_price_break

SEGMENTS = {('NSE','E'):'NSE_EQ',('BSE','E'):'BSE_EQ',('NSE','I'):'IDX_I',('BSE','I'):'IDX_I',
            ('NSE','D'):'NSE_FNO',('BSE','D'):'BSE_FNO'}
CASH = ('EQUITY','INDEX')
INTERVALS = (1,5,15,25,60)
FIRST_YEAR = 2010
REGISTER = 'known_instruments.json'
IDENTITY = ('EXCH_ID','SEGMENT','SECURITY_ID','ISIN','INSTRUMENT','UNDERLYING_SYMBOL','SYMBOL_NAME','TICK_SIZE')


@dataclass
class Series:
    id: str
    symbol: str
    name: str
    isin: str
    segment: str
    instrument: str
    period: int
    oi: bool
    tick: float | None
    frame: pd.DataFrame
    chunks: list = field(default_factory=list)

    @property
    def item(self):
        return dict(id=self.id,symbol=self.symbol,segment=self.segment,instrument=self.instrument,isin=self.isin)


def _payload(row_id, segment, instrument, period, oi):
    body=dict(securityId=row_id,exchangeSegment=segment,instrument=instrument,oi=oi)
    if period==1440:
        if instrument not in ('OPTIDX','OPTSTK'):
            body['expiryCode']=0
        return '/charts/historical',body
    body['interval']=str(period)
    return '/charts/intraday',body


def _months(now):
    return [f'{y}-{m:02d}' for y in range(FIRST_YEAR,now.year+1) for m in range(1,13)
            if (y,m)<=(now.year,now.month)]


def open_cache(root=None):
    path=Path(root or ROOT)/'dhan_data.sqlite'
    if not path.is_file():
        return None
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=20)


def register_path(root=None):
    return Path(root or ROOT)/'research'/REGISTER


def known_instruments(root=None):
    try:
        saved=json.loads(register_path(root).read_text('utf-8'))
        return [dict(r) for r in saved if set(IDENTITY)<=set(r)]
    except (OSError,ValueError,TypeError):
        return []


def remember(rows, root=None):
    """Add instruments whose candles were read. Existing entries are never rewritten."""
    key=lambda r: (r['EXCH_ID'],r['SEGMENT'],r['SECURITY_ID'])
    known={key(r):r for r in known_instruments(root)}
    fresh=[r for r in rows if key(r) not in known]
    if not fresh:
        return
    path=register_path(root)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps([*known.values(),*fresh],indent=0),'utf-8')
    os.replace(tmp,path)


def add_absent(master, root, instruments):
    """Today's list plus known instruments missing from it, and the IDs that now belong to someone else."""
    today={(r.EXCH_ID,r.SEGMENT,r.SECURITY_ID):r for r in master.itertuples(index=False)}
    absent,reused=[],set()
    for r in known_instruments(root):
        if r['INSTRUMENT'] not in instruments:
            continue
        key=(r['EXCH_ID'],r['SEGMENT'],r['SECURITY_ID'])
        now=today.get(key)
        if now is None:
            absent.append(r)
        elif r['ISIN']!=now.ISIN and r['UNDERLYING_SYMBOL']!=now.UNDERLYING_SYMBOL:
            # A split changes the ISIN and a rename the symbol. Both at once is another security.
            reused.add(key)
    if reused:
        master=master[[(a,b,c) not in reused for a,b,c in zip(master.EXCH_ID,master.SEGMENT,master.SECURITY_ID)]]
    if absent:
        master=pd.concat([master,pd.DataFrame(absent,columns=IDENTITY)],ignore_index=True)
    return master,{(r['EXCH_ID'],r['SEGMENT'],r['SECURITY_ID']) for r in absent},sorted(today[k].UNDERLYING_SYMBOL for k in reused)


def _probe_months(months):
    """Recent months catch current instruments. Sparse older ones catch discontinued series."""
    return list(dict.fromkeys(months[-5:][::-1]+months[::-6]))


def load(root=None, *, periods=(1440,), instruments=CASH, now=None):
    """Return matched series plus a coverage receipt. Empty result when no cache exists."""
    now=pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz=IST)
    receipt=dict(status='NO_CACHE',source='Local Dhan history cache, read-only',network_requests=0)
    db=open_cache(root)
    if db is None:
        return [],receipt
    with closing(db):
        keys={r[0] for r in db.execute('SELECT key FROM history_chunks')}
        row=db.execute('SELECT csv,fetched FROM instrument_master WHERE id=1').fetchone()
        if not keys or not row:
            return [],dict(receipt,status='NO_HISTORY_OR_MASTER')
        master=pd.read_csv(io.BytesIO(row[0]),dtype=str,low_memory=False).fillna('')
        master=master[master.INSTRUMENT.isin(instruments)].drop_duplicates(['EXCH_ID','SEGMENT','SECURITY_ID'])
        master,gone,reused=add_absent(master.reindex(columns=IDENTITY,fill_value=''),root,instruments)
        read={}
        months=_months(now)
        probes=_probe_months(months)
        series=[]
        separated=[]
        used=set()
        digest=sha256()
        for r in master.itertuples(index=False):
            segment=SEGMENTS.get((r.EXCH_ID,r.SEGMENT))
            if not segment:
                continue
            for period in periods:
                for oi in ((False,) if r.INSTRUMENT in CASH else (True,False)):
                    path,body=_payload(r.SECURITY_ID,segment,r.INSTRUMENT,period,oi)
                    late=(False,True) if period==1440 else (False,)
                    if not any(chunk_key(path,body,m,flag) in keys for m in probes for flag in late):
                        continue
                    rows,chunks={},[]
                    for month in months:
                        for flag in late:
                            key=chunk_key(path,body,month,flag)
                            if key not in keys:
                                continue
                            used.add(key)
                            raw,fetched=db.execute('SELECT payload,fetched FROM history_chunks WHERE key=?',(key,)).fetchone()
                            saved=json.loads(raw)
                            data=saved['data']
                            chunks.append(dict(month=month,until=saved['until'],fetched=fetched,quality=saved['quality'],
                                               bars=len(data['timestamp'])))
                            digest.update(key.encode()+sha256(raw.encode()).digest())
                            columns=['open','high','low','close','volume']+(['open_interest'] if 'open_interest' in data else [])
                            for i,t in enumerate(data['timestamp']):
                                # The later close rule replaces the earlier partition of the same month.
                                rows[t]=[data[k][i] for k in columns]
                    if not rows:
                        continue
                    width=max(map(len,rows.values()))
                    names=['open','high','low','close','volume','oi'][:width]
                    times=sorted(rows)
                    frame=pd.DataFrame([rows[t]+[None]*(width-len(rows[t])) for t in times],columns=names,
                                       index=pd.to_datetime(times,unit='s',utc=True).tz_convert(IST))
                    runs=split_runs(frame.astype(float),chunks,continuous=r.INSTRUMENT not in ('OPTIDX','OPTSTK'))
                    if len(runs)>1:
                        separated.append(dict(symbol=r.UNDERLYING_SYMBOL,period=period,runs=[
                            [p.index[0].date().isoformat(),p.index[-1].date().isoformat(),len(p)] for p in runs]))
                    read[r.EXCH_ID,r.SEGMENT,r.SECURITY_ID]=r._asdict()
                    for part in runs:
                        series.append(Series(r.SECURITY_ID,r.UNDERLYING_SYMBOL or r.SYMBOL_NAME,r.SYMBOL_NAME,r.ISIN,segment,
                                             r.INSTRUMENT,period,oi,tick_rupees(r.TICK_SIZE),part,chunks))
    remember(read.values(),root)
    receipt.update(status='LOADED',series=len(series),
                   absent_from_todays_list=sorted(read[k]['UNDERLYING_SYMBOL'] for k in gone if k in read),reused_security_ids=reused,
                   bars=sum(len(s.frame) for s in series),
                   partitions_in_cache=len(keys),partitions_used=len(used),
                   master_fetched=pd.Timestamp(row[1],unit='s',tz='UTC').tz_convert(IST).isoformat(),
                   corpus_sha256=digest.hexdigest(),separated_runs=separated,
                   by_interval=dict(Counter(f'{s.instrument} {s.period}m' for s in series)))
    return series,receipt


def split_runs(frame, chunks, continuous=True):
    """Contiguous, single-price-basis stretches.

    Requests made for different research questions can leave years between cached
    months, and months saved before a bonus keep the old price basis. Neither may
    be read as one price series.
    """
    edges=[]
    ordered=sorted(chunks,key=lambda c:(c['month'],c['until']))
    latest={}
    for c in ordered:
        latest[c['month']]=max(latest.get(c['month'],''),c['until'])
    months=sorted(latest)
    for a,b in zip(months,months[1:]):
        start=pd.Timestamp(b+'-01',tz=IST)
        if pd.Timestamp(latest[a])<start:
            edges.append(start)
    parts,rest=[],frame
    for edge in edges:
        parts.append(rest[rest.index<edge])
        rest=rest[rest.index>=edge]
    parts.append(rest)
    result=[]
    for part in parts:
        tail=[]
        while continuous and len(part):
            broken=last_price_break(part)
            if broken is None:
                break
            tail.append(part[part.index>=broken])
            part=part[part.index<broken]
        result+=[part]+tail[::-1]
    return [p for p in result if len(p)]


def observed_calendar(series, minimum=20):
    """Dates on which the exchange demonstrably traded, from agreement across independent stocks.

    The holiday file on disk covers one year. Past sessions are instead derived
    from the panel: a date counts as a session when at least half of the stocks
    whose history spans it returned a daily candle.
    """
    present=Counter()
    spans=[]
    for s in series:
        if s.period!=1440 or s.instrument!='EQUITY' or s.frame.empty:
            continue
        days=sorted({t.date() for t in s.frame.index})
        present.update(days)
        spans.append((days[0],days[-1]))
    starts=Counter(a for a,_ in spans)
    ends=Counter(b for _,b in spans)
    sessions,disputed={},{}
    alive=0
    if not spans:
        return sessions,disputed
    day,last=min(starts),max(ends)
    while day<=last:
        alive+=starts[day]
        n=present[day]
        if n and alive>=minimum:
            (sessions if n*2>=alive else disputed)[day]=dict(present=n,listed=alive)
        alive-=ends[day]
        day+=timedelta(days=1)
    return sessions,disputed


def by_security(series):
    """One daily NSE series per ISIN. Longer history wins when an ISIN appears twice."""
    chosen={}
    for s in series:
        if s.period!=1440 or s.instrument!='EQUITY' or s.segment!='NSE_EQ' or not s.isin.startswith('INE'):
            continue
        if s.isin not in chosen or len(s.frame)>len(chosen[s.isin].frame):
            chosen[s.isin]=s
    return chosen


def index_series(series, symbol='NIFTY', period=1440):
    matches=[s for s in series if s.instrument=='INDEX' and s.period==period and symbol in (s.symbol.upper(),s.name.upper())]
    return max(matches,key=lambda s:len(s.frame)) if matches else None


def gaps(days, sessions):
    """Observed sessions a stock should have traded inside its own span but did not."""
    have=set(days)
    if not have:
        return []
    lo,hi=min(have),max(have)
    return sorted(d for d in sessions if lo<=d<=hi and d not in have)


def group_runs(days, sessions):
    """Contiguous missing sessions, e.g. one suspension rather than forty separate errors."""
    order={d:i for i,d in enumerate(sorted(sessions))}
    runs=defaultdict(list)
    for d in days:
        runs[order[d]-len([x for x in days if x<d])].append(d)
    return [dict(first=v[0].isoformat(),last=v[-1].isoformat(),sessions=len(v)) for v in runs.values()]


def year_dates(year):
    d=date(year,1,1)
    while d.year==year:
        yield d
        d+=timedelta(days=1)
