"""Is this breakout likely to be fake? A check laid over BUY and SELL signals, never a change to them.

A fake breakout closes beyond a level and soon falls back through it. Before that happens, the chart often shows the same
warnings: the break came on thin volume, the candle closed weakly with a long wick against the move, it barely cleared the
level, the retest sank deep back through the level, price was already stretched far from its 20-candle average, earlier
breaks of the same level had failed, or the break made a new high (low) while momentum (RSI) did not.

Every measure uses the candles up to the signal candle, so later candles never change an earlier verdict. Which warnings
count, and how many make a signal "Avoid", was chosen on January 2024 to November 2025 only (fake_breakout_study.py).
The signal itself, its entry, stop and targets are left exactly as their own rule made them.
"""
from types import SimpleNamespace

import numpy as np
import pandas as pd

VERSION = 'fake-breakout-1'

# Chosen on EARLIER (January 2024 to November 2025, 593,713 chart signals; see fake_breakout_results.py). A warning is raised
# when a measure is on the bad side of its line. Hourly, daily and same-day charts behaved differently, so each has its own
# warnings. On daily charts and same-day index charts no measure told fake breakouts from real ones dependably, so there
# the warnings are information only and never mark "Avoid".
WARNINGS = dict(
    div=('div', '>=', 1, 'the break made a new extreme while RSI did not (divergence)'),
    stretch=('stretch', '>', 2.5, 'price was already stretched {:.1f} ATR from its 20-candle average'),
    big=('beyond', '>', 1.0, 'the breakout candle ran {:.1f} ATR past the level, a climax that often fades'),
    depth=('depth', '>', .3, 'the retest sank {:.2f} ATR back through the level'),
    against=('stretch', '<', -.1, 'price was on the wrong side of its 20-candle average ({:.1f} ATR)'),
    thin=('vol', '<', .6, 'the break came on thin volume ({:.1f}x a usual candle)'),
)
GROUPS = {
    'hour': (('div', 'stretch', 'big', 'depth'), 2),        # One-hour charts.
    'daily': (('div', 'stretch', 'big', 'depth'), None),    # Daily charts: on shares avoided signals did better, so information only.
    'share-day': (('against', 'thin'), 2),                  # Shares, 1 to 15 minutes.
    'index-day': (('against',), None),                      # Indices, 1 to 15 minutes: information only.
}
RULES = tuple(WARNINGS[k] for k in GROUPS['hour'][0])         # Kept for older callers.
AVOID = 2


def group(tf, kind):
    if tf in ('60m', '1h'):
        return 'hour'
    if tf in ('1d', 'daily'):
        return 'daily'
    return 'index-day' if kind in ('index', 'commodity') else 'share-day'


def prepare(o, h, l, c, v=None):
    """Arrays every measure needs, worked out once per chart."""
    o, h, l, c = (np.asarray(a, float) for a in (o, h, l, c))
    v = np.full(len(c), np.nan) if v is None else np.asarray(v, float)
    prev = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h-l, np.fmax(np.abs(h-prev), np.abs(l-prev)))
    tr[0] = h[0]-l[0] if len(c) else np.nan
    atr = pd.Series(tr).ewm(alpha=1/14, adjust=False, min_periods=14).mean().to_numpy()
    e20 = pd.Series(c).ewm(span=20, adjust=False).mean().to_numpy()
    move = pd.Series(c).diff()
    up = move.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    down = (-move.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    with np.errstate(divide='ignore', invalid='ignore'):
        rsi = (100-100/(1+up/down)).to_numpy()
        usual = pd.Series(np.where(v > 0, v, np.nan)).rolling(20, min_periods=10).median().shift(1).to_numpy()
    return SimpleNamespace(o=o, h=h, l=l, c=c, v=v, atr=atr, e20=e20, rsi=rsi, usual=usual, n=len(c))


def _location(p, k, side):
    span = p.h[k]-p.l[k]
    if not span > 0:
        return .5
    return float((p.c[k]-p.l[k])/span if side > 0 else (p.h[k]-p.c[k])/span)


def _fails(p, broke, side, level, back=60, within=3):
    """Earlier closes beyond the level that fell back inside within three candles."""
    count, k = 0, max(1, broke-back)
    while k < broke:
        if side*(p.c[k]-level) > 0 and side*(p.c[k-1]-level) <= 0:
            if any(side*(p.c[j]-level) <= 0 for j in range(k+1, min(broke, k+1+within))):
                count += 1
            k += within
        k += 1
    return count


def _divergence(p, broke, side, back=30):
    a = max(0, broke-back)
    if broke-a < 5 or not np.isfinite(p.rsi[broke]):
        return 0
    if side > 0:
        j = a+int(np.argmax(p.h[a:broke]))
        return int(p.h[broke] > p.h[j] and np.isfinite(p.rsi[j]) and p.rsi[broke] < p.rsi[j]-2)
    j = a+int(np.argmin(p.l[a:broke]))
    return int(p.l[broke] < p.l[j] and np.isfinite(p.rsi[j]) and p.rsi[broke] > p.rsi[j]+2)


def measure(p, i, broke, side, level):
    """Raw measures of the signal on candle `i` whose level broke on candle `broke`. `side` is +1 for BUY, -1 for SELL."""
    i, broke = int(i), int(broke)
    if not (0 <= broke <= i < p.n) or not np.isfinite(level):
        return None
    if side*(p.c[broke]-level) <= 0:                 # A trap: the break that counts is the candle that took the level back.
        broke = next((k for k in range(broke+1, i+1) if side*(p.c[k]-level) > 0), broke)
    size = p.atr[broke] if np.isfinite(p.atr[broke]) and p.atr[broke] > 0 else p.atr[i]
    if not (np.isfinite(size) and size > 0):
        return None
    after = slice(broke+1, i+1)
    if i > broke:
        depth = (level-float(p.l[after].min()))/size if side > 0 else (float(p.h[after].max())-level)/size
    else:
        depth = 0.
    vol = p.v[broke]/p.usual[broke] if np.isfinite(p.usual[broke]) and p.usual[broke] > 0 and np.isfinite(p.v[broke]) else np.nan
    return dict(vol=float(vol), loc=_location(p, broke, side), beyond=float(side*(p.c[broke]-level)/size), depth=float(depth),
                stretch=float(side*(p.c[i]-p.e20[i])/size), fails=_fails(p, broke, side, level), div=_divergence(p, broke, side),
                sig_loc=_location(p, i, side), bars=i-broke)


def crossing(p, i, side, level, back=240):
    """The latest candle at or before `i` that closed through the level in the signal's direction (the break)."""
    for k in range(int(i), max(0, int(i)-back), -1):
        if side*(p.c[k]-level) > 0 and side*(p.c[k-1]-level) <= 0:
            return k
    return int(i)


def judge(m, grp='share-day'):
    """Warnings raised by the measures, and whether there are enough of them to avoid the signal."""
    names, limit = GROUPS.get(grp, GROUPS['share-day'])
    if not m:
        return dict(version=VERSION, avoid=False, warnings=[], checked=False, group=grp)
    out = []
    for key in names:
        name, op, line, text = WARNINGS[key]
        value = m.get(name)
        if value is None or not np.isfinite(value):
            continue                                 # Missing volume is left out, not guessed.
        hit = value < line if op == '<' else value > line if op == '>' else value >= line
        if hit:
            out.append(text.format(value))
    return dict(version=VERSION, avoid=limit is not None and len(out) >= limit, warnings=out, checked=True, group=grp,
                measured=limit is not None)


def check(p, i, broke, side, level, grp='share-day'):
    return judge(measure(p, i, broke, side, level), grp)


def frame_check(df, i, broke, side, level, grp='share-day'):
    """The same check straight from a candle table with open, high, low, close and volume."""
    v = df['volume'].to_numpy(float) if 'volume' in df else None
    return check(prepare(df['open'], df['high'], df['low'], df['close'], v), i, broke, side, level, grp)
