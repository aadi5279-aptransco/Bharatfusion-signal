"""Volume: relative volume, volume by price, VPA, VSA, delivery and the candle traces big money can leave.

Relative volume (RVOL) is a candle's volume over the average of the 20 before it. Candles do not carry bid/ask sizes, so
delta, cumulative volume delta and footprint imbalances cannot be measured here and are never estimated. Every "footprint"
below is evidence seen in candles, not proof of institutional orders.

VSA signals (Tom Williams' terms), each checked on the last 20 candles:
  Selling climax   falling market, ultra-high volume (2.2x), wide candle making a 20-candle low, close off the low
  Buying climax    rising market, ultra-high volume, wide candle making a 20-candle high, close off the high
  Stopping volume  falling market, high volume (1.5x), close in the upper half
  Shakeout/spring  a dip under the 20-candle low that closes back above it, in the upper half
  Upthrust         a push over the 20-candle high that closes back below it, in the lower half
  No demand        an up candle, narrow, on less volume than each of the two before
  No supply        a down candle, narrow, on less volume than each of the two before
  Test of supply   a narrow, quiet candle dipping into the bottom of the range and closing high
  Test of demand   a narrow, quiet candle poking into the top of the range and closing low
"""
from __future__ import annotations

import numpy as np

from insights.technical.ta import num

ORDER_FLOW = ('Bid/ask imbalance, delta, cumulative volume delta and footprint imbalances need tick-by-tick trades or the '
              'order book, which this app does not receive for this share. They cannot be confirmed here and are not estimated.')


def profile(f, look=120, bins=24):
    """Volume by price over the last `look` candles: point of control (POC) and the 70% value area."""
    g = f.tail(look)
    lo, hi = float(g.low.min()), float(g.high.max())
    if not np.isfinite(lo) or hi <= lo or g.volume.sum() <= 0:
        return None
    edges = np.linspace(lo, hi, bins+1)
    l, h, v = g.low.to_numpy(float)[:, None], g.high.to_numpy(float)[:, None], g.volume.to_numpy(float)[:, None]
    over = np.clip(np.minimum(h, edges[1:])-np.maximum(l, edges[:-1]), 0, None)
    width = np.where(h > l, h-l, np.nan)
    share = np.where(np.isfinite(width), over/width, 0.)
    flat = ~np.isfinite(width[:, 0])
    if flat.any():                                     # A candle with one price puts its volume in that price's bin.
        idx = np.clip(np.searchsorted(edges, l[flat, 0], side='right')-1, 0, bins-1)
        share[flat] = 0.
        share[np.flatnonzero(flat), idx] = 1.
    vol = (share*v).sum(0)
    poc = int(np.argmax(vol))
    lo_i = hi_i = poc
    total, got = vol.sum(), vol[poc]
    while got < .7*total and (lo_i > 0 or hi_i < bins-1):
        down = vol[lo_i-1] if lo_i > 0 else -1
        up = vol[hi_i+1] if hi_i < bins-1 else -1
        if up >= down:
            hi_i += 1
            got += vol[hi_i]
        else:
            lo_i -= 1
            got += vol[lo_i]
    mid = (edges[:-1]+edges[1:])/2
    return dict(poc=num(mid[poc]), vah=num(edges[hi_i+1]), val=num(edges[lo_i]), candles=len(g))


def vpa(f):
    """Volume Price Analysis of the last candle and the last 20."""
    x, prev = f.iloc[-1], f.iloc[-2]
    rv = float(x.rvol) if np.isfinite(x.rvol) else np.nan
    move = float(x.close-prev.close)
    a = float(x.atr) if np.isfinite(x.atr) and x.atr > 0 else np.nan
    result = abs(move)/a if np.isfinite(a) else np.nan
    hv, lv = rv >= 1.5, rv <= .7
    up = move > 0
    if hv and up:
        kind = 'High volume + price up: real buying behind the move'
    elif hv and not up:
        kind = 'High volume + price down: real selling behind the move'
    elif lv and up:
        kind = 'Low volume + price up: little buying interest; the rise is not confirmed'
    elif lv and not up:
        kind = 'Low volume + price down: little selling pressure; a quiet dip'
    else:
        kind = 'Average volume: ' + ('price up' if up else 'price down')
    effort = None
    if np.isfinite(rv) and np.isfinite(result):
        if rv >= 1.5 and result < .3:
            effort = 'High effort, little result: heavy volume did not move the price (absorption by the other side)'
        elif rv <= .8 and result >= 1:
            effort = 'Low effort, big result: price moved far on light volume (little opposition)'
        else:
            effort = 'Effort and result in line'
    g = f.tail(20)
    upv = float(g.volume[g.close > g.close.shift()].sum())
    dnv = float(g.volume[g.close < g.close.shift()].sum())
    ratio = upv/dnv if dnv > 0 else None
    return dict(last=kind, effort=effort, rvol=num(rv), prev_ratio=num(x.volume/prev.volume) if prev.volume > 0 else None,
                up_down=num(ratio), supports=('up' if ratio and ratio >= 1.25 else 'down' if ratio and ratio <= .8 else 'neither'))


def vsa(f, look=20):
    """VSA signals of the last `look` candles, latest of each kind, and the balance between them."""
    if len(f) < 30:
        return dict(signals=[], bias=0, verdict='Not enough candles')
    c, o, h, l, v = (f[x].to_numpy(float) for x in ('close', 'open', 'high', 'low', 'volume'))
    rv, clv, sp = f.rvol.to_numpy(float), f.clv.to_numpy(float), f.spread20.to_numpy(float)
    e21 = f.ema21.to_numpy(float)
    n = len(c)
    found = {}
    for i in range(max(22, n-look), n):
        if not np.isfinite(sp[i]) or sp[i] <= 0:
            continue
        spread = (h[i]-l[i])/sp[i]
        lo20, hi20 = l[i-20:i].min(), h[i-20:i].max()
        falling = c[i] < e21[i] and c[i-10] > c[i] if np.isfinite(e21[i]) else False
        rising = c[i] > e21[i] and c[i-10] < c[i] if np.isfinite(e21[i]) else False
        quiet = v[i] < v[i-1] and v[i] < v[i-2]
        narrow = spread < .7
        pos = (c[i]-lo20)/(hi20-lo20) if hi20 > lo20 else .5
        checks = (
            ('Selling climax', 2, falling and rv[i] >= 2.2 and spread >= 1.5 and l[i] <= lo20 and clv[i] >= .35),
            ('Buying climax', -2, rising and rv[i] >= 2.2 and spread >= 1.5 and h[i] >= hi20 and clv[i] <= .65),
            ('Stopping volume', 1, falling and rv[i] >= 1.5 and clv[i] >= .5),
            ('Shakeout (spring)', 2, l[i] < lo20 and c[i] > lo20 and clv[i] >= .5),
            ('Upthrust', -2, h[i] > hi20 and c[i] < hi20 and clv[i] <= .5),
            ('No demand', -1, c[i] > c[i-1] and narrow and quiet and (rising or pos > .7)),
            ('No supply', 1, c[i] < c[i-1] and narrow and quiet),
            ('Test of supply', 1, narrow and quiet and pos < .3 and clv[i] >= .6),
            ('Test of demand', -1, narrow and quiet and pos > .7 and clv[i] <= .4),
        )
        for name, w, hit in checks:
            if hit:
                found[name] = dict(name=name, weight=w, bar=i, when=f.index[i].isoformat(), rvol=num(rv[i]))
    signals = sorted(found.values(), key=lambda s: s['bar'])
    bias = sum(s['weight']*(1 if s['bar'] >= n-5 else .5) for s in signals)
    verdict = ('Accumulation (smart-money buying) more likely' if bias >= 2 else 'Distribution (smart-money selling) more likely'
               if bias <= -2 else 'Balanced: no clear accumulation or distribution in the last 20 candles')
    return dict(signals=signals, bias=round(bias, 1), verdict=verdict)


def legs(f, swings):
    """Average volume of the leg since the last swing against the leg before it."""
    if len(swings) < 2:
        return None
    a, b = swings[-2], swings[-1]
    prior = f.volume.iloc[a['i']:b['i']+1].mean()
    now = f.volume.iloc[b['i']+1:].mean() if b['i']+1 < len(f) else np.nan
    if not (np.isfinite(prior) and np.isfinite(now)) or prior <= 0:
        return None
    going = 'down' if b['kind'] == 'H' else 'up'
    return dict(direction=going, ratio=num(now/prior), since=f.index[b['i']].isoformat())


def delivery(daily, dates, pct):
    """Delivery percentage from the NSE daily file, matched to the daily candles by date."""
    if pct is None or not len(pct):
        return None
    m = dict(zip(dates, pct))
    d = daily.tail(60).copy()
    d['dlv'] = [m.get(t.date().isoformat(), np.nan) for t in d.index]
    d = d[np.isfinite(d.dlv)]
    if not len(d):
        return None
    if len(d) < 10:                                       # Shown, but too few days to compare up and down days.
        return dict(latest=num(d.dlv.iloc[-1], 1), day=d.index[-1].date().isoformat(), avg20=None, avg60=None, up_days=None,
                    down_days=None, qty_ratio=None, days=int(len(d)),
                    read=f'Only {len(d)} of the last 60 sessions have delivery figures in the saved NSE table, too few to compare up and down days')
    last20 = d.tail(20)
    upd = last20.dlv[last20.close > last20.close.shift()].mean()
    dnd = last20.dlv[last20.close < last20.close.shift()].mean()
    qty = d.volume*d.dlv/100
    read = None
    if np.isfinite(upd) and np.isfinite(dnd):
        if upd-dnd >= 5:
            read = 'More shares taken into delivery on up days than on down days: buyers holding, an accumulation sign'
        elif dnd-upd >= 5:
            read = 'More shares delivered on down days than on up days: holders selling out, a distribution sign'
        else:
            read = 'Delivery about the same on up and down days: no clear sign'
    return dict(latest=num(d.dlv.iloc[-1], 1), day=d.index[-1].date().isoformat(), days=int(len(d)), avg20=num(last20.dlv.mean(), 1),
                avg60=num(d.dlv.mean(), 1), up_days=num(upd, 1), down_days=num(dnd, 1),
                qty_ratio=num(qty.tail(5).mean()/qty.tail(20).mean()) if qty.tail(20).mean() > 0 else None, read=read)


def footprints(f, demand=None, supply=None, look=20):
    """Traces in the candles: absorption, aggressive candles and zones defended again and again."""
    g = f.tail(look)
    rng = (g.high-g.low).replace(0, np.nan)
    lower = (g[['open', 'close']].min(axis=1)-g.low)/rng
    upper = (g.high-g[['open', 'close']].max(axis=1))/rng
    big = g.rvol >= 1.8
    out = []

    def add(text, mask, side):
        hits = g.index[mask.fillna(False)]
        if len(hits):
            out.append(dict(text=text, side=side, count=int(len(hits)), last=hits[-1].isoformat()))
    add('Selling absorbed: heavy volume with a long lower wick and a close in the top part of the candle', big & (lower >= .5) & (g.clv >= .6), 1)
    add('Buying absorbed: heavy volume with a long upper wick and a close in the bottom part of the candle', big & (upper >= .5) & (g.clv <= .4), -1)
    wide = (g.high-g.low) >= 1.5*g.atr
    add('Aggressive buying: wide up candle closing near its high on 1.5x volume', wide & (g.clv >= .75) & (g.rvol >= 1.5) & (g.close > g.open), 1)
    add('Aggressive selling: wide down candle closing near its low on 1.5x volume', wide & (g.clv <= .25) & (g.rvol >= 1.5) & (g.close < g.open), -1)
    for z, side in ((demand, 1), (supply, -1)):
        if not z:
            continue
        after = f.iloc[z.get('made', 0)+1:]
        if side > 0:
            held = int(((after.low <= z['high']) & (after.close > z['high'])).sum())
        else:
            held = int(((after.high >= z['low']) & (after.close < z['low'])).sum())
        if held >= 2:
            out.append(dict(text=f"{'Demand' if side > 0 else 'Supply'} zone {z['low']:.2f}-{z['high']:.2f} defended {held} times "
                                 f"(price entered it and closed back {'above' if side > 0 else 'below'})", side=side, count=held, last=None))
    return out
