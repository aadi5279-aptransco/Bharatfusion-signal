"""The user's swing rules on past prices (base_entry.py). Written down before any result was seen, 2 January 2027:

  Data      daily candles of every NSE share in the evening table (today's list: delisted companies are missing, which flatters a little), adjusted for splits.
  Periods   EARLIER: bases found from 1 July 2024 to 30 November 2025 choose the version. LATER: 1 December 2025 onwards, read once with the version fixed. Other lists
            have been tested on this later year before, so it is not fresh.
  Versions  base of 15, 25 or 40 sessions; at most 8, 12 or 18% deep; RS 70 or 85; bought at the next open inside the base ('in') or at the first trade above its high within
            ten sessions ('out'); a base low more than 8% away: stop moved up to 8% ('cap') or no trade ('skip'); stop trailed 8% under the highest close ('pct'), under the
            lowest low of ten sessions ('low10') or one risk behind in steps ('step'); 60 sessions at most. 216 versions.
  Result    per cent of the price a trade after 0.5% costs; the same against the middle liquid share over the same days; trades of one week are one draw for the 95% range.
  Choice    the highest average after costs on EARLIER among versions with 200 trades or more whose neighbours (one setting changed) are above zero on average as well;
            if none is, the best average, and the list is shown watch-only.
  For the   the chosen version again: without trailing (stop and time only), and with a stop at the base's low however far away. Do the user's small and trailing stops help?
  record    Growing sales: among shares whose company page is saved (332, the F&O shares and recent leaders), growing against not growing, as published on the day.

ROUND 1 on EARLIER: 99 versions had 200 trades or more, one was above zero: 40 sessions, 18% deep, RS 70, bought above the high, stop capped at 8%, trailed in steps: +0.09% a trade (342).
  The user's two stop rules helped: the same without trailing -0.95%, with the stop at the base's low however far -1.39%. It lies at the edge of the grid, so:
ROUND 2, written down before it was run, EARLIER only: around that version, bases of 40 or 60 sessions, 18 or 25% deep, RS 70, 80 or 85, 60 or 120 sessions at most, trailed in steps or
  8% under the highest close, and the market: any, 'up' (the average share above its 50-session average) or 'breadth' (half of all shares above theirs). 144 versions, the same
  choice. LATER is read once with the version of this round.

RESULT of round 2 (23 of 56 versions above zero, every neighbour of the chosen one too): 60 sessions, 25% deep, RS 80, above the high, 8% cap, steps, any market, 60 sessions at most.
  EARLIER  +0.99% a trade (269 trades, -0.27 to 2.25, profit factor 1.27); growing sales +2.89% (80, 0.38 to 5.41, 1.95); not trailed -0.84%; stop at the base's low -2.23%
  LATER    -2.13% a trade (307 trades, -3.63 to -0.63, profit factor 0.57); growing sales -1.73% (100, -3.79 to 0.34, 0.63); not trailed -1.96%; stop at the base's low -0.29%
  Read once on 2 January 2027. The rules did not last: the list is shown as the user asked, watch-only, with these figures. LATER is spent for this rule set.

  python -m insights.smart_money.base_entry_study ROUND1 | EARLIER | LATER
"""
from __future__ import annotations

import itertools
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.smart_money import base_entry as B, panel as P, scans as S
from insights.smart_money.study import period, summary

GRID = dict(days=(15, 25, 40), width=(.08, .12, .18), rs=(70, 85), entry=('in', 'out'), far=('cap', 'skip'), trail=('pct', 'low10', 'step'))
ROUND2 = dict(days=(40, 60), width=(.18, .25), rs=(70, 80, 85), entry=('out',), far=('cap',), trail=('pct', 'step'), market=(None, 'up', 'breadth'), hold=(60, 120))
LEAST = 200


def tables():
    pn = P.Panel.load(Path(ROOT)/'smart_money'/'panel.npz')
    return pn, S.everything(pn)


def trades(pn, t, plan, when):
    """Every finished trade of one version in a period."""
    on, hi, lo = B.bases(t, plan['days'], plan['width'], plan['rs'], plan.get('market'))
    x = t['x']
    o, h, l, c = (x[k].to_numpy() for k in 'ohlc')
    mkt = x['market'].to_numpy()
    days, hi, lo, out = pn.days, hi.to_numpy(), lo.to_numpy(), []
    for i, j in zip(*np.nonzero(B.firsts(on.to_numpy()))):
        if period(str(days[i])) != when:
            continue
        s = B.follow(o[:, j], h[:, j], l[:, j], c[:, j], i, float(hi[i, j]), float(lo[i, j]), plan)
        if s['state'] not in ('STOP', 'TIME') or not np.isfinite(s['exit']):
            continue
        a, b = s['entry_at'], s['at']
        r = B.net(s)
        out.append(dict(symbol=str(pn.symbols[j]), day=str(days[i]), net=r, excess=r-100*(mkt[b]/mkt[a]-1), held=b-a+1, risk=100*(1-s['first']/s['entry']), stopped=s['state'] == 'STOP'))
    return pd.DataFrame(out, columns=['symbol', 'day', 'net', 'excess', 'held', 'risk', 'stopped'])


def figures(d):
    if not len(d):
        return dict(n=0)
    a, e = summary(d, 'net'), summary(d, 'excess')
    lost = -d.net[d.net < 0].sum()
    return dict(n=len(d), net=a['mean'], low=a['low'], high=a['high'], excess=e['mean'], won=int(round(100*(d.net > 0).mean())), pf=round(float(d.net[d.net > 0].sum()/lost), 2) if lost else None,
                held=int(d.held.median()), risk=round(float(d.risk.mean()), 1), worst=round(float(d.net.min()), 1))


def choose(pn, t, grid):
    keys = list(grid)
    got = {v: figures(trades(pn, t, dict(dict(hold=60), **dict(zip(keys, v))), 'EARLIER')) for v in itertools.product(*grid.values())}

    def near(v):
        out = []
        for k, name in enumerate(keys):
            for other in grid[name]:
                if other != v[k]:
                    f = got[v[:k]+(other,)+v[k+1:]]
                    if f['n'] >= LEAST/2:
                        out.append(f['net'])
        return float(np.mean(out)) if out else -9.
    big = [(v, f, near(v)) for v, f in got.items() if f['n'] >= LEAST]
    good = [x for x in big if x[1]['net'] > 0 and x[2] > 0]
    best = max(good or big, key=lambda x: x[1]['net'])
    return dict(dict(hold=60), **dict(zip(keys, best[0]))), sorted(big, key=lambda x: -x[1]['net']), got


def growing(st, day):
    """Sales up 10% a year over 3 years and the latest quarter above a year ago, from what was public on `day`. None when not known."""
    from insights.fundamentals import strength as X
    m = X.measure(st, date.fromisoformat(day))
    if not m or not X._f(m['sales3']) or not X._f(m['q_sales']):
        return None
    return m['sales3'] >= 10 and m['q_sales'] > 0


def sales(d):
    pages, out = {}, []
    for r in d.itertuples():
        if r.symbol not in pages:
            try:
                pages[r.symbol] = json.loads((Path(ROOT)/'fundamentals'/'pages'/f'{r.symbol}.json').read_text('utf-8'))['statements']
            except (OSError, ValueError, KeyError):
                pages[r.symbol] = None
        out.append(growing(pages[r.symbol], r.day) if pages[r.symbol] else None)
    d = d.assign(growing=out)
    return {k: figures(d[d.growing == v]) for k, v in (('growing', True), ('not growing', False))}


if __name__ == '__main__':
    when = sys.argv[1] if len(sys.argv) > 1 else ''
    if when not in ('ROUND1', 'EARLIER', 'LATER'):
        sys.exit(__doc__)
    grid = GRID if when == 'ROUND1' else ROUND2
    pn, t = tables()
    plan = B.PLAN
    if when != 'LATER':
        plan, top, got = choose(pn, t, grid)
        print(len(got), 'versions,', sum(f['n'] >= LEAST for f in got.values()), 'with enough trades,', sum(f['n'] >= LEAST and f['net'] > 0 for f in got.values()), 'above zero')
        for v, f, n in top[:12]:
            print(v, f, 'neighbours', round(n, 2))
        when = 'EARLIER'
        for k, name in enumerate(grid):
            print(name, {o: round(float(np.mean([f['net'] for v, f in got.items() if v[k] == o and f['n'] >= LEAST/2] or [0])), 2) for o in grid[name]})
    d = trades(pn, t, plan, when)
    print('CHOSEN', plan, figures(d))
    print('  not trailed', figures(trades(pn, t, dict(plan, trail='none'), when)))
    cap, B.CAP = B.CAP, .99
    print('  stop at the base low, any distance', figures(trades(pn, t, dict(plan, far='cap', trail='none' if plan['trail'] == 'pct' else plan['trail']), when)))
    B.CAP = cap
    print('  sales', sales(d))
