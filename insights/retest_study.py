"""Collect five-minute candles once, so the breakout and retest rules can be measured on the past.

Read-only Dhan history in its own research folder. Shares are today's futures list, the 120 most traded in the two
months BEFORE the test starts, so later winners are not picked with hindsight.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import threading

import numpy as np
import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport
from insights.gap_study import Patience, folder as daily_home, frame
from insights.phase5_corpus import open_cache

FROM='2023-12-01'
SHARES=120
CHOSEN_ON=('2023-10-01','2023-11-30')
INDICES=(('13','NIFTY'),('25','BANKNIFTY'),('51','SENSEX'),('27','FINNIFTY'),('442','MIDCPNIFTY'))


def folder(root=None):
    path=Path(root or ROOT)/'research'/'retest_study'/'min5'
    path.mkdir(parents=True,exist_ok=True)
    return path


def name(x):
    return {'INDEX':'IDX-','FUTCOM':'MCX-'}.get(x['instrument'],'EQ-')+x['id']+'.npz'


def contracts(root=None):
    with closing(open_cache(root)) as db:
        raw=db.execute('SELECT csv FROM instrument_master WHERE id=1').fetchone()[0]
    return pd.read_csv(io.BytesIO(raw),dtype=str,low_memory=False).fillna('')


def universe(root=None):
    m=contracts(root);out=[dict(id=i,symbol=s,segment='IDX_I',instrument='INDEX') for i,s in INDICES]
    crude=m[(m.INSTRUMENT=='FUTCOM')&(m.UNDERLYING_SYMBOL=='CRUDEOIL')].sort_values('SM_EXPIRY_DATE').head(2)
    out+=[dict(id=r.SECURITY_ID,symbol=r.DISPLAY_NAME,segment='MCX_COMM',instrument='FUTCOM') for r in crude.itertuples()]
    listed=set(m[(m.INSTRUMENT=='FUTSTK')&(m.EXCH_ID=='NSE')].UNDERLYING_SECURITY_ID);home=daily_home(root);shares=[]
    for x in json.loads((home/'shares.json').read_text('utf-8')):
        path=home/'daily'/(x['id']+'.npz')
        if x['id'] in listed and path.is_file():
            with np.load(path) as z:
                on=(z['day']>=CHOSEN_ON[0])&(z['day']<=CHOSEN_ON[1])
                if on.sum()>=30: shares.append((float(np.median((z['close']*z['volume'])[on])),dict(id=x['id'],symbol=x['symbol'],segment='NSE_EQ',instrument='EQUITY')))
    return out+[x for _,x in sorted(shares,key=lambda p:-p[0])[:SHARES]]


def collect(root=None, *, credentials, until, progress=print, stop=None, rate=2.5, workers=2):
    home=folder(root);wire=Transport(home.parent,lambda: credentials,buckets={k:Bucket(min(v,rate)) for k,v in LIMITS.items()})
    patient=Patience(progress,stop);last=date.fromisoformat(until)+timedelta(days=1);spans=[];a=date.fromisoformat(FROM)
    while a<last:
        b=min(a+timedelta(days=85),last);spans.append((a.isoformat(),b.isoformat()));a=b
    todo=universe(root);(home.parent/'shares.json').write_text(json.dumps(todo),'utf-8')
    todo=[x for x in todo if not (home/name(x)).is_file()];done=[0];failed=[];lock=threading.Lock()
    def ask(x,s,e):
        body=dict(securityId=x['id'],exchangeSegment=x['segment'],instrument=x['instrument'],oi=False,fromDate=s,toDate=e,interval='5')
        try: return frame(wire.request('POST','/charts/intraday',body))
        except DataError as exc:
            if exc.code in ('DH-907','DH-905'): return None          # Before the contract or share was listed.
            raise
    def one(x):
        if stop and stop(): return
        try:
            parts=[]
            for s,e in spans:
                if stop and stop(): return
                p=patient(lambda: ask(x,s,e))
                if p is not None and len(p): parts.append(p)
            if parts:
                f=pd.concat(parts);f=f[~f.index.duplicated(keep='last')].sort_index();path=home/name(x);tmp=path.with_suffix('.tmp.npz')
                np.savez_compressed(tmp,time=f.index.tz_convert('UTC').as_unit('s').asi8,**{k:f[k].to_numpy() for k in f});os.replace(tmp,path)
        except DataError as exc:
            with lock: failed.append((x['symbol'],str(exc)[:120]))
        with lock:
            done[0]+=1
            if done[0]%10==0: progress(f'{done[0]} of {len(todo)}, {len(failed)} failed')
    with ThreadPoolExecutor(workers) as pool: list(pool.map(one,todo))
    return dict(done=done[0],of=len(todo),failed=failed,requests=wire.status()['requests'],stopped=bool(stop and stop()))


def load(x, root=None):
    with np.load(folder(root)/name(x)) as z:
        return pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.to_datetime(z['time'],unit='s',utc=True).tz_convert(IST))


# ---------------------------------------------------------------- measuring
#
# The rules were chosen on EARLIER only. LATER is read once, after the choice was written down here (14 December 2026):
#   signals on fifteen-minute candles, followed on five-minute candles; 'BREAK' and 'TRAP' signals, not the trend pullback;
#   smallest stop .35% of an index or crude oil and .75% of a share; a share's signal only when NIFTY is not against it on
#   the day and price is on the right side of the day's VWAP; half out at 1.5R, the rest at 2.5R or at the entry price.
# On EARLIER they made about .05 of the risk per trade BEFORE costs, which is less than an option costs to trade.
# No condition tried there did dependably better, so none was added to make the result look good.

EARLIER,LATER=('2024-01-01','2025-11-30'),('2025-12-01','2026-12-11')


def signals(x, root=None, until=None, start=None):
    """Every trade the live code would have shown for one instrument, entered at the open after the signal."""
    from insights.strategies import break_retest as rule
    session={'INDEX':rule.CASH,'FUTCOM':rule.MCX}.get(x['instrument'],rule.SHARE)
    def chart(y,s):
        f=load(y,root)
        return rule.Chart(f[f.index<pd.Timestamp(until,tz=IST)+pd.Timedelta(days=1)] if until else f,s)
    fast=chart(x,session);slow=rule.Chart(rule.fifteen(fast.f,session.opens),session.slow());out=[]
    market=chart(dict(id='13',instrument='INDEX'),rule.CASH) if x['instrument']=='EQUITY' else None
    first=25 if x['instrument']!='FUTCOM' else 5
    if start: first=max(first,int(np.searchsorted(slow.days,int(start.replace('-','')))))
    for k in range(first,len(slow.days)):
        for r in rule.trades(slow,fast,k,market=market)[0]:
            g=r['trade'];level=r['level']
            if g is None: continue
            out.append(dict(share=x['symbol'],id=x['id'],kind=x['instrument'],rule=r['kind'],side='BUY' if r['side']>0 else 'SELL',at=fast.index[r['fill']],entry=r['fill_price'],
                            names=' + '.join(level['names']),exits=[fast.index[j] for j in g['exits']],why=g['why'],half=g['half'] is not None,bars=g['exits'][-1]-r['fill']+1,
                            stop=r['stop'],t1=g['t1'],t2=g['t2'],room=r['room'],risk_pct=100*g['risk']/r['fill_price'],one=g['one'],two=g['two'],split=g['split']))
    return out


# ---------------------------------------------------------------- what the at-the-money option really did
#
# Dhan's rolling option history names strikes by their distance from the market price at each moment. One fixed strike is
# followed by joining the neighbouring distances. Entry: the option's first price in the candle after the signal. Exit: its
# last price in the five-minute candle in which the underlying reached the stop or a target.

WEEKLY={'13':1,'51':3}      # NIFTY Tuesday, SENSEX Thursday. All others: the month's last Tuesday.
STEPS=['ATM']+[f'ATM{s}{n}' for n in range(1,11) for s in '+-']       # Dhan serves ten strikes either side for indices, three for shares.


def expiry(sid, day, sessions):
    """The contract the app would pick on `day`, as (expiry date, 1 for the nearest or 2 for the next one)."""
    def on_or_before(d):
        while d>day and d.isoformat() not in sessions and d<=date.fromisoformat(max(sessions)): d-=timedelta(days=1)
        return d
    if sid in WEEKLY:
        d=day+timedelta(days=(WEEKLY[sid]-day.weekday())%7);first=on_or_before(d)
        if first<day: d+=timedelta(days=7);first=on_or_before(d)
        return (first,1) if first>day else (on_or_before(d+timedelta(days=7)),2)
    def last(y,m):
        d=date(y+(m==12),m%12+1,1)-timedelta(days=1);return on_or_before(d-timedelta(days=(d.weekday()-1)%7))
    d=last(day.year,day.month);n=last(day.year+(day.month==12),day.month%12+1);near=3 if sid not in ('25','27','442') else 0
    if d<day: d,n=n,None
    if (d-day).days<=near: return (n,2) if n else (d,1)
    return d,1


def premium(trade, ask, sessions, pick=None):
    """Entry and exit prices of the real at-the-money option for one trade, or the reason it cannot be read.

    `pick` names another contract than the app's own choice, as (expiry date, number counted from the nearest one).
    """
    day=trade['at'].date();end,code=pick or expiry(trade['id'],day,sessions);kind='CALL' if trade['side']=='BUY' else 'PUT'
    got=[];strike=None;before=trade['at']-pd.Timedelta(minutes=5);need=[trade['at'],*trade['exits']]
    for step in STEPS if trade['kind']=='INDEX' else STEPS[:7]:
        f=ask(trade,day,code,step,kind)
        if f is None or not len(f):
            if step=='ATM': return dict(missing='no option prices')
            continue
        if step=='ATM':
            if before not in f.index: return dict(missing='no price before the signal')
            strike=float(f.strike[before])
            if abs(strike/trade['entry']-1)>.03: return dict(missing='strikes not adjusted')
        got.append(f[f.strike==strike])
        line=pd.concat(got);line=line[~line.index.duplicated()]
        if all(w in line.index for w in need): break
    else: return dict(missing='strike moved out of range')
    if not line.volume[need[0]]>0: return dict(missing='option did not trade')
    paid=float(line.open[need[0]]);out=[float(line.close[w]) for w in trade['exits']]
    return dict(strike=strike,option=kind,expiry=end.isoformat(),left=(end-day).days,paid=paid,out=out,iv=float(line.iv[need[0]]),gross=100*(sum(out)/len(out)/paid-1))


def rolling(wire, patient):
    """Reads one day of one strike distance, remembering what it has read."""
    seen={}
    def ask(t,day,code,step,kind):
        flag=t.get('flag') or ('WEEK' if t['id'] in WEEKLY else 'MONTH');key=(t['id'],day,flag,code,step,kind)
        if key not in seen:
            index=t['kind']=='INDEX'
            body=dict(exchangeSegment='BSE_FNO' if t['id']=='51' else 'NSE_FNO',interval='5',securityId=t['id'],instrument='OPTIDX' if index else 'OPTSTK',expiryFlag=flag,
                      expiryCode=str(code),strike=step,drvOptionType=kind,requiredData=['open','high','low','close','iv','volume','strike','spot'],fromDate=day.isoformat(),toDate=(day+timedelta(days=1)).isoformat())
            def call():
                try: return wire.request('POST','/charts/rollingoption',body)
                except DataError as exc:
                    if exc.code in ('DH-907','DH-905'): return {}
                    raise
            d=((patient(call) or {}).get('data') or {}).get('ce' if kind=='CALL' else 'pe') or {}
            f=None
            if d.get('timestamp'):
                f=pd.DataFrame({k:d[k] for k in ('open','close','iv','volume','strike')},index=pd.to_datetime(d['timestamp'],unit='s',utc=True).tz_convert(IST));f=f[f.index.date==day]
            seen[key]=f
        return seen[key]
    return ask
