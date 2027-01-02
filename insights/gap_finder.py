"""Tonight's likely gap-ups, listed before 3 PM, beside the existing BTST strategies.

This layer has its own thread, its own files and its own few requests. It reads the
market, never places orders, and never changes what the other BTST strategies decide.

  evening        load daily history of NSE shares, record the ten biggest gainers and how the last list opened
  12:00, 13:50   remember prices (the list needs to know how the afternoon went)
  14:50          rank every liquid share and publish the list
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import sqlite3
import threading
from contextlib import closing
import io

import numpy as np
import pandas as pd

from insights import gap_rule, gap_study as study
from insights.config import IST, backoff
from insights.data_layer.transport import DataError
from insights.files import swap
from insights.exchange_calendar import session_kind, special_sessions

NOON, HOUR, DECIDE, TOO_LATE, EVENING = 12*60, 13*60+50, 14*60+50, 15*60+15, 18*60
WINDOW = 5                   # Minutes in which a remembered price still belongs to its time.
BATCH = 1000                 # Dhan's limit for one quote request.
SHOWN = 10
SESSIONS = 23                # About one month.
KEEP_DAYS = 45
STATE = ('chg','range_pos','vs_vwap','last_hour','rvol','off_20h','ret5')
HISTORY_DAYS = 420
MIN_PRICE = 20.
QUIET = .4                   # Share of the minimum turnover below which a nightly refresh is pointless.
PROBES = ('RELIANCE','HDFCBANK','ICICIBANK')
log = logging.getLogger(__name__)


def minute(now):
    return now.hour*60+now.minute


def trading(day, holidays):
    return session_kind(day,holidays,special_sessions()) in ('REGULAR','FULL')


def step(day, holidays, direction):
    for _ in range(20):
        day+=timedelta(days=direction)
        if trading(day,holidays):
            return day
    raise ValueError('No trading day found near '+day.isoformat())


def prepare(daily, day):
    """One share's history as it stood before `day` opened, using the study's own function."""
    d=daily[daily.index<day]
    if len(d)<121:
        return None
    row=study.history_features(pd.concat([d,pd.DataFrame([[np.nan]*5],columns=d.columns,index=[day])])).iloc[-1]
    return row.to_dict()


def features(base, quotes, snaps, nights):
    """The same measurements as the study, from one quote batch."""
    x=base.join(quotes,how='inner')
    x['noon']=snaps.get(NOON,pd.Series(dtype=float)).reindex(x.index)
    x['hour_ago']=snaps.get(HOUR,pd.Series(dtype=float)).reindex(x.index)
    f=study.snapshot_features(x)
    f['breadth']=float((f.chg>0).mean())
    f['rel_chg']=f.chg-f.chg.median()
    f['nights']=float(min(nights,5))
    return x,f.assign(day='today')


class GapFinder:
    def __init__(self, broker, root, holidays, workers=2):
        self.broker=broker;self.holidays=holidays;self.workers=workers
        self.home=Path(root)/'gap_finder'
        self.lock=threading.RLock();self.stop_event=threading.Event();self.thread=None
        self.base=None;self.base_day=None;self.names={};self.snaps={};self.snap_day=None
        self.status='Starts with the next market session';self.attempts={}

    # -------------------------------------------------------------- files

    def path(self, name):
        self.home.mkdir(parents=True,exist_ok=True)
        return self.home/name

    def write(self, name, value):
        path=self.path(name);tmp=path.with_name(path.name+'.tmp')
        tmp.write_text(json.dumps(value,allow_nan=False),'utf-8');swap(tmp,path)

    def read(self, name):
        try:
            return json.loads((self.home/name).read_text('utf-8'))
        except (OSError,ValueError):
            return None

    def day_file(self, day):
        return 'day-'+(day if isinstance(day,str) else day.isoformat())+'.json'

    # -------------------------------------------------------------- Dhan, read only

    def transport(self):
        wire=getattr(self.broker,'transport',None)
        return wire if wire is not None and self.broker.configured() else None

    def shares(self):
        path=getattr(getattr(self.broker,'master',None),'path',None) or self.home.parent/'dhan_data.sqlite'
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
            master=pd.read_csv(io.BytesIO(db.execute('SELECT csv FROM instrument_master WHERE id=1').fetchone()[0]),dtype=str,low_memory=False,
                               usecols=['EXCH_ID','SEGMENT','SECURITY_ID','ISIN','INSTRUMENT','UNDERLYING_SYMBOL','SYMBOL_NAME','SERIES','ASM_GSM_FLAG'])
        return study.company_shares(master)

    def quotes(self, ids):
        out={}
        for a in range(0,len(ids),BATCH):
            raw=self.transport().request('POST','/marketfeed/quote',{'NSE_EQ':[int(i) for i in ids[a:a+BATCH]]})
            part=(raw.get('data') or {}).get('NSE_EQ') or {}
            for key,q in part.items():
                try:
                    o=q['ohlc'];row=dict(last=q['last_price'],day_open=o['open'],high=o['high'],low=o['low'],volume=q['volume'],vwap=q['average_price'],
                                         shown_close=o['close'],upper=q.get('upper_circuit_limit') or 0)
                    row={k:float(v) for k,v in row.items()}
                except (KeyError,TypeError,ValueError):
                    continue
                if min(row['last'],row['day_open'],row['high'],row['low'],row['vwap'],row['volume'])>0:
                    out[str(key)]=row
        return pd.DataFrame.from_dict(out,orient='index',dtype=float)

    # -------------------------------------------------------------- the jobs

    def load_history(self, day, stop=lambda: False):
        """Daily candles for every ordinary NSE share, refreshed once per session."""
        before=step(day,self.holidays(),-1).isoformat()
        folder=self.home/'daily';folder.mkdir(parents=True,exist_ok=True)
        shares=self.shares();start=(day-timedelta(days=HISTORY_DAYS)).isoformat()
        wire=self.transport();rows={};recent={};late=[0];lock=threading.Lock();weeks=(day-timedelta(days=14)).isoformat()
        def one(x):
            if stop():
                return
            path=folder/(x['id']+'.npz');daily=None
            if path.is_file():
                try:
                    with np.load(path) as z: daily=pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=z['day'])
                except (OSError,ValueError,KeyError):
                    daily=None
            if daily is not None and len(daily)>=20 and weeks<=daily.index[-1]<before and float((daily.close*daily.volume).tail(20).median())<study.MIN_TURNOVER*QUIET:
                return                                  # Far too little trading to qualify. Look again in two weeks.
            if daily is None or daily.index[-1]<before:
                try:
                    f=study.ask(wire,'/charts/historical',x,start,day.isoformat(),expiryCode=0)
                except DataError as exc:
                    if exc.code in ('AUTH_REJECTED','CONNECTION_UNAVAILABLE'):
                        raise
                    return
                if f is None or not len(f):
                    return
                f.index=f.index.strftime('%Y-%m-%d');daily=f[f.index<day.isoformat()]
                if len(daily) and daily.index[-1]<before:
                    # Dhan publishes late in the evening; NSE's own end-of-day file gives the same candle earlier.
                    try:
                        from insights import official_close
                        bar=official_close.bar_for(date.fromisoformat(before),x['symbol'],float(daily.close.iloc[-1]))
                    except Exception:
                        bar=None
                    if bar:
                        daily=pd.concat([daily,pd.DataFrame([{k:bar[k] for k in daily.columns if k in bar}],index=[before])])
                tmp=path.with_suffix('.tmp.npz')
                np.savez_compressed(tmp,day=np.asarray(daily.index,dtype='U10'),**{k:daily[k].to_numpy() for k in daily});swap(tmp,path)
            if not len(daily):
                return
            if daily.index[-1]<before:
                with lock: late[0]+=1
                return                                  # Did not trade, or Dhan has not published the session yet.
            value=(daily.close*daily.volume).rolling(20).median().shift(1)
            with lock: recent[x['id']]=daily[['open','high','close']].assign(turnover=value).tail(SESSIONS+4)
            row=prepare(daily,day.isoformat())
            if row and row['turnover20']>=study.MIN_TURNOVER and row['prev_close']>=MIN_PRICE and np.isfinite(row['high250']):
                with lock: rows[x['id']]=row
        # Three large shares show whether Dhan has published the session, before asking for all of them.
        first=sorted(shares,key=lambda x:x['symbol'] not in PROBES)[:len(PROBES)]
        for x in first:
            one(x)
        if late[0]==len(first):
            self.status='Waiting for Dhan to publish the last session'
            return False
        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one,[x for x in shares if x not in first]))
        if stop():
            return False
        if late[0]>len(shares)*.25 or not rows:
            self.status='Waiting for Dhan to publish the last session'
            return False
        with self.lock:
            self.base=pd.DataFrame.from_dict(rows,orient='index',dtype=float);self.base_day=day
            self.names={x['id']:x['symbol'] for x in shares}
            self.record(recent)
            self.status=f'Ready: {len(rows)} liquid shares prepared for {day:%d %b %Y}'
        return True

    def remember(self, now, slot):
        q=self.quotes(list(self.base.index))
        if not len(q):
            raise DataError('Empty quote batch')
        with self.lock:
            self.snaps[slot]=q['last']
        self.write('prices.json',dict(day=now.date().isoformat(),slots={str(k):v.to_dict() for k,v in self.snaps.items()}))

    def restore(self, day):
        saved=self.read('prices.json') or {}
        self.snaps={int(k):pd.Series(v,dtype=float) for k,v in saved.get('slots',{}).items()} if saved.get('day')==day.isoformat() else {}
        self.snap_day=day

    def fill(self, x, day):
        """Read the missing noon and 13:50 prices for a few shares when the app was not running then."""
        def one(i):
            try:
                f=study.ask(self.transport(),'/charts/intraday',dict(id=i),day.isoformat(),(day+timedelta(days=1)).isoformat(),interval='5')
            except DataError:
                return
            if f is None:
                return
            m=np.asarray(f.index.hour*60+f.index.minute);same=np.asarray([d==day for d in f.index.date])
            for slot in (NOON,HOUR):
                c=f.close[same&(m<slot)&(m>=study.OPEN)]
                if len(c):
                    with self.lock: self.snaps.setdefault(slot,pd.Series(dtype=float)).loc[i]=float(c.iloc[-1])
        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one,x))

    def decide(self, now):
        day=now.date();holidays=self.holidays()
        nights=(step(day,holidays,1)-day).days
        q=self.quotes(list(self.base.index))
        if len(q)<len(self.base)*.5:
            raise DataError('Incomplete quote batch')
        shown=q.shown_close.reindex(self.base.index)
        changed=(shown>0)&((shown/self.base.prev_close-1).abs()>.005)
        if changed.mean()>.2:                            # Not a fifth of the market at once: the quote field means something else now.
            log.warning('Gap finder: previous close in quotes does not match history; skipped that check')
            changed[:]=False
        base=self.base[~changed]                         # A bonus, split or dividend today: old prices no longer compare.
        x,f=features(base,q,self.snaps,nights)
        late=[s for s in (NOON,HOUR) if s not in self.snaps or x.index.isin(self.snaps[s].index).mean()<.9]
        if late:
            first=gap_rule.score(f).where((x.upper<=0)|(x['last']<x.upper*.9995)).nlargest(60)
            self.fill(list(first.index),day);x,f=features(base,q,self.snaps,nights)
        # Every share still takes part in the comparison; only the fully measured ones can be listed.
        score=gap_rule.score(f)
        if late:
            score=score.where(f.index.isin(first.index))
        free=(x.upper<=0)|(x['last']<x.upper*.9995)      # At the upper circuit nobody is selling.
        best=score.where(free).dropna().sort_values(ascending=False).head(SHOWN)
        rows=[dict(rank=k+1,id=i,symbol=self.names.get(i,i),price=round(float(x['last'][i]),2),score=round(float(best[i]),4),
                   **{key:None if pd.isna(f[key][i]) else round(float(f[key][i]),5) for key in ('chg','range_pos','vs_vwap','last_hour','rvol','off_20h','off_250h','ret5','ret20','gap_today')},
                   why=gap_rule.reasons(f.loc[i]),layers=self.layers(i,q.loc[i],day)) for k,i in enumerate(best.index)]
        payload=dict(day=day.isoformat(),asof=now.isoformat(),next_day=step(day,holidays,1).isoformat(),checked=len(x),changed=int(changed.sum()),
                     version=gap_rule.VERSION,limited=bool(late),rows=rows)
        keep=f[list(STATE)].round(5).assign(price=x['last'].round(2))
        self.write('state-'+day.isoformat()+'.json',{i:[None if pd.isna(v) else v for v in r] for i,r in zip(keep.index,keep.to_numpy().tolist())})
        self.write(self.day_file(day),payload)
        self.status=f'List ready at {now:%H:%M:%S}. {len(x)} liquid shares ranked'
        return payload

    def layers(self, share, quote, day):
        """Traps and strong levels on the daily chart, with today as it stands."""
        from insights.ai_dashboard import traps
        try:
            with np.load(self.home/'daily'/(share+'.npz')) as z:
                d=pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.DatetimeIndex(z['day']).tz_localize(IST))
            d.loc[pd.Timestamp(day,tz=IST)]=[quote.day_open,quote.high,quote.low,quote['last'],quote.volume]
            bars=[type('Bar',(),dict(time=t,open=r[0],high=r[1],low=r[2],close=r[3],volume=r[4])) for t,r in zip(d.index[-320:],d.to_numpy()[-320:])]
            return traps.notes([dict(layers=traps.layer(bars,'daily'))],'BUY')
        except (OSError,ValueError,KeyError):
            return []

    def record(self, recent):
        """Each recent session's ten biggest gainers, and how every earlier list opened. Official daily prices."""
        frames={k:pd.DataFrame({i:d[k] for i,d in recent.items()}).sort_index() for k in ('open','high','close','turnover')}
        close=frames['close'];holidays=self.holidays()
        full=(close.notna().mean(axis=1)>.5)&np.array([trading(date.fromisoformat(d),holidays) for d in close.index])    # Not the one-hour Diwali session.
        close,opened,high,turnover=(frames[k][full] for k in ('close','open','high','turnover'))
        days=list(close.index);out=[]
        for before,day in list(zip(days,days[1:]))[-SESSIONS:]:
            gain=close.loc[day]/close.loc[before]-1;gap=opened.loc[day]/close.loc[before]-1
            state=self.read('state-'+before+'.json') or {};listing=self.read(self.day_file(before))
            ranks={r['id']:r['rank'] for r in listing['rows']} if listing else {}
            # Liquid on the afternoon before, when the list would have been made. Not judged by what happened later.
            top=gain[(gain.abs()<.35)&(turnover.loc[before]>=study.MIN_TURNOVER)&(close.loc[before]>=MIN_PRICE)].nlargest(SHOWN)
            out.append(dict(day=day,before=before,had_list=listing is not None,replayed=bool(listing and listing.get('replayed')),gainers=[
                dict(place=k+1,id=i,symbol=self.names.get(i,i),gain=round(float(v),5),gap=round(float(gap[i]),5),
                     before=dict(zip(STATE,state[i])) if i in state else None,listed=ranks.get(i)) for k,(i,v) in enumerate(top.items())]))
            if listing and not listing.get('settled') and listing['next_day']==day:
                for r in listing['rows']:
                    if r['id'] in close and np.isfinite(opened.loc[day,r['id']]):
                        r.update(opened=round(float(opened.loc[day,r['id']]/r['price']-1),5),reached=round(float(high.loc[day,r['id']]/r['price']-1),5),
                                 closed=round(float(close.loc[day,r['id']]/r['price']-1),5))
                others=pd.Series({i:opened.loc[day,i]/v[-1]-1 for i,v in state.items() if i in opened and v[-1]}).dropna()
                others=others[others.abs()<.21]          # From the same 3 PM price as the list.
                listing.update(settled=day,others_opened=round(float(others.mean()),5) if len(others) else None)
                self.write(self.day_file(before),listing)
        self.write('month.json',out)
        for kind in ('day-*.json','state-*.json'):
            for p in sorted(self.home.glob(kind))[:-KEEP_DAYS]:
                p.unlink()

    # -------------------------------------------------------------- clock

    def tick(self, now):
        now=now.astimezone(IST);holidays=self.holidays()
        if holidays is None:
            self.status='NSE\'s holiday list for this year is not here yet; the app asks again every hour';return None
        if self.transport() is None:
            self.status='Dhan is not configured';return None
        today=now.date();m=minute(now);open_today=trading(today,holidays)
        target=today if open_today and m<EVENING else step(today,holidays,1)
        if self.snap_day!=today:
            self.restore(today)
        if self.base_day!=target:
            if open_today and EVENING>m>=DECIDE-15:
                self.status='Not ready today: start the app before 2:30 PM so it can load price history';return None
            return self.once(now,'history',target,900,lambda: self.load_history(target,self.stop_event.is_set))
        if not open_today or self.base_day!=today:
            return None
        for slot in (NOON,HOUR):
            if slot<=m<slot+WINDOW and slot not in self.snaps:
                return self.once(now,slot,today,20,lambda: self.remember(now,slot))
        if DECIDE<=m<TOO_LATE and not (self.home/self.day_file(today)).is_file():
            return self.once(now,'list',today,20,lambda: self.decide(now))
        return None

    def once(self, now, name, day, wait, job):
        """Run a job; after a failure, wait before trying again."""
        last=self.attempts.get((name,day))
        if last and (now-last).total_seconds()<wait:
            return None
        self.attempts={k:v for k,v in self.attempts.items() if k[1]>=day};self.attempts[name,day]=now
        job()
        return name

    def start(self):
        if self.thread:
            return
        def loop():
            fails=0
            while not self.stop_event.is_set():
                try:
                    self.tick(datetime.now(IST));fails=0
                except Exception as exc:
                    fails+=1
                    self.status='Delayed: '+(str(exc)[:120] if isinstance(exc,DataError) else type(exc).__name__)
                    if fails==1 or fails%20==0:
                        log.warning('Gap finder delayed (%s), %d in a row',type(exc).__name__,fails)
                self.stop_event.wait(backoff(3,fails))
        self.thread=threading.Thread(target=loop,name='GapFinder',daemon=True);self.thread.start()

    def stop(self):
        self.stop_event.set()

    # -------------------------------------------------------------- screen

    def view(self, now):
        today=now.astimezone(IST).date().isoformat()
        lists=[x for p in sorted(self.home.glob('day-*.json'),reverse=True) if (x:=self.read(p.name))] if self.home.is_dir() else []
        def results(replayed):
            done=[x for x in lists if x.get('settled') and bool(x.get('replayed'))==replayed]
            moves=[r['opened'] for x in done for r in x['rows'] if r.get('opened') is not None]
            others=[x['others_opened'] for x in done if x.get('others_opened') is not None]
            return dict(lists=len(done),shares=len(moves),opened_up=sum(v>0 for v in moves),opened_2=sum(v>=.02 for v in moves),
                        average=round(float(np.mean(moves)),5) if moves else None,others=round(float(np.mean(others)),5) if others else None)
        return dict(status=self.status,current=next((x for x in lists if x['next_day']>=today and not x.get('replayed')),None),
                    previous=next((x for x in lists if x.get('settled')),None),live=results(False),replay=results(True),
                    days=(self.read('month.json') or [])[::-1],findings=gap_rule.FINDINGS,findings_period=gap_rule.FINDINGS_PERIOD,tested=gap_rule.TESTED,rule=gap_rule.DESCRIPTION,version=gap_rule.VERSION)

    def mark(self, data, now):
        """Note on an existing BTST candidate that is also on today's list. The candidate itself is unchanged."""
        today=now.astimezone(IST).date().isoformat();files=sorted(self.home.glob('day-*.json'))[-1:] if self.home.is_dir() else []
        latest=self.read(files[0].name) if files else None
        # The latest list belongs to its own day and to the closed days before the next session.
        fresh=latest and not latest.get('replayed') and (latest['day']==today or latest['day']<today<latest['next_day'])
        ranks={r['id']:r['rank'] for r in latest['rows']} if fresh else {}
        if not ranks:
            return data
        rows=[dict(r,gap_rank=ranks[str(r.get('instrument_id'))]) if str(r.get('instrument_id')) in ranks else r for r in data.get('candidates',[])]
        return dict(data,candidates=rows)
