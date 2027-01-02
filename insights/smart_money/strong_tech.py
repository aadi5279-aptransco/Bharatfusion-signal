"""The evening's technical measures of every liquid share, saved for the Strong stocks lists (insights/strong.py).

Worked out in the evening build from the same tables as the other lists; one row a share, with the names of the lists it is
on, so that a share found by several lists is still shown once."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

LEAST_CR = 1.                         # average traded value, crore rupees a day


def rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    down = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    return 100-100/(1+up/down.replace(0, np.nan))


def atr(x, n=14):
    before = x['c'].shift(1)
    tr = np.maximum(x['h']-x['l'], np.maximum((x['h']-before).abs(), (x['l']-before).abs()))
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()


def age(stage):
    """Sessions since each share entered the stage it is in (how old the trend is)."""
    a = stage.to_numpy()
    same = a[::-1] == a[-1]
    return np.where(np.isfinite(a[-1]), np.where(same.all(0), len(a), (~same).argmax(0)), 0)


def rows(t, dhan, lists=None):
    """One dict a share for the last session of the tables."""
    x = t['x']
    k = -1
    c = x['c'].iloc[k]
    last300 = {n: x[n].iloc[-300:] for n in ('o', 'h', 'l', 'c')}
    r, a = rsi(last300['c'].ffill(limit=5)).iloc[k], atr(last300).iloc[k]
    where = {}
    for name, got in (lists or {}).items():
        for s in got:
            where.setdefault(s, []).append(name)
    old = pd.Series(age(t['stage']), index=x['c'].columns)
    col = dict(close=c, change=100*(c/x['c'].iloc[k-1]-1), rs=t['rs'].iloc[k], rs_change=t['rs_change'].iloc[k], stage=t['stage'].iloc[k],
               checks=t['price_checks'].iloc[k], rsi=r, atr=a, sma50=x['sma50'].iloc[k], sma200=x['sma200'].iloc[k], off_high=100*(c/x['high252'].iloc[k]-1),
               value_cr=x['value'].iloc[k]/1e7, volume20=x['v'].iloc[-20:].mean(), updown=t['acc']['updown'].iloc[k], delivery_ratio=t['acc']['delivery_ratio'].iloc[k],
               low10=x['l'].iloc[-10:].min(), high20=x['h'].iloc[-20:].max(), ma20=x['c'].iloc[-20:].mean(), range20=100*((x['h']-x['l'])/x['c']).iloc[-20:].mean(),
               r63=100*x['r63'].iloc[k], r252=100*x['r252'].iloc[k], age=old)
    d = pd.DataFrame(col)
    d = d[np.isfinite(d['close']) & (d['value_cr'] >= LEAST_CR)]
    out = []
    for s, row in d.iterrows():
        one = {n: (None if not np.isfinite(v) else round(float(v), 2)) for n, v in row.items()}
        out.append(dict(symbol=str(s), id=(dhan or {}).get(str(s)), lists=where.get(str(s), []), **one))
    return out


def build(t, day, dhan, home, lists=None):
    x = t['x']
    out = dict(asof=str(day), market=dict(up=bool(x['market'].iloc[-1] > x['market'].iloc[-50:].mean()), breadth50=round(100*float(x['breadth'].iloc[-1]), 1)),
               rows=rows(t, dhan, lists))
    path = Path(home)/'strong_tech.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(out, separators=(',', ':')), 'utf-8')
    os.replace(tmp, path)
    return out
