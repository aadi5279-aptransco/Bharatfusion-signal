"""A complete simulated trading day through the real application on saved Dhan candles.

Nothing here can reach a network: the Dhan transport is answered from the local
cache and every non-loopback socket is refused. Candles are released only when
the simulated clock reaches them. Option chains and market depth are not stored
by the application, so the chain is priced by formula and clearly marked.
"""
from collections import Counter, defaultdict
from contextlib import closing
import ctypes
from datetime import date, datetime, timedelta
import gc
import json
import logging
import os
from math import erf, exp, log, sqrt
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.history import chunk_key
from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport
from insights.phase5_corpus import open_cache

LATENCY=.12             # Assumed round trip per request, in simulated seconds.
TICK=20                 # The production scheduler wakes every twenty seconds.
PAGES=('dashboard','pre-market','intraday','btst','btst-closing','index-options','fo-stocks','swing-trades','multibagger',
       'track-record','backtests','status','readiness','model-health','scanner','positional','premarket-followthrough',
       'event-calendar','notifications','qglp','index-orderflow','fii-holdings','fii-stock-deals','participant-positioning',
       'analyse/choices','gap-finder','triple-ema','option-retest?tab=index','option-retest?tab=stocks')
JOBS=('scan_premarket','dashboard','refresh_liquidity','scan_intraday','scan_fo','scan_swing_shortlist','scan_index_options',
      'scan_btst','scan_btst_closing','reconcile_outcomes','scan_longterm')


class Clock:
    """Real elapsed time plus every simulated wait, so a slow scan is seen as slow."""
    def __init__(self, start):
        self.start,self.offset,self.origin=start,0.,time.perf_counter()
        self.lock=threading.Lock()

    def elapsed(self):
        return time.perf_counter()-self.origin+self.offset

    def now(self):
        return self.start+timedelta(seconds=self.elapsed())

    def sleep(self, seconds):
        with self.lock:
            self.offset+=max(0.,float(seconds))

    def advance_to(self, when):
        with self.lock:
            self.offset+=max(0.,(when-self.now()).total_seconds())


def simulated(clock):
    class Kind(type):
        def __instancecheck__(cls,value): return isinstance(value,datetime)
        def __subclasscheck__(cls,value): return issubclass(value,datetime)
    class Simulated(datetime,metaclass=Kind):
        @classmethod
        def now(cls,tz=None):
            return clock.now().astimezone(tz) if tz else clock.now().replace(tzinfo=None)
        @classmethod
        def utcnow(cls):
            raise RuntimeError('A naive UTC clock was used')
    class Time:
        monotonic=staticmethod(clock.elapsed)
        sleep=staticmethod(clock.sleep)
        @staticmethod
        def time(): return clock.now().timestamp()
        def __getattr__(self,name): return getattr(time,name)
    return Simulated,Time()


class patched_time:
    """Every application module sees the simulated clock; the standard library keeps the real one."""
    def __init__(self, clock): self.clock=clock
    def __enter__(self):
        fake,ticks=simulated(self.clock)
        self.saved=[]
        for name,module in list(sys.modules.items()):
            if module is None or not (name=='data' or name.startswith('insights')) or name in (__name__,'insights.phase5_soak','__main__'):
                continue
            for key,old,new in (('datetime',datetime,fake),('time',time,ticks)):
                if getattr(module,key,None) is old:
                    self.saved.append((module,key,old))
                    setattr(module,key,new)
    def __exit__(self,*_):
        for module,key,old in self.saved:
            setattr(module,key,old)


class no_network:
    """Only this computer can be contacted. Attempts are counted, never sent."""
    def __init__(self): self.refused=Counter()
    def __enter__(self):
        self.real=socket.socket.connect
        outer=self
        def connect(sock,address):
            if isinstance(address,tuple) and address[0] not in ('127.0.0.1','::1','localhost'):
                outer.refused[str(address[0])]+=1
                raise OSError('Network disabled during the simulated day')
            return outer.real(sock,address)
        self.lookup=socket.getaddrinfo
        def getaddrinfo(host,*a,**kw):
            if host not in ('127.0.0.1','::1','localhost',None):
                outer.refused[str(host)]+=1
                raise OSError('Network disabled during the simulated day')
            return outer.lookup(host,*a,**kw)
        socket.socket.connect=connect
        socket.getaddrinfo=getaddrinfo
        return self
    def __exit__(self,*_):
        socket.socket.connect=self.real
        socket.getaddrinfo=self.lookup


class Measured(Bucket):
    """The production limiter, recording when each permission was granted."""
    def __init__(self,*a):
        super().__init__(*a);self.gate,self.granted=threading.Lock(),[]
    def acquire(self):
        with self.gate:
            super().acquire();self.granted.append(self.last)


def normal(x):
    return .5*(1+erf(x/sqrt(2)))


def premium(spot, strike, years, side, sigma=.18, rate=.065):
    if years<=0:
        return max(0.,spot-strike if side=='CE' else strike-spot)
    d1=(log(spot/strike)+(rate+sigma*sigma/2)*years)/(sigma*sqrt(years))
    d2=d1-sigma*sqrt(years)
    call=spot*normal(d1)-strike*exp(-rate*years)*normal(d2)
    return call if side=='CE' else call-spot+strike*exp(-rate*years)


class Market:
    """Answers the allow-listed data requests from the saved cache, as of the simulated moment."""
    def __init__(self, clock, root=None, faults=()):
        self.clock,self.faults=clock,faults
        self.db=open_cache(root)
        if self.db is None:
            raise FileNotFoundError('No saved Dhan history on this PC')
        self.path=self.db.execute('PRAGMA database_list').fetchone()[2]
        self.db.close()
        self.lock=threading.Lock()
        self.calls,self.missing,self.injected=Counter(),Counter(),Counter()
        self.chunks={}
        self.contracts=None

    def read(self, key):
        with self.lock:
            if key not in self.chunks:
                with closing(sqlite3.connect(Path(self.path).as_uri()+'?mode=ro',uri=True)) as db:
                    row=db.execute('SELECT payload FROM history_chunks WHERE key=?',(key,)).fetchone()
                if len(self.chunks)>400:
                    self.chunks.clear()
                self.chunks[key]=json.loads(row[0])['data'] if row else None
            return self.chunks[key]

    def candles(self, path, body):
        first,last=date.fromisoformat(body['fromDate'][:10]),date.fromisoformat(body['toDate'][:10])-timedelta(days=1)
        if path=='/charts/intraday' and first.strftime('%Y-%m')<last.strftime('%Y-%m'):
            # The application saves calendar months. A longer request is put together from them.
            parts=[]
            while first<=last:
                after=(first.replace(day=1)+timedelta(days=32)).replace(day=1)
                parts.append(self.candles(path,dict(body,fromDate=first.isoformat(),toDate=min(after,last+timedelta(days=1)).isoformat())));first=after
            parts=[p for p in parts if p]
            return {k:[v for p in parts for v in p[k]] for k in set(parts[0]).intersection(*parts)} if parts else None
        month=body['fromDate'][:7]
        found=None
        for oi in (body.get('oi',False),True):
            for late in ((False,True) if path=='/charts/historical' else (False,)):
                data=self.read(chunk_key(path,dict(body,oi=oi),month,late))
                if data and (found is None or len(data['timestamp'])>len(found['timestamp'])):
                    found=data
            if found:
                break
        if found is None:
            return None
        lo,hi=(pd.Timestamp(body[k],tz=IST).timestamp() for k in ('fromDate','toDate'))
        # The candle that is still forming is returned on purpose, as a live response can contain it.
        hi=min(hi,self.clock.now().timestamp())
        keep=[i for i,t in enumerate(found['timestamp']) if lo<=t<hi]
        return {k:[v[i] for i in keep] for k,v in found.items()}

    def price(self, security, segment, instrument):
        now=self.clock.now()
        body=dict(securityId=str(security),exchangeSegment=segment,instrument=instrument,interval='5',oi=False,
                  fromDate=now.strftime('%Y-%m-01'),toDate=(now+timedelta(days=1)).strftime('%Y-%m-%d'))
        data=self.candles('/charts/intraday',body)
        if not data:
            return None
        rows=[(pd.Timestamp(t,unit='s',tz='UTC').tz_convert(IST),*(data[k][i] for k in ('open','high','low','close','volume')))
              for i,t in enumerate(data['timestamp']) if t+300<=now.timestamp()]
        today=[r for r in rows if r[0].date()==now.date()]
        before=[r for r in rows if r[0].date()<now.date()]
        return (today,before[-1][4] if before else 0) if today else None

    def master(self):
        if self.contracts is None:
            import data as legacy
            frame=legacy._MASTER
            self.contracts=frame[frame.INSTRUMENT.isin(['OPTIDX','OPTSTK','FUTIDX','FUTSTK'])]
        return self.contracts

    def send(self, method, path, body, headers):
        now=self.clock.now()
        self.calls[path]+=1
        self.clock.sleep(LATENCY)
        for start,end,kind in self.faults:
            if start<=now.strftime('%H:%M')<end:
                self.injected[kind]+=1
                if kind=='timeout': raise URLError('simulated timeout')
                if kind=='rate_limited': raise HTTPError('',429,'simulated',{},None)
                if kind=='server_error': raise HTTPError('',503,'simulated',{},None)
                if kind=='expired_token': raise HTTPError('',401,'simulated',{},None)
                if kind=='empty': return {}
                if kind=='partial' and path.startswith('/charts'):
                    good=self.candles(path,body) or dict(timestamp=[1],open=[1],high=[1],low=[1],close=[1],volume=[1])
                    return dict(good,close=good['close'][:-1])
        if path=='/profile':
            return dict(dataPlan='Active',dataValidity='simulated',tokenValidity='simulated')
        if path.startswith('/charts'):
            data=self.candles(path,body)
            if not data or not data['timestamp']:
                self.missing[body['instrument']]+=1
                return dict(status='failure',errorCode='DH-905')
            return data
        if path=='/marketfeed/quote':
            out=defaultdict(dict)
            for segment,ids in body.items():
                for security in ids:
                    v=self.price(security,segment,'INDEX' if segment=='IDX_I' else 'EQUITY') if segment in ('NSE_EQ','IDX_I') else None
                    if v:
                        rows,previous=v
                        out[segment][str(security)]=dict(last_price=rows[-1][4],volume=sum(r[5] for r in rows),last_trade_time=now.strftime('%d/%m/%Y %H:%M:%S'),
                            ohlc=dict(open=rows[0][1],high=max(r[2] for r in rows),low=min(r[3] for r in rows),close=previous))
            return dict(status='success',data=dict(out))
        f=self.master()
        mine=f[(f.UNDERLYING_SECURITY_ID==str(body['UnderlyingScrip']))&f.INSTRUMENT.isin(['OPTIDX','OPTSTK'])]
        days=sorted({str(x)[:10] for x in mine.SM_EXPIRY_DATE if str(x)[:10]>=now.date().isoformat()}) if len(mine) else []
        if path=='/optionchain/expirylist':
            return dict(status='success',data=days) if days else dict(status='failure',errorCode='DH-905')
        segment=body['UnderlyingSeg']
        spot=self.price(body['UnderlyingScrip'],segment,'INDEX' if segment=='IDX_I' else 'EQUITY')
        if not spot or body['Expiry'] not in days:
            self.missing['OPTION CHAIN']+=1
            return dict(status='failure',errorCode='DH-905')
        s=spot[0][-1][4]
        expiry=datetime.combine(date.fromisoformat(body['Expiry']),datetime.min.time(),IST)+timedelta(hours=15,minutes=30)
        years=(expiry-now).total_seconds()/31_557_600
        chain=defaultdict(dict)
        rows=mine[mine.SM_EXPIRY_DATE.str[:10]==body['Expiry']]
        for r in rows.itertuples(index=False):
            strike=float(r.STRIKE_PRICE)
            if abs(strike/s-1)>.08:
                continue
            p=round(max(.05,premium(s,strike,years,r.OPTION_TYPE)),2)
            chain[f'{strike:.6f}'][r.OPTION_TYPE.lower()]=dict(security_id=int(r.SECURITY_ID),last_price=p,previous_close_price=p,oi=100000,previous_oi=90000,
                volume=50000,implied_volatility=18.,top_bid_price=round(p*.995,2),top_ask_price=round(p*1.005,2),top_bid_quantity=1000,
                top_ask_quantity=1000,greeks=dict(delta=.5 if r.OPTION_TYPE=='CE' else -.5,gamma=.001,theta=-5,vega=5),simulated=True)
        return dict(status='success',data=dict(last_price=s,oc=dict(chain)))


def resident_mb():
    """Resident memory of this process."""
    if sys.platform!='win32':
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
    class Counters(ctypes.Structure):
        _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(k,ctypes.c_size_t) for k in
                  ('peak','working','a','b','c','d','pagefile','peak_pagefile')]
    c=Counters();c.cb=ctypes.sizeof(c)
    handle=ctypes.windll.kernel32.GetCurrentProcess
    handle.restype=ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle()),ctypes.byref(c),c.cb)
    return c.pagefile/1048576


def percentile(values, q):
    ordered=sorted(values)
    return round(ordered[min(len(ordered)-1,int(q*len(ordered)))],3) if ordered else None


def busiest(stamps, window):
    """Largest number of requests inside any window of simulated seconds."""
    stamps=sorted(stamps);best=j=0
    for i,t in enumerate(stamps):
        while t-stamps[j]>=window:
            j+=1
        best=max(best,i-j+1)
    return best


def users(base, count, rounds=1):
    """Several people opening every tab at once."""
    latency,bad,dropped=[],Counter(),[]
    def visit(n):
        for _ in range(rounds):
            for page in PAGES[n%len(PAGES):]+PAGES[:n%len(PAGES)]:
                t=time.perf_counter()
                try:
                    with urlopen(base+'/api/v1/market-insights/'+page,timeout=60) as r:
                        json.loads(r.read())
                except HTTPError as exc:
                    bad[f'{page} HTTP {exc.code}']+=1
                except (OSError,ValueError) as exc:
                    bad[f'{page} {type(exc).__name__}']+=1
                    dropped.append(dict(page=page,error=type(exc).__name__,windows_code=getattr(getattr(exc,'reason',exc),'winerror',None),
                                        after_seconds=round(time.perf_counter()-t,3),pc_time=datetime.now().strftime('%H:%M:%S')))
                latency.append(time.perf_counter()-t)
    threads=[threading.Thread(target=visit,args=(n,)) for n in range(count)]
    for t in threads: t.start()
    for t in threads: t.join()
    return latency,bad,dropped


def simulate(day, *, begin='08:00', end='15:56', faults=(), cache=None, progress=print, visitors=8, at_times=None, previous=None):
    """Run one day and return measurements. The user's own files are copied, never changed.

    With a previous session the application worked that day too, so past candles are
    already saved, as on any normal morning. Without one this is the first day after
    installation and everything has to be downloaded.
    """
    import insights.alpha.forward_lab, insights.alpha.lab_api, insights.tab_outcomes  # Loaded before the clock is replaced.
    import data as legacy
    from insights.alpha.research_program import Program
    from insights.api import create_app
    from insights.brokers.dhan import DhanReadOnly
    from insights.service import InsightsService
    from werkzeug.serving import make_server
    source=Path(cache or ROOT)
    at=lambda text,on=day: datetime.combine(date.fromisoformat(on),datetime.strptime(text,'%H:%M').time(),IST)
    clock=Clock(at('09:46',previous) if previous else at(begin))
    market=Market(clock,source,faults)
    out=dict(day=day,previous_session=previous,faults=[list(f) for f in faults])
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder, no_network() as net, patched_time(clock), patch.dict(os.environ):
        root=Path(folder)
        (root/'holidays.json').write_text(json.dumps(dict(year=int(day[:4]),holidays=[])),'utf-8')
        wanted={'INSIGHTS_HOLIDAY_FILE':str(root/'holidays.json')}
        sectors=Path(__file__).resolve().parents[1]/'insights_sector_map.json'
        if sectors.is_file() and not os.getenv('INSIGHTS_SECTOR_MAP_FILE'):
            wanted['INSIGHTS_SECTOR_MAP_FILE']=str(sectors)
        os.environ.update(wanted)
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        if (source/'nifty500_constituents.json').is_file():
            shutil.copy(source/'nifty500_constituents.json',root)
        wire=Transport(root,lambda:('simulated','simulated'),sender=market.send,sleep=clock.sleep,
                       buckets={k:Measured(v,clock.elapsed,clock.sleep) for k,v in LIMITS.items()})
        broker=DhanReadOnly('simulated','simulated',transport=wire,allow_renewal=False)
        def store_contracts():
            with closing(open_cache(source)) as db, wire.db() as mine:
                csv=db.execute('SELECT csv FROM instrument_master WHERE id=1').fetchone()[0]
                mine.execute('INSERT OR REPLACE INTO instrument_master VALUES(1,?,?)',(csv,clock.now().timestamp()))
                mine.commit()
        store_contracts()
        if previous:
            earlier=InsightsService(broker,root)
            for text in ('09:46','15:42'):
                clock.advance_to(at(text,previous))
                earlier.run_due(clock.now())
            earlier.stop()
            clock.advance_to(at(begin))
            store_contracts()
            market.calls.clear();market.missing.clear()
            for bucket in wire.buckets.values():
                bucket.granted.clear()
        svc=InsightsService(broker,root)
        ran,slow,problems=Counter(),defaultdict(list),[]
        for name in JOBS:
            real=getattr(svc,name)
            def job(now,*a,real=real,name=name,**kw):
                slot=now.strftime('%H:%M') if name.startswith('scan_btst') else f'{now.hour:02d}:{now.minute//5*5:02d}'
                t,sent=clock.elapsed(),sum(market.calls.values())
                try: return real(now,*a,**kw)
                finally:
                    # The scheduler asks for the shortlist on every wake-up. Only a refresh that went to Dhan is a run.
                    if name!='refresh_liquidity' or sum(market.calls.values())>sent:
                        ran[name,slot]+=1
                        slow[name].append(clock.elapsed()-t)
            setattr(svc,name,job)
        program=Program(svc,root)
        try:
            stock=next((x for x in svc.instruments() if x.get('kind')=='stock' and x['symbol'].upper().startswith('RELIANCE')),None)
            isin=next((x.get('isin') for x in broker.longterm_instruments() if stock and str(x['id'])==str(stock['id'])),None)
            if stock:
                program.switch(dict(receipt_id='a'*64,report_id='b'*64,lineage=[],
                                    securities={isin:dict(stock,isin=isin,id=str(stock['id']))}),clock.now(),True)
        except Exception as exc:
            problems.append(dict(at=begin,source='setup',error=f'{type(exc).__name__}: {exc}'[:200]))
        app=create_app(svc)
        server=make_server('127.0.0.1',0,app,threaded=True)
        host=threading.Thread(target=server.serve_forever,daemon=True);host.start()
        base=f'http://127.0.0.1:{server.server_port}'
        from insights import service as service_module
        memory,visits,bad,statuses,behind,dropped=[],[],Counter(),Counter(),[],[]
        appointments=sorted((at(k),k,f) for k,f in (at_times or {}).items())
        seen={}
        finish,next_visit,next_memory=at(end),at(begin)+timedelta(minutes=10),at(begin)
        ticks_run=0;scanned=dict(checked=0,refused=0,longest_seconds=0.)
        try:
            while clock.now()<finish:
                now=clock.now()
                svc._last_error=''
                try:
                    broker.check_profile()
                    result=svc.run_due(now)
                    statuses[result.get('status','')]+=1
                    svc.tab_sources.local_cues(svc,now)
                    svc.premarket_followthrough.run_due(now)
                    program.tick(now,service_module._holiday_set())
                except Exception as exc:
                    problems.append(dict(at=now.strftime('%H:%M'),source='scheduler',error=f'{type(exc).__name__}: {exc}'[:200]))
                if svc._last_error:
                    problems.append(dict(at=now.strftime('%H:%M'),source='job',error=svc._last_error[:200]))
                ticks_run+=1
                behind.append((now.strftime('%H:%M'),(clock.now()-now).total_seconds()))
                # The breakout and retest scanner normally has its own threads. Here it runs after the market work, one request
                # at a time, so the next cycle waits for all of it. The real app is never slower than this.
                for part in (lambda: svc.option_retest.main(clock.now()),lambda: svc.option_retest.shares(clock.now(),clock.now)):
                    t=clock.elapsed()
                    try: scanned['checked']+=part()
                    except DataError: scanned['refused']+=1
                    except Exception as exc: problems.append(dict(at=now.strftime('%H:%M'),source='option-retest',error=f'{type(exc).__name__}: {exc}'[:200]))
                    scanned['longest_seconds']=max(scanned['longest_seconds'],round(clock.elapsed()-t,1))
                if clock.now()>=next_memory:
                    gc.collect()
                    memory.append(dict(at=clock.now().strftime('%H:%M'),mb=round(resident_mb(),1),threads=threading.active_count()))
                    next_memory=clock.now()+timedelta(minutes=30)
                    progress(f'Simulated {clock.now():%H:%M}: {memory[-1]["mb"]} MB, {sum(market.calls.values())} requests')
                if visitors and clock.now()>=next_visit:
                    t,wrong,lost=users(base,visitors)
                    visits+=t;bad+=wrong;dropped+=lost
                    next_visit=clock.now()+timedelta(minutes=60)
                while appointments and clock.now()>=appointments[0][0]:
                    _,label,visit=appointments.pop(0)
                    seen[label]=visit(base)
                clock.advance_to(now+timedelta(seconds=TICK))
            quota=wire.status()
            with wire.db() as db:
                removed=sum(json.loads(r[0]).get('forming_removed',0) for r in db.execute('SELECT report FROM data_quality'))
                quarantined=db.execute('SELECT COUNT(*) FROM quarantine').fetchone()[0]
            final={name:svc.snapshot(name).get('status') for name in ('dashboard','pre-market','intraday','btst','btst-closing','index-options','fo-stocks','swing-trades','multibagger')}
            ingest=len(program.registry.records(('INGEST',)))
        finally:
            server.shutdown();host.join();server.server_close()
            scanned['signals']=len(svc.option_retest.records);svc.stop()
            legacy._MASTER=None
    repeated=[f'{n} {s} ×{c}' for (n,s),c in ran.items() if c>1]
    out.update(ticks=ticks_run,jobs={n:sum(c for (k,_),c in ran.items() if k==n) for n in JOBS},repeated_jobs=repeated,problems=problems,
               scheduler_status=dict(statuses),option_retest=scanned,memory=memory,
               job_seconds={k:dict(median=percentile(v,.5),longest=round(max(v),1)) for k,v in slow.items() if v},
               longest_cycle_seconds=round(max((s for t,s in behind if '09:15'<=t<'15:30'),default=0),1),
               longest_cycle_outside_market_seconds=round(max((s for t,s in behind if not '09:15'<=t<'15:30'),default=0),1),
               late_cycles=[dict(at=t,seconds=round(s,1)) for t,s in behind if s>300][:20],
               requests=dict(market.calls),requests_total=sum(market.calls.values()),quota=quota['requests'],
               granted_per_window={k:dict(allowed=1+int(window*LIMITS[k]+1e-9),seconds=window,largest=busiest(b.granted,window))
                                   for k,b in wire.buckets.items() for window in (10,)},
               history_not_saved=dict(market.missing),injected_faults=dict(market.injected),forming_candles_removed=removed,quarantined=quarantined,
               api=dict(users=visitors,requests=len(visits),median_seconds=percentile(visits,.5),p95_seconds=percentile(visits,.95),
                        slowest_seconds=round(max(visits),3) if visits else None,failures=dict(bad),dropped=dropped[:20]),
               visits=seen,final_status=final,after_close_archives=ingest,network_attempts_refused=dict(net.refused))
    return out