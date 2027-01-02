"""Market structure and Smart Money Concepts from candles, by fixed rules.

Swings     A swing high is the highest high of the k candles each side of it (a low the same way). It is known only k
           candles later, and never before. Consecutive highs (or lows) keep the more extreme one, so highs and lows
           alternate. Each is labelled against the previous one: HH, LH or EQH (lows HL, LL, EQL; "equal" = within 0.1 ATR).
BOS/CHoCH  A close beyond the latest unbroken swing. With the trend it is a break of structure (BOS); against it, a change
           of character (CHoCH), which turns the trend. External structure uses wide swings, internal structure narrow ones.
Strong/weak The low that started the move which broke structure up is the strong (protected) low; the high still ahead of
           an up-trend is weak (it is where the stops and the next target sit). Down-trends the other way round.
Order block The last down candle before the move that broke structure up (bullish), or the last up candle before a break
           down (bearish). Valid until a close beyond its far side; "tested" once price traded back into it.
Breaker /  When a CHoCH ends a trend, the candle at the failed extreme becomes a breaker block if that extreme had swept the
mitigation previous swing (a higher high, or lower low), or a mitigation block if it had not (a lower high, or higher low).
FVG        Three candles where the third one's low is above the first one's high (bullish) or its high below the first
           one's low (bearish), at least 0.1 ATR wide. CE is its middle. Filled once price traded through it.
Liquidity  Untaken swing highs (buy-side, BSL) and lows (sell-side, SSL), equal highs and lows, and the previous day, week
           and month extremes. A sweep is a wick beyond such a level with the close back inside; a stop hunt is a sweep on
           1.5x the usual volume.
Premium /  The dealing range runs from the last external swing low to the last external swing high (stretched to any
discount   later extreme). Above its middle is premium (sell side), below is discount (buy side). OTE is 62-79% of the
           range back from the extreme.
"""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from insights.technical.ta import num


def _stamp(f, i):
    try:
        return f.index[int(i)].isoformat()
    except (IndexError, TypeError, ValueError):
        return None


def pivots(f, k):
    """Alternating swing points: dicts with i (bar), at (bar when known), kind H or L, price and label."""
    h, l, c, o = (f[x].to_numpy(float) for x in ('high', 'low', 'close', 'open'))
    n = len(h)
    if n < 2*k+1:
        return []
    wh, wl = sliding_window_view(h, 2*k+1), sliding_window_view(l, 2*k+1)
    mid_h, mid_l = wh[:, k], wl[:, k]
    left_h = wh[:, :k].max(1) if k else np.full(len(mid_h), -np.inf)
    left_l = wl[:, :k].min(1) if k else np.full(len(mid_l), np.inf)
    is_h = (mid_h >= wh.max(1)) & (mid_h > left_h)
    is_l = (mid_l <= wl.min(1)) & (mid_l < left_l)
    raw = []
    for j in np.flatnonzero(is_h | is_l):
        i = j+k
        both = is_h[j] and is_l[j]
        pts = [('H', h[i]), ('L', l[i])]
        if both and c[i] < o[i]:
            pts.reverse()                       # A down candle made its high first.
        for kind, price in pts:
            if (kind == 'H' and is_h[j]) or (kind == 'L' and is_l[j]):
                raw.append(dict(i=i, at=i+k, kind=kind, price=float(price)))
    out = []
    for s in raw:
        if out and out[-1]['kind'] == s['kind']:
            better = s['price'] > out[-1]['price'] if s['kind'] == 'H' else s['price'] < out[-1]['price']
            if better:
                out[-1] = s
            continue
        out.append(s)
    return out


def label(swings, atr):
    last = {}
    for s in swings:
        p = last.get(s['kind'])
        tol = .1*atr[s['i']] if np.isfinite(atr[s['i']]) else 0.
        if p is None:
            s['label'] = 'H' if s['kind'] == 'H' else 'L'
        elif s['kind'] == 'H':
            s['label'] = 'EQH' if abs(s['price']-p) <= tol else 'HH' if s['price'] > p else 'LH'
        else:
            s['label'] = 'EQL' if abs(s['price']-p) <= tol else 'LL' if s['price'] < p else 'HL'
        last[s['kind']] = s['price']
    return swings


def structure(f, swings):
    """Walk the closes: (trend +1/-1/0, events). Each event has t, dir, kind BOS/CHoCH, level, origin bar."""
    c, h, l = (f[x].to_numpy(float) for x in ('close', 'high', 'low'))
    order = sorted(swings, key=lambda s: s['at'])
    trend, events, sh, sl, k = 0, [], None, None, 0
    for t in range(len(c)):
        while k < len(order) and order[k]['at'] <= t:
            s = order[k]
            if s['kind'] == 'H':
                sh = dict(s, broken=False)
            else:
                sl = dict(s, broken=False)
            k += 1
        if sh and not sh['broken'] and c[t] > sh['price']:
            o = sh['i']+int(np.argmin(l[sh['i']:t+1]))
            events.append(dict(t=t, dir=1, kind='CHoCH' if trend == -1 else 'BOS', level=sh['price'], swing=sh['i'], origin=o))
            trend, sh['broken'] = 1, True
        if sl and not sl['broken'] and c[t] < sl['price']:
            o = sl['i']+int(np.argmax(h[sl['i']:t+1]))
            events.append(dict(t=t, dir=-1, kind='CHoCH' if trend == 1 else 'BOS', level=sl['price'], swing=sl['i'], origin=o))
            trend, sl['broken'] = -1, True
    return trend, events


def _suffix(a, fn):
    """out[i] = fn over a[i+1:], with +-inf when empty."""
    fill = np.inf if fn is np.minimum else -np.inf
    out = np.full(len(a), fill)
    if len(a) > 1:
        out[:-1] = fn.accumulate(a[::-1])[::-1][1:]
    return out


def _block(f, origin, bullish, atr):
    """The order-block candle for a move that started at `origin`: the last opposite candle at or just before it."""
    o, c, h, l = (f[x].to_numpy(float) for x in ('open', 'close', 'high', 'low'))
    pick = origin
    for j in range(origin, max(-1, origin-4), -1):
        if (c[j] < o[j]) if bullish else (c[j] > o[j]):
            pick = j
            break
    lo, hi = float(l[pick]), float(h[pick])
    a = atr[pick] if np.isfinite(atr[pick]) else hi-lo
    if hi-lo > 1.5*a:                                  # A very long candle: keep the body side only.
        if bullish:
            hi = float(max(o[pick], c[pick]))
        else:
            lo = float(min(o[pick], c[pick]))
    return pick, lo, hi


def blocks(f, events, swings, atr):
    """Order blocks, breaker blocks and mitigation blocks with their state at the last candle."""
    c, h, l = (f[x].to_numpy(float) for x in ('close', 'high', 'low'))
    n = len(c)
    min_low, max_high = _suffix(l, np.minimum), _suffix(h, np.maximum)
    min_close, max_close = _suffix(c, np.minimum), _suffix(c, np.maximum)
    out = []
    for ev in events:
        bull = ev['dir'] > 0
        pick, lo, hi = _block(f, ev['origin'], bull, atr)
        t = ev['t']
        broken = (min_close[t] < lo) if bull else (max_close[t] > hi)
        tested = (min_low[t] <= hi) if bull else (max_high[t] >= lo)
        out.append(dict(type='Bullish order block' if bull else 'Bearish order block', side=1 if bull else -1,
                        low=lo, high=hi, bar=pick, made=t, event=ev['kind'], valid=not broken, tested=bool(tested and t < n-1)))
        if ev['kind'] == 'CHoCH':
            # The swing that was just broken held the old trend's order block (the last up candle at a swing high before
            # a CHoCH up, the last down candle at a swing low before a CHoCH down). If the move between took the previous
            # swing's stops (a lower low, or a higher high) it is a breaker block; if it fell short, a mitigation block.
            before = [s for s in swings if s['i'] < ev['swing'] and s['kind'] == ('L' if bull else 'H')]
            if not before:
                continue
            ext = float(l[ev['origin']] if bull else h[ev['origin']])
            swept = ext < before[-1]['price'] if bull else ext > before[-1]['price']
            j, blo, bhi = _block(f, ev['swing'], not bull, atr)
            # A failed bearish candle zone becomes support after a CHoCH up (and the other way round).
            gone = (min_close[t] < blo) if bull else (max_close[t] > bhi)
            out.append(dict(type=('Bullish ' if bull else 'Bearish ')+('breaker block' if swept else 'mitigation block'),
                            side=1 if bull else -1, low=blo, high=bhi, bar=j, made=t, event='CHoCH', valid=not gone,
                            tested=bool(((min_low[t] <= bhi) if bull else (max_high[t] >= blo)) and t < n-1)))
    return out


def gaps(f, atr, keep=40):
    """Fair value gaps: the recent ones and every older one still unfilled."""
    h, l = f.high.to_numpy(float), f.low.to_numpy(float)
    n = len(h)
    min_low, max_high = _suffix(l, np.minimum), _suffix(h, np.maximum)
    out = []
    for i in range(2, n):
        a = atr[i] if np.isfinite(atr[i]) else np.nan
        if not np.isfinite(a):
            continue
        if l[i] > h[i-2] and l[i]-h[i-2] >= .1*a:
            lo, hi, side = h[i-2], l[i], 1
            depth = (hi-min(min_low[i], hi))/(hi-lo)
        elif h[i] < l[i-2] and l[i-2]-h[i] >= .1*a:
            lo, hi, side = h[i], l[i-2], -1
            depth = (max(max_high[i], lo)-lo)/(hi-lo)
        else:
            continue
        depth = float(min(max(depth, 0.), 1.)) if i < n-1 else 0.
        if depth < 1 or i >= n-keep:
            out.append(dict(type='Bullish FVG' if side > 0 else 'Bearish FVG', side=side, low=float(lo), high=float(hi),
                            ce=float((lo+hi)/2), bar=i, filled=depth >= 1, mitigated=depth >= .5, depth=round(depth, 2)))
    return out


def liquidity(f, swings, atr, rvol, recent=30):
    """Untaken levels on each side, equal highs/lows, and the sweeps of the last `recent` candles."""
    c, h, l = (f[x].to_numpy(float) for x in ('close', 'high', 'low'))
    n = len(c)
    a = atr[-1] if np.isfinite(atr[-1]) else 0.
    bsl, ssl, sweeps = [], [], []
    for s in swings:
        start = s['at']+1 if s['at'] < n else n
        seg_h, seg_l = h[start:], l[start:]
        if s['kind'] == 'H':
            hit = np.flatnonzero(seg_h > s['price'])
            if not len(hit):
                bsl.append(dict(level=s['price'], bar=s['i'], label=s.get('label')))
                continue
            u = start+int(hit[0])
            if c[u] < s['price'] and u >= n-recent:
                sweeps.append(dict(side='BSL', level=s['price'], bar=u, when=_stamp(f, u), rvol=num(rvol[u]),
                                   hunt=bool(np.isfinite(rvol[u]) and rvol[u] >= 1.5)))
        else:
            hit = np.flatnonzero(seg_l < s['price'])
            if not len(hit):
                ssl.append(dict(level=s['price'], bar=s['i'], label=s.get('label')))
                continue
            u = start+int(hit[0])
            if c[u] > s['price'] and u >= n-recent:
                sweeps.append(dict(side='SSL', level=s['price'], bar=u, when=_stamp(f, u), rvol=num(rvol[u]),
                                   hunt=bool(np.isfinite(rvol[u]) and rvol[u] >= 1.5)))
    tol = .1*a if a else 0.
    eqh = [dict(level=max(x['level'], y['level']), bars=(x['bar'], y['bar'])) for x, y in zip(bsl, bsl[1:]) if abs(x['level']-y['level']) <= tol]
    eql = [dict(level=min(x['level'], y['level']), bars=(x['bar'], y['bar'])) for x, y in zip(ssl, ssl[1:]) if abs(x['level']-y['level']) <= tol]
    price = c[-1]
    above = sorted((x for x in bsl if x['level'] > price), key=lambda x: x['level'])
    below = sorted((x for x in ssl if x['level'] < price), key=lambda x: -x['level'])
    return dict(bsl=above, ssl=below, equal_highs=eqh, equal_lows=eql, sweeps=sorted(sweeps, key=lambda x: x['bar']))


def dealing_range(f, swings):
    h, l, c = f.high.to_numpy(float), f.low.to_numpy(float), float(f.close.iloc[-1])
    hs = [s for s in swings if s['kind'] == 'H']
    ls = [s for s in swings if s['kind'] == 'L']
    if not hs or not ls:
        return None
    sh, sl = hs[-1], ls[-1]
    hi = max(sh['price'], float(h[min(sh['i'], sl['i']):].max()))
    lo = min(sl['price'], float(l[min(sh['i'], sl['i']):].min()))
    if hi <= lo:
        return None
    pos = (c-lo)/(hi-lo)
    r = hi-lo
    return dict(high=hi, low=lo, eq=(hi+lo)/2, position=round(pos, 3),
                zone='Premium' if pos > .55 else 'Discount' if pos < .45 else 'Equilibrium',
                ote_long=(hi-.79*r, hi-.618*r), ote_short=(lo+.618*r, lo+.79*r))


def analyse(f, k_ext=5, k_int=2):
    """Everything above for one timeframe. `f` comes from ta.features."""
    atr = f.atr.to_numpy(float)
    rvol = f.rvol.to_numpy(float)
    ext = label(pivots(f, k_ext), atr)
    inn = label(pivots(f, k_int), atr)
    trend, events = structure(f, ext)
    itrend, ievents = structure(f, inn)
    obs = blocks(f, events, ext, atr)+blocks(f, ievents[-12:], inn, atr)
    fv = gaps(f, atr)
    liq = liquidity(f, inn, atr, rvol)
    dr = dealing_range(f, ext)
    strong = weak = None
    last_up = next((e for e in reversed(events) if e['dir'] > 0), None)
    last_dn = next((e for e in reversed(events) if e['dir'] < 0), None)
    if trend > 0 and last_up:
        strong = dict(kind='Strong (protected) low', price=float(f.low.iloc[last_up['origin']]), when=_stamp(f, last_up['origin']))
        hs = [s for s in ext if s['kind'] == 'H']
        weak = dict(kind='Weak high (target)', price=hs[-1]['price'], when=_stamp(f, hs[-1]['i'])) if hs else None
    elif trend < 0 and last_dn:
        strong = dict(kind='Strong (protected) high', price=float(f.high.iloc[last_dn['origin']]), when=_stamp(f, last_dn['origin']))
        ls = [s for s in ext if s['kind'] == 'L']
        weak = dict(kind='Weak low (target)', price=ls[-1]['price'], when=_stamp(f, ls[-1]['i'])) if ls else None
    return dict(trend=trend, internal=itrend, swings=ext, internal_swings=inn, events=events, internal_events=ievents,
                blocks=obs, fvgs=fv, liquidity=liq, range=dr, strong=strong, weak=weak)


def nearest(zones, price, side):
    """The closest valid zone below the price for side +1 (demand), above it for side -1 (supply)."""
    best = None
    for z in zones:
        if z['side'] != side or not z.get('valid', True) or z.get('filled'):
            continue
        if side > 0 and z['low'] < price:
            d = price-min(z['high'], price)
        elif side < 0 and z['high'] > price:
            d = max(z['low'], price)-price
        else:
            continue
        if best is None or d < best[0]:
            best = (d, z)
    return best[1] if best else None
