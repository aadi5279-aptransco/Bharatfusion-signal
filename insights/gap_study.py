"""What did tomorrow's top gainers look like at 2:50 PM today? Collect, measure, test.

Read-only Dhan history for every ordinary NSE company share, kept in its own
research folder so no other study or application cache is changed. One row is one
share on one day, described only by what was visible at the decision time.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import threading
import time

import numpy as np
import pandas as pd

from insights.config import IST, ROOT
from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport

DECISION = 14*60+50          # The last five-minute candle used closes at 14:50.
ENTRY = 15*60                # First price after the list is on screen: the 15:00 candle's open.
OPEN = 9*60+15
DAILY_FROM = '2023-06-01'
INTRADAY_FROM = '2024-10-01'
MIN_TURNOVER = 5e7           # Rupees. Median of the last 20 days before a share is worth five-minute requests.
FIELDS = ('day_open','high','low','last','volume','vwap','hour_ago','noon','entry','close','next_open','next_0920','next_high15','next_low15','bars','locked')


def folder(root=None):
    path=Path(root or ROOT)/'research'/'gap_study'
    path.mkdir(parents=True,exist_ok=True)
    return path


def company_shares(master):
    """Ordinary shares in the EQ series. Trade-to-trade series cannot be sold the next morning."""
    f=master.fillna('')
    keep=f[(f.EXCH_ID=='NSE')&(f.SEGMENT=='E')&(f.INSTRUMENT=='EQUITY')&(f.SERIES=='EQ')&f.ISIN.str.startswith('INE')]
    keep=keep[keep.ASM_GSM_FLAG!='Y'].drop_duplicates('SECURITY_ID')
    return [dict(id=r.SECURITY_ID,symbol=r.UNDERLYING_SYMBOL or r.SYMBOL_NAME,name=r.SYMBOL_NAME,isin=r.ISIN) for r in keep.itertuples(index=False)]


def frame(raw):
    data=raw.get('data',raw)
    if not data.get('timestamp'):
        return None
    out=pd.DataFrame({k:np.asarray(data[k],dtype=float) for k in ('open','high','low','close','volume')},
                     index=pd.to_datetime(np.asarray(data['timestamp'],dtype=float),unit='s',utc=True).tz_convert(IST))
    out=out[~out.index.duplicated(keep='last')].sort_index()
    good=(out.low>0)&(out.high>=out[['open','close']].max(axis=1))&(out.low<=out[['open','close']].min(axis=1))&(out.volume>=0)
    return out[good]


def ask(wire, path, share, start, stop, **extra):
    body=dict(securityId=share['id'],exchangeSegment='NSE_EQ',instrument='EQUITY',oi=False,fromDate=start,toDate=stop,**extra)
    try:
        return frame(wire.request('POST',path,body))
    except DataError as exc:
        if exc.code=='DH-907':           # Dhan's answer for a period without candles.
            return None
        raise


def day_rows(bars):
    """One row per session from five-minute candles. Later candles only describe what happened next."""
    minute=np.asarray(bars.index.hour*60+bars.index.minute)
    bars=bars[(minute>=OPEN)&(minute<930)]
    minute=np.asarray(bars.index.hour*60+bars.index.minute)
    days=np.asarray(bars.index.strftime('%Y-%m-%d'))
    o,h,l,c,v=(bars[k].to_numpy() for k in ('open','high','low','close','volume'))
    edges=np.flatnonzero(np.r_[True,days[1:]!=days[:-1]]).tolist()+[len(days)]
    rows,names=[],[]
    for a,b in zip(edges,edges[1:]):
        m=minute[a:b]
        seen=np.flatnonzero(m<DECISION)
        if not len(seen):
            continue
        s=slice(a,a+seen[-1]+1)
        volume=v[s].sum()
        at=lambda t: c[a+np.flatnonzero(m<t)[-1]] if (m<t).any() else np.nan
        later=np.flatnonzero(m>=ENTRY)
        first=np.flatnonzero(m<OPEN+15)
        rows.append([o[a] if m[0]==OPEN else np.nan,h[s].max(),l[s].min(),c[s][-1],volume,
                     ((h[s]+l[s]+c[s])/3*v[s]).sum()/volume if volume>0 else np.nan,at(DECISION-60),at(12*60),
                     o[a+later[0]] if len(later) and m[later[0]]<ENTRY+10 else np.nan,c[b-1],
                     o[a] if m[0]==OPEN else np.nan,c[a] if m[0]==OPEN else np.nan,
                     h[a+first].max() if len(first) else np.nan,l[a+first].min() if len(first) else np.nan,
                     len(seen),float(h[s][-6:].max()==l[s][-6:].min())])
        names.append(days[a])
    out=pd.DataFrame(rows,columns=FIELDS,index=pd.Index(names,name='day'))
    # The next_ columns were measured on their own day. Move them to the evening before.
    for k in ('next_open','next_0920','next_high15','next_low15'):
        out[k]=out[k].shift(-1)
    return out


class Patience:
    """Dhan also limits long bursts, not only requests per second. After a refusal everyone waits, longer each time."""
    def __init__(self, progress, stop=None, first=300, longest=1800, sleep=time.sleep):
        self.first=self.wait=first;self.longest=longest;self.until=0.;self.lock=threading.Lock();self.progress=progress;self.stop=stop;self.sleep=sleep
    def __call__(self, request):
        while True:
            while time.monotonic()<self.until:
                if self.stop and self.stop(): raise DataError('Stopped')
                self.sleep(min(5,max(.01,self.until-time.monotonic())))
            try:
                out=request()
            except DataError as exc:
                if exc.code not in ('HTTP_429','CONNECTION_UNAVAILABLE'):
                    raise
                with self.lock:
                    if time.monotonic()>=self.until:
                        self.until=time.monotonic()+self.wait
                        self.progress(f'Dhan asked for a pause ({exc.code}); waiting {self.wait//60} minutes')
                        self.wait=min(self.longest,self.wait*2)
                continue
            self.wait=self.first
            return out


def collect(root=None, *, credentials, until, progress=print, workers=2, stop=None, rate=2.5):
    """Download what is missing, the latest weeks of every share first. Safe to stop and start again."""
    home=folder(root)
    wire=Transport(home,lambda: credentials,buckets={k:Bucket(min(v,rate)) for k,v in LIMITS.items()})
    patient=Patience(progress,stop)
    import sqlite3
    with closing(sqlite3.connect((Path(root or ROOT)/'dhan_data.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        master=pd.read_csv(io.BytesIO(db.execute('SELECT csv FROM instrument_master WHERE id=1').fetchone()[0]),dtype=str,low_memory=False)
    shares=company_shares(master)
    (home/'shares.json').write_text(json.dumps(shares),'utf-8')
    last=(date.fromisoformat(until)+timedelta(days=1)).isoformat()
    failed,lock=[],threading.Lock()
    def keep(table, path):
        tmp=path.with_suffix('.tmp.npz')
        np.savez_compressed(tmp,day=np.asarray(table.index if table.index.dtype==object else table.index.strftime('%Y-%m-%d'),dtype='U10'),
                            **{k:table[k].to_numpy() for k in table})
        os.replace(tmp,path)
    def run(job, items, label):
        done=[0]
        def guarded(x):
            if stop and stop():
                return
            try:
                job(x)
            except DataError as exc:
                with lock: failed.append((label,x['symbol'],str(exc)[:120]))
            with lock:
                done[0]+=1
                if done[0]%100==0: progress(f'{label}: {done[0]} of {len(items)}, {len(failed)} failed')
        with ThreadPoolExecutor(workers) as pool:
            list(pool.map(guarded,items))
        progress(f'{label}: finished {done[0]} of {len(items)}, {len(failed)} failed')
    (home/'daily').mkdir(exist_ok=True);(home/'days').mkdir(exist_ok=True)
    def daily(x):
        path=home/'daily'/(x['id']+'.npz')
        if not path.is_file():
            data=patient(lambda: ask(wire,'/charts/historical',x,DAILY_FROM,last,expiryCode=0))
            if data is not None and len(data): keep(data,path)
    run(daily,[x for x in shares if not (home/'daily'/(x['id']+'.npz')).is_file()],'Daily candles')
    def liquid(x):
        path=home/'daily'/(x['id']+'.npz')
        if not path.is_file():
            return False
        with np.load(path) as z:
            value=pd.Series(z['close']*z['volume'])[z['day']>=INTRADAY_FROM]
        x['size']=float(value.median())
        return len(value)>30 and value.rolling(20).median().max()>=MIN_TURNOVER
    chosen=sorted((x for x in shares if liquid(x)),key=lambda x:-x['size'])      # The most traded shares first.
    progress(f'{len(chosen)} of {len(shares)} shares were liquid enough at some time')
    windows=[]
    a=date.fromisoformat(INTRADAY_FROM)
    while a<date.fromisoformat(last):
        b=min(a+timedelta(days=85),date.fromisoformat(last))
        windows.append((a.isoformat(),b.isoformat()));a=b
    def five(x, name, spans):
        path=home/name/(x['id']+'.npz')
        if path.is_file():
            return
        parts=[patient(lambda: ask(wire,'/charts/intraday',x,s,e,interval='5')) for s,e in spans]
        parts=[p for p in parts if p is not None and len(p)]
        if parts: keep(day_rows(pd.concat(parts)[lambda f: ~f.index.duplicated(keep='last')].sort_index()),path)
    (home/'recent').mkdir(exist_ok=True)
    missing=lambda name: [x for x in chosen if not (home/'days'/(x['id']+'.npz')).is_file() and not (home/name/(x['id']+'.npz')).is_file()]
    run(lambda x: five(x,'recent',windows[-1:]),missing('recent'),'Latest weeks')
    run(lambda x: five(x,'days',windows),missing('days'),'Five-minute candles')
    (home/'collected.json').write_text(json.dumps(dict(until=until,shares=len(shares),liquid=len(chosen),failed=failed)),'utf-8')
    return dict(shares=len(shares),liquid=len(chosen),failed=failed,requests=wire.status()['requests'])


# ---------------------------------------------------------------- measuring

FEATURES=('chg','gap_today','range_pos','off_high','vs_vwap','last_hour','afternoon','rvol','prev_rvol','off_20h','off_250h','ret5','ret20',
          'over20','over50','over200','atr_pct','squeeze','up_days','rel_chg','breadth','log_turnover','log_price','nights')


def history_features(daily):
    """Everything known before the market opens on each day. Row t only uses days before t."""
    c,h,l,v=(daily[k].to_numpy(float) for k in ('close','high','low','volume'))
    s=lambda x: pd.Series(x)
    before=lambda x: s(x).shift(1).to_numpy()
    tr=np.maximum(h-l,np.maximum(abs(h-np.r_[np.nan,c[:-1]]),abs(l-np.r_[np.nan,c[:-1]])))
    up=np.r_[0,(c[1:]>c[:-1]).astype(int)]
    run=np.zeros(len(c))
    for i in range(1,len(c)):
        run[i]=run[i-1]+1 if up[i] else 0
    return pd.DataFrame(dict(prev_close=before(c),vol20=before(s(v).rolling(20).mean()),prev_vol=before(v),high20=before(s(h).rolling(20).max()),
        high250=before(s(h).rolling(250,min_periods=120).max()),close5=s(c).shift(5).to_numpy(),close20=s(c).shift(20).to_numpy(),
        ma20=before(s(c).rolling(20).mean()),ma50=before(s(c).rolling(50).mean()),ma200=before(s(c).rolling(200,min_periods=120).mean()),
        atr=before(s(tr).rolling(14).mean()),range5=before(s(h-l).rolling(5).mean()),range20=before(s(h-l).rolling(20).mean()),
        up_days=before(run),turnover20=before(s(c*v).rolling(20).median())),index=daily.index)


def snapshot_features(x):
    """Combine the morning's history with a 2:50 PM snapshot. The live scan calls this same function."""
    f=pd.DataFrame(index=x.index)
    f['chg']=x['last']/x.prev_close-1
    f['gap_today']=x.day_open/x.prev_close-1
    span=(x.high-x.low)
    f['range_pos']=((x['last']-x.low)/span.where(span>0)).fillna(.5)
    f['off_high']=x['last']/x.high-1
    f['vs_vwap']=x['last']/x.vwap-1
    f['last_hour']=x['last']/x.hour_ago-1
    f['afternoon']=x['last']/x.noon-1
    f['rvol']=np.log((x.volume/x.vol20).clip(.02,50))
    f['prev_rvol']=np.log((x.prev_vol/x.vol20).clip(.02,50))
    f['off_20h']=x['last']/x.high20-1
    f['off_250h']=x['last']/x.high250-1
    f['ret5']=x['last']/x.close5-1
    f['ret20']=x['last']/x.close20-1
    f['over20']=x['last']/x.ma20-1
    f['over50']=x['last']/x.ma50-1
    f['over200']=x['last']/x.ma200-1
    f['atr_pct']=x.atr/x.prev_close
    f['squeeze']=x.range5/x.range20
    f['up_days']=x.up_days
    f['log_turnover']=np.log(x['last']*x.volume+1)
    f['log_price']=np.log(x['last'])
    return f


def table(root=None, *, minimum=MIN_TURNOVER):
    """One row per tradeable share and day: 2:50 PM features and what the next session did."""
    home=folder(root)
    shares=json.loads((home/'shares.json').read_text('utf-8'))
    parts,names=[],[]
    for x in shares:
        a,b=home/'daily'/(x['id']+'.npz'),home/'days'/(x['id']+'.npz')
        if not b.is_file():
            b=home/'recent'/(x['id']+'.npz')
        if not (a.is_file() and b.is_file()):
            continue
        with np.load(a) as z: daily=pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=z['day'])
        with np.load(b) as z: snap=pd.DataFrame({k:z[k] for k in FIELDS},index=z['day'])
        hist=history_features(daily)
        hist['official_close']=daily.close;hist['next_official_open']=daily.open.shift(-1);hist['next_close']=daily.close.shift(-1)
        hist['next_day']=pd.Series(daily.index,index=daily.index).shift(-1)
        j=snap.join(hist,how='inner')
        # A bonus or split between the two sources would fake a move.
        same=(j.close/j.official_close-1).abs()<.06
        j=j[same&(j.turnover20>=minimum)&(j.prev_close>=20)&(j.bars>=50)&j.high250.notna()]
        if len(j):
            f=snapshot_features(j)
            keep=j[['entry','close','official_close','next_open','next_0920','next_high15','next_low15','next_official_open','next_close','next_day','locked','turnover20']]
            part=pd.concat([f,keep],axis=1)
            # Whole-number days and category codes keep 600,000 rows small enough for this PC.
            nights=(pd.to_datetime(part.next_day)-pd.to_datetime(part.index.to_series())).dt.days.clip(upper=5)
            part['next_day']=part.next_day.fillna('0').str.replace('-','').astype('int32')
            part.insert(0,'day',part.index.str.replace('-','').astype('int32'))
            part=part.assign(nights=nights,share=len(names)).reset_index(drop=True)
            parts.append(part.astype({k:'float32' for k in part.select_dtypes('float64')}))
            names.append((x['symbol'],x['id']))
    t=pd.concat(parts,ignore_index=True)
    parts.clear()
    t['symbol']=pd.Categorical.from_codes(t.share,[s if sum(n==s for n,_ in names)==1 else s+' '+i for s,i in names])
    t['id']=pd.Categorical.from_codes(t.pop('share'),[i for _,i in names])
    day=t.groupby('day')
    t['breadth']=(t.chg>0).astype('float32').groupby(t.day).transform('mean')
    t['rel_chg']=t.chg-day.chg.transform('median')
    t['gap_open']=t.next_official_open/t.official_close-1           # What a chart shows as the opening gap.
    t['next_gain']=t.next_close/t.official_close-1
    return t.sort_values(['day','id'],ignore_index=True)


# ---------------------------------------------------------------- the study. Dates, costs and candidates were fixed before any result was seen.

DEVELOP=('2024-10-01','2025-11-28')     # Choose between candidates here, always training on the past and scoring the future.
TEST=('2025-12-01','2026-11-12')        # Opened once, with one frozen rule.
MONTH=('2026-11-13','2026-12-11')       # The month to explain. It is never used to fit or choose anything.
FOLDS=('2025-04-01','2025-06-01','2025-08-01','2025-10-01','2025-12-01')
COST=.0036                              # Delivery charges both ways about 0.26%, plus 0.05% slippage on each side.
PICKS=5
EMBARGO=5


def tradeable(t):
    """Could this share really be bought at 15:00 and sold at the next open?"""
    limit=np.zeros(len(t),bool)
    for band in (.05,.10,.20):
        limit|=((t.chg-band).abs()<.0025).to_numpy()
    at_limit=limit&(t.off_high.to_numpy()>-.0005)       # Sitting on an upper circuit: no sellers.
    return (t.locked==0).to_numpy()&~at_limit&t.entry.notna().to_numpy()


def outcome(t):
    """Net overnight return. A move beyond the widest price band is a bonus or split, not a gap."""
    r=t.next_open/t.entry-1
    return r.where((r.abs()<.21)&((t.next_open/t.next_official_open-1).abs()<.03))-COST


def number(day):
    return int(day.replace('-',''))


def between(t, span):
    return t[(t.day>=number(span[0]))&(t.day<=number(span[1]))]


def ranks(t):
    """Features plus their standing against every other share on the same day."""
    plain=[f for f in FEATURES if f not in ('breadth','nights')]
    r=t.groupby('day')[plain].rank(pct=True).astype('float32').add_prefix('r_')
    return pd.concat([t[list(FEATURES)],r],axis=1)


RULES={
 'Strong close': lambda t: ((t.chg>=.03)&(t.range_pos>=.8)&(t.rvol>=np.log(2))&(t.off_20h>=-.01),t.chg),
 'Breakout on volume': lambda t: ((t.off_20h>0)&(t.rvol>=np.log(1.5))&(t.vs_vwap>0)&(t.chg<.08),t.rvol),
 'Quiet coil near high': lambda t: ((t['squeeze']<.8)&(t.off_250h>=-.05)&(t.chg>0)&(t.chg<.03),-t['squeeze']),
 'Late-day surge': lambda t: ((t.last_hour>=.01)&(t.range_pos>=.85)&(t.over50>0),t.last_hour),
 'Sharp fall, late recovery': lambda t: ((t.ret5<=-.08)&(t.range_pos>=.6)&(t.last_hour>0),-t.ret5),
}


def rule_score(name, t):
    keep,order=RULES[name](t)
    return order.astype(float).where(keep)


def _params(kind):
    base=dict(num_leaves=15,learning_rate=.03,min_data_in_leaf=400,feature_fraction=.6,bagging_fraction=.7,bagging_freq=1,
              lambda_l2=20.,verbosity=-1,num_threads=2,seed=7,deterministic=True,force_row_wise=True)
    return dict(base,objective='binary') if kind=='gap' else dict(base,objective='regression')


def target(kind, t):
    if kind=='gap':                                     # Opens 2% or more above the 15:00 price.
        return ((t.next_open/t.entry-1)>=.02).astype(float)
    r=outcome(t)
    return (r-r.groupby(t.day).transform('mean')).clip(-.05,.05)


def train(kind, t, rounds=250):
    import lightgbm as lgb
    good=tradeable(t)&outcome(t).notna().to_numpy()
    x,y=ranks(t)[good],target(kind,t)[good]
    return lgb.train(_params(kind),lgb.Dataset(x,y,free_raw_data=True),num_boost_round=rounds)


def picks(t, score, count=PICKS):
    """The best few each day that could really be traded."""
    s=pd.Series(np.asarray(score,float),index=t.index).where(tradeable(t))
    chosen=t.assign(score=s).dropna(subset=['score']).sort_values(['day','score'],ascending=[True,False],kind='stable').groupby('day').head(count)
    return chosen


def measure(t, chosen):
    """Net result per day, against all tradeable shares on the same days."""
    if not len(chosen):
        return dict(days=0,trades=0)
    net=outcome(chosen);ok=net.notna();chosen,net=chosen[ok],net[ok]
    every=t[tradeable(t)];base=outcome(every).groupby(every.day).mean()
    daily=net.groupby(chosen.day).mean();extra=daily-base.reindex(daily.index)
    rng=np.random.default_rng(11);v=daily.to_numpy();n=len(v);block=5
    draws=[v[(rng.integers(0,n,int(np.ceil(n/block)))[:,None]+np.arange(block)).ravel()[:n]%n].mean() for _ in range(2000)] if n>=10 else [np.nan]
    gross=net+COST
    return dict(days=n,trades=len(net),net_pct=round(100*float(v.mean()),3),low_pct=round(100*float(np.quantile(draws,.025)),3),high_pct=round(100*float(np.quantile(draws,.975)),3),
                above_all_pct=round(100*float(extra.mean()),3),t=round(float(v.mean()/v.std(ddof=1)*n**.5),2) if n>2 else None,
                won_pct=round(100*float((net>0).mean()),1),gap_up_pct=round(100*float((gross>0).mean()),1),gap_2_pct=round(100*float((gross>=.02).mean()),1),
                gap_down_2_pct=round(100*float((gross<=-.02).mean()),1),worst_pct=round(100*float(net.min()),2),
                all_gap_2_pct=round(100*float(((outcome(every)+COST)>=.02).mean()),1),all_net_pct=round(100*float(base.mean()),3))


def develop(t, progress=print):
    """Every candidate is scored only on days after the ones it was trained on."""
    d=between(t,DEVELOP);later=d[d.day>=number(FOLDS[0])]
    out={name:measure(later,picks(later,rule_score(name,later))) for name in RULES}
    days=np.sort(d.day.unique())
    for kind in ('gap','return'):
        parts=[]
        for a,b in zip(map(number,FOLDS),map(number,FOLDS[1:])):
            known=days[days<a][:-EMBARGO]
            fold=d[(d.day>=a)&(d.day<b)]
            model=train(kind,d[d.day.isin(known)])
            parts.append(pd.Series(model.predict(ranks(fold)),index=fold.index))
            progress(f'  {kind} model scored {a} to {b}')
        out['Model: '+('gap of 2% or more' if kind=='gap' else 'overnight return')]=measure(later,picks(later,pd.concat(parts).reindex(later.index)))
    return out


def month_study(t, root=None, span=MONTH, count=10):
    """Each day's biggest gainers, and how they compared at 2:50 PM the day before with every other liquid share."""
    d=t[(t.next_day>=number(span[0]))&(t.next_day<=number(span[1]))&t.next_gain.abs().lt(.35)].copy()
    d['place']=d.groupby('next_day').next_gain.rank(ascending=False,method='first')
    top=d[d.place<=count].sort_values(['next_day','place'])
    r=d[['day']].join(d.groupby('day')[[f for f in FEATURES if f not in ('breadth','nights')]].rank(pct=True))
    traits=[dict(trait=f,winners=float(top[f].median()),others=float(d[f].median()),standing=round(100*float(r.loc[top.index,f].median()),1)) for f in r.columns if f!='day']
    return d,top,sorted(traits,key=lambda x:-abs(x['standing']-50))


def choose(results):
    """Fixed in advance. A method must beat zero after costs with room to spare; otherwise the best gap finder is kept as a watchlist only."""
    enough={k:v for k,v in results.items() if v.get('days',0)>=60 and v.get('trades',0)>=200}
    paying={k:v for k,v in enough.items() if v['low_pct']>0}
    if paying:
        return max(paying,key=lambda k:paying[k]['t']),'trade candidate'
    return max(enough,key=lambda k:enough[k]['gap_2_pct']-enough[k]['gap_down_2_pct']),'watchlist only'


def scores(method, t, model=None):
    return rule_score(method,t) if method in RULES else pd.Series(model.predict(ranks(t)),index=t.index)


def freeze(t, results, root=None):
    """Write down the one method before the test period is opened."""
    home=folder(root);method,role=choose(results);text=None
    if method not in RULES:
        kind='gap' if 'gap of' in method else 'return'
        text=train(kind,between(t,DEVELOP)).model_to_string()
        (home/'model.txt').write_text(text,'utf-8',newline='\n')
    frozen=dict(method=method,role=role,develop=results,model=hashlib.sha256(text.encode()).hexdigest() if text else None,
                periods=dict(develop=DEVELOP,test=TEST,month=MONTH),cost=COST,picks=PICKS,candidates=len(results))
    (home/'frozen.json').write_text(json.dumps(frozen,indent=1),'utf-8')
    return frozen


def load_model(path, fingerprint):
    """LightGBM finds its trees by byte position, so changed line endings would crash it. Only the frozen text is accepted."""
    import lightgbm as lgb
    text=Path(path).read_bytes().decode('utf-8').replace('\r\n','\n')
    if hashlib.sha256(text.encode()).hexdigest()!=fingerprint:
        raise ValueError('The model changed after it was frozen')
    return lgb.Booster(model_str=text)


def open_test(t, root=None):
    """The unseen period, once. A second call returns the first answer."""
    home=folder(root);path=home/'test.json'
    if path.is_file():
        return json.loads(path.read_text('utf-8'))
    frozen=json.loads((home/'frozen.json').read_text('utf-8'));model=None
    if frozen['model']:
        model=load_model(home/'model.txt',frozen['model'])
    d=between(t,TEST);rng=np.random.default_rng(3)
    out=dict(method=frozen['method'],result=measure(d,picks(d,scores(frozen['method'],d,model))),
             top10=measure(d,picks(d,scores(frozen['method'],d,model),10)),
             compare={'Any five liquid shares':measure(d,picks(d,pd.Series(rng.random(len(d)),index=d.index))),
                      'Five biggest gainers at 2:50 PM':measure(d,picks(d,d.chg))})
    path.write_text(json.dumps(out,indent=1),'utf-8')
    return out


def replay(t, score, reasons, finder, version, span=('2026-11-05','2026-12-11')):
    """Give the BTST tab a first month: what the frozen method would have listed, marked as replayed, never as live."""
    from insights.gap_finder import SHOWN, STATE, step
    import shutil
    home=finder.home;(home/'daily').mkdir(parents=True,exist_ok=True)
    for p in (folder()/'daily').glob('*.npz'):
        if not (home/'daily'/p.name).is_file(): shutil.copyfile(p,home/'daily'/p.name)
    d=between(t,span).copy();holidays=finder.holidays()
    for day,g in d.groupby('day'):
        when=date(day//10000,day//100%100,day%100);after=step(when,holidays,1)
        g=g.assign(nights=float(min((after-when).days,5))).set_index(g.id.astype(str))
        free=tradeable(g);s=score(g).where(free).nlargest(SHOWN)
        rows=[dict(rank=k+1,id=i,symbol=str(g.symbol[i]),price=round(float(g.entry[i]),2),score=round(float(s[i]),4),
                   **{c:None if pd.isna(g[c][i]) else round(float(g[c][i]),5) for c in STATE},why=reasons(g.loc[i]),layers=[]) for k,i in enumerate(s.index)]
        keep=g[list(STATE)].astype(float).round(5).assign(price=g.entry.astype(float).round(2))
        finder.write('state-'+when.isoformat()+'.json',{i:[None if pd.isna(v) else v for v in r] for i,r in zip(keep.index,keep.to_numpy().tolist())})
        if not (home/finder.day_file(when)).is_file():
            finder.write(finder.day_file(when),dict(day=when.isoformat(),asof=when.isoformat()+'T14:50:00+05:30',next_day=after.isoformat(),checked=len(g),changed=0,
                                                    version=version,limited=False,replayed=True,rows=rows))
