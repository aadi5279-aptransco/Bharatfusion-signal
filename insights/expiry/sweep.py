"""The sweep-and-retest call: ten conditions that must happen in this order on completed five-minute candles (the user, 31 Dec 2026).

For a CE (a PE is the same upside down, from the previous day's high or equal highs):
   1  price comes to the previous day's low, the session low or equal lows
   2  it breaks below that level
   3  a candle closes back above it, at most 3 candles later
   4  a strong up candle (displacement): body of one ATR or more, closing in the top third of its range
   5  CHoCH: a close above the last small swing high before the sweep
   6  BOS: a close above the last lower high (the wider swing) before the sweep
   7  a bullish fair value gap of at least 0.1 ATR forms in that move
   8  price comes back into that gap, or into the order block the move started from
   9  the candle that confirms the retest closes above the VWAP
  10  the displacement candle traded at least 1.5 times the average volume of the 20 candles before it
Entry  only when a candle has closed up and out of the retested zone: never on the sweep itself.
SL1    below the retested zone: the retest has failed.      SL2  below the sweep low with a quarter ATR of room: the idea is dead.
T1     the VWAP or the nearest internal high (PE: low), T2 the high of the session before (PE: the session's low), T3 the previous day's
       high (PE: low) or the next outer one. A level nearer than 1, 2 or 3 times the risk to SL1 is passed over for the next.

Before this module the app looked at most of these one by one, and any single one could give a call; the order was never asked for.
The walk is a pure function of the candles: the same candles always give the same calls, whenever and however often they are read.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

STEPS = ('Price reaches a liquidity level', 'Price breaks through it', 'A candle closes back inside', 'Strong candle away from it', '5-minute CHoCH',
         'Break of structure (BOS)', 'Fair value gap forms', 'Price comes back to the gap or order block', 'Right side of the VWAP', 'Volume expands on the strong candle')


@dataclass(frozen=True)
class Rule:
    reclaim: int = 3            # candles to close back inside
    displace: int = 6           # candles after that for the strong candle
    body: float = 1.            # of the ATR
    structure: int = 24         # candles after the close back inside for CHoCH, BOS and the gap (two hours)
    retest: int = 24            # candles after that for the retest
    hold: int = 3               # candles from the touch to the confirming close
    volume: float = 1.5
    room: float = .25           # ATR below the sweep low
    old: int = 6                # a session low counts as liquidity after 30 minutes
    equal: float = .15          # ATR between two lows that count as equal
    minor: int = 1
    major: int = 3
    session_high: bool = False  # the user's PE list has no session high
    wait: int = 15              # minutes after the open before the first sweep counts
    need: tuple = (4, 5, 6, 7, 8, 9, 10)          # the study leaves single conditions out; the app needs them all


@dataclass(frozen=True)
class Market:
    opens: int
    closes: int
    last: int                   # last minute a call may be given
    out: int                    # every call is closed by then
    split: int = 0              # MCX: the evening session starts here, and "the session before" is the morning


NSE = Market(555, 930, 870, 915)
MCX = Market(540, 1435, 1365, 1420, 1020)


def _atr(h, l, c, n=14):
    p = np.r_[c[0], c[:-1]]
    tr = np.maximum(h-l, np.maximum(abs(h-p), abs(l-p)))
    return pd.Series(tr).ewm(alpha=1/n, adjust=False, min_periods=n).mean().to_numpy()


def _pivot_highs(h, k):
    """[(bar, price)] of highs above the k candles each side; known k candles later."""
    out = []
    for i in range(k, len(h)-k):
        if h[i] > h[i-k:i].max() and h[i] >= h[i+1:i+k+1].max():
            out.append((i, float(h[i])))
    return out


def prepare(f, market, volume=None):
    """Arrays of up to a few sessions. `f`: five-minute candles, oldest first. `volume`: a frame with close and volume at the same
    times when the candles themselves have none (an index: its future's)."""
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    day = f.index.normalize()
    minute = (f.index.hour*60+f.index.minute).to_numpy()
    if volume is not None and len(volume):
        g = volume.reindex(f.index)
        v, src = g.volume.to_numpy(float), g.close.to_numpy(float)
    else:
        v, src = f.volume.to_numpy(float), c
    v = np.where(np.isfinite(v), v, 0.)
    codes = pd.factorize(day)[0]
    known = np.zeros(len(c), bool)
    vwap = np.full(len(c), np.nan)
    for d in np.unique(codes):
        w = np.flatnonzero(codes == d)
        tp = (h[w]+l[w]+c[w])/3
        vv = v[w]
        if (vv > 0).mean() > .5:                                  # the VWAP of the contract that traded, moved to the index's level
            x = np.where(np.isfinite(src[w]), tp+(src[w]-c[w]), 0.)
            s = np.cumsum(vv)
            vwap[w] = np.where(s > 0, np.cumsum(x*vv)/np.where(s > 0, s, 1), np.nan)-np.where(np.isfinite(src[w]), src[w]-c[w], 0.)
            known[w] = True
        else:                                                     # no volume anywhere: the day's average price stands in
            vwap[w] = np.cumsum(tp)/np.arange(1, len(w)+1)
    base = pd.Series(v).rolling(20, min_periods=10).mean().shift(1).to_numpy()
    return dict(o=o, h=h, l=l, c=c, v=v, rv=np.where(base > 0, v/np.where(base > 0, base, 1), np.nan), known=known, vwap=vwap, atr=_atr(h, l, c), codes=codes, minute=minute,
                index=f.index, market=market)


def _side(b, s):
    """The arrays as a buyer sees them; a seller sees them upside down."""
    if s > 0:
        return b
    return dict(b, o=-b['o'], h=-b['l'], l=-b['h'], c=-b['c'], vwap=-b['vwap'])


def walk(b, day, side, rule=Rule()):
    """(calls of that session and side, the state at the last candle). A call: bar (the confirming candle), entry, sl1, sl2, targets, steps."""
    x = _side(b, side)
    o, h, l, c, atr, vw, rv, m, mk = x['o'], x['h'], x['l'], x['c'], x['atr'], x['vwap'], x['rv'], x['minute'], x['market']
    today = np.flatnonzero(x['codes'] == day)
    if not len(today) or today[0] < 30:
        return [], None
    a0, end = int(today[0]), int(today[-1])+1
    before = np.flatnonzero(x['codes'] == day-1)
    pdl, pdh = float(l[before].min()), float(h[before].max())
    since = max(0, int(before[0]))
    small = [(i+since, p) for i, p in _pivot_highs(h[since:end], rule.minor)]
    wide = [(i+since, p) for i, p in _pivot_highs(h[since:end], rule.major)]
    lows = [(i+since, -p) for i, p in _pivot_highs(-l[since:end], 2)]
    need, calls, q, last = set(rule.need), [], None, None

    def levels(j):
        got = [("previous day's low" if side > 0 else "previous day's high", pdl)]
        if j-a0 > rule.old and (side > 0 or rule.session_high):
            i = a0+int(np.argmin(l[a0:j]))
            if i <= j-rule.old and h[i:j].max()-l[i] >= atr[j-1]:
                got.append(('session low' if side > 0 else 'session high', float(l[i])))
        seen = [(i, p) for i, p in lows if i+2 < j and l[i+1:j].min() >= p-1e-9]          # still untouched
        tol = rule.equal*atr[j-1]
        for (i, p), (k, r) in zip(seen, seen[1:]):
            if abs(p-r) <= tol and k-i >= 4:
                got.append(('equal lows' if side > 0 else 'equal highs', min(p, r)))
        return got

    def start(j, name, level):
        s_ = [p for i, p in small if i+rule.minor < j+1 and i < j]
        w_ = [p for i, p in wide if i+rule.major < j+1 and i < j]
        a, z = (s_[-1] if s_ else None), (w_[-1] if w_ else None)
        if a is None or z is None:
            return None
        return dict(name=name, level=level, sweep=j, low=float(l[j]), back=None, strong=None, weak=None, choch=None, bos=None, small=min(a, z), wide=max(a, z), gaps=[], ready=None,
                    touch=None, zone=None, block=None)

    def order_block(q_):
        for i in range(q_['strong'], max(a0, q_['strong']-6)-1, -1):
            if c[i] < o[i]:
                return dict(low=float(l[i]), high=float(h[i]), bar=i, kind='order block')
        return None

    for j in range(a0+1, end):
        a = atr[j-1]
        if not np.isfinite(a) or a <= 0:
            continue
        if q is None:
            if m[j] < mk.opens+rule.wait:
                continue
            hit = [(n, p) for n, p in levels(j) if c[j-1] > p > l[j]]
            if not hit:
                continue
            inside = [z for z in hit if c[j] > z[1]] or hit
            name, level = max(inside, key=lambda z: z[1])
            q = start(j, ' and '.join(dict.fromkeys(n for n, p in inside)), level)
            if q is None:
                continue
        elif l[j] < q['low']:                                     # a new extreme: the sweep starts again, or it was a real break
            if q['back'] is not None:
                if c[j] > q['level']:
                    q = start(j, q['name'], q['level']) or q
                else:
                    last, q = dict(q, ended='price went back through the sweep', at=j), None
                    continue
            q['low'] = min(q['low'], float(l[j]))
        if q['back'] is None:
            if c[j] > q['level']:
                q['back'] = j
            elif j-q['sweep'] >= rule.reclaim:
                last, q = dict(q, ended='it did not close back inside: a real break', at=j), None
                continue
        if q['back'] is None:
            continue
        rng = h[j]-l[j]
        if q['strong'] is None and c[j]-o[j] >= rule.body*a and rng > 0 and (h[j]-c[j])/rng <= 1/3 and j <= q['back']+rule.displace:
            if 10 not in need or not x['known'][j] or rv[j] >= rule.volume:
                q['strong'] = j
            else:
                q['weak'] = j                                     # strong in price, but without the volume
        if q['strong'] is None and j >= q['back']+rule.displace and 4 in need:
            last, q = dict(q, ended='no strong candle followed' if q['weak'] is None else 'the strong candle had no volume behind it', at=j), None
            continue
        if q['choch'] is None and c[j] > q['small']:
            q['choch'] = j
        if q['bos'] is None and c[j] > q['wide']:
            q['bos'] = j
        if j-2 >= a0 and j-2 >= q['sweep']-1 and l[j]-h[j-2] >= .1*a and q['ready'] is None:
            q['gaps'].append(dict(low=float(h[j-2]), high=float(l[j]), bar=j, kind='fair value gap'))
        done = ((4 not in need or q['strong'] is not None) and (5 not in need or q['choch'] is not None) and (6 not in need or q['bos'] is not None) and
                (7 not in need or q['gaps']))
        if q['ready'] is None:
            if done:
                q['ready'] = j
                q['block'] = order_block(q) if q['strong'] is not None else None
            elif j-q['back'] >= rule.structure:
                last, q = dict(q, ended='the structure did not turn in two hours', at=j), None
            if q is None or 8 in need or q['ready'] is None:
                continue
        zones = q['gaps']+([q['block']] if q['block'] else [])
        if 8 in need:
            if j <= q['ready']:
                continue
            floor = min(z['low'] for z in zones) if zones else q['low']
            if c[j] < floor:
                last, q = dict(q, ended='price fell back through the gap and the order block', at=j), None
                continue
            touched = [z for z in zones if l[j] <= z['high']]
            if touched:
                q['touch'], q['zone'] = j, min(touched, key=lambda z: z['high'])
            if q['touch'] is None or j-q['touch'] > rule.hold:
                if j-q['ready'] >= rule.retest:
                    last, q = dict(q, ended='price never came back for the retest', at=j), None
                continue
            if not (c[j] > o[j] and c[j] > q['zone']['high']):
                continue
        if 9 in need and not c[j] > vw[j]:
            continue
        if m[j] >= mk.last:
            last, q = dict(q, ended='too late in the session for a new call', at=j), None
            continue
        calls.append(_call(q, j, x, a, a0, pdh, small, wide, side, rule))
        last, q = dict(q, ended='call given', at=j), None
    return calls, dict(active=q, last=last, a0=a0, levels=[(n, side*p) for n, p in levels(end)] if np.isfinite(atr[end-1]) else [], close=side*float(c[-1]), vwap=side*float(vw[-1]) if np.isfinite(vw[-1]) else None,
                       atr=float(atr[-1]), side=side)


def _call(q, j, x, a, a0, pdh, small, wide, side, rule):
    c, h, l, vw, mk, m = x['c'], x['h'], x['l'], x['vwap'], x['market'], x['minute']
    e = float(c[j])
    sl2 = q['low']-rule.room*a
    near = min(q['zone']['low'], float(l[q['touch']:j+1].min())) if q['zone'] else e-.5*(e-sl2)
    sl1 = max(min(near-.1*a, e-.6*a), sl2+.25*(e-sl2))            # inside the candles' noise is no stop; and always before SL2
    r = e-sl1
    up = [p for i, p in small if i+rule.minor <= j and p > e and h[i+1:j+1].max() <= p]
    outer = [p for i, p in wide if i+rule.major <= j and p > e and h[i+1:j+1].max() <= p]
    if mk.split and m[j] >= mk.split and side > 0:
        w = np.arange(a0, j+1)[m[a0:j+1] < mk.split]
        session = float(h[w].max()) if len(w) else float(h[a0:j+1].max())
    else:
        session = float(h[a0:j+1].max())
    t = []
    for k, cands in enumerate(([vw[j]]+up, [session]+outer, [pdh]+outer), 1):
        least = max(e+k*r, t[-1]+.5*r if t else 0.)
        good = sorted(p for p in cands if np.isfinite(p) and p >= least and p <= e+(2*k+2)*r)
        first = cands[0]
        t.append(first if k > 1 and first in good else good[0] if good else least)
    steps = [(1, q['sweep']), (2, q['sweep']), (3, q['back']), (4, q['strong']), (5, q['choch']), (6, q['bos']), (7, q['gaps'][0]['bar'] if q['gaps'] else None), (8, q['touch']), (9, j),
             (10, q['strong'] if x['known'][j] else None)]
    return dict(side=side, bar=j, sweep=q['sweep'], name=q['name'], level=side*q['level'], extreme=side*q['low'], entry=side*e, sl1=side*sl1, sl2=side*sl2, targets=[side*p for p in t],
                zone=None if not q['zone'] else dict(kind=q['zone']['kind'], low=min(side*q['zone']['low'], side*q['zone']['high']), high=max(side*q['zone']['low'], side*q['zone']['high'])),
                steps=steps, atr=float(a), volume=float(x['rv'][q['strong']]) if q['strong'] is not None and x['known'][q['strong']] else None)


def follow(call, b, day):
    """How the call went on the underlying: half out at SL1, all out at SL2; after T1 the stop is the entry, after T2 it is T1; out at T3
    or at the end. Returns dict(status, stage, half, closed, points): points as the average of the two halves."""
    s, j = call['side'], call['bar']
    o, h, l, c = (b['o'], b['h'], b['l'], b['c']) if s > 0 else (-b['o'], -b['l'], -b['h'], -b['c'])
    e, sl1, sl2, t = s*call['entry'], s*call['sl1'], s*call['sl2'], [s*p for p in call['targets']]
    idx = np.flatnonzero(b['codes'] == day)
    stage, left, got, half = 0, 1., 0., None
    for i in range(j+1, int(idx[-1])+1):
        if b['minute'][i] >= b['market'].out:
            return dict(status='TIME', stage=stage, half=half, closed=i, points=got+left*(o[i]-e))
        stop = sl2 if stage == 0 else e if stage == 1 else t[0]
        if stage == 0 and half is None and l[i] <= sl1:
            half, got, left = i, .5*(min(o[i], sl1)-e), .5
        if l[i] <= stop:
            return dict(status='SL2' if stage == 0 else 'TRAIL', stage=stage, half=half, closed=i, points=got+left*(min(o[i], stop)-e))
        while stage < 3 and h[i] >= t[stage]:
            stage += 1
        if stage == 3:
            return dict(status='T3', stage=3, half=half, closed=i, points=got+left*(t[2]-e))
    return dict(status='OPEN', stage=stage, half=half, closed=None, points=got+left*(c[int(idx[-1])]-e))


def one_at_a_time(b, day, rule=Rule(), limit=3):
    """The session's calls of both sides in order: while one is open no other is given, on either side, and a new one needs a sweep
    that came after the last call. Each with its outcome so far."""
    both = sorted((x for s in (1, -1) for x in walk(b, day, s, rule)[0]), key=lambda x: (x['bar'], x['sweep']))
    out, free, after = [], -1, -1
    for x in both:
        if len(out) >= limit or x['bar'] < free or x['sweep'] <= after:
            continue
        y = follow(x, b, day)
        out.append(dict(x, outcome=y))
        free, after = (y['closed'] if y['closed'] is not None else 10**9), x['bar']
    return out


def progress(state, b):
    """The ten conditions of one side as they stand, for the screen: [(step, True / False, when it was met, text)], and what is missing."""
    q, s = state['active'], state['side']
    f = lambda v: f'{s*v:,.0f}' if abs(v) >= 1000 else f'{s*v:,.2f}'
    at = lambda i: (b['index'][i]+pd.Timedelta(minutes=5)).strftime('%H:%M')
    beyond, back, up = ('below', 'above', 'up') if s > 0 else ('above', 'below', 'down')
    if q is None:
        near = sorted((z for z in state['levels'] if s*(state['close']-z[1]) > 0), key=lambda z: abs(z[1]-state['close']))
        named = ' or '.join(f'{n} {p:,.0f}' for n, p in {round(p, 1): (n, p) for n, p in near}.values())
        return [(k, False, None, None) for k in range(1, 11)], (f'price to break {beyond} the {named}' if named else
                                                                f"equal {'lows' if s > 0 else 'highs'} to form: price is already {beyond} the previous day's {'low' if s > 0 else 'high'}")
    strong, known = q['strong'], b['known'][q['sweep']]
    ready, touch = q['ready'] is not None, q['touch']
    zones = q['gaps']+([q['block']] if q['block'] else [])
    top = max(zones, key=lambda z: z['high']) if zones else None
    right = state['vwap'] is not None and s*state['close'] > s*state['vwap']
    rows = [(1, True, at(q['sweep']), f"{q['name']} {f(q['level'])}"), (2, True, at(q['sweep']), f"traded to {f(q['low'])}"),
            (3, q['back'] is not None, at(q['back']) if q['back'] is not None else None, None), (4, strong is not None, at(strong) if strong is not None else None, None),
            (5, q['choch'] is not None, at(q['choch']) if q['choch'] is not None else None, f"past {f(q['small'])}"),
            (6, q['bos'] is not None, at(q['bos']) if q['bos'] is not None else None, f"past {f(q['wide'])}"),
            (7, bool(q['gaps']), at(q['gaps'][0]['bar']) if q['gaps'] else None, None),
            (8, touch is not None, at(touch) if touch is not None else None, None),
            (9, right, None, f"now at {state['vwap']:,.0f}" if state['vwap'] is not None else None),
            (10, bool(strong is not None and known), at(strong) if strong is not None and known else None, None if known else 'no volume data')]
    wait = (f"a 5-minute close back {back} {f(q['level'])}" if q['back'] is None else
            f"a strong {up} candle with volume" if strong is None else
            f"a 5-minute close {back} {f(q['small'])} (CHoCH)" if q['choch'] is None else
            f"a 5-minute close {back} {f(q['wide'])} (BOS)" if q['bos'] is None else
            'a fair value gap' if not q['gaps'] else
            f"price to come back to {f(top['high'])}" if ready and touch is None and top else
            f"a candle closing {up} and {back} {f(q['zone']['high'])}" if touch is not None and q['zone'] else 'the next candle')
    if touch is not None and not right:
        wait += ', and on the right side of the VWAP'
    return rows, wait


def without(*steps):
    return replace(Rule(), need=tuple(n for n in Rule().need if n not in steps))
