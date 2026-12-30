"""Institutional footprints for the Intraday tab: which liquid shares are trading huge volume today, whether that volume
looks like an execution algorithm working a large order, and which way it leans.

Two steps, so Dhan is asked little:
  every 2 minutes  one quote request for the 300 most traded NSE shares: volume against the usual for this time of day
                   (from the evening build's 20-session average and the usual intraday volume curve), VWAP, the day's
                   change against the average of the 300, and the pending buy and sell quantity in the order book.
  every 5 minutes  today's one-minute candles of the 20 shares with the most unusual volume (2 times usual or more):
                   persist, spike, hold, flow and absorption, worked out exactly as in footprint_study.py.

What was measured (footprint_study.py, 60 shares, one-minute candles) is in results.FOOTPRINTS and shown with the list:
huge, steady volume is followed by bigger moves than usual in either direction; the lean is a tilt, not a proven signal.
"""
from __future__ import annotations

import threading
import time
from datetime import time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST, is_market_session
from insights.smart_money import actions, engine
from insights.smart_money.live import FRACTION, usual_fraction
from insights.smart_money.splits import change_today, split_today

UNIVERSE = 300                 # Most traded shares over 20 sessions.
QUOTE_EVERY = 120
CANDLE_EVERY = 300
DEEP = 20                      # Shares whose candles are read.
HUGE = 2.0                     # Volume against usual that counts as huge.
START = dtime(9, 20)
STEADY, SPIKE = .3, .1


def universe(home, root):
    """The most traded shares from the evening build's price panel: symbol, Dhan id, average volume and delivery."""
    path = Path(home)/'panel.npz'
    with np.load(path, allow_pickle=False) as z:
        symbols = z['symbols'].astype(str)
        days = z['days'].astype(str)
        close, volume, delivery = (z[k][-20:].astype(float) for k in ('close', 'volume', 'delivery'))
    value = np.nanmean(close*volume, axis=0)
    ids = engine.ids(root)
    order = [j for j in np.argsort(-np.nan_to_num(value)) if symbols[j] in ids and np.isfinite(value[j]) and value[j] > 0]
    rows = []
    for j in order[:UNIVERSE]:
        d = delivery[:, j]
        rows.append(dict(symbol=str(symbols[j]), id=ids[symbols[j]], close=_last(close[:, j]), volume20=float(np.nanmean(volume[:, j])), value20=round(value[j]/1e7, 1),
                         delivery=None if not np.isfinite(d[-1]) else round(float(d[-1]), 1),
                         delivery20=None if not np.isfinite(np.nanmean(d)) else round(float(np.nanmean(d)), 1)))
    return dict(asof=str(days[-1]), rows=rows)


def _last(x):
    x = x[np.isfinite(x)]
    return round(float(x[-1]), 2) if len(x) else None


def on_today(rows, quotes, notices=None):
    """The shares with their usual volume on today's scale: on the day a split takes effect ten times the shares trade at a
    tenth of the price, which is not huge volume."""
    out = []
    for r in rows:
        q = quotes.get(str(r['id'])) or {}
        ratio = split_today(r.get('close'), q, (notices or {}).get(r['symbol'])) if q else 1.
        out.append(r if ratio == 1. else dict(r, volume20=r['volume20']/ratio, split=ratio))
    return out


def slot_share(m0, m1):
    """Usual share of a day's volume traded between minute m0 and m1 of the session."""
    def at(m):
        keys = sorted(FRACTION)
        if m <= 0:
            return 0.
        if m >= keys[-1]:
            return 1.
        lo = max([0]+[k for k in keys if k <= m])
        hi = min(k for k in keys if k > m)
        a = FRACTION.get(lo, 0)
        return a+(FRACTION[hi]-a)*(m-lo)/(hi-lo)
    return max(at(m1)-at(m0), 1e-4)


def measure(frame, volume20):
    """Footprints from today's completed one-minute candles (09:15 onwards). Same definitions as the study."""
    f = frame[frame.index.normalize() == frame.index[-1].normalize()]
    m = ((f.index.hour*60+f.index.minute)-555).to_numpy()
    keep = (m >= 0) & (m < 375)
    f, m = f[keep], m[keep]
    if len(f) < 12:
        return None
    o, h, l, c, v = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume'))
    total = v.sum()
    if total <= 0:
        return None
    bars = {}
    for k, x in zip(m//5, v):
        bars[k] = bars.get(k, 0.)+x
    done = [k for k in bars if (k+1)*5 <= m[-1]+1]
    persist = float(np.mean([bars[k] > 1.5*volume20*slot_share(5*k, 5*k+5) for k in done])) if done else 0.
    spike = float(v.max()/total)
    tp = (h+l+c)/3
    vwap = np.cumsum(tp*v)/np.maximum(np.cumsum(v), 1)
    late = m >= (15 if m[-1] >= 24 else 5)           # as footprint_study: a 09:30 read holds from 09:20 (none after 09:30 yet)
    hold = float((c[late] > vwap[late]).mean()) if late.any() else .5
    span = h-l
    clv = np.where(span > 0, ((c-l)-(h-c))/np.where(span > 0, span, 1), 0)
    flow = float((clv*v).sum()/total)
    lo, hi = np.minimum.accumulate(l), np.maximum.accumulate(h)
    heavy = v >= np.quantile(v, .9)
    both = heavy & (span <= np.median(span))
    where = np.where(hi > lo, (c-lo)/np.where(hi > lo, hi-lo, 1), .5)
    absorb_at = float((where*both).sum()/both.sum()) if both.any() else None
    node = float((tp[heavy]*v[heavy]).sum()/v[heavy].sum())
    return dict(persist=round(persist, 2), spike=round(spike, 3), hold=round(hold, 2), flow=round(flow, 2),
                absorb=round(float(both.sum()/max(heavy.sum(), 1)), 2), absorb_at=None if absorb_at is None else round(absorb_at, 2),
                vwap=round(float(vwap[-1]), 2), node=round(node, 2), minutes=int(len(f)))


def lean(row):
    """UP, DOWN or '' by the rule of footprint_study.lean, with the reasons that agreed."""
    if not row.get('rvol') or row['rvol'] < HUGE or row.get('persist') is None or row['persist'] < STEADY:
        return '', []
    at = row.get('absorb_at')
    up = [t for t, ok in (('held above VWAP', row['hold'] >= .8), ('buyers closed the minutes', row['flow'] >= .1),
                          ('ahead of the average share', row['rel'] >= .5), ('heavy volume absorbed near the low', at is not None and at <= 1/3)) if ok]
    down = [t for t, ok in (('held below VWAP', row['hold'] <= .2), ('sellers closed the minutes', row['flow'] <= -.1),
                            ('behind the average share', row['rel'] <= -.5), ('heavy volume absorbed near the high', at is not None and at >= 2/3)) if ok]
    if len(up) >= 3:
        return 'UP', up
    if len(down) >= 3:
        return 'DOWN', down
    return '', []


def kind(row):
    if row.get('persist') is None:
        return 'Not read yet'
    if row['persist'] >= STEADY and row['spike'] < SPIKE:
        return 'Steady, algorithm-like'
    if row['spike'] >= SPIKE:
        return 'One big print'
    return 'Mixed'


class Footprints:
    def __init__(self, sm):
        self.sm = sm
        self._lock = threading.Lock()
        self._universe, self._mtime = None, None
        self._last_quote = self._last_deep = 0.
        self._deep = {}
        self._state = dict(status='WAITING', rows=[])

    def members(self):
        path = self.sm.home/'panel.npz'
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        if self._universe is None or mtime != self._mtime:
            self._universe, self._mtime = universe(self.sm.home, self.sm.root), mtime
        return self._universe

    def tick(self, now):
        if not is_market_session(now, self.sm.holidays()) or now.time() < START:
            return
        if self._last_quote and time.monotonic()-self._last_quote < QUOTE_EVERY:
            return
        broker = self.sm.broker
        if not callable(getattr(broker, 'market_quotes', None)):
            return
        u = self.members()
        if not u or not u['rows']:
            return
        self._last_quote = time.monotonic()
        items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', instrument='EQUITY', symbol=r['symbol']) for r in u['rows']]
        try:
            quotes = broker.market_quotes(items, now)
        except Exception:
            quotes = {}
        deep = time.monotonic()-self._last_deep >= CANDLE_EVERY
        if u['asof'] < str(now.date()):
            u = dict(u, rows=on_today(u['rows'], quotes, actions.today(self.sm.home, u['asof'], now.date())))
        self.update(u, quotes, now, deep)

    def update(self, u, quotes, now, deep=True):
        frac = usual_fraction(now)
        rows = []
        for r in u['rows']:
            q = quotes.get(str(r['id']))
            if not q or not frac or not r['volume20']:
                continue
            rows.append(dict(symbol=r['symbol'], id=r['id'], price=q['last_price'], change=change_today(r.get('close'), q, r.get('split', 1.)), volume=q['volume'],
                             rvol=round(q['volume']/(r['volume20']*frac), 2), quote_vwap=q.get('average_price'),
                             high=q.get('day_high'), low=q.get('day_low'), open=q.get('day_open'), book=_book(q),
                             upper=q.get('upper_circuit_limit'), lower=q.get('lower_circuit_limit'),
                             delivery=r.get('delivery'), delivery20=r.get('delivery20'), value20=r['value20']))
        if not rows:
            with self._lock:
                self._state = dict(self._state, status='NO QUOTES', checked=now.isoformat(timespec='seconds'))
            return
        market = sum(x['change'] for x in rows)/len(rows)
        for x in rows:
            x['rel'] = round(x['change']-market, 2)
        rows.sort(key=lambda x: -x['rvol'])
        if deep:
            self._last_deep = time.monotonic()
            for x in [x for x in rows if x['rvol'] >= HUGE][:DEEP]:
                item = dict(segment='NSE_EQ', id=x['id'], kind='stock', instrument='EQUITY', symbol=x['symbol'])
                try:
                    got = measure(self.sm.broker.history(item, now, minutes=1, lookback_days=1), next(r['volume20'] for r in u['rows'] if r['id'] == x['id']))
                except Exception:
                    got = None
                if got:
                    self._deep[x['symbol']] = dict(got, at=now.isoformat(timespec='minutes'), day=str(now.date()))
        huge = []
        for x in rows:
            d = self._deep.get(x['symbol'])
            if d and d['day'] == str(now.date()):
                x.update({k: v for k, v in d.items() if k != 'day'})
            x['kind'] = kind(x)
            x['lean'], x['why'] = lean(x)
            if x['rvol'] >= HUGE:
                huge.append(x)
        with self._lock:
            self._state = dict(status='LIVE', checked=now.isoformat(timespec='seconds'), market=round(market, 2), universe=len(rows),
                               asof=u['asof'], rows=huge[:40], next=[x for x in rows if x['rvol'] < HUGE][:10])
            # Every quoted share, kept for the sector lists (insights/sector_flow.py); the screen still gets the rows above.
            self._all = dict(checked=now.isoformat(timespec='seconds'), day=str(now.date()), market=round(market, 2),
                             rows=[{k: x.get(k) for k in ('symbol', 'id', 'price', 'change', 'volume', 'rvol', 'quote_vwap', 'high', 'low', 'open', 'rel', 'upper', 'lower')}
                                   for x in rows])

    def snapshot(self):
        with self._lock:
            return dict(self._state)

    def everything(self):
        """All shares of the last quote round (about 300), or None before the first one."""
        with self._lock:
            return getattr(self, '_all', None)


def _book(q):
    """Pending buy against sell quantity in the order book, when Dhan sends it. Live only, never measured."""
    b, s = q.get('buy_quantity'), q.get('sell_quantity')
    try:
        b, s = float(b), float(s)
    except (TypeError, ValueError):
        return None
    return round(b/s, 2) if s > 0 else None

