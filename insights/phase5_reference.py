"""Pattern agreement with independent implementations on real Dhan candles.

This is NOT human gold-label accuracy. Candlesticks are compared with TA-Lib,
whose published definitions differ on purpose (average-body instead of ATR
scaling, compulsory gaps). Range patterns are compared with a second, separately
written definition and must agree exactly, including both price levels.
"""
from collections import Counter
from hashlib import sha256
import json

import numpy as np
import pandas as pd

from insights import phase5_swing as ps
from patterns import Context, PatternConfig
from patterns.candles import detect as candle_shapes
from patterns.charts import detect as chart_shapes

TALIB = {'Doji':('CDLDOJI',0),'Dragonfly Doji':('CDLDRAGONFLYDOJI',0),'Gravestone Doji':('CDLGRAVESTONEDOJI',0),
         'Hammer':('CDLHAMMER',0),'Hanging Man':('CDLHANGINGMAN',0),'Inverted Hammer':('CDLINVERTEDHAMMER',0),
         'Shooting Star':('CDLSHOOTINGSTAR',0),'Bullish Marubozu':('CDLMARUBOZU',1),'Bearish Marubozu':('CDLMARUBOZU',-1),
         'Spinning Top':('CDLSPINNINGTOP',0),'Bullish Engulfing':('CDLENGULFING',1),'Bearish Engulfing':('CDLENGULFING',-1),
         'Piercing':('CDLPIERCING',0),'Dark Cloud':('CDLDARKCLOUDCOVER',0),'Bullish Harami':('CDLHARAMI',1),'Bearish Harami':('CDLHARAMI',-1),
         'Morning Star':('CDLMORNINGSTAR',0),'Evening Star':('CDLEVENINGSTAR',0),'Three White Soldiers':('CDL3WHITESOLDIERS',0),
         'Three Black Crows':('CDL3BLACKCROWS',0),'Three Inside Up':('CDL3INSIDE',1),'Three Inside Down':('CDL3INSIDE',-1)}
NO_REFERENCE=('Tweezer Bottom','Tweezer Top')
EXACT=('NR4','NR7','Inside Bar','52-week Breakout','Darvas Box')
WEAK_F1=.5
CFG=PatternConfig()


def rates(tp, fp, fn, tn):
    precision=tp/(tp+fp) if tp+fp else None
    recall=tp/(tp+fn) if tp+fn else None
    f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None
    return dict(tp=int(tp),fp=int(fp),fn=int(fn),tn=int(tn),precision=round(precision,4) if precision is not None else None,
                recall=round(recall,4) if recall is not None else None,f1=round(f1,4) if f1 is not None else None)


def talib_reference(stock):
    import talib
    arrays=(stock.open,stock.high,stock.low,stock.close)
    cache={}
    out={}
    for name,(function,sign) in TALIB.items():
        values=cache.setdefault(function,getattr(talib,function)(*arrays))
        out[name]=values!=0 if not sign else values*sign>0
    return out


def range_reference(stock):
    """Definitions written again from their descriptions; they share no code with /patterns.

    Each gives, per candle, the buy-side breakout level and the stop level of
    the pattern formed by the candles before it, or NaN where there is no pattern.
    A pattern without height, such as a locked-circuit day, cannot give a setup.
    """
    h,l=pd.Series(stock.high),pd.Series(stock.low)
    last_h,last_l=h.shift(),l.shift()
    spread=last_h-last_l
    out={}
    def keep(name,rule,top,bottom):
        rule=rule&(top>bottom)
        out[name]=np.where(rule,top,np.nan),np.where(rule,bottom,np.nan)
    for n in (4,7):
        keep(f'NR{n}',spread<spread.shift().rolling(n-1).min(),last_h,last_l)
    keep('Inside Bar',(last_h<h.shift(2))&(last_l>l.shift(2)),h.shift(2),l.shift(2))
    keep('52-week Breakout',h.shift(252).notna(),last_h.rolling(252).max(),last_l.rolling(20).min())
    highest=last_h.rolling(10).apply(lambda w:int(np.argmax(w)),raw=True)
    lowest=last_l.rolling(10).apply(lambda w:int(np.argmin(w)),raw=True)
    top,bottom=last_h.rolling(10).max(),last_l.rolling(10).min()
    keep('Darvas Box',(highest<=6)&(lowest<=6)&(top-bottom>=pd.Series(stock.atr).shift()),top,bottom)
    return out


def same_levels(found, reference, i):
    """Both prices of one production setup against the second definition."""
    return bool(abs(found.trigger-reference[0][i])<1e-9 and abs(found.stop-reference[1][i])<1e-9)


def measure(panel):
    totals={name:Counter() for name in (*TALIB,*EXACT)}
    wrong_levels=Counter()
    for s in panel.values():
        reference,second=talib_reference(s),range_reference(s)
        for i in range(260,len(s.bars)):
            shapes={x.name for x in candle_shapes(s.bars,i,s.atr[i-1],CFG)}
            # A chart level is formed by the bars before the current one.
            window=s.bars[i-259:i+1]
            ranges={x.name:x for x in chart_shapes(window,'daily',s.atr[i-1],CFG,Context(tick_size=s.tick)) if x.sign==1 and x.name in EXACT}
            for name in TALIB:
                totals[name][(name in shapes,bool(reference[name][i]))]+=1
            for name in EXACT:
                here=ranges.get(name);expected=not np.isnan(second[name][0][i])
                if here is not None and expected and not same_levels(here,second[name],i):
                    wrong_levels[name]+=1
                totals[name][(here is not None,expected)]+=1
    rows=[]
    for name,c in totals.items():
        r=rates(c[True,True],c[True,False],c[False,True],c[False,False])
        exact=name in EXACT
        rows.append(dict(pattern=name,reference='Second implementation' if exact else 'TA-Lib '+TALIB[name][0],**r,
                         **(dict(levels_compared=r['tp'],different_levels=wrong_levels[name]) if exact else {}),
                         review=bool(r['fp'] or r['fn'] or wrong_levels[name]) if exact else r['f1'] is None or r['f1']<WEAK_F1))
    broken=[r['pattern'] for r in rows if r['pattern'] in EXACT and (r['fp'] or r['fn'] or r['different_levels'] or not r['tp'])]
    return dict(status='FAIL' if broken else 'PASS',candles=sum(len(s.bars)-260 for s in panel.values()),stocks=len(panel),rows=rows,
                definition_differs_most=[r['pattern'] for r in rows if r['review'] and r['pattern'] not in EXACT],
                no_independent_reference=list(NO_REFERENCE)+[n for n in ps.catalogue() if n not in TALIB and n not in EXACT and n not in NO_REFERENCE],
                exact_mismatches=broken,
                meaning='Agreement between implementations, not accuracy against human labels. Human gold labels remain a separate gate.')


def golden(panel, found, *, stocks=('RELIANCE','TCS','HDFCBANK','INFY','SBIN'), since='2025-01-01', until='2025-11-28'):
    """Dated detections without any price, so they can be stored in a public repository."""
    rows=[]
    by_symbol={s.symbol:isin for isin,s in panel.items()}
    for symbol in stocks:
        isin=by_symbol.get(symbol)
        if not isin:
            continue
        s=panel[isin]
        for i,buy,sell,_ in found[isin]:
            if since<=s.days[i]<=until:
                rows+=[[symbol,s.days[i],p,'BUY'] for p in buy]+[[symbol,s.days[i],p,'SELL'] for p in sell]
    rows.sort()
    return dict(since=since,until=until,detections=rows,sha256=sha256(json.dumps(rows).encode()).hexdigest())