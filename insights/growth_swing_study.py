"""Do the app's swing setups work better on companies whose growth is speeding up? The test behind the growth list of Swing Trades.

Written down before any result was seen, 31 December 2026. The filter is the user's (fundamentals/growth.py): TTM sales growth above the yearly
growth of three years, TTM net profit above zero, from what was public on each day (a quarter after 45 days, 60 for March; a year after 75).

  Shares     today's F&O shares whose company page is saved, as in strong_study.py: the other pages were read first for today's leaders and
             would flatter every result. Companies that failed or were dropped are missing.
  Setups     the seven of swing_edge_study.py with its own trigger, stop, target variant and 20-session exit, chosen there before; 0.5% costs. Added after
             the first run, for the list to be complete: pocket pivots, RS line highs and volume breakouts, with the rule of the near list.
  Compared   trades on days when the share passed the filter against all other trades of the same shares; and simply holding a share that
             passes against the average of the same shares, day by day, shown for 20 sessions without costs.
  EARLIER    from 16 August 2024, the first day with four public quarters, to 30 November 2025. LATER from then on, read once. These setups were tested on
             that later year before, so it is not fresh; the filter is new.
  Also       the filter with a TTM net profit that grew as well (known from mid-August 2025 only).

RESULT (31 December 2026), average net per cent a trade, growing companies / the others:
                        EARLIER                 LATER
    near            +2.88 / -1.08           +0.48 / -2.62       42 and 48 growing trades; best on EARLIER, the only one with 40+ that stayed above zero
    all ten         +0.70 / -0.41           -1.10 / -0.49       633 and 882 growing trades
    profit growing  +1.77                   -1.00
    just holding    +0.31 (t 0.8)           +0.26 (t 1.1)       against the average share, 20 sessions, before costs
Tried on EARLIER to repair the losing setups and dropped: only when the average share is above its 50-day average (+0.89, then -1.25), few risk points
(+0.78, then -1.12). So the list leads with near and calls the others watch only.

    python -m insights.growth_swing_study
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.fundamentals import growth as G, strength as X
from insights.smart_money import growth_swing as GS, panel as P, swing_edge_study as W
from insights.strong_study import pages, table

START, SPLIT = '2024-08-16', '2025-11-30'


def flags(st, symbols, days):
    """days x shares: 1 passes, 0 does not, -1 not known. It changes only when a quarter or a year becomes public."""
    out, more = np.full((len(days), len(symbols)), -1, np.int8), np.zeros((len(days), len(symbols)), bool)
    for j, s in enumerate(symbols):
        if s not in st:
            continue
        cols = {(c, q) for k, q in (('profit_loss', False), ('quarters', True)) for c in (st[s].get(k) or {}).get('columns') or []}
        change = sorted({str(d) for d in (X._public(c, q) for c, q in cols) if d})
        starts = [days[0]]+[d for d in change if days[0] < d <= days[-1]]
        for a, b in zip(starts, starts[1:]+['9999']):
            i, k = np.searchsorted(days, a), np.searchsorted(days, b)
            m = G.measure(st[s], date.fromisoformat(days[i])) if i < k else None
            if m:
                out[i:k, j], more[i:k, j] = m['passes'], m['passes'] and (m['profit_growth'] or 0) > 0
    return out, more


def show(name, rows, value='net'):
    r = table(dict(rows, week=[str(pd.Timestamp(str(d)).to_period('W')) for d in rows['day']]), value, 'week')
    print(f"  {name:34s} {r['n']:5d}" + (f"  {r['mean']:+.2f}% ({r['low']:+.2f} to {r['high']:+.2f}), won {r['won']}%, PF {r['pf']}" if r['n'] > 1 else ''))


def run(panel=None):
    path = Path(panel or Path(ROOT)/'smart_money'/'panel.npz')
    pn = P.Panel.load(path)
    st = pages()
    days, symbols = np.array([str(d) for d in pn.days]), list(pn.symbols)
    ok, more = flags(st, symbols, days)
    at_day, at = {d: i for i, d in enumerate(days)}, {s: j for j, s in enumerate(symbols)}
    d = W.run(path, setups=GS.ORDER, more=GS.more)
    d = d[d.symbol.isin(st) & (d.day.astype(str) >= START)].copy()
    chosen = GS.CHOSEN
    d = d[[(r.target or None) == chosen[r.setup]['target'] and (r.market_ok or not chosen[r.setup]['market']) for r in d.itertuples()]]
    i, j = d.day.astype(str).map(at_day).to_numpy(), d.symbol.map(at).to_numpy()
    d['grow'], d['more'], d['day'] = ok[i, j], more[i, j], d.day.astype(str)
    c = pd.DataFrame(np.asarray(pn.close, float)).ffill(limit=5).to_numpy()
    mine = np.array([s in st for s in symbols])
    for name, a, b in (('EARLIER', START, SPLIT), ('LATER', '2025-12-01', '9999')):
        q = d[(d.day >= a) & (d.day <= b) & (d.grow >= 0)]
        print(f'{name}: {q.symbol.nunique()} shares, {100*np.mean(ok[(days >= a) & (days <= b)][:, mine] == 1):.0f}% of share-days pass')
        for setup in GS.ORDER+['ALL']:
            z = q if setup == 'ALL' else q[q.setup == setup]
            show(f'{setup}: growing', z[z.grow == 1])
            show(f'{setup}: the others', z[z.grow == 0])
        show('ALL: growing, against the market', q[q.grow == 1], 'excess')
        show('ALL: growing and profit growing', q[q.more])
        gap = []
        for k in range(np.searchsorted(days, a)+1, min(np.searchsorted(days, b, 'right'), len(days))):
            r = 100*(c[k]/c[k-1]-1)
            pick = mine & (ok[k-1] == 1) & np.isfinite(r)
            if pick.sum() >= 10:
                gap.append(r[pick].mean()-np.nanmean(r[mine]))
        gap = np.array(gap)
        print(f'  just holding growing shares, less the average share: {20*gap.mean():+.2f}% in 20 sessions, t {gap.mean()/(gap.std(ddof=1)/len(gap)**.5):+.1f}')


if __name__ == '__main__':
    run(*sys.argv[1:2])
