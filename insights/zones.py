"""Buy and sell zones: the quiet bases that price last left with force.

A buy zone (demand) is the base of one to three small candles just before a strong move up; a sell zone (supply) the
base before a strong move down. A buy zone runs from the base's lowest low to its highest candle body, a sell zone from
its lowest candle body to its highest high. A zone stays until a candle closes through its far edge. A fresh zone (price
has not come back yet) is the strongest; every return uses up some of the orders left there, so a zone tested three
times is dropped.

Only completed candles are used and each zone is dated at the candle that confirmed the move, so later candles never
move an earlier zone; they can only test or break it. Zones are areas to watch for a reaction, not signals.

Measured once by zones_study.py on daily charts of liquid NSE shares, zones confirmed January 2024 to November 2025: at the
first return price held and moved one ATR away 46% of the time (5,489 returns), against 48% at a band of the same width just
beyond the zone (5,269). Zones after bigger moves, heavier volume, or quick or late returns did no better. The page says so.
"""
import numpy as np
import pandas as pd

VERSION = 'zones-1'
IMPULSE = 1.5        # The candle that leaves the base moves at least this many ATR (its body).
BASE = 3             # At most this many candles in a base.
QUIET = .6           # A base candle's body is at most this many ATR.
WIDEST = 1.5         # A base wider than this many ATR is a range, not a zone.
TESTS = 3            # A zone tested this often is used up.
NEAR = 8.            # Zones further than this many ATR from the price are not shown.
KEEP = 2             # Zones shown on each side of the price.


def _atr(h, l, c, n=14):
    prev = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h-l, np.fmax(np.abs(h-prev), np.abs(l-prev)))
    if len(tr):
        tr[0] = h[0]-l[0]
    return pd.Series(tr).ewm(alpha=1/n, adjust=False, min_periods=n).mean().to_numpy()


def scan(o, h, l, c, v=None):
    """Every zone with its life: confirmed at candle `at`, tested at `tests`, broken at `broken` (or None)."""
    o, h, l, c = (np.asarray(a, float) for a in (o, h, l, c))
    n = len(c)
    if n < 30:
        return []
    atr = _atr(h, l, c)
    vol = None if v is None else np.asarray(v, float)
    usual = None if vol is None else pd.Series(np.where(vol > 0, vol, np.nan)).rolling(20, min_periods=10).median().shift(1).to_numpy()
    top, bottom = np.maximum(o, c), np.minimum(o, c)
    found = []
    for i in range(16, n):
        size = atr[i-1]
        if not (np.isfinite(size) and size > 0):
            continue
        body = c[i]-o[i]
        if abs(body) < IMPULSE*size:
            continue
        side = 1 if body > 0 else -1
        base = []
        j = i-1
        while j >= 1 and len(base) < BASE and abs(c[j]-o[j]) <= QUIET*size:
            base.append(j)
            j -= 1
        if not base:
            continue
        if side > 0:
            low, high = float(l[base].min()), float(top[base].max())
            if c[i] <= h[base].max():
                continue                                      # The move must leave the base.
        else:
            low, high = float(bottom[base].min()), float(h[base].max())
            if c[i] >= l[base].min():
                continue
        if high-low > WIDEST*size or high <= low:
            continue
        power = abs(body)/size
        surge = None
        if usual is not None and np.isfinite(usual[i]) and usual[i] > 0 and np.isfinite(vol[i]):
            surge = float(vol[i]/usual[i])
        found.append(dict(side=side, low=low, high=high, start=min(base), at=i, power=power, surge=surge, tests=[], broken=None))
    for z in found:                                           # Their later life, candle by candle.
        away = True
        for k in range(z['at']+1, n):
            if (z['side'] > 0 and c[k] < z['low']) or (z['side'] < 0 and c[k] > z['high']):
                z['broken'] = k
                break
            inside = l[k] <= z['high'] if z['side'] > 0 else h[k] >= z['low']
            if inside and away:
                z['tests'].append(k)
                if len(z['tests']) >= TESTS:
                    z['broken'] = k
                    break
            away = not inside
    return found


def current(df, keep=KEEP, near=NEAR, times=None):
    """The zones a chart shows now: up to `keep` buy zones at or below the price and `keep` sell zones at or above it."""
    if df is None or len(df) < 30:
        return []
    v = df['volume'].to_numpy(float) if 'volume' in df else None
    o, h, l, c = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    zones = [z for z in scan(o, h, l, c, v) if z['broken'] is None]
    if not zones:
        return []
    atr = _atr(h, l, c)
    last, size = float(c[-1]), float(atr[-1]) if np.isfinite(atr[-1]) else float(np.nanmean(h-l))
    stamp = times if times is not None else [int(t.timestamp()) for t in df.index]
    out = []
    for side in (1, -1):
        mine = [z for z in zones if (z['high'] <= last+.25*size if side > 0 else z['low'] >= last-.25*size)]
        mine = [z for z in mine if (last-z['high'] if side > 0 else z['low']-last) <= near*size]
        mine.sort(key=lambda z: (last-z['high']) if side > 0 else (z['low']-last))
        for z in mine[:keep]:
            tested = len(z['tests'])
            out.append(dict(side='BUY' if side > 0 else 'SELL', low=round(z['low'], 2), high=round(z['high'], 2), start=int(stamp[z['start']]),
                            confirmed=int(stamp[z['at']]), tests=tested, strength='Fresh' if not tested else 'Tested once' if tested == 1 else f'Tested {tested} times',
                            move_atr=round(z['power'], 1), volume=None if z['surge'] is None else round(z['surge'], 1),
                            inside=bool(z['low'] <= last <= z['high']),
                            distance_pct=round(100*((z['high'] if side > 0 else z['low'])/last-1), 2)))
    return out


def label(zones):
    """One line for the page: where the nearest zones are."""
    buy = [z for z in zones if z['side'] == 'BUY']
    sell = [z for z in zones if z['side'] == 'SELL']
    parts = []
    if buy:
        parts.append(f"buy zone {buy[0]['low']:,.2f} to {buy[0]['high']:,.2f}")
    if sell:
        parts.append(f"sell zone {sell[0]['low']:,.2f} to {sell[0]['high']:,.2f}")
    return 'Nearest ' + ' and '.join(parts) if parts else 'No open buy or sell zone near the price'
