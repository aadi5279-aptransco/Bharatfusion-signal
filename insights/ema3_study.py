"""Does the user's Triple EMA swing strategy pay? Collect hourly candles once, then measure the same code the app runs.

The shares are the 200 most traded in the two months BEFORE the test starts, so later winners are not picked with hindsight.
Read-only Dhan history, kept in its own research folder.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
from pathlib import Path
import threading

import numpy as np
import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport
from insights.gap_study import Patience, frame, folder as daily_home

FROM='2023-12-01'
SHARES=200
CHOSEN_ON=('2023-10-01','2023-11-30')
INDICES=[dict(id='13',symbol='NIFTY'),dict(id='25',symbol='BANKNIFTY'),dict(id='51',symbol='SENSEX')]


def folder(root=None):
    path=Path(root or ROOT)/'research'/'ema3_study'/'hours'
    path.mkdir(parents=True,exist_ok=True)
    return path


def name(x):
    """NIFTY and ABB are both number 13 at Dhan, so an index says what it is."""
    return ('IDX-' if x['instrument']=='INDEX' else '')+x['id']+'.npz'


def universe(root=None):
    home=daily_home(root);out=[]
    for x in json.loads((home/'shares.json').read_text('utf-8')):
        path=home/'daily'/(x['id']+'.npz')
        if path.is_file():
            with np.load(path) as z:
                on=(z['day']>=CHOSEN_ON[0])&(z['day']<=CHOSEN_ON[1])
                if on.sum()>=30: out.append(dict(x,size=float(np.median((z['close']*z['volume'])[on]))))
    return sorted(out,key=lambda x:-x['size'])[:SHARES]


def collect(root=None, *, credentials, until, progress=print, stop=None, rate=2.5, workers=2):
    home=folder(root);wire=Transport(home.parent,lambda: credentials,buckets={k:Bucket(min(v,rate)) for k,v in LIMITS.items()})
    patient=Patience(progress,stop);last=date.fromisoformat(until)+timedelta(days=1);spans=[];a=date.fromisoformat(FROM)
    while a<last:
        b=min(a+timedelta(days=85),last);spans.append((a.isoformat(),b.isoformat()));a=b
    todo=[dict(x,segment='IDX_I',instrument='INDEX') for x in INDICES]+[dict(x,segment='NSE_EQ',instrument='EQUITY') for x in universe(root)]
    (home.parent/'shares.json').write_text(json.dumps(todo),'utf-8')
    todo=[x for x in todo if not (home/name(x)).is_file()];done=[0];failed=[];lock=threading.Lock()
    def ask(x,s,e):
        body=dict(securityId=x['id'],exchangeSegment=x['segment'],instrument=x['instrument'],oi=False,fromDate=s,toDate=e,interval='60')
        try: return frame(wire.request('POST','/charts/intraday',body))
        except DataError as exc:
            if exc.code=='DH-907': return None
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
            if done[0]%20==0: progress(f'{done[0]} of {len(todo)}, {len(failed)} failed')
    with ThreadPoolExecutor(workers) as pool: list(pool.map(one,todo))
    return dict(done=done[0],of=len(todo),failed=failed,requests=wire.status()['requests'],stopped=bool(stop and stop()))


def load(x, root=None):
    with np.load(folder(root)/name(x)) as z:
        return pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.to_datetime(z['time'],unit='s',utc=True).tz_convert(IST))

# ---------------------------------------------------------------- measuring
#
# The rules come from the user's document and were not changed after a result was seen. Periods, costs and exits were
# also fixed first. The comparison was corrected once, after the first run: it used random moments in the signal's month,
# which looks ahead (see by_chance).

EARLIER,LATER=('2024-01-01','2025-11-30'),('2025-12-01','2026-12-11')
HOLD={'1H':105,'1D':60}              # Candles: 15 sessions, the "2-3 weeks" of the document; about a quarter for daily charts.
COST={'BUY':.0036,'SELL':.0020}      # Share of the price, there and back: delivery shares, and futures for short trades. Includes slippage.
CONTROLS=5                           # For each signal: other shares entered at the same moment, in the same direction, with the same stop distance and exit.


def trades(x, f, frame_name):
    """Every signal the app would have shown for one share, entered at the next candle's open."""
    from insights.strategies import triple_ema as rule
    out=[]
    for part in rule.parts(f):
        times=part.index;o=part.open.to_numpy(float)
        for side in ('BUY','SELL'):
            for s in rule.setups(part,side):
                if s['signal'] is None or s['signal']+1>=len(part): continue
                i=s['signal']+1;entry=o[i];found=measured(part,side,i,entry,s['stop'],HOLD[frame_name])
                if found is None: continue
                row=dict(share=x['symbol'],kind=x.get('instrument','EQUITY'),side=side,frame=frame_name,at=times[s['signal']],suitable=s['suitable'],
                         retested=s['retested'],squeeze=s['squeeze'],risk=abs(entry-s['stop'])/entry,**found)
                out.append(row)
    return out


def by_chance(t, frames, rng):
    """The same trade in other shares at the same moment. It shares the market's direction, so only the rules differ.

    Random moments in the signal's own month would look ahead: a Buy signal exists only where price has risen.
    """
    out=[]
    for r in t.itertuples():
        sign=1 if r.side=='BUY' else -1;got=[]
        for k in rng.permutation(len(frames)):
            symbol,parts=frames[k]
            part=next((p for p in parts if p.index[0]<=r.at<=p.index[-1]),None)
            if symbol==r.share or part is None or len(got)==CONTROLS:
                if len(got)==CONTROLS: break
                continue
            i=int(part.index.searchsorted(r.at))+1
            if i<=warm() or i>=len(part) or part.index[i-1]!=r.at: continue
            entry=float(part.open.iloc[i]);d=measured(part,r.side,i,entry,entry*(1-sign*r.risk),HOLD[r.frame],('A',))
            if d and d['A'] is not None: got.append(d['A'])
        out.append(float(np.mean(got)) if got else np.nan)
    return out


def warm():
    from insights.strategies import triple_ema as rule
    return rule.WARM


def measured(part, side, i, entry, stop, hold, options=('A','A2','B','C')):
    from insights.strategies import triple_ema as rule
    sign=1 if side=='BUY' else -1
    if sign*(entry-stop)<=0: return None
    got={}
    for k in options:
        r=rule.follow(part,side,i,entry,stop,k,hold)
        got[k]=None if r is None or r['open'] else r['r']          # Trades still open at the end of the data are left out.
        if k=='A' and r: got.update(first=r['first'],why=r['why'],bars=r['at']-i+1)
    return got


def summary(t, option, span=None):
    """Average per trade after costs, with a range from resampling whole weeks, because signals bunch together."""
    if span: t=t[(t['at']>=pd.Timestamp(span[0],tz=IST))&(t['at']<pd.Timestamp(span[1],tz=IST)+pd.Timedelta(days=1))]
    t=t[t[option].notna()]
    if not len(t): return dict(trades=0)
    cost=t.side.map(COST)/t.risk;net=t[option].astype(float)-cost;pct=net*t.risk
    week=(t['at'].dt.tz_localize(None).dt.to_period('W')).astype(str);g=pd.DataFrame(dict(w=week,n=net,p=pct)).groupby('w').agg(n=('n','sum'),p=('p','sum'),k=('n','size'))
    rng=np.random.default_rng(7);pick=rng.integers(0,len(g),(2000,len(g)));v=g.to_numpy()[pick].sum(axis=1);means=v[:,0]/v[:,2]
    out=dict(trades=len(t),weeks=len(g),net_r=float(net.mean()),low_r=float(np.percentile(means,2.5)),high_r=float(np.percentile(means,97.5)),net_pct=float(100*pct.mean()),
             won=float(100*(net>0).mean()),first=float(100*t['first'].mean()))
    if option=='A' and 'chance' in t: out['chance_r']=float((t.chance-cost).mean())
    return {k:round(x,3) if isinstance(x,float) else x for k,x in out.items()}


def measure(root=None, progress=print, chance=True):
    """All trades on hourly candles, and on the official daily candles the gap study saved (from June 2023)."""
    home=folder(root);shares=json.loads((home.parent/'shares.json').read_text('utf-8'));rows=[];frames={'1H':[],'1D':[]}
    from insights.strategies import triple_ema as rule
    for x in shares:
        if not (home/name(x)).is_file(): continue
        f=rule.hourly(load(x,root));rows+=trades(x,f,'1H')
        path=daily_home(root)/'daily'/(x['id']+'.npz')
        if x['instrument']!='EQUITY' or not path.is_file(): continue
        frames['1H'].append((x['symbol'],rule.parts(f)))
        with np.load(path) as z:
            d=pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.DatetimeIndex(z['day']).tz_localize(IST))
        rows+=trades(x,d,'1D');frames['1D'].append((x['symbol'],rule.parts(d)))
    t=pd.DataFrame(rows);progress(f'{len(t)} signals')
    if chance:
        t['chance']=np.nan
        for k in frames:
            t.loc[t.frame==k,'chance']=by_chance(t[t.frame==k],frames[k],np.random.default_rng(11))
            progress(f'{k}: compared with other shares')
    return t
