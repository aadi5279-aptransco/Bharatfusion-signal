"""Indicators on a candle table (columns open, high, low, close, volume; rows in time order).

Wilder smoothing for RSI, ATR and ADX, as on TradingView and in most terminals. Every value at a row uses that row and the
rows before it only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s, n):
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s, n):
    return s.rolling(n, min_periods=n).mean()


def wilder(s, n):
    return s.ewm(alpha=1/n, adjust=False, min_periods=n).mean()


def true_range(f):
    pc = f.close.shift()
    return pd.concat([f.high-f.low, (f.high-pc).abs(), (f.low-pc).abs()], axis=1).max(axis=1)


def atr(f, n=14):
    return wilder(true_range(f), n)


def rsi(c, n=14):
    d = c.diff()
    up, dn = wilder(d.clip(lower=0), n), wilder(-d.clip(upper=0), n)
    with np.errstate(divide='ignore', invalid='ignore'):
        r = 100-100/(1+up/dn)
    return r.where(dn != 0, 100.).where(up.notna())


def macd(c, fast=12, slow=26, signal=9):
    line = ema(c, fast)-ema(c, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line-sig


def stoch_rsi(c, n=14, k=3, d=3):
    r = rsi(c, n)
    lo, hi = r.rolling(n).min(), r.rolling(n).max()
    with np.errstate(divide='ignore', invalid='ignore'):
        raw = 100*(r-lo)/(hi-lo)
    kk = raw.rolling(k).mean()
    return kk, kk.rolling(d).mean()


def adx(f, n=14):
    up, dn = f.high.diff(), -f.low.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.), f.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.), f.index)
    a = atr(f, n)
    with np.errstate(divide='ignore', invalid='ignore'):
        pdi, mdi = 100*wilder(plus, n)/a, 100*wilder(minus, n)/a
        dx = 100*(pdi-mdi).abs()/(pdi+mdi)
    return wilder(dx.fillna(0), n), pdi, mdi


def supertrend(f, n=10, mult=3.):
    """(line, direction): direction +1 while price holds above the lower band, -1 below the upper band."""
    a = atr(f, n).to_numpy()
    hl2 = ((f.high+f.low)/2).to_numpy()
    c = f.close.to_numpy()
    ub, lb = hl2+mult*a, hl2-mult*a
    fu, fl = ub.copy(), lb.copy()
    d = np.zeros(len(c))
    line = np.full(len(c), np.nan)
    for i in range(len(c)):
        if not np.isfinite(a[i]):
            continue
        if i and np.isfinite(fu[i-1]):
            fu[i] = ub[i] if ub[i] < fu[i-1] or c[i-1] > fu[i-1] else fu[i-1]
            fl[i] = lb[i] if lb[i] > fl[i-1] or c[i-1] < fl[i-1] else fl[i-1]
        prev = d[i-1] if i else 0
        d[i] = (-1 if c[i] < fl[i] else 1) if prev >= 0 else (1 if c[i] > fu[i] else -1)
        line[i] = fl[i] if d[i] > 0 else fu[i]
    return pd.Series(line, f.index), pd.Series(d, f.index)


def obv(f):
    return (np.sign(f.close.diff()).fillna(0)*f.volume).cumsum()


def session_vwap(f):
    day = f.index.date
    tp = (f.high+f.low+f.close)/3
    with np.errstate(divide='ignore', invalid='ignore'):
        return (tp*f.volume).groupby(day).cumsum()/f.volume.groupby(day).cumsum().replace(0, np.nan)


def features(f, intraday=False):
    """A copy of the candles with every indicator the analysis reads."""
    f = f[['open', 'high', 'low', 'close', 'volume']].astype(float).copy()
    c = f.close
    for n in (9, 21, 50, 200):
        f[f'ema{n}'] = ema(c, n)
    for n in (20, 50, 200):
        f[f'sma{n}'] = sma(c, n)
    f['rsi'] = rsi(c)
    f['macd'], f['macd_signal'], f['macd_hist'] = macd(c)
    f['stoch_k'], f['stoch_d'] = stoch_rsi(c)
    f['adx'], f['pdi'], f['mdi'] = adx(f)
    f['atr'] = atr(f)
    f['st'], f['st_dir'] = supertrend(f)
    f['obv'] = obv(f)
    f['vol20'] = f.volume.shift(1).rolling(20, min_periods=10).mean()
    with np.errstate(divide='ignore', invalid='ignore'):
        f['rvol'] = f.volume/f.vol20.replace(0, np.nan)
    rng = (f.high-f.low).replace(0, np.nan)
    f['clv'] = ((f.close-f.low)/rng).fillna(.5)              # Where the close sits in the candle: 0 at the low, 1 at the high.
    f['spread20'] = (f.high-f.low).shift(1).rolling(20, min_periods=10).mean()
    if intraday:
        f['vwap'] = session_vwap(f)
    return f


def num(x, nd=2):
    """A plain float rounded for display, or None when missing."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if np.isfinite(v) else None
