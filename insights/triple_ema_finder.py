"""Live scan for the Triple EMA swing strategy, beside the existing swing strategies.

Every futures-listed share and index is checked after each hourly candle closes, and on
daily candles in the evening. This layer has its own thread and files, waits while the
five-minute market cycle is working, never places orders, and never changes what the
other swing strategies decide.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import threading
import time

import numpy as np
import pandas as pd

from insights import triple_ema_results as results
from insights.config import IST, backoff
from insights.data_layer.transport import DataError
from insights.files import swap
from insights.gap_finder import minute, step, trading
from insights.gap_study import frame
from insights.strategies import triple_ema as rule

HOUR, DAY = '1H', '1D'
HOLD = {HOUR:105,DAY:60}             # Candles a trade is followed: 15 sessions on hourly charts, about a quarter on daily ones.
RECENT = {HOUR:7,DAY:1}              # A signal is listed as new for one session.
SPAN = {HOUR:170,DAY:900}            # Calendar days of history.
WINDOW = 88                          # Dhan allows 90 days of intraday candles in one request, so two requests cover SPAN.
READY = 2                            # Minutes after a close before its candle is expected.
EVENING = 18*60+20                   # Official daily candles, after the gap-up finder has fetched its own.
BTST = (14*60+46,14*60+58)           # The gap-up list comes first.
PATIENCE = 1500                      # Seconds after which a scan stops waiting for the market cycle. Even the longest cycles leave room for a scan in that time.
KEEP = 500
BARS = 260
log = logging.getLogger(__name__)


def last_hour(now, holidays):
    """Start of the newest hourly candle that should be available."""
    day=now.date()
    if trading(day,holidays):
        for k in range(6,-1,-1):
            end=min(555+60*(k+1),930)
            if minute(now)>=end+READY:
                return stamp(day,555+60*k)
    return stamp(step(day,holidays,-1),915)


def last_day(now, holidays):
    day=now.date()
    return day if trading(day,holidays) and minute(now)>=EVENING else step(day,holidays,-1)


def stamp(day, minutes):
    return pd.Timestamp(day,tz=IST)+pd.Timedelta(minutes=minutes)


def closed_at(when, name):
    return rule.closes_at(pd.DatetimeIndex([when]))[0] if name==HOUR else when.normalize()+pd.Timedelta(hours=15,minutes=30)


def money(v):
    return None if v is None or not np.isfinite(v) else round(float(v),2)


class TripleEma:
    def __init__(self, broker, root, holidays, busy=lambda: False, workers=2):
        self.broker=broker;self.holidays=holidays;self.busy=busy;self.workers=workers
        self.home=Path(root)/'triple_ema'
        self.lock=threading.RLock();self.stop_event=threading.Event();self.thread=None
        self.items=[];self.items_day=None;self.attempts={};self.status='Starts with the next hourly candle'
        saved=self.read('state.json') or {}
        self.state=saved if saved.get('version')==rule.VERSION else dict(version=rule.VERSION,done={},frames={})
        self.records=self.read('signals.json') or {}
        if self.state['done']: self.status='Showing the last saved check. The next one follows the next hourly candle'

    # -------------------------------------------------------------- files

    def path(self, *names):
        path=self.home.joinpath(*names);path.parent.mkdir(parents=True,exist_ok=True)
        return path

    def write(self, name, value):
        path=self.path(name);tmp=path.with_name(path.name+'.tmp')
        tmp.write_text(json.dumps(value,allow_nan=False),'utf-8');swap(tmp,path)

    def read(self, name):
        try:
            return json.loads((self.home/name).read_text('utf-8'))
        except (OSError,ValueError):
            return None

    def candles(self, item, name):
        """Saved candles. Shares and indices can have the same number, so the segment is part of the name."""
        try:
            with np.load(self.home/name/f"{item['segment']}-{item['id']}.npz") as z:
                return pd.DataFrame({k:z[k] for k in ('open','high','low','close','volume')},index=pd.to_datetime(z['time'],unit='s',utc=True).tz_convert(IST))
        except (OSError,ValueError,KeyError):
            return None

    def keep(self, item, name, f):
        path=self.path(name,f"{item['segment']}-{item['id']}.npz");tmp=path.with_suffix('.tmp.npz')
        np.savez_compressed(tmp,time=f.index.tz_convert('UTC').as_unit('s').asi8,**{k:f[k].to_numpy() for k in ('open','high','low','close','volume')});swap(tmp,path)

    # -------------------------------------------------------------- Dhan, read only

    def transport(self):
        wire=getattr(self.broker,'transport',None)
        return wire if wire is not None and self.broker.configured() else None

    def universe(self, day):
        if self.items_day!=day or not self.items:
            found=[x for x in self.broker.instruments() if x.get('kind')=='index' or x.get('kind')=='stock' and x.get('future') and x.get('segment')=='NSE_EQ']
            self.items=[dict(id=str(x['id']),segment=x['segment'],instrument=x['instrument'],symbol=x.get('ticker') or x['symbol'],name=x['symbol'],index=x['kind']=='index')
                        for x in sorted(found,key=lambda x:(x['kind']!='index',x.get('ticker') or x['symbol']))]
            self.items_day=day
        return self.items

    def ask(self, item, name, start, stop):
        body=dict(securityId=item['id'],exchangeSegment=item['segment'],instrument=item['instrument'],oi=False,fromDate=start.isoformat(),toDate=stop.isoformat())
        path='/charts/intraday' if name==HOUR else '/charts/historical'
        body.update({'interval':'60'} if name==HOUR else {'expiryCode':0})
        try:
            return frame(self.transport().request('POST',path,body))
        except DataError as exc:
            if exc.code=='DH-907':                          # Dhan's answer for a period without candles.
                return None
            raise

    def refresh(self, item, name, expected, now):
        """Saved candles brought up to date. Only closed candles are kept."""
        old=self.candles(item,name);today=now.date();start=today-timedelta(days=SPAN[name]);stop=today+timedelta(days=1)
        if old is not None and len(old) and old.index[-1]>=expected and old.index[0]<=stamp(start,0)+pd.Timedelta(days=45):
            return old
        def tidy(f):
            if name==HOUR: return rule.hourly(f,now)
            f=f.set_axis(f.index.normalize());return f[(f.index<=expected)&~f.index.duplicated(keep='last')]
        def whole():
            parts=[];a=start
            while a<stop:
                b=min(a+timedelta(days=WINDOW),stop) if name==HOUR else stop
                p=self.ask(item,name,a,b)
                if p is not None and len(p): parts.append(p)
                a=b
            if not parts: return None
            f=pd.concat(parts);return tidy(f[~f.index.duplicated(keep='last')].sort_index())
        new=None
        if name==HOUR and old is not None and len(old)>rule.WARM and (today-old.index[-1].date()).days<WINDOW-5:
            fresh=self.ask(item,name,old.index[-1].date()-timedelta(days=4),stop)
            if fresh is not None and len(fresh):
                fresh=tidy(fresh);shared=old.index.intersection(fresh.index)
                # After a split or bonus Dhan changes the older prices too, and the whole history is needed again.
                if len(shared) and abs(fresh.close[shared]/old.close[shared]-1).max()<.005:
                    new=pd.concat([old[~old.index.isin(fresh.index)],fresh]).sort_index();new=new[new.index>=stamp(start,0)]
        if new is None: new=whole()
        if new is None or not len(new): return None
        self.keep(item,name,new)
        return new

    def wait_for_cycle(self, until):
        while self.busy() and time.monotonic()<until and not self.stop_event.is_set():
            self.stop_event.wait(.5)

    # -------------------------------------------------------------- one scan

    def scan(self, name, expected, now):
        items=self.universe(now.date());until=time.monotonic()+PATIENCE
        waiting=[];signals=[];moving=[0];short=[];failed=[];late=[];done=[0];lock=threading.Lock();refused=[]
        charts={}
        def one(item):
            if self.stop_event.is_set() or refused:
                return
            self.wait_for_cycle(until)
            try:
                f=self.refresh(item,name,expected,now)
            except DataError as exc:
                with lock:
                    failed.append(item['symbol'])
                    if exc.code in ('AUTH_REJECTED','CONNECTION_UNAVAILABLE','HTTP_429'): refused.append(exc)
                return
            f=f[f.index<=expected] if f is not None else None   # Everyone is judged on the same last candle.
            part=rule.parts(f)[-1] if f is not None and len(f)>1 else None
            with lock:
                done[0]+=1
                if done[0]%20==0: self.status=f"Checking {'hourly' if name==HOUR else 'daily'} candles: {done[0]} of {len(items)}"
            if f is not None and len(f) and f.index[-1]<expected:
                with lock: late.append(item['symbol'])
                return
            if part is None or len(part)<=rule.WARM:
                with lock: short.append(item['symbol'])
                return
            a=[];b=[];m=0
            for side in ('BUY','SELL'):
                for x in rule.setups(part,side):
                    if x['signal'] is not None and x['signal']>=len(part)-HOLD[name]: b.append(self.signal(item,name,part,x))
                    if x['status']=='WAITING':
                        if x['stage']=='BREAK': a.append(self.waiting(item,name,part,x))
                        else: m+=1
            with lock:
                waiting.extend(a);signals.extend(b);moving[0]+=m;charts[item['segment']+'-'+item['id']]=part
        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one,items))
        if self.stop_event.is_set():
            return False
        if refused:
            raise refused[0]
        if len(late)+len(failed)>len(items)*.1:
            self.status='Waiting for Dhan to publish the last candle';return False
        with self.lock:
            self.remember(name,signals,charts,now)
            self.state['frames'][name]=dict(asof=closed_at(expected,name).isoformat(),checked=len(charts),listed=len(items),moving=moving[0],waiting_count=len(waiting),too_new=len(short),
                missing=sorted(failed+late),scanned_at=now.isoformat(),waiting=sorted(waiting,key=lambda r:(-r['closes'],abs(r['distance'])))[:60])
            self.state['done'][name]=expected.isoformat();self.write('state.json',self.state)
            self.status=f"Checked {len(charts)} shares and indices on the {'hourly candle that closed at '+format(closed_at(expected,name),'%H:%M on %d %b') if name==HOUR else 'daily candle of '+format(expected,'%d %b')}"
        return True

    def about(self, item, name, x):
        return dict(id=item['id'],segment=item['segment'],symbol=item['symbol'],name=item['name'],index=item['index'],frame=name,side=x['side'],
                    squeeze=x['squeeze'],retested=x['retested'],level=money(x['level']),swing=money(x['swing']))

    def waiting(self, item, name, f, x):
        last=float(f.close.iloc[-1]);sign=1 if x['side']=='BUY' else -1
        return dict(self.about(item,name,x),price=money(last),closes=x['closes'],stop=money(x['stop']),crossed_at=f.index[x['cross']].isoformat(),retested_at=f.index[x['touch']].isoformat(),
                    distance=round(sign*(x['level']/last-1),5),risk_pct=round(sign*(x['level']-x['stop'])/x['level'],5))

    def signal(self, item, name, f, x):
        when=f.index[x['signal']]
        return dict(self.about(item,name,x),key=f"{name}:{item['segment']}-{item['id']}:{x['side']}:{when.isoformat()}",bar=when.isoformat(),at=closed_at(when,name).isoformat(),
                    entry=money(x['entry']),stop=money(x['stop']),first=money(x['first']),full=money(x['full']),risk_pct=round(x['risk_pct'],5),suitable=x['suitable'],
                    crossed_at=f.index[x['cross']].isoformat(),retested_at=f.index[x['touch']].isoformat())

    def remember(self, name, signals, charts, now):
        """Signals are written down once, when first seen, and then only followed."""
        for s in signals:
            if s['key'] not in self.records:
                seen=(now-datetime.fromisoformat(s['at'])).total_seconds()
                # A live record must have been on screen before the next candle had gone far, or before the next session for daily signals.
                live=seen<=(2*3600 if name==HOUR else 17*3600)
                self.records[s['key']]=dict(s,seen_at=now.isoformat(),live=bool(live),fill=None,options={},state='NEW')
        for r in self.records.values():
            f=charts.get(r['segment']+'-'+r['id'])
            if r['frame']==name and r['state']!='CLOSED' and f is not None:
                self.follow(r,f)
        order=sorted(self.records.values(),key=lambda r:r['at'])
        self.records={r['key']:r for r in order if r['state']!='CLOSED' or r in order[-KEEP:]}
        self.write('signals.json',self.records)

    def follow(self, r, f):
        bar=pd.Timestamp(r['bar'])
        if bar not in f.index:
            r.update(state='CLOSED',note='The price history changed; this signal can no longer be followed');return
        i=f.index.get_loc(bar);ratio=float(f.close.iloc[i])/r['entry']
        if abs(ratio-1)>.005:                               # A split or bonus since the signal: move the levels with it.
            for k in ('entry','stop','first','full','level','swing','fill'):
                if r.get(k) is not None: r[k]=money(r[k]*ratio)
        last=float(f.close.iloc[-1]);age=len(f)-1-i;r.update(price=money(last),age=age)
        if not age:
            return
        sign=1 if r['side']=='BUY' else -1
        if r['fill'] is None:
            r['fill']=money(f.open.iloc[i+1])
        risk=sign*(r['fill']-r['stop'])
        if risk<=0:
            r.update(state='CLOSED',note='The next candle opened beyond the stop; no trade');return
        r.update(fill_first=money(r['fill']+sign*rule.FIRST*risk),fill_full=money(r['fill']+sign*rule.FULL*risk))
        for k in ('A','B','C'):
            x=rule.follow(f,r['side'],i+1,r['fill'],r['stop'],k,HOLD[r['frame']])
            r['options'][k]=dict(open=x['open'],r=round(x['r'],2),why=x['why'],at=f.index[x['at']].isoformat(),first=x['first'],
                                 stop=money(x.get('stop_now')),mid=money(x.get('mid')),exit=money(x['exit']))
        busy=[o for o in r['options'].values() if o['open']]
        r['reached_first']=any(o['first'] for o in r['options'].values())
        r['state']='NEW' if busy and age<=RECENT[r['frame']] and not r['reached_first'] else 'RUNNING' if busy else 'CLOSED'

    # -------------------------------------------------------------- clock

    def tick(self, now):
        now=now.astimezone(IST);holidays=self.holidays()
        if holidays is None:
            self.status='NSE\'s holiday list for this year is not here yet; the app asks again every hour';return None
        if self.transport() is None:
            self.status='Dhan is not configured';return None
        if trading(now.date(),holidays) and BTST[0]<=minute(now)<BTST[1]:
            return None
        for name,expected in ((HOUR,last_hour(now,holidays)),(DAY,pd.Timestamp(last_day(now,holidays),tz=IST))):
            if self.state['done'].get(name)==expected.isoformat():
                continue
            last=self.attempts.get(name)
            if last and last[0]==expected and 0<=(now-last[1]).total_seconds()<(120 if name==HOUR else 900):
                continue
            self.attempts[name]=(expected,now)
            self.scan(name,expected,now)
            return name
        return None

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
                        log.warning('Triple EMA delayed (%s), %d in a row',type(exc).__name__,fails)
                self.stop_event.wait(backoff(5,fails))
        self.thread=threading.Thread(target=loop,name='TripleEma',daemon=True);self.thread.start()

    def stop(self):
        self.stop_event.set()

    # -------------------------------------------------------------- screen

    def view(self, now):
        with self.lock:
            rows,frames=json.loads(json.dumps([sorted(self.records.values(),key=lambda r:r['at'],reverse=True),self.state['frames']]))
        live=[r for r in rows if r['live']];tally={}
        for k in ('A','B','C'):
            ended=[r['options'][k]['r'] for r in live if r['options'].get(k) and not r['options'][k]['open']]
            tally[k]=dict(closed=len(ended),won=sum(v>0 for v in ended),average=round(float(np.mean(ended)),2) if ended else None)
        since=(now.astimezone(IST)-timedelta(days=21)).isoformat()
        return dict(status=self.status,frames=frames,new=[r for r in rows if r['state']=='NEW'],running=[r for r in rows if r['state']=='RUNNING'],
                    closed=[r for r in rows if r['state']=='CLOSED' and r['at']>=since][:40],live=dict(signals=len(live),options=tally),
                    exits=rule.EXITS,tested=results.TESTED,version=rule.VERSION)

    def chart(self, segment, number, name):
        """Candles, the three EMAs and the newest setup for one share, as the scan sees them."""
        item=next((x for x in self.items if x['segment']==segment and x['id']==number),None) or dict(segment=segment,id=number)
        f=self.candles(item,name)
        if f is None or len(f)<2:
            return None
        part=rule.parts(f)[-1];e=rule.lines(part);tail=part.iloc[-BARS:];first=len(part)-len(tail);epoch=tail.index.tz_convert('UTC').as_unit('s').asi8
        found=[x for side in ('BUY','SELL') for x in rule.setups(part,side) if x['stage']!='MOVE' and x['touch'] is not None and x['status'] in ('WAITING','SIGNAL')]
        marks=[]
        for x in found:
            for k,text in (('cross','30 EMA crosses'),('touch','Retest'),('signal','Entry signal')):
                if x[k] is not None and x[k]>=first: marks.append(dict(time=int(epoch[x[k]-first]),side=x['side'],text=text))
        newest=max(found,key=lambda x:x['touch'],default=None)
        return dict(frame=name,candles=[dict(time=int(t),open=r[0],high=r[1],low=r[2],close=r[3]) for t,r in zip(epoch,tail[['open','high','low','close']].round(2).to_numpy().tolist())],
                    ema={str(n):[dict(time=int(t),value=round(float(v),2)) for t,v in zip(epoch,e[n][first:])] for n in (rule.FAST,rule.MID,rule.SLOW)},marks=marks,
                    setup={k:(money(newest[k]) if k!='side' and k!='status' else newest[k]) for k in ('side','status','level','stop','entry','first','full') if newest.get(k) is not None} if newest else None)