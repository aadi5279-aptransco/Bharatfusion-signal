"""Divergences between price and RSI, MACD and OBV, and between price and volume.

Two swing lows (or highs) of price, 5 to 60 candles apart, are compared with the indicator at the same candles:
  regular bullish  price lower low,  indicator higher low   (selling losing force; possible turn up)
  hidden bullish   price higher low, indicator lower low    (pullback in an up-trend; continuation)
  regular bearish  price higher high, indicator lower high  (buying losing force; possible turn down)
  hidden bearish   price lower high, indicator higher high  (bounce in a down-trend; continuation)
"Confirmed" when the second swing is confirmed (k candles have passed); "developing" when the last candle is the new
extreme and the indicator disagrees, but the swing is not confirmed yet.
"""
from __future__ import annotations

import numpy as np

NAMES = (('rsi', 'RSI'), ('macd_hist', 'MACD histogram'), ('obv', 'OBV'))


def _pairs(swings, kind):
    pts = [s for s in swings if s['kind'] == kind]
    return [(a, b) for a, b in zip(pts, pts[1:]) if 5 <= b['i']-a['i'] <= 60]


def _kind(p1, p2, o1, o2, low):
    if low:
        if p2 < p1 and o2 > o1:
            return 'Regular bullish'
        if p2 > p1 and o2 < o1:
            return 'Hidden bullish'
    else:
        if p2 > p1 and o2 < o1:
            return 'Regular bearish'
        if p2 < p1 and o2 > o1:
            return 'Hidden bearish'
    return None


def find(f, swings, tf, recent=25, volume=True):
    """`volume` False (index candles carry none): OBV is left out instead of reading a flat line."""
    n = len(f)
    out = []
    for col, name in NAMES:
        if col == 'obv' and not volume:
            continue
        x = f[col].to_numpy(float)
        for kind, low in (('L', True), ('H', False)):
            pr = f.low.to_numpy(float) if low else f.high.to_numpy(float)
            pairs = _pairs(swings, kind)
            if pairs:
                a, b = pairs[-1]
                if b['i'] >= n-recent and np.isfinite(x[a['i']]) and np.isfinite(x[b['i']]):
                    k = _kind(a['price'], b['price'], x[a['i']], x[b['i']], low)
                    if k:
                        out.append(dict(indicator=name, kind=k, timeframe=tf, state='Confirmed', since=f.index[a['i']].isoformat(),
                                        at=f.index[b['i']].isoformat(), bullish=k.endswith('bullish')))
            last = [s for s in swings if s['kind'] == kind]
            if last and n-1-last[-1]['i'] >= 5 and np.isfinite(x[-1]) and np.isfinite(x[last[-1]['i']]):
                s = last[-1]
                seg = pr[s['i']+1:]
                extreme = (pr[-1] <= seg.min()) if low else (pr[-1] >= seg.max())
                if extreme:
                    k = _kind(s['price'], pr[-1], x[s['i']], x[-1], low)
                    if k and k.startswith('Regular'):
                        out.append(dict(indicator=name, kind=k, timeframe=tf, state='Developing', since=f.index[s['i']].isoformat(),
                                        at=f.index[-1].isoformat(), bullish=k.endswith('bullish')))
    return out


def macd_state(f):
    h = f.macd_hist.to_numpy(float)[-4:]
    if len(h) < 4 or not np.isfinite(h).all():
        return None
    grow = abs(h[-1]) > abs(h[-2]) > abs(h[-3])
    shrink = abs(h[-1]) < abs(h[-2]) < abs(h[-3])
    flip = np.sign(h[-1]) != np.sign(h[-4])
    side = 'bullish' if h[-1] > 0 else 'bearish'
    text = (f'MACD histogram turned {side} in the last 3 candles (momentum reversal)' if flip else
            f'{side.title()} momentum expanding' if grow else f'{side.title()} momentum fading (histogram contracting)' if shrink else
            f'{side.title()} momentum steady')
    return text


def volume_price(f):
    """Price against volume over the last 10 candles."""
    if len(f) < 25:
        return []
    g = f.tail(10)
    ret = g.close.iloc[-1]/g.close.iloc[0]-1
    v1, v0 = f.volume.iloc[-5:].mean(), f.volume.iloc[-10:-5].mean()
    a = f.atr.iloc[-1]
    out = []
    if v0 > 0:
        vchg = v1/v0-1
        if ret > 0 and vchg <= -.2:
            out.append('Rising price on falling volume: the advance is losing participation')
        if ret < 0 and vchg <= -.2:
            out.append('Falling price on falling volume: selling is drying up')
        if vchg >= .3 and np.isfinite(a) and abs(g.close.iloc[-1]-g.close.iloc[-5]) < .5*a:
            out.append('Volume rising without price progress: absorption, a turn may be near')
    x = f.iloc[-1]
    prior_high = f.high.iloc[-21:-1].max()
    prior_low = f.low.iloc[-21:-1].min()
    if x.close > prior_high and np.isfinite(x.rvol) and x.rvol < 1.2:
        out.append(f'Breakout above {prior_high:.2f} without volume ({x.rvol:.1f}x): not confirmed')
    if x.close < prior_low and np.isfinite(x.rvol) and x.rvol < 1.2:
        out.append(f'Breakdown below {prior_low:.2f} without volume ({x.rvol:.1f}x): not confirmed')
    hi20, obv20 = f.high.iloc[-20:].max(), f.obv.iloc[-20:].max()
    lo20, obvl20 = f.low.iloc[-20:].min(), f.obv.iloc[-20:].min()
    if x.high >= hi20 and x.obv < obv20:
        out.append('New 20-candle high not confirmed by OBV (distribution risk)')
    if x.low <= lo20 and x.obv > obvl20:
        out.append('New 20-candle low not confirmed by OBV (accumulation sign)')
    return out
