"""Top 5 by 09:40: institutional footprints in the first 25 minutes, traded with a stop and targets.

Written on 16 December 2026 before any result was seen. One-minute candles of the shares collected for the retest study
(2023-12-15 to 2026-12-14). Every measure uses the candles from 09:15 to 09:39 only (the 09:39 candle closes at 09:40):

  rvol, persist, spike, hold, flow, absorb_at, rel   exactly as footprint_study.measures at check minute 25
  opening range                                     the high and low from 09:15 to 09:39
  lean                                              footprint_study.lean: UP or DOWN when three of the four signs agree,
                                                    with volume at least R times usual and steady volume (persist >= 0.3)

Each day the five shares with a lean and the highest volume against usual are the Top 5 (fewer on quiet days).

The trade, for each variant below:
  direction   WITH the lean (the institutions keep pushing) or AGAINST it (the opening push is a trap and fails)
  entry       AT 09:40 (the 09:40 candle's open), or on a BREAK of the opening range in the trade's direction between
              09:40 and 11:15 (a buy stop at the range high; a gap through the level fills at that minute's open)
  stop        the other side of the opening RANGE, or the VWAP at 09:40 (skipped when it is on the wrong side)
  target      1R or 2R (R = entry minus stop), or none: held to the 15:15 close
  rules       the stop is checked before the target inside a minute (the worse case); a stop closer than 0.3% or
              wider than 3% of the price skips the trade; 0.1% round-trip costs; every trade is closed at 15:15

09:30 version, written 21 December 2026 before its results were seen (the user: big moves can come by 09:40, so the
read must be ready at 09:30): OPENING_STUDY_CHECK=15, every measure from 09:15 to 09:29, the opening range is 09:15-09:29,
and hold counts the minutes from 09:20 (09:30 leaves none after 09:30). Same grid, chosen on EARLIER the same way;
LATER had been read for the 09:40 version, so its 09:30 result is reported as seen twice.

R (2 or 3) and the 2 x 2 x 2 x 3 trade variants are chosen on EARLIER (2024-01-01 to 2025-11-30) by the average net
result per trade, with at least 100 trades. LATER (2025-12-01 to 2026-12-14) is read once with the choice fixed.
The same table answers the second question: do the Top 5 move more than usual after 09:40 (expansion, 1.0 = usual)?

  python -m insights.smart_money.opening_study OUT.pkl
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import itertools
import os
import sys

import numpy as np
import pandas as pd

from insights.smart_money.footprint_study import EXIT, HOME, grid, lean, measures, summary
from insights.smart_money.intraday_study import minutes

CHECK = int(os.environ.get('OPENING_STUDY_CHECK', '25'))   # 25 = 09:40; 15 = 09:30 (the user's 21 Dec 2026 request: big moves
                                                           # can come by 09:40, so the read must be ready at 09:30)
LAST_BREAK = 120               # A break must come by 11:15.
COST = .1
MIN_RISK, MAX_RISK = .3, 3.
SIDES = ('WITH', 'AGAINST')
ENTRIES = ('AT', 'BREAK')
STOPS = ('RANGE', 'VWAP')
TARGETS = (1., 2., 0.)         # 0 = no target, hold to 15:15.
SPLIT = '2025-11-30'


def trade(o, h, l, c, buy, entry_mode, stop_mode, target, or_high, or_low, vwap):
    """Net % of one trade on one day's minute arrays, or NaN when it is not taken."""
    if entry_mode == 'AT':
        k, price = CHECK, o[CHECK]
    else:
        level = or_high if buy else or_low
        hit = np.nonzero(h[CHECK:LAST_BREAK+1] >= level)[0] if buy else np.nonzero(l[CHECK:LAST_BREAK+1] <= level)[0]
        if not len(hit):
            return np.nan
        k = CHECK+int(hit[0])
        price = max(level, o[k]) if buy else min(level, o[k])
    stop = (or_low if buy else or_high) if stop_mode == 'RANGE' else vwap
    risk = (price-stop) if buy else (stop-price)
    if not np.isfinite(risk) or risk <= 0 or not MIN_RISK <= 100*risk/price <= MAX_RISK:
        return np.nan
    goal = (price+target*risk if buy else price-target*risk) if target else None
    for j in range(k, EXIT):
        if (l[j] <= stop) if buy else (h[j] >= stop):
            out = stop if (o[j] > stop if buy else o[j] < stop) or j == k else o[j]
            return 100*((out/price-1) if buy else (1-out/price))-COST
        if goal is not None and j > k and ((h[j] >= goal) if buy else (l[j] <= goal)):
            out = goal if (o[j] < goal if buy else o[j] > goal) else o[j]
            return 100*((out/price-1) if buy else (1-out/price))-COST
    out = c[EXIT-1]
    return 100*((out/price-1) if buy else (1-out/price))-COST


def one(item):
    """Measures at 09:40 for every day of one share, and both directions' trades for the days with huge volume."""
    sym, d = item
    days, g = grid(d)
    if len(days) < 40:
        return None
    m = measures(sym, days, g, CHECK)
    o, h, l, c = (g[k] for k in 'ohlc')
    rows = m.reset_index(drop=True)
    for col in [f'{s}_{b}_{e}_{t}_{x:g}' for s, b, e, t, x in itertools.product(('UP', 'DOWN'), ('',), ENTRIES, STOPS, TARGETS)]:
        rows[col] = np.nan
    for i in np.nonzero(rows.rvol.to_numpy() >= 2)[0]:
        r = rows.iloc[i]
        for side, e, t, x in itertools.product(('UP', 'DOWN'), ENTRIES, STOPS, TARGETS):
            rows.at[i, f'{side}__{e}_{t}_{x:g}'] = trade(o[i], h[i], l[i], c[i], side == 'UP', e, t, x, r.high, r.low, r.vwap)
    return rows


def run(workers=4):
    data = minutes(HOME)
    with ProcessPoolExecutor(workers) as pool:
        parts = [p for p in pool.map(one, data.items(), chunksize=4) if p is not None]
    d = pd.concat(parts, ignore_index=True)
    d = d[d.day >= '2024-01-01'].dropna(subset=['rvol', 'change'])
    d['rel'] = d.change-d.groupby('day').change.transform('mean')
    d['period'] = np.where(d.day <= SPLIT, 'EARLIER', 'LATER')
    return d


def top5(d, rvol):
    """The day's five shares with a lean and the most volume against usual."""
    x = d.assign(lean=lean(d, rvol))
    x = x[x.lean != '']
    return x.sort_values(['day', 'rvol'], ascending=[True, False]).groupby('day').head(5)


def results(x, side, entry, stop, target):
    """Net % per trade of the Top 5 rows for one variant."""
    up = np.where(x.lean == 'UP', 'UP', 'DOWN') if side == 'WITH' else np.where(x.lean == 'UP', 'DOWN', 'UP')
    col = {s: f'{s}__{entry}_{stop}_{target:g}' for s in ('UP', 'DOWN')}
    net = np.where(up == 'UP', x[col['UP']], x[col['DOWN']])
    return x.assign(net=net)


def grid_search(d, period='EARLIER'):
    rows = []
    for rvol in (2., 3.):
        t5 = top5(d[d.period == period], rvol)
        for side, entry, stop, target in itertools.product(SIDES, ENTRIES, STOPS, TARGETS):
            s = summary(results(t5, side, entry, stop, target))
            rows.append(dict(rvol=rvol, side=side, entry=entry, stop=stop, target=target, **s))
    return pd.DataFrame(rows)


if __name__ == '__main__':
    d = run()
    d.to_pickle(sys.argv[1])
    print(len(d), 'share-days', d.groupby('period').size().to_dict())
