"""Daily pattern signals and net outcomes on real Dhan history.

Uses the production pattern engine on the same lookback the application requests.
Entry is the next session's open, a stop and target touched in one candle counts
as the stop, and every result is after delivery charges and slippage.
"""
from dataclasses import dataclass, field, replace
from datetime import date
from hashlib import sha256
import inspect
import json
from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from insights import exchange_calendar
from insights.alpha.benchmark_strategies import DELIVERY
from insights.alpha.cash_costs import TARIFF
from insights.config import IST, ROOT
from insights.pattern_engine import bars_from_frame, last_price_break, session_grid
from insights.phase5_corpus import by_security
from patterns import CANDLE_NAMES, CHART_NAMES, Context, scan

LOOKBACK = 300        # About 450 calendar days, as the live scanner requests.
WARMUP = 60
MIN_SESSIONS = 500    # Fixed before any result was computed.
SIGNALS_VERSION = 'phase5-signals-1'
PROJECT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Spec:
    """Predeclared trade rules. Stress runs change one field at a time."""
    horizon: int = 10
    stop_atr: float = 1.
    target_atr: float = 1.5
    notional: float = 100_000.
    base_slippage_bps: float = 2.
    impact_bps: float = 20.
    max_participation: float = .01
    cost_multiple: float = 1.
    entry_delay: int = 0
    slots: int = 20


SPEC = Spec()


@dataclass
class Stock:
    isin: str
    symbol: str
    tick: float
    bars: tuple
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    days: list
    atr: np.ndarray
    average_volume: np.ndarray
    index: dict = field(default_factory=dict)
    last_exit: np.ndarray | None = None  # Intraday positions must close inside their own session.


def wilder(high, low, close, n=14):
    before=np.r_[close[0],close[:-1]]
    tr=np.maximum(high-low,np.maximum(abs(high-before),abs(low-before)))
    tr[0]=high[0]-low[0]
    out=np.full(len(tr),np.nan)
    if len(tr)>=n:
        value=tr[:n].mean()
        out[n-1]=value
        for i in range(n,len(tr)):
            value=(value*(n-1)+tr[i])/n
            out[i]=value
    return out


def make_stock(isin, symbol, tick, bars):
    o,h,l,c,v=(np.array([getattr(b,k) for b in bars],float) for k in ('open','high','low','close','volume'))
    days=[b.time.date().isoformat() for b in bars]
    mean=pd.Series(v).rolling(20).mean().to_numpy()
    return Stock(isin,symbol,tick or .05,tuple(bars),o,h,l,c,v,days,wilder(h,l,c),mean,{d:i for i,d in enumerate(days)})


def build_panel(series, *, before=None, minimum=MIN_SESSIONS, timeframe='daily'):
    """Stocks with enough history. `before` removes later candles from memory, not merely from a report."""
    now=pd.Timestamp('2100-01-01',tz=IST)
    panel={}
    for isin,s in sorted(by_security(series).items()):
        if len(s.frame)<minimum:
            continue
        frame=s.frame if before is None else s.frame[s.frame.index<pd.Timestamp(before,tz=IST)]
        if frame.empty:
            continue
        bars=bars_from_frame(frame,timeframe,now if before is None else min(now,pd.Timestamp(before,tz=IST)),set())
        # One price all day means the stock was locked at its band and could not be traded freely.
        bars=tuple(replace(b,circuit_locked=b.high==b.low) for b in bars)
        if len(bars)>WARMUP:
            panel[isin]=make_stock(isin,s.symbol,s.tick,bars)
    return panel


INTRADAY = {5:'5m',15:'15m',60:'1h'}


def intraday_panel(series, period, minimum_sessions=15):
    """Short saved intraday history. Enough to measure, never enough to approve a pattern."""
    best={}
    for s in series:
        if s.period==period and s.instrument=='EQUITY' and s.segment=='NSE_EQ' and s.isin.startswith('INE'):
            if s.isin not in best or len(s.frame)>len(best[s.isin].frame):
                best[s.isin]=s
    panel={}
    for isin,s in sorted(best.items()):
        bars=tuple(replace(b,circuit_locked=b.high==b.low and b.volume==0) for b in
                   bars_from_frame(s.frame,INTRADAY[period],pd.Timestamp('2100-01-01',tz=IST),set()))
        if len({b.time.date() for b in bars})<minimum_sessions:
            continue
        stock=make_stock(isin,s.symbol,s.tick,bars)
        final={}
        for i,b in enumerate(bars):
            if (b.closed_at.hour,b.closed_at.minute)<=(15,15):
                final[b.time.date()]=i
        stock.last_exit=np.array([final.get(b.time.date(),-1) for b in bars])
        panel[isin]=stock
    return panel


def panel_hash(panel):
    h=sha256()
    for isin,s in sorted(panel.items()):
        h.update(isin.encode()+s.days[0].encode()+s.days[-1].encode())
        h.update(np.column_stack((s.open,s.high,s.low,s.close,s.volume)).tobytes())
    return h.hexdigest()


def rules_hash():
    """Everything that decides a detection: the engine, candle preparation and reviewed session dates."""
    code=b''.join(p.name.encode()+p.read_bytes().replace(b'\r\n',b'\n') for p in sorted((PROJECT/'patterns').glob('*.py')))
    preparation=''.join(inspect.getsource(f) for f in (bars_from_frame,last_price_break,session_grid,exchange_calendar.session_kind,detect))
    dates=json.dumps([sorted(v) for v in (exchange_calendar.CLOSURES,exchange_calendar.FULL_SPECIAL,exchange_calendar.SHORT_SPECIAL)])
    return sha256((SIGNALS_VERSION+preparation.replace('\r\n','\n')+dates).encode()+code).hexdigest()


def detect(stock, i, timeframe='daily'):
    """Confirmed directional patterns known at the close of bar i."""
    window=stock.bars[max(0,i-LOOKBACK+1):i+1]
    found={'BUY':[],'SELL':[]}
    score=0.
    for p in scan(window,timeframe,stock.bars[i].closed_at,context=Context(tick_size=stock.tick)):
        if p.confirmed and p.direction in found:
            found[p.direction].append(p.pattern)
            score=max(score,p.score)
    return sorted(found['BUY']),sorted(found['SELL']),score


def detections(panel, *, timeframe='daily', progress=None, root=None):
    """All detections. Saved under a hash of the candles and rules, so changed code never reuses old signals."""
    key=sha256((panel_hash(panel)+rules_hash()+timeframe).encode()).hexdigest()[:24]
    path=Path(root or ROOT)/'research'/'phase5_signals'/(key+'.json')
    if path.is_file():
        return json.loads(path.read_text('utf-8')),key
    result={}
    for n,(isin,s) in enumerate(sorted(panel.items())):
        rows=[]
        for i in range(WARMUP,len(s.bars)):
            buy,sell,score=detect(s,i,timeframe)
            if buy or sell:
                rows.append([i,buy,sell,score])
        result[isin]=rows
        if progress and n%20==0:
            progress(f'Signals {timeframe}: {n+1} of {len(panel)} stocks')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(result,separators=(',',':')),'utf-8')
    temporary.replace(path)
    return result,key


def charges(entry, exit_, quantity, fees=DELIVERY):
    """Delivery round trip with the reviewed 2026 rates. Earlier years use the same rates by assumption."""
    buy,sell=entry*quantity,exit_*quantity
    turnover=buy+sell
    exchange=turnover*(fees.exchange+fees.ipft)
    sebi=turnover*fees.sebi
    depository=np.where(quantity>0,fees.delivery_sell_fee,0.)
    brokerage=sum(np.minimum(leg*fees.brokerage_rate,fees.brokerage_cap) for leg in (buy,sell)) if fees.brokerage_rate else 0.
    return (buy*fees.stt_buy+sell*fees.stt_sell+buy*fees.stamp_buy+exchange+sebi
            +fees.gst*(exchange+sebi+depository+brokerage)+depository+brokerage)


RESOLVED,PENDING,LOCKED,CAPACITY,NO_ATR,LATE=0,1,2,3,4,5


def outcomes(stock, side=1, spec=SPEC):
    """Outcome of entering after every bar. Vectorised over signal bars; each uses only its own later candles."""
    n=len(stock.close)
    o,h,l,c=stock.open,stock.high,stock.low,stock.close
    i=np.arange(n)
    e=i+1+spec.entry_delay
    status=np.full(n,PENDING)
    ready=np.isfinite(stock.atr)&np.isfinite(stock.average_volume)&(stock.average_volume>0)&(stock.atr>0)
    inside=e<n
    last=stock.last_exit
    late=inside&(e>last) if last is not None else np.zeros(n,bool)
    inside=inside&~late
    entry_raw=np.where(inside,o[np.minimum(e,n-1)],np.nan)
    with np.errstate(divide='ignore',invalid='ignore'):
        quantity=np.floor(spec.notional/entry_raw)
        participation=quantity/stock.average_volume
        slip=(spec.base_slippage_bps+spec.impact_bps*np.sqrt(participation))/1e4*spec.cost_multiple
    entry=entry_raw*(1+side*slip)
    risk=stock.atr*spec.stop_atr
    stop=entry-side*risk
    target=entry+side*stock.atr*spec.target_atr
    exit_at=np.full(n,-1)
    exit_raw=np.full(n,np.nan)
    active=ready&inside&(quantity>=1)
    status[late]=LATE
    status[~ready]=NO_ATR
    locked_entry=active&(h[np.minimum(e,n-1)]==l[np.minimum(e,n-1)])
    status[locked_entry]=LOCKED
    large=active&~locked_entry&(participation>spec.max_participation)
    status[large|(ready&inside&(quantity<1))]=CAPACITY
    active&=~locked_entry&~large
    for k in range(spec.horizon+30):
        at=e+k
        live=active&(exit_at<0)&(at<n)
        if not live.any():
            break
        j=np.minimum(at,n-1)
        free=live&(h[j]!=l[j])  # No exit is assumed on a day with a single traded price.
        def leave(mask,price):
            exit_at[mask]=j[mask]
            exit_raw[mask]=price[mask]
        final=(at>=last) if last is not None else np.full(n,k==spec.horizon-1)
        if last is not None and k==spec.horizon-1:
            final=np.ones(n,bool)
        if k>=spec.horizon:  # Only positions trapped at the limit remain; leave at the first free open.
            leave(free,o[j])
            continue
        if k:
            leave(free&(side*(o[j]-stop)<=0),o[j])
            leave(free&(exit_at<0)&(side*(o[j]-target)>=0),target)
        worst,best=(l[j],h[j]) if side==1 else (h[j],l[j])
        leave(free&(exit_at<0)&(side*(worst-stop)<=0),stop)
        leave(free&(exit_at<0)&(side*(best-target)>=0),target)
        leave(free&(exit_at<0)&final,c[j])
    done=exit_at>=0
    status[done]=RESOLVED
    exit_=exit_raw*(1-side*slip)
    q=np.where(done,quantity,0.)
    bought,sold=(entry,exit_) if side==1 else (exit_,entry)
    fees=DELIVERY if last is None else TARIFF
    cost=np.where(done,charges(np.nan_to_num(bought),np.nan_to_num(sold),np.nan_to_num(q),fees),0.)*spec.cost_multiple
    with np.errstate(divide='ignore',invalid='ignore'):
        gross=side*(exit_raw-entry_raw)
        net=side*(exit_-entry)-cost/quantity
        return dict(status=status,entry_at=e,exit_at=exit_at,entry=entry,exit=exit_,quantity=quantity,
                    net_r=np.where(done,net/risk,np.nan),gross_r=np.where(done,gross/risk,np.nan),
                    net_return=np.where(done,net/entry,np.nan),fee_return=np.where(done,cost/quantity/entry,np.nan))


def daily_marks(stock, result, i, side=1):
    """Daily profit of one trade as a fraction of entry value; the parts add up to its net return."""
    e,x=int(result['entry_at'][i]),int(result['exit_at'][i])
    entry=result['entry'][i]
    marks=[]
    previous=entry
    for j in range(e,x+1):
        price=result['exit'][i] if j==x else stock.close[j]
        marks.append((stock.days[j],side*(price-previous)/entry-(result['fee_return'][i] if j==x else 0)))
        previous=price
    return marks


def portfolio(panel, results, picks, *, slots=SPEC.slots, side=1):
    """Equal-value positions. `picks` maps a decision date to (rank, isin, bar), best first.

    A date's entries only compete for places free at that day's close.
    """
    daily={}
    open_positions={}
    trades=[]
    for day in sorted(picks):
        # A position closing on a later session still occupies its place today.
        open_positions={k:v for k,v in open_positions.items() if v>day}
        for rank,isin,i in sorted(picks[day],key=lambda p:(-p[0],p[1])):
            if len(open_positions)>=slots:
                break
            r=results[isin]
            if isin in open_positions or r['status'][i]!=RESOLVED:
                continue
            s=panel[isin]
            open_positions[isin]=s.days[r['exit_at'][i]]
            for d,v in daily_marks(s,r,i,side):
                daily[d]=daily.get(d,0.)+v/slots
            trades.append(dict(isin=isin,day=day,exit_day=s.days[r['exit_at'][i]],net_r=float(r['net_r'][i]),
                               net_return=float(r['net_return'][i])))
    return daily,trades


def sessions_of(panel):
    return sorted({d for s in panel.values() for d in s.days})


def catalogue():
    return CANDLE_NAMES+CHART_NAMES


def day_gap(a, b):
    return (date.fromisoformat(b)-date.fromisoformat(a)).days