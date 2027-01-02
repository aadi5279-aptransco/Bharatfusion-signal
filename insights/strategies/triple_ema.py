"""Triple EMA swing strategy (30 / 50 / 100), from the user's document "3ema strategy.doc".

The document's steps, and how each one is read here:

  1  Squeeze or crossover   the three EMAs come within one ATR of each other, or all three pairs cross,
                            in the 20 candles before the 30 EMA moves to the outside
  2  Direction              BUY when the 30 EMA goes above both others, SELL when it goes below both
  3  Initial move           one whole candle clear of all three EMAs
  4  Retest                 a later candle touches an EMA again
  5  Marked level           highest high (BUY) or lowest low (SELL) from the crossover to the end of the retest
  6  Entry                  two candles in a row close beyond the level while the EMAs are stacked 30-50-100
     Cancelled              when the 30 EMA crosses back over either of the others before the entry
  7  Stop                   just beyond the far end of the retest (0.1 ATR of room)
  8  Targets                1.5R first target, 3R full target; exits past the 50 EMA or a stop at the 100 EMA

One trade for each crossover. Only closed candles are used, so a signal never changes later.
SELL is worked out on mirrored prices with the same code as BUY.
"""
import numpy as np
import pandas as pd

NAME='Triple EMA 30/50/100'
VERSION='triple-ema-1'
FAST,MID,SLOW=30,50,100
WARM=300                    # Candles needed before the 100 EMA no longer depends on where the history starts.
LOOK=20                     # Candles before the crossover in which the squeeze must appear.
SQUEEZE=1.                  # ATR.
CLOSES=2
ROOM=.1                     # ATR beyond the swing for "just below" and "just above".
RISK=(.003,.09)             # Stop distance accepted, the same limits as the existing Swing Opportunity Finder.
JUMP=.2                     # An overnight change this large is a split or bonus, or makes the old EMAs meaningless.
FIRST,FULL=1.5,3.
STAGES=('MOVE','RETEST','BREAK')


def ema(x, n):
    return pd.Series(x).ewm(span=n,adjust=False).mean().to_numpy()


def atr(h, l, c, n=14):
    before=np.r_[c[0],c[:-1]]
    return ema_wilder(np.maximum(h-l,np.maximum(abs(h-before),abs(l-before))),n)


def ema_wilder(x, n):
    return pd.Series(x).ewm(alpha=1/n,adjust=False).mean().to_numpy()


def hourly(f, now=None):
    """Regular-session hourly candles on the 09:15 grid, with the 15:15 candle that lasts 15 minutes, as on other charts.

    Shares with futures have no 15:15 candle from 3 August to 4 December 2026: their closing auction began at 15:15 then,
    and at 15:30 from 7 December. That is how they traded, so nothing is filled in.
    """
    m=np.asarray(f.index.hour*60+f.index.minute)
    f=f[(m>=555)&(m<=915)&((m-555)%60==0)]
    if now is not None:
        f=f[closes_at(f.index)<=pd.Timestamp(now)]
    return f


def closes_at(index):
    end=index+pd.Timedelta(minutes=60);bell=index.normalize()+pd.Timedelta(hours=15,minutes=30)
    return end.where(end<=bell,bell)


def parts(f):
    """The history cut at every split, bonus or similar jump. The last part is the current one."""
    o,c=f.open.to_numpy(float),f.close.to_numpy(float)
    edges=[0,*(np.flatnonzero(abs(o[1:]/c[:-1]-1)>JUMP)+1).tolist(),len(f)]
    return [f.iloc[a:b] for a,b in zip(edges,edges[1:])]


def mirrored(f, side):
    o,h,l,c=(f[k].to_numpy(float) for k in ('open','high','low','close'))
    return (o,h,l,c) if side=='BUY' else (-o,-l,-h,-c)


def lines(f):
    c=f.close.to_numpy(float)
    return {n:ema(c,n) for n in (FAST,MID,SLOW)}


def setups(f, side):
    """Every crossover in the history with how far it got. The last one may still be open (status WAITING)."""
    if len(f)<=WARM:
        return []
    o,h,l,c=mirrored(f,side);e30,e50,e100=(ema(c,n) for n in (FAST,MID,SLOW));a=atr(h,l,c)
    above=(e30>e50)&(e30>e100);stacked=above&(e50>e100)
    spread=(np.maximum(np.maximum(e30,e50),e100)-np.minimum(np.minimum(e30,e50),e100))/np.where(a>0,a,np.nan)
    orders=[e30>e50,e30>e100,e50>e100]
    out=[];x=None
    def close(status, i):
        nonlocal x
        x.update(status=status,ended=i);out.append(x);x=None
    for i in range(WARM,len(c)):
        if not above[i]:
            if x: close('CANCELLED',i)
            continue
        if not above[i-1]:
            b=i-LOOK;tight=float(np.nanmin(spread[b:i+1]));crossed=all(k[b:i+1].any() and not k[b:i+1].all() for k in orders)
            if tight<=SQUEEZE or crossed:
                x=dict(side=side,cross=i,squeeze=tight,crossed=crossed,stage='MOVE',top=h[i],moved=None,touch=None,closes=0)
            continue
        if x is None:
            continue
        if x['stage']=='BREAK':
            x['low']=min(x['low'],l[i]);x['peak']=max(x['peak'],h[i]);deepest(x,l[i],e50[i],e100[i])
            if c[i]>x['level']:
                x['closes']+=1
                if x['closes']==CLOSES:
                    if stacked[i]:
                        x.update(signal=i,entry=c[i],stop=x['low']-ROOM*a[i]);x['stage']='SIGNAL';close('SIGNAL',i)
                    else:                                   # EMAs not in order yet: this leg is over, the next one needs its own retest.
                        x.update(stage='RETEST',top=x['peak'],touch=None,closes=0)
            else:
                x['closes']=0;x['level']=x['peak']              # A failed push through the level leaves a higher swing to beat.
            if x: x['room']=a[i]
            continue
        x['top']=max(x['top'],h[i])
        if x['stage']=='MOVE':
            if l[i]>e30[i]: x.update(stage='RETEST',moved=i)
        elif l[i]<=e30[i]:
            x.update(stage='BREAK',touch=i,level=x['top'],peak=x['top'],low=l[i],deep=FAST,closes=0,room=a[i]);deepest(x,l[i],e50[i],e100[i])
    if x:
        x.update(status='WAITING',ended=None);out.append(x)
    return [present(x,f,side) for x in out]


def deepest(x, low, e50, e100):
    x['deep']=max(x['deep'],SLOW if low<=e100 else MID if low<=e50 else FAST)


def present(x, f, side):
    """Real prices and times again."""
    s=1 if side=='BUY' else -1
    out=dict(side=side,status=x['status'],stage=x['stage'],cross=x['cross'],squeeze=round(x['squeeze'],2),crossed=x['crossed'],moved=x['moved'],touch=x['touch'],
             closes=x['closes'],ended=x['ended'],level=None,swing=None,retested=None,signal=None,entry=None,stop=None)
    if x['touch'] is not None:
        out.update(level=s*x['level'],swing=s*x['low'],retested=x['deep'],stop=s*(x['low']-ROOM*x['room']))
    if x.get('signal') is not None:
        out.update(signal=x['signal'],entry=s*x['entry'],stop=s*x['stop'])
        out.update(plan(side,out['entry'],out['stop']))
    return out


def plan(side, entry, stop):
    s=1 if side=='BUY' else -1;risk=s*(entry-stop)
    share=risk/entry if entry>0 else 0
    return dict(risk=risk,risk_pct=share,first=entry+s*FIRST*risk,full=entry+s*FULL*risk,suitable=bool(RISK[0]<=share<=RISK[1]))


EXITS={'A':'Option A: everything at 3R','A2':'Option A: half at 1.5R, the rest at 3R','B':'Option B: after 1.5R, exit on a close past the 50 EMA',
       'C':'Option C: after 1.5R, stop trailed beyond the 100 EMA'}


def follow(f, side, start, entry, stop, option, limit):
    """Walk candles from `start` after an entry at `entry`. Returns result in R, or where the trade stands.

    Until 1.5R is reached only the first stop counts; then the chosen option takes over, as in the document.
    When a candle reaches both the stop and the target, the stop counts. A gap beyond the stop fills at the open.
    """
    s=1 if side=='BUY' else -1
    o,h,l,c=mirrored(f,side);e50,e100=ema(c,MID),ema(c,SLOW);a=atr(h,l,c)
    e,first_stop=s*entry,s*stop;risk=e-first_stop
    if risk<=0:
        return None
    hard=first_stop;part=0.;left=1.;best=0.;touched=False
    last=min(len(c),start+limit)
    def done(price, i, why):
        return dict(r=float(part+left*(price-e)/risk),exit=s*price,at=i,why=why,best=float(best),first=bool(touched),open=False)
    for i in range(start,last):
        if option=='C' and touched:
            hard=max(hard,e100[i-1]-ROOM*a[i-1])            # Known when the candle before closed.
        if l[i]<=hard:
            return done(min(o[i],hard),i,'STOP' if hard==first_stop else '100 EMA')
        best=max(best,(h[i]-e)/risk);touched=touched or best>=FIRST
        if option=='A2' and left==1. and best>=FIRST:
            part=.5*max(FIRST,(o[i]-e)/risk);left=.5
        if option in ('A','A2') and best>=FULL:
            return done(max(o[i],e+FULL*risk),i,'3R')
        if option=='B' and touched and c[i]<e50[i]:
            return done(c[i],i,'50 EMA')
    if last==start+limit:
        return done(c[last-1],last-1,'TIME')
    i=len(c)-1
    return dict(r=float(part+left*(c[i]-e)/risk),exit=None,at=i,why='OPEN',best=float(best),first=bool(touched),open=True,
                stop_now=s*(max(hard,e100[i]-ROOM*a[i]) if option=='C' and touched else hard),mid=s*e50[i],slow=s*e100[i])