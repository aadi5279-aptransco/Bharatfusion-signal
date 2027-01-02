"""Does the direction of the Trendlines button (AI_Chart_Reader/engine/trendlines.py) say anything about what comes next?

Written before it was run, 31 December 2026, with the rules as they are on the button. Saved 15-minute Dhan candles of the study's
instruments (retest_study): about once a session, at a rotating time, the last 300 candles are read as the button reads them, without higher
timeframes. The yardstick is the price move in the direction it says over the next 8 candles (two hours) and 25 candles (a session), in basis
points before costs, next to the average move of every reading of the same period. EARLIER 2024-01-01 to 2025-11-30, LATER since then.

RESULT (31 December 2026, 84,113 readings, half of them SIDEWAYS): no use as a forecast.
                      two hours / session, basis points    the same for all readings    right way after a session
    EARLIER  UP           +1.5 / +10.0                          +0.7 / +7.1                   50%
             DOWN         -0.5 /  -5.2                          -0.7 / -7.1                   49%
    LATER    UP           -0.1 /  -3.4                          -0.4 / -1.7                   47%
             DOWN         +0.5 /  -4.0                          +0.4 / +1.7                   49%
"Strong" readings did no better. The button therefore says that the direction describes the chart now, not what comes next.

    python -m insights.trendline_study
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from insights import retest_study as RS

ENGINE = Path(__file__).resolve().parents[1]/'AI_Chart_Reader'
PERIODS = dict(EARLIER=('2024-01-01', '2025-11-30'), LATER=('2025-12-01', '2026-12-31'))
WINDOW, STEP = 300, 27


def one(x):
    sys.path.insert(0, str(ENGINE))
    from engine import trendlines as TL
    try:
        f = RS.load(x)
    except FileNotFoundError:                            # no candles were saved for this contract
        return []
    g = f.resample('15min', origin='start_day', offset='15min').agg(dict(open='first', high='max', low='min', close='last')).dropna()
    o, h, l, c = (g[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    rows = [dict(o=a, h=b, l=d, c=e) for a, b, d, e in zip(o, h, l, c)]
    out = []
    for i in range(WINDOW, len(rows)-26, STEP):
        r = TL.analyse(rows[i-WINDOW:i])
        if r['status'] == 'READ':
            d = r['direction']
            out.append((str(g.index[i-1].date()), d['word'], d['strong'], 1e4*(c[i+7]/c[i-1]-1), 1e4*(c[i+24]/c[i-1]-1)))
    return out


def run(limit=None, workers=4):
    names = RS.universe()[:limit] if limit else RS.universe()
    with ProcessPoolExecutor(workers) as pool:
        rows = [r for part in pool.map(one, names, chunksize=2) for r in part]
    f = pd.DataFrame(rows, columns=['day', 'word', 'strong', 'two_hours', 'session'])
    for name, (lo, hi) in PERIODS.items():
        q = f[(f.day >= lo) & (f.day <= hi)]
        if not len(q):
            continue
        base = q[['two_hours', 'session']].mean()
        for word, s in (('UP', 1), ('DOWN', -1)):
            for strong in (False, True):
                z = q[(q.word == word) & (q.strong | (not strong))]
                by = z.groupby('day')[['two_hours', 'session']].mean()*s
                print(f"{name:8s} {word:5s}{'strong' if strong else 'all   '} {len(z):6d} readings  two hours {s*z.two_hours.mean():+6.1f} bps (all readings {s*base.two_hours:+.1f}), session {s*z.session.mean():+6.1f} ({s*base.session:+.1f}), "
                      f"t {by.session.mean()/(by.session.std()/np.sqrt(len(by))):+.1f}, right way after a session {100*(s*z.session > 0).mean():.0f}%")
        print(f"{name:8s} sideways {100*(q.word == 'SIDEWAYS').mean():.0f}% of {len(q)} readings")
    return f


if __name__ == '__main__':
    run(int(sys.argv[1]) if len(sys.argv) > 1 else None)
