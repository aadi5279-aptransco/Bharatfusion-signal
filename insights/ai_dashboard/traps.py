"""Bull traps, bear traps and strong support / resistance on one chart.

A trap is a failed breakout. Price moves through a level many traders watch, buyers
(or sellers) commit, and within a few candles price closes back on the other side.
Large orders are often filled against that crowd, which is why volume and the speed
of the return matter. Candles cannot show who traded: this is price and volume
evidence, not proof of institutional activity.

Every mark uses completed candles only and is dated at the candle that confirmed it.
Later candles never move, add or remove an earlier mark.
"""
import numpy as np
import pandas as pd

from .structure import atr

RETURN_BARS = 3          # A breakout that fails later than this was a real breakout first.
LEVEL_AGE = 150          # Candles for which an untouched swing level stays relevant.
MIN_BEYOND = .15         # How far price must go past the level, in ATR, before it counts as a break.
MAX_BEYOND = 3.
SHOW = 45                # Lower scores are ordinary noise around a level.
RECENT = 10              # A trap older than this no longer describes today's setup.
# Measured once on 13 Dec 2026 over 34,907 daily traps, buying at the next open. Nothing was adjusted afterwards.
MEASURED = ('Checked on 922 liquid NSE shares, August 2023 to December 2026. Five sessions after a bull trap the price was higher 45% of the time, '
            'against 48% on any day: a small effect. After a bear trap it was higher 52% of the time until November 2025 and 44% since, so bear traps have not been dependable. '
            'A higher evidence score did not give better results. Price turned at strong lines about as often (53%) as at other prices the same distance away (55%). '
            'Use these marks to judge risk, not as a reason to trade on their own.')
UNMEASURED = 'These marks have been checked against past results only on daily charts of shares, where the effect was small. Use them to judge risk, not as a reason to trade on their own.'
NEAR = 1.5               # Percent. Closer than this, a strong level matters for a new entry.


def pivots(h, l, n):
    """Swing highs and lows as (index, confirmed index, side, price). A pivot is known n candles later."""
    out=[]
    for i in range(n,len(h)-n):
        if h[i]==h[i-n:i+n+1].max() and h[i]>h[i-n:i].max():
            out.append((i,i+n,1,float(h[i])))
        if l[i]==l[i-n:i+n+1].min() and l[i]<l[i-n:i].min():
            out.append((i,i+n,-1,float(l[i])))
    return sorted(out,key=lambda p:p[1])


def _score(side, first, last, level, touches, o, h, l, c, typical, volume):
    """Out of 100, from what had happened by the confirming candle. Missing volume is left out, not guessed."""
    committed=any(side*(c[k]-level)>0 for k in range(first,last+1))
    span=h[last]-l[last]
    reject=(h[last]-c[last] if side>0 else c[last]-l[last])/span if span>0 else 0
    beyond_first=c[last]<l[first] if side>0 else c[last]>h[first]
    points=(25 if committed else 10)+min(touches,4)*5+(15 if reject>=.7 else 8 if reject>=.5 else 0)+(15 if last>first and beyond_first else 0)
    ratio=None
    if typical>0:
        ratio=float(max(volume[first:last+1])/typical)
        return points+(25 if ratio>=2 else 15 if ratio>=1.5 else 8 if ratio>=1.2 else 0),ratio,committed
    return points/75*100,ratio,committed


def find(df, n=4):
    """All confirmed traps in order, plus breakouts that are still inside the window."""
    if len(df)<n*2+20:
        return [],[]
    o,h,l,c=(df[k].to_numpy(float) for k in ('open','high','low','close'))
    v=np.nan_to_num(df['volume'].to_numpy(float)) if 'volume' in df else np.zeros(len(df))
    a=atr(df).to_numpy()
    points=pivots(h,l,n)
    levels,open_breaks,traps=[],[],[]
    j=0
    for i in range(20,len(df)):
        while j<len(points) and points[j][1]<i:
            levels.append(points[j]);j+=1
        levels=[p for p in levels if i-p[0]<=LEVEL_AGE]
        for p in list(levels):
            side,level=p[2],p[3]
            if side*((h[i] if side>0 else l[i])-level)>0:
                open_breaks.append(dict(point=p,first=i));levels.remove(p)
        found=[]
        for b in list(open_breaks):
            _,_,side,level=b['point']
            first=b['first']
            extreme=h[first:i+1].max() if side>0 else l[first:i+1].min()
            beyond=side*(extreme-level)/a[i] if a[i]>0 else 0
            returned=side*(level-c[i])
            if returned>0:
                open_breaks.remove(b)
                if beyond<MIN_BEYOND:
                    levels.append(b['point'])          # A touch, not a break. The level still stands.
                elif beyond<=MAX_BEYOND and returned>=.05*a[i]:
                    touches=sum(1 for q in points if q[1]<first and q[2]==side and abs(q[3]-level)<=.5*a[i] and first-q[0]<=2*LEVEL_AGE)
                    typical=float(np.median(v[max(0,first-20):first]))
                    score,ratio,committed=_score(side,first,i,level,touches,o,h,l,c,typical,v)
                    found.append(dict(i=i,first=first,since=b['point'][0],side=side,level=level,extreme=float(extreme),touches=touches,
                                      score=round(score),volume_ratio=ratio,committed=committed,beyond_atr=round(float(beyond),2)))
            elif i-first>=RETURN_BARS:
                open_breaks.remove(b)
        for side in (1,-1):                            # One candle through several levels is one trap.
            same=[x for x in found if x['side']==side]
            if same:
                traps.append(max(same,key=lambda x:(x['score'],x['touches'],side*x['level'])))
    waiting={}                                         # Several highs at one price are one breakout.
    for b in open_breaks:
        since,_,side,level=b['point']
        if (side,b['first']) not in waiting or side*level>side*waiting[side,b['first']]['level']:
            waiting[side,b['first']]=dict(side=side,level=level,first=b['first'],since=since)
    return traps,list(waiting.values())


def levels(df, n=4, lookback=260, keep=3):
    """Prices where the market turned repeatedly, strongest first on each side of the last close."""
    d=df.iloc[-lookback:]
    if len(d)<n*2+20:
        return []
    h,l,c=(d[k].to_numpy(float) for k in ('high','low','close'))
    v=np.nan_to_num(d['volume'].to_numpy(float)) if 'volume' in d else np.zeros(len(d))
    unit=float(atr(d).iloc[-1]);last=float(c[-1])
    if not np.isfinite(unit) or unit<=0:
        return []
    typical=float(np.median(v)) if len(v) else 0.
    points=sorted(pivots(h,l,n),key=lambda p:p[3])
    groups=[]
    for p in points:
        if groups and p[3]-groups[-1][-1][3]<=.5*unit and p[3]-groups[-1][0][3]<=unit:
            groups[-1].append(p)
        else:
            groups.append([p])
    out=[]
    for g in groups:
        turns=[]
        for p in sorted(g):                            # Two pivots within n candles are one visit.
            if not turns or p[0]-turns[-1][0]>n:
                turns.append(p)
        if len(turns)<2:
            continue
        low,high=min(p[3] for p in g),max(p[3] for p in g)
        mid=float(np.mean([p[3] for p in g]))
        away=[]
        for p in turns:
            after=slice(p[0]+1,p[0]+11)
            move=(p[3]-l[after].min() if p[2]>0 else h[after].max()-p[3]) if len(h[after]) else 0.
            away.append(move/unit)
        through=int(np.sum((c[:-1]<low)&(c[1:]>high))+np.sum((c[:-1]>high)&(c[1:]<low)))
        recency=turns[-1][0]/(len(d)-1)
        heavy=float(np.mean([v[p[0]] for p in turns])/typical) if typical>0 else 1.
        strength=min(len(turns),6)*12+min(float(np.median(away)),4)*8+recency*15+min(max(heavy-1,0),1)*10-through*6
        out.append(dict(price=round(mid,2),low=round(low,2),high=round(high,2),touches=len(turns),strength=int(round(max(0,min(100,strength)))),
                        through=through,last_touch=d.index[turns[-1][0]],side='support' if mid<=last else 'resistance',distance_pct=round((mid/last-1)*100,2)))
    chosen=[]
    for side in ('support','resistance'):
        near=[x for x in out if x['side']==side and abs(x['price']-last)<=max(10*unit,.12*last)]
        chosen+=sorted(near,key=lambda x:(-x['strength'],abs(x['distance_pct'])))[:keep]
    for x in chosen:
        x['grade']='Strong' if x['strength']>=60 and x['touches']>=3 else 'Moderate'
    return sorted(chosen,key=lambda x:-x['price'])


def read(df, tf, share=True):
    """What the Stock Research chart shows."""
    n=5 if tf=='1d' else 4
    found,pending=find(df,n)
    stamp=lambda i:int(df.index[i].timestamp())
    c=df['close'].to_numpy(float)
    rows=[]
    for t in found:
        if t['score']<SHOW:
            continue
        rows.append(dict(kind='Bull trap' if t['side']>0 else 'Bear trap',time=stamp(t['i']),broke_at=stamp(t['first']),level_from=stamp(t['since']),
                         level=round(t['level'],2),extreme=round(t['extreme'],2),score=t['score'],grade='Strong' if t['score']>=65 else 'Moderate',
                         touches=t['touches'],volume_ratio=None if t['volume_ratio'] is None else round(t['volume_ratio'],2),committed=t['committed'],
                         move_since_pct=round((c[-1]/c[t['i']]-1)*100,2)))
    waiting=[dict(kind='Possible bull trap' if p['side']>0 else 'Possible bear trap',level=round(p['level'],2),broke_at=stamp(p['first']),
                  candles_left=RETURN_BARS-(len(df)-1-p['first'])) for p in pending]
    waiting=[max((w for w in waiting if w['kind']==k),key=lambda w:w['broke_at']) for k in dict.fromkeys(w['kind'] for w in waiting)]
    lines=[dict(x,last_touch=int(x['last_touch'].timestamp())) for x in levels(df,n)]
    return dict(traps=rows[-40:],waiting=waiting,levels=lines,measured=MEASURED if tf=='1d' and share else UNMEASURED,
                note='Failed breakouts and repeated turning prices, from completed candles. Candles cannot show who traded.')


def layer(bars, timeframe):
    """The same evidence, shortened, for a setup that another strategy has already found."""
    if len(bars)<40:
        return None
    df=pd.DataFrame([(b.open,b.high,b.low,b.close,b.volume) for b in bars],columns=['open','high','low','close','volume'],
                    index=pd.DatetimeIndex([b.time for b in bars]))
    n=5 if timeframe in ('1d','daily') else 4
    found,pending=find(df,n)
    recent=[t for t in found if t['score']>=SHOW and len(df)-1-t['i']<=RECENT]
    lines=[x for x in levels(df,n) if x['grade']=='Strong']
    above=min((x for x in lines if x['side']=='resistance'),key=lambda x:x['price'],default=None)
    below=max((x for x in lines if x['side']=='support'),key=lambda x:x['price'],default=None)
    short=lambda x: None if x is None else {k:x[k] for k in ('price','touches','distance_pct')}
    last=recent[-1] if recent else None
    return dict(timeframe=timeframe,resistance=short(above),support=short(below),waiting=sorted({p['side'] for p in pending}),
                trap=None if last is None else dict(kind='Bull trap' if last['side']>0 else 'Bear trap',level=round(last['level'],2),
                                                    grade='Strong' if last['score']>=65 else 'Moderate',asof=df.index[last['i']].isoformat()))


def notes(charts, direction):
    """What the layer says about one setup. It never changes the setup's score, levels or status."""
    sign=-1 if direction=='SELL' else 1
    out=[]
    for c in charts:
        x=c.get('layers')
        if not x:
            continue
        where=x['timeframe']+' chart'
        if x['trap']:
            against=(x['trap']['kind']=='Bull trap')==(sign>0)
            out.append(dict(tone='against' if against else 'with',text=f"{x['trap']['grade']} {x['trap']['kind'].lower()} at ₹{indian(x['trap']['level'])} on the {where}"))
        ahead,behind=(x['resistance'],x['support']) if sign>0 else (x['support'],x['resistance'])
        names=('resistance','support') if sign>0 else ('support','resistance')
        if ahead and abs(ahead['distance_pct'])<=NEAR:
            out.append(dict(tone='against',text=f"Strong {names[0]} ₹{indian(ahead['price'])} is only {abs(ahead['distance_pct']):.1f}% away on the {where}"))
        if behind and abs(behind['distance_pct'])<=NEAR:
            out.append(dict(tone='with',text=f"Strong {names[1]} ₹{indian(behind['price'])} is {abs(behind['distance_pct']):.1f}% behind the price on the {where}"))
    return out


def indian(value):
    """12,34,567.5 grouping for text made on the server."""
    whole,_,part=f'{value:.2f}'.partition('.')
    head,tail=whole[:-3],whole[-3:]
    while len(head)>2:
        tail=head[-2:]+','+tail;head=head[:-2]
    return (head+','+tail if head else tail)+('' if part=='00' else '.'+part.rstrip('0'))
