"""Breakout, trap check, retest, then entry. One chart of five-minute candles in, dated setups out.

A level is a price many traders watch: the previous day's high or low, the five-day high or low, the opening range,
or a price where the market has turned several times. Three things are looked for around each level:

  BREAK    price closes beyond the level, comes back to it, holds it, and a candle closes in the breakout's direction.
  TRAP     the breakout fails: price closes back inside within three candles. The trade is the other way, after price
           comes back to the level from inside and is turned away.
  TREND    no level: the averages are in order, price pulls back to the 20 EMA, and a candle closes past the last one.

Every decision uses completed candles only. Adding later candles never changes an earlier setup.
"""
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

VERSION = 'break-retest-1'
BEYOND = .10        # A close this far past a level, in ATR, is a break. Less is noise.
NEAR = .30          # A retest comes at least this close to the level, in ATR.
FAIL = .30          # A close this far back inside ends the setup.
TRAP_BARS = 3       # A breakout that fails this fast trapped the traders who followed it.
WAIT_BARS = 18      # Ninety minutes for the retest and its confirmation.
PAD = .10           # The stop goes this far past the swing, in ATR.
RISK = (.5, 3.)     # Stop distance in ATR. Closer is noise, further is too late.
T1, T2 = 1.5, 2.5
MERGE = .35         # Levels closer than this, in ATR, are one level.
PER_LEVEL = 2
KINDS = ('BREAK','TRAP')
ORDER = dict(TRAP=0,BREAK=1,TREND=2)          # A failed breakout is also a break the other way. The trap says more and has the safer stop.
NAMES = dict(BREAK='Breakout and retest',TRAP='Trap reversal after retest',TREND='Trend pullback')


def fifteen(f, opens=555):
    """Five-minute candles joined into fifteen-minute ones on the session's own grid. The last one may still be forming."""
    if not len(f): return f
    m=np.asarray(f.index.hour*60+f.index.minute);f=f[m>=opens];m=m[m>=opens]
    key=np.asarray(f.index.year*10000+f.index.month*100+f.index.day)*1000+(m-opens)//15
    first=np.flatnonzero(np.r_[True,key[1:]!=key[:-1]]);last=np.r_[first[1:],len(f)]-1
    at=f.index[first]-pd.to_timedelta((m[first]-opens)%15,unit='min')
    return pd.DataFrame(dict(open=f.open.to_numpy()[first],high=np.maximum.reduceat(f.high.to_numpy(),first),low=np.minimum.reduceat(f.low.to_numpy(),first),
                             close=f.close.to_numpy()[last],volume=np.add.reduceat(f.volume.to_numpy(),first)),index=at)


@dataclass(frozen=True)
class Session:
    """Minutes after midnight. Entries stop early enough for a trade to work before its exit."""
    opens: int = 555
    closes: int = 930
    last_entry: int = 14*60+30
    exit: int = 15*60+10
    range_bars: int = 3
    step: int = 5
    floor: float = 0.    # Smallest stop, as a share of the price. An option's costs swallow a smaller one.

    def slow(self):
        """The same session on fifteen-minute candles."""
        return replace(self,step=15,range_bars=2)


CASH = Session(floor=.0035)                     # Indices.
SHARE = Session(floor=.0075)                    # Share options cost more to trade, so their stops must be wider.
MCX = Session(opens=540,closes=23*60+30,last_entry=22*60+15,exit=23*60+10,range_bars=6,floor=.0035)


class Chart:
    """Arrays shared by every level of one instrument."""
    def __init__(self, f, session=CASH):
        m=np.asarray(f.index.hour*60+f.index.minute);f=f[(m>=session.opens)&(m+session.step<=session.closes)]
        self.f=f;self.session=session;self.index=f.index
        self.o,self.h,self.l,self.c,self.v=(f[k].to_numpy(float) for k in ('open','high','low','close','volume'))
        self.minute=np.asarray(f.index.hour*60+f.index.minute)
        day=np.asarray(f.index.year*10000+f.index.month*100+f.index.day)
        self.starts=np.flatnonzero(np.r_[True,day[1:]!=day[:-1]]) if len(f) else np.array([],int)
        self.ends=np.r_[self.starts[1:],len(f)] if len(f) else self.starts
        self.days=day[self.starts] if len(f) else day
        prev=np.r_[np.nan,self.c[:-1]]
        tr=np.fmax(self.h-self.l,np.fmax(abs(self.h-prev),abs(self.l-prev)))
        # An overnight gap is not five-minute noise.
        if len(f): tr[self.starts]=(self.h-self.l)[self.starts]
        self.atr=pd.Series(tr).rolling(14,min_periods=14).mean().to_numpy()
        close=pd.Series(self.c);line=lambda n: close.ewm(span=n,adjust=False).mean().to_numpy()
        self.e20,self.e50,self.e60,self.e150=(line(n) for n in (20,50,60,150))
        usual=pd.Series(self.v).rolling(20,min_periods=10).median().shift(1).to_numpy()
        with np.errstate(divide='ignore',invalid='ignore'):
            self.rvol=np.where(usual>0,self.v/usual,np.nan)
        self.vwap=np.full(len(f),np.nan);self.move=np.full(len(f),np.nan)
        for k,(a,b) in enumerate(zip(self.starts,self.ends)):
            with np.errstate(divide='ignore',invalid='ignore'):
                self.vwap[a:b]=np.cumsum(self.c[a:b]*self.v[a:b])/np.cumsum(self.v[a:b])
            if k: self.move[a:b]=self.c[a:b]/self.c[a-1]-1       # Since the previous session's last close.

    def fifteen(self, stop, bars=520):
        """Fifteen-minute candles of the sessions before `stop`, for repeatedly tested prices."""
        a=max(0,stop-bars*15//self.session.step);g=self.f.iloc[a:stop]
        if not len(g): return g
        slot=(self.minute[a:stop]-self.session.opens)//15
        key=np.asarray(g.index.normalize().asi8)+slot
        first=np.flatnonzero(np.r_[True,key[1:]!=key[:-1]])
        out=pd.DataFrame(dict(open=self.o[a:stop][first],high=np.maximum.reduceat(self.h[a:stop],first),low=np.minimum.reduceat(self.l[a:stop],first),
                              close=self.c[a:stop][np.r_[first[1:],len(g)]-1],volume=np.add.reduceat(self.v[a:stop],first)),index=g.index[first])
        return out


def levels(x, k, tested):
    """Prices to watch on day number `k`, each with the candle from which it is known."""
    s=x.starts[k];e=x.ends[k];out=[]
    if k==0: return []
    unit=x.atr[s-1]
    if not np.isfinite(unit) or unit<=0: return []
    a,b=x.starts[k-1],x.ends[k-1]
    out+=[(float(x.h[a:b].max()),'Previous day high',s,3),(float(x.l[a:b].min()),'Previous day low',s,3)]
    if k>=5:
        a=x.starts[k-5]
        out+=[(float(x.h[a:s].max()),'Five-day high',s,4),(float(x.l[a:s].min()),'Five-day low',s,4)]
    out+=[(t['price'],f"Tested {t['touches']} times",s,2) for t in tested]
    n=x.session.range_bars
    if e-s>n:
        out+=[(float(x.h[s:s+n].max()),'Opening range high',s+n,2),(float(x.l[s:s+n].min()),'Opening range low',s+n,2)]
    merged=[]
    # Levels known from the open are merged on their own. A later level must not change them after the fact.
    for price,name,start,weight in sorted(out,key=lambda v:(v[2],v[0],v[1])):
        last=merged[-1] if merged else None
        if last and start==last['start'] and price-last['price']<=MERGE*unit:
            last['names'].append(name)
            if weight>last['weight']: last.update(price=price,weight=weight)
        else: merged.append(dict(price=price,names=[name],start=start,weight=weight))
    return sorted(merged,key=lambda v:(v['price'],v['start']))


class Side:
    """The same chart, upside down for falling markets, so each rule is written once."""
    def __init__(self, x, up):
        self.sign=1 if up else -1
        if up: self.o,self.h,self.l,self.c=x.o,x.h,x.l,x.c
        else: self.o,self.h,self.l,self.c=-x.o,-x.l,-x.h,-x.c
        self.atr=x.atr;self.e20,self.e50,self.e60,self.e150=(self.sign*v for v in (x.e20,x.e50,x.e60,x.e150))


def confirms(d, i):
    """A candle that closes in the trade's direction: past the one before it, or a strong turn within itself."""
    span=d.h[i]-d.l[i]
    return d.c[i]>d.o[i] and (d.c[i]>d.h[i-1] or (span>0 and (d.c[i]-d.l[i])/span>=.7 and d.c[i]>d.c[i-1]))


def walk(x, d, level, s, e):
    """Every break of one level in one direction during candles s..e-1, followed to its end."""
    L=d.sign*level['price'];out=[];i=max(s,level['start']);found=0
    while i<e and found<PER_LEVEL:
        a=d.atr[i-1] if i else np.nan
        if not (np.isfinite(a) and a>0 and d.c[i]>L+BEYOND*a and (i==0 or d.c[i-1]<=L+BEYOND*a)):
            i+=1;continue
        b=i;touch=None;done=None
        for j in range(b+1,min(e,b+1+WAIT_BARS)):
            a=d.atr[j-1]
            if d.c[j]<L-BEYOND*a and j-b<=TRAP_BARS: done=('TRAPPED',j);break
            if d.c[j]<L-FAIL*a: done=('FAILED',j);break
            if d.l[j]<=L+NEAR*a: touch=j if touch is None else touch
            if touch is not None and d.c[j]>L+BEYOND*a and confirms(d,j): done=('SIGNAL',j);break
        row=dict(kind='BREAK',side=d.sign,level=level,broke=b,touch=touch)
        if done is None:
            out.append(dict(row,state='WAITING' if b+WAIT_BARS>=e else 'EXPIRED',at=min(e,b+1+WAIT_BARS)-1,stage='CONFIRM' if touch is not None else 'RETEST'))
            i=b+1+WAIT_BARS;continue
        state,j=done;out.append(dict(row,state=state,at=j))
        if state=='SIGNAL':
            out[-1]['swing']=d.sign*float(d.l[b+1:j+1].min());found+=1
        i=j+1
        if state=='TRAPPED':
            t=reversal(x,Side(x,d.sign<0),level,b,j,e)
            out.append(t)
            if t['state']=='SIGNAL': found+=1
    return out


def reversal(x, d, level, broke, trap, e):
    """After a failed breakout: back to the level from inside, turned away, and a candle that closes with the new direction."""
    L=d.sign*level['price'];row=dict(kind='TRAP',side=d.sign,level=level,broke=broke,trapped=trap,touch=None)
    for j in range(trap+1,min(e,trap+1+WAIT_BARS)):
        a=d.atr[j-1]
        if d.c[j]<L-BEYOND*a: return dict(row,state='FAILED',at=j)            # Price went through again; nobody was trapped.
        if d.l[j]<=L+NEAR*a and row['touch'] is None: row['touch']=j
        if row['touch'] is not None and d.c[j]>L+BEYOND*a and confirms(d,j):
            return dict(row,state='SIGNAL',at=j,swing=d.sign*float(d.l[broke:j+1].min()))
    return dict(row,state='WAITING' if trap+WAIT_BARS>=e else 'EXPIRED',at=min(e,trap+1+WAIT_BARS)-1,stage='CONFIRM' if row['touch'] is not None else 'RETEST')


def pullbacks(x, d, s, e):
    """A trend day: averages in order and rising, price pulls back to the 20 EMA and turns."""
    out=[];i=s+x.session.range_bars;quiet=0
    while i<e:
        a=d.atr[i-1]
        ready=np.isfinite(a) and a>0 and d.e20[i]>d.e50[i]>d.e150[i] and d.e50[i]>d.e50[i-6] and d.c[i]>d.e50[i] and i>=quiet
        if not ready or not confirms(d,i): i+=1;continue
        back=d.l[max(s,i-3):i+1]
        near=back.min()<=d.e20[i]+.1*a and d.c[i]>d.e20[i]+BEYOND*a
        away=d.h[max(s,i-15):max(s,i-3)].max()-d.e20[i]>=1.5*a if i-s>6 else False      # It had moved away first.
        if near and away:
            out.append(dict(kind='TREND',side=d.sign,level=None,broke=None,touch=int(max(s,i-3)+back.argmin()),state='SIGNAL',at=i,swing=d.sign*float(back.min())))
            quiet=i+12
        i+=1
    return out


def plan(x, r, lines):
    """Entry, stop and targets on the underlying, and what speaks for or against the trade."""
    i=r['at'];a=float(x.atr[i]);sign=r['side'];entry=float(x.c[i]);stop=r['swing']-sign*PAD*a;risk=sign*(entry-stop)
    if not np.isfinite(a) or a<=0: return None
    least=max(RISK[0]*a,x.session.floor*entry)
    if risk<least: stop=entry-sign*least;risk=least
    ahead=[sign*(v['price']-entry) for v in lines if v['start']<=i and sign*(v['price']-entry)>.2*a]
    trend=sign*(x.e60[i]-x.e150[i])>0 and sign*(entry-x.e60[i])>0
    b=r['broke'];span=None if b is None else x.h[b]-x.l[b]
    return dict(entry=entry,stop=float(stop),risk=float(risk),risk_atr=float(risk/a),t1=entry+sign*T1*risk,t2=entry+sign*T2*risk,atr=a,
                room=float(min(ahead)/risk) if ahead else None,trend=bool(trend),minute=int(x.minute[i]),
                body=None if b is None or span<=0 else float(abs(x.c[b]-x.o[b])/span),rvol=None if b is None or not np.isfinite(x.rvol[b]) else float(x.rvol[b]),
                weight=r['level']['weight']+len(r['level']['names'])-1 if r['level'] else 0)


def day(x, k, tested=None):
    """All setups of session number `k`, in the order they ended."""
    s,e=int(x.starts[k]),int(x.ends[k])
    if tested is None: tested=tested_levels(x,k)
    lines=levels(x,k,tested);out=[]
    for up in (True,False):
        d=Side(x,up)
        for v in lines: out+=walk(x,d,v,s,e)
        out+=pullbacks(x,d,s,e) if k else []
    kept=[]
    for r in sorted(out,key=lambda r:(r['at'],ORDER[r['kind']],-(r['level'] or dict(weight=0))['weight'])):
        if r['state']=='SIGNAL':
            p=plan(x,r,lines)
            if p is None: continue
            r=dict(r,**p)
        kept.append(r)
    return kept,lines


def tested_levels(x, k):
    from insights.ai_dashboard.traps import levels as found
    g=x.fifteen(int(x.starts[k]))
    return [t for t in found(g) if t['touches']>=3] if len(g)>=60 else []


def follow(x, r, i, entry, end, final=True):
    """A trade entered at the open of candle `i`: where each way of leaving stands. A candle that reaches both stop and target counts as stopped.

    one: everything out at 1.5R. two: everything out at 2.5R. split: half out at 1.5R, then the stop moves to the entry and the rest aims for 2.5R.
    """
    sign=r['side'];risk=sign*(entry-r['stop'])
    if risk<=0: return None
    goal=lambda m: entry+sign*m*risk
    got=dict(one=None,two=None,split=None);half=None;now=0.;exits=[];why=None;j=i
    for j in range(i,end):
        bad,good=(x.l[j],x.h[j]) if sign>0 else (x.h[j],x.l[j])
        last=(final and j==end-1) or x.minute[j]+x.session.step>=x.session.exit
        stopped=sign*(bad-r['stop'])<=0
        loss=sign*(x.o[j]-entry)/risk if j>i and sign*(x.o[j]-r['stop'])<=0 else -1.
        now=sign*(x.c[j]-entry)/risk
        for key,m in (('one',T1),('two',T2)):
            if got[key] is None: got[key]=loss if stopped else m if sign*(good-goal(m))>=0 else now if last else None
        if got['split'] is None:
            if half is None:
                if stopped: got['split']=loss;exits=[j];why='STOPPED'
                elif sign*(good-goal(T1))>=0: half=j;exits=[j]
                elif last: got['split']=now;exits=[j];why='TIME'
            if half is not None and got['split'] is None:
                if j>half and sign*(bad-entry)<=0: got['split']=T1/2;why='BACK TO ENTRY'
                elif sign*(good-goal(T2))>=0: got['split']=(T1+T2)/2;why='TARGET 2'
                elif last: got['split']=(T1+now)/2;why='TIME'
                if got['split'] is not None: exits=[half,j]
        if all(v is not None for v in got.values()) or last: break
    open_=got['split'] is None
    return dict(got,open=open_,half=half,exits=exits,why=why,now=float(now),end=j,t1=float(goal(T1)),t2=float(goal(T2)),risk=float(risk))


def against(r, fast, j, market):
    """Why a share's signal is not taken: the whole market, or the day's average price, stands against it at candle `j`."""
    out=[];m=int(np.searchsorted(market.index,fast.index[j]))
    if m>=len(market.index) or market.index[m]!=fast.index[j] or not np.isfinite(market.move[m]): out.append('NIFTY could not be read at that moment')
    elif r['side']*market.move[m]<0: out.append(f"NIFTY was {'down' if market.move[m]<0 else 'up'} {abs(100*market.move[m]):.2f}% on the day")
    if not r['side']*(fast.c[j]-fast.vwap[j])>0: out.append(f"price was {'below' if r['side']>0 else 'above'} the day's average price (VWAP)")
    return out


def trades(slow, fast, k, tested=None, final=True, market=None, also=None):
    """The session's signals that could really be taken: before the entry cut-off, and one open trade for each chart at a time.

    `slow` holds the fifteen-minute candles that give the signals, `fast` the five-minute candles that follow them.
    With `market` (the NIFTY chart, for shares) a signal against the market or the share's VWAP is marked `skip` and not taken.
    `also` may name further reasons, as a function of the signal, the fast chart and the candle that gave it.
    """
    kept,lines=day(slow,k,tested);out=[];free=-1
    day_of=np.flatnonzero(fast.days==slow.days[k])
    if not len(day_of): return out,kept,lines
    s,e=int(fast.starts[day_of[0]]),int(fast.ends[day_of[0]])
    for r in kept:
        if r['state']!='SIGNAL' or r['kind'] not in KINDS: continue
        ready=int(slow.minute[r['at']])+slow.session.step
        if ready>slow.session.last_entry: continue
        i=s+int(np.searchsorted(fast.minute[s:e],ready))
        if i<free or i==s: continue
        if fast.minute[i-1]!=ready-fast.session.step: continue
        if market is not None:
            why=against(r,fast,i-1,market)+(also(r,fast,i-1) if also else [])
            if why: out.append(dict(r,ready=ready,skip=why,fill=None,trade=None));continue
        if i>=e or fast.minute[i]!=ready:
            if not final and i>=e: out.append(dict(r,ready=ready,fill=None,trade=None));free=e+1     # The next candle has not traded yet.
            continue
        entry=float(fast.o[i]);got=follow(fast,r,i,entry,e,final)
        if got is None: continue
        out.append(dict(r,ready=ready,fill=i,fill_price=entry,trade=got));free=e+1 if got['open'] else got['exits'][-1]+1      # The plan's own exit, not that of the other ways of leaving.
    return out,kept,lines
