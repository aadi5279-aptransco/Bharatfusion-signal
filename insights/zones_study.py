"""Does price react at the buy and sell zones of zones.py more than at other prices? Daily charts of NSE shares.

For every zone confirmed in the period, the first time price comes back into it is followed for up to 20 sessions: it
"held" when a close moves one ATR away from the zone in its direction (up from a buy zone, down from a sell zone) before
a close goes through the zone's far edge. The same test is run on a band of the same width just beyond the far edge,
which is an ordinary price with no zone; the difference is what the zone adds.

  python -m insights.zones_study EARLIER|LATER
"""
from concurrent.futures import ProcessPoolExecutor
import json
import sys

import numpy as np
import pandas as pd

from insights import zones
from insights.gap_study import folder

PERIODS = dict(EARLIER=('2024-01-01', '2025-11-30'), LATER=('2025-12-01', '2026-12-11'))
AHEAD = 20


def follow(side, low, high, start, h, l, c, atr):
    """First return into [low, high] from `start`, then held / failed / undecided."""
    n = len(c)
    for k in range(start, n):
        inside = l[k] <= high if side > 0 else h[k] >= low
        if not inside:
            continue
        if (side > 0 and c[k] < low) or (side < 0 and c[k] > high):
            return k, 'failed'
        size = atr[k]
        for j in range(k+1, min(n, k+1+AHEAD)):
            if (side > 0 and c[j] < low) or (side < 0 and c[j] > high):
                return k, 'failed'
            if (side > 0 and c[j] >= high+size) or (side < 0 and c[j] <= low-size):
                return k, 'held'
        return k, 'undecided'
    return None, None


def one(job):
    path, (start, end) = job
    try:
        with np.load(path) as z:
            day = z['day'].astype(str)
            o, h, l, c, v = (z[k].astype(float) for k in ('open', 'high', 'low', 'close', 'volume'))
    except (OSError, KeyError, ValueError):
        return []
    keep = day >= '2023-06-01'
    day, o, h, l, c, v = day[keep], o[keep], h[keep], l[keep], c[keep], v[keep]
    if len(c) < 120 or np.median((c*v)[-250:]) < 5e7:                      # Liquid shares only.
        return []
    atr = zones._atr(h, l, c)
    out = []
    for z in zones.scan(o, h, l, c, v):
        if not start <= day[z['at']] <= end:
            continue
        width = z['high']-z['low']
        for kind, (lo, hi) in (('zone', (z['low'], z['high'])),
                               ('beside', (z['low']-width, z['low']) if z['side'] > 0 else (z['high'], z['high']+width))):
            k, how = follow(z['side'], lo, hi, z['at']+1, h, l, c, atr)
            if k is not None:
                out.append(dict(kind=kind, side=z['side'], how=how, wait=k-z['at'], day=day[k], power=z['power'], surge=z['surge']))
    return out


def run(period, workers=3):
    files = sorted((folder()/'daily').glob('*.npz'))
    with ProcessPoolExecutor(workers) as pool:
        return pd.DataFrame([r for part in pool.map(one, [(p, PERIODS[period]) for p in files], chunksize=20) for r in part])


def report(d):
    out = {}
    for (kind, side), g in d.groupby(['kind', 'side']):
        decided = g[g.how != 'undecided']
        out[f"{kind} {'buy' if side > 0 else 'sell'}"] = dict(returns=len(g), held_pct=round(100*(decided.how == 'held').mean(), 1), decided=len(decided))
    return out


if __name__ == '__main__':
    d = run(sys.argv[1])
    print(json.dumps(report(d), indent=1))
