"""Institutional footprints on one-minute candles, measured on the 120 shares collected for the retest study.

Large orders are split by execution algorithms (VWAP, TWAP, percentage of volume), so they leave traces that a single
news spike does not. Measured at the check time, from the minutes before it only:

  rvol      volume since 09:15 against the same minutes of the previous 20 sessions ("huge volume" when 2 or more)
  persist   share of five-minute bars with volume 1.5 times their usual for that time of day: steady algorithm buying or
            selling keeps volume high bar after bar
  spike     the biggest minute's share of the volume so far: one block or one news print, not a program
  hold      share of minutes since 09:30 that closed above the running VWAP (institutions are measured against VWAP)
  flow      volume-weighted close location of each minute, -1 to +1: where buyers or sellers finished each minute
  absorb    share of the heaviest minutes whose range stayed small (effort without result: a large passive order
            absorbing the other side), and where in the day's range they happened
  rel       the day's change against the average of the 120 shares

Two questions, written before any result was seen (15 December 2026):
  1. Move potential: does a share with huge volume and a steady footprint move more than usual for the rest of the day?
     The range from the check to 15:15 is compared with the same share's median for that time over its previous 20
     sessions (1.0 = a usual afternoon).
  2. Direction: a lean is UP when at least three of hold >= 0.8, flow >= 0.1, rel >= 0.5 and absorption in the lower
     third of the range agree, with rvol >= 2 and persist >= 0.3; DOWN is the mirror. Entry at the next minute's open,
     exit at the 15:15 close, stop at the day's low so far (high for DOWN) or at the VWAP; 0.1% round-trip costs.
  Check time 10:15 or 11:15, rvol 2 or 3 and the stop are chosen on EARLIER (2024-01-01 to 2025-11-30); LATER
  (2025-12-01 to 2026-12-11) is read once afterwards with the choice fixed.

  python -m insights.smart_money.footprint_study OUT.pkl
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from insights.smart_money.intraday_study import minutes

COST = .1
EXIT = 360                     # The 15:14 candle closes at 15:15.
CHECKS = (60, 120)             # 10:15 and 11:15.
HOME = Path(os.path.expanduser('~/.bharatsignal-insights/research/retest_study'))


def grid(d):
    """Day by minute arrays (375 minutes from 09:15) of full sessions."""
    full = d.groupby('day').m.transform('size') >= 300
    d = d[full & (d.m < 375)]
    days = np.array(sorted(d.day.unique()))
    if not len(days):
        return days, {}
    r = np.searchsorted(days, d.day.to_numpy())
    m = d.m.to_numpy().astype(int)
    out = {}
    for k in 'ohlcv':
        a = np.full((len(days), 375), np.nan)
        a[r, m] = d[k].to_numpy(float)
        out[k] = a
    v = np.nan_to_num(out['v'])
    c = pd.DataFrame(out['c']).ffill(axis=1).bfill(axis=1).to_numpy()
    for k in 'ohl':
        out[k] = np.where(np.isnan(out[k]), c, out[k])
    out['c'], out['v'] = c, v
    return days, out


def before(a, n):
    """Mean of the previous n rows (not the row itself), needing at least half of them."""
    s = pd.DataFrame(a).shift(1).rolling(n, min_periods=n//2)
    return s.mean().to_numpy()


def measures(sym, days, g, ct):
    o, h, l, c, v = (g[k] for k in 'ohlcv')
    cum = v.cumsum(axis=1)
    rvol = cum[:, ct-1]/before(cum[:, ct-1:ct], 20)[:, 0]
    v5 = v.reshape(len(days), 75, 5).sum(axis=2)
    persist = (v5[:, :ct//5] > 1.5*before(v5, 20)[:, :ct//5]).mean(axis=1)
    spike = v[:, :ct].max(axis=1)/np.maximum(cum[:, ct-1], 1)
    tp = (h+l+c)/3
    vwap = np.cumsum(tp*v, axis=1)/np.maximum(cum, 1)
    hf = 15 if ct >= 25 else 5                       # a 09:30 check (ct 15) has no minutes after 09:30: hold from 09:20
    hold = (c[:, hf:ct] > vwap[:, hf:ct]).mean(axis=1)
    span = h-l
    clv = np.where(span > 0, ((c-l)-(h-c))/np.where(span > 0, span, 1), 0)
    flow = (clv[:, :ct]*v[:, :ct]).sum(axis=1)/np.maximum(cum[:, ct-1], 1)
    lo, hi = np.minimum.accumulate(l, axis=1), np.maximum.accumulate(h, axis=1)
    heavy = v[:, :ct] >= np.quantile(v[:, :ct], .9, axis=1, keepdims=True)
    small = span[:, :ct] <= np.median(span[:, :ct], axis=1, keepdims=True)
    where = np.where(hi[:, :ct] > lo[:, :ct], (c[:, :ct]-lo[:, :ct])/np.where(hi[:, :ct] > lo[:, :ct], hi[:, :ct]-lo[:, :ct], 1), .5)
    both = heavy & small
    absorb = both.sum(axis=1)/np.maximum(heavy.sum(axis=1), 1)
    absorb_at = np.where(both.any(axis=1), (where*both).sum(axis=1)/np.maximum(both.sum(axis=1), 1), np.nan)
    price = c[:, ct-1]
    prev = np.r_[np.nan, c[:-1, -1]]
    after_range = (h[:, ct:EXIT].max(axis=1)-l[:, ct:EXIT].min(axis=1))/price
    usual_after = pd.Series(after_range).shift(1).rolling(20, min_periods=10).median().to_numpy()
    return pd.DataFrame(dict(symbol=sym, day=days, check=ct, rvol=rvol, persist=persist, spike=spike, hold=hold, flow=flow,
                             absorb=absorb, absorb_at=absorb_at, change=100*(price/prev-1), price=price, vwap=vwap[:, ct-1],
                             low=lo[:, ct-1], high=hi[:, ct-1], entry=o[:, ct], exit=c[:, EXIT-1],
                             path_low=l[:, ct:EXIT].min(axis=1), path_high=h[:, ct:EXIT].max(axis=1),
                             expansion=after_range/usual_after, move=100*np.abs(c[:, EXIT-1]/price-1)))


def one(item):
    sym, d = item
    days, g = grid(d)
    if len(days) < 40:
        return None
    return pd.concat([measures(sym, days, g, ct) for ct in CHECKS])


def run(workers=4):
    data = minutes(HOME)
    with ProcessPoolExecutor(workers) as pool:
        parts = [p for p in pool.map(one, data.items(), chunksize=4) if p is not None]
    d = pd.concat(parts, ignore_index=True)
    d = d[d.day >= '2024-01-01'].dropna(subset=['rvol', 'change'])
    d['rel'] = d.change-d.groupby(['day', 'check']).change.transform('mean')
    d['period'] = np.where(d.day <= '2025-11-30', 'EARLIER', 'LATER')
    return d


def lean(d, rvol=2.):
    """UP / DOWN / '' for each row, by the rule written above."""
    up = (d.hold >= .8).astype(int)+(d.flow >= .1)+(d.rel >= .5)+(d.absorb_at <= 1/3)
    down = (d.hold <= .2).astype(int)+(d.flow <= -.1)+(d.rel <= -.5)+(d.absorb_at >= 2/3)
    base = (d.rvol >= rvol) & (d.persist >= .3)
    return np.where(base & (up >= 3), 'UP', np.where(base & (down >= 3), 'DOWN', ''))


def trades(d, side, stop='day'):
    x = d.copy()
    if side == 'UP':
        level = x.low if stop == 'day' else x.vwap
        hit = x.path_low <= level
        out = np.where(hit, np.minimum(level, x.entry)/x.entry-1, x.exit/x.entry-1)
    else:
        level = x.high if stop == 'day' else x.vwap
        hit = x.path_high >= level
        out = np.where(hit, 1-np.maximum(level, x.entry)/x.entry, 1-x.exit/x.entry)
    return x.assign(net=100*out-COST, stopped=hit)


def summary(x, col='net'):
    """Average with a 95% range that treats one session's trades as one draw."""
    x = x.dropna(subset=[col])
    if len(x) < 5:
        return dict(n=len(x))
    g = x.groupby('day')[col].agg(['sum', 'size'])
    mean = g['sum'].sum()/g['size'].sum()
    spread = 1.96*np.sqrt(((g['sum']-mean*g['size'])**2).sum())/g['size'].sum()
    out = dict(n=len(x), days=len(g), mean=round(mean, 3), low=round(mean-spread, 3), high=round(mean+spread, 3))
    if col == 'net':
        out['won'] = int(round(100*(x[col] > 0).mean()))
    return out


if __name__ == '__main__':
    d = run()
    d.to_pickle(sys.argv[1])
    print(len(d), 'share-days', d.groupby('period').size().to_dict())
