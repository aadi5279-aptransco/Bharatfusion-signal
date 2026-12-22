"""Which rule gives the Renko chart its BUY and SELL, and what it did on past prices.

Written down on 14 December 2026, before any result was seen:

Data      One-minute candles. The rule is chosen on five indices, January 2024 to November 2025 (EARLIER). December 2025 to
          11 December 2026 (LATER) is read once, with the chosen rule only. The 60 most traded shares and Crude Oil are measured with
          that same rule and choose nothing. Dhan keeps about four months of crude candles.
Chart     Exactly the page's: each day's box comes from the five sessions before it, its bricks and lines from the ten before it.
Tried     Four setups, two ways out, two smallest stops (.25% and .5%), with or without the day's direction: 32 rules.
Costs     Per round trip, slippage included: .04% index futures, .10% shares, .05% crude futures.
Choice    The best average of the mean result per trade at the chosen box size and at twice that size, with at least 300 trades at each.
Showing   A box size whose whole 95% range is below zero in either period carries a warning. (At first its signals were to start hidden;
          the owner asked for every signal after a successful retest, so they are always shown. Retests that fail a check were then
          measured as a group of their own, 'weak'.)

Outcome   Every rule lost a little. The best: breakout and retest in the day's direction, half out at 1.5 times the risk and the rest
          at 2.5, stop at least .25% away. Results per box size are in insights/renko_results.py.

  python -m insights.renko_study choose out.pkl            all 32 rules on EARLIER
  python -m insights.renko_study measure out.pkl           the chosen rule on both periods
  Both need one-minute candles beside those of insights/retest_study.py.
"""
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from types import SimpleNamespace
import sys

import numpy as np
import pandas as pd

from insights import renko, retest_study as past
from insights.config import IST
from insights.renko_signals import CASH, OIL, PLAN, Plan, trades, turns

PERIODS = dict(EARLIER=past.EARLIER, LATER=past.LATER)
COST = dict(INDEX=.04, EQUITY=.10, FUTCOM=.05)
SIZES = (.5, 1, 2, 4)
GRID = [Plan(*v) for v in product(('FLIP', 'BOUNCE', 'RETEST', 'TREND'), ('TARGETS', 'TURN'), (.0025, .005), (False, True))]


def load(x):
    with np.load(past.folder().parent/'min1'/past.name(x)) as z:
        f = pd.DataFrame({k: z[k].astype(float) for k in ('open', 'high', 'low', 'close')}, index=pd.to_datetime(z['time'], unit='s', utc=True).tz_convert(IST))
    minute = f.index.hour*60+f.index.minute
    a, b = (540, 1435) if x['instrument'] == 'FUTCOM' else (555, 930)
    return f[(minute >= a) & (minute < b)]


def one(job):
    x, (start, end), plans, every = job
    try:
        f = load(x)
    except OSError:
        return []
    f = f[(f.index >= pd.Timestamp(start, tz=IST)-pd.Timedelta(days=30)) & (f.index < pd.Timestamp(end, tz=IST)+pd.Timedelta(days=1))]
    if not len(f):
        return []
    o, h, l, c = (f[k].to_numpy() for k in ('open', 'high', 'low', 'close'))
    minute = np.asarray(f.index.hour*60+f.index.minute)
    day = np.asarray(f.index.year*10000+f.index.month*100+f.index.day)
    edge = np.r_[np.flatnonzero(np.r_[True, day[1:] != day[:-1]]), len(f)]
    first = int(pd.Timestamp(start).strftime('%Y%m%d'))
    hours = OIL if x['instrument'] == 'FUTCOM' else CASH
    out = []
    for k in range(renko.SESSIONS, len(edge)-1):
        s, e = edge[k], edge[k+1]
        if day[s] < first:
            continue
        w = edge[k-renko.SESSIONS]
        usual = renko.auto_box(f.iloc[edge[k-renko.MEMORY]:s])
        z = SimpleNamespace(o=o[w:e], h=h[w:e], l=l[w:e], c=c[w:e], minute=minute[w:e])
        p = edge[k-1]
        for size in SIZES:
            box = usual*size
            turned = turns(z.c, box, s-w, float(h[p:s].max()), float(l[p:s].min()))
            for n, plan in plans:
                for r in trades(z, turned, box, plan, hours, float(c[s-1]), every=every):
                    out.append((bool(r['weak']), x['instrument'], x['symbol'], size, n, int(day[s]), r['known'], r['side'], r['risk'], r['move']-COST[x['instrument']], r['why']))
    return out


def run(period, plans, instruments, every=False, workers=9):
    todo = [x for x in past.universe() if x['instrument'] in instruments]
    with ProcessPoolExecutor(workers) as pool:
        rows = [r for part in pool.map(one, [(x, PERIODS[period], plans, every) for x in todo]) for r in part]
    return pd.DataFrame(rows, columns=['weak', 'type', 'share', 'size', 'rule', 'day', 'known', 'side', 'risk', 'net', 'why'])


def summary(g):
    """Average per trade after costs and its 95% range, with all trades of a day counted as one draw."""
    s = g.groupby('day').net.agg(['sum', 'size'])
    mean = s['sum'].sum()/s['size'].sum()
    spread = 1.96*np.sqrt(((s['sum']-mean*s['size'])**2).sum())/s['size'].sum()
    return dict(trades=len(g), won=int(round(100*(g.net > 0).mean())), net=float(round(mean, 3)), low=float(round(mean-spread, 3)), high=float(round(mean+spread, 3)))


def choose(d):
    """The best rule on the indices by the written measure, and the whole table, best first."""
    d = d[d.type == 'INDEX']
    table = []
    for n, g in d.groupby('rule'):
        a, b = (g[g['size'] == size] for size in (1, 2))
        if min(len(a), len(b)) >= 300:
            table.append(((a.net.mean()+b.net.mean())/2, n, summary(a), summary(b)))
    return sorted(table, key=lambda t: -t[0])


if __name__ == '__main__':
    if sys.argv[1] == 'choose':
        d = run('EARLIER', list(enumerate(GRID)), ('INDEX',))
        for mean, n, a, b in choose(d):
            print(f'{mean:+.4f}', GRID[n], a, b)
    else:
        d = pd.concat([run(p, [(0, PLAN)], tuple(COST), every=True).assign(period=p) for p in PERIODS], ignore_index=True)
        for key, g in d.groupby(['weak', 'type', 'size', 'period']):
            print('weak' if key[0] else 'all checks', *key[1:], summary(g))
    d.to_pickle(sys.argv[2])
