"""How small can the stop on a bought option be? NIFTY weekly options, 2024 to December 2026 (the user, 30 December 2026: always show
entry, targets and stop as option prices, and always keep the stop as small as possible).

Written down before any result was seen. The trades are the expiry tool's saved past setups (study.py): an entry trigger, no gate
against it, not on expiry day, real option candles, all costs. Each is replayed with the card's own stop and with the stop never
further than 8, 10, 12, 15, 20, 25 or 30% of the premium, and with two sets of targets: the card's (index levels) and multiples of
the smaller risk (1.5, 2.5 and 4 times). Within a candle the stop counts first. After target 1 the stop moves to the entry, after
target 2 to target 1; out at 15:15. EARLIER (to 30 Nov 2025) chooses the cap by the average result per trade; LATER is read once.
Both periods were studied before with the card's stop, so LATER is not fresh.

Corrected the same day: the first run used Dhan's option candles as sent and favoured 8%. Those candles mix two strikes whenever the
index crosses the middle between them (strike_oi_study.repair), which hit stops that were never reached. On the repaired candles 15%
with the card's targets did best on EARLIER (-0.05% a trade, every setup's own stop -0.81%); on LATER -0.78% against -2.04%.

  python -m insights.expiry.stop_study EARLIER | LATER
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from insights.expiry import study as Y

CAPS = (None, .30, .25, .20, .15, .12, .10, .08)
MULTIPLES = (1.5, 2.5, 4.)


def walk(o, h, l, c, minute, entry, stop, targets):
    """(exit price, candles held, why) of one bought option along its five-minute candles."""
    stage = 0
    for i in range(len(o)):
        if minute[i] >= 915:
            return o[i], i, 'square-off'
        if l[i] <= stop:
            return (min(o[i], stop) if i else stop), i, 'stop' if stage == 0 else f'trail after T{stage}'
        while stage < 3 and h[i] >= targets[stage]:
            stage += 1
            if stage == 3:
                return targets[2], i, 'T3'
            stop = entry if stage == 1 else targets[0]
    return c[-1], len(o)-1, 'data ended'


def paths():
    """{(day, strike, side): (times, arrays)} for quick replays."""
    out = {}
    for side, f in (('CE', Y._G['ce']), ('PE', Y._G['pe'])):
        for (d, k), g in f.groupby([f.index.date, f.strike]):
            out[str(d), float(k), side] = (g.index.hour.to_numpy()*60+g.index.minute.to_numpy(), *(g[x].to_numpy(float) for x in ('open', 'high', 'low', 'close')))
    return out


def replay(cands, path, cap, multiples):
    from insights.technical import option_math as OM
    out, day, busy, n = [], None, -1, 0
    for c in cands:
        d, m = c['t'][:10], int(c['t'][11:13])*60+int(c['t'][14:16])
        if d != day:
            day, busy, n = d, -1, 0
        if n >= Y.MAX_PER_DAY or m < busy:
            continue
        got = path.get((d, float(c['strike']), c['side']))
        if got is None:
            continue
        t, o, h, l, cl = got
        i = int(np.searchsorted(t, m))
        if i >= len(t):
            continue
        fill = o[i]
        if fill <= c['stop'] or fill >= c['targets'][0]:
            continue
        stop = c['stop'] if cap is None else max(c['stop'], fill*(1-cap))
        risk = fill-stop
        targets = [fill+k*risk for k in MULTIPLES] if multiples else c['targets']
        px, held, why = walk(o[i:], h[i:], l[i:], cl[i:], t[i:], fill, stop, targets)
        net = (px-fill)*c['lot']-OM.round_cost(fill, c['lot'], 'NSE', .005*fill)
        out.append((d, 100*net/(fill*c['lot']), 100*risk/fill, why))
        n += 1
        busy = t[i+held]+5
    return out


def table(period):
    Y._G or Y._init()
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[period]
    cands = [c for c in json.loads((Y.HOME/f'{period}_candidates.json').read_text('utf-8')) if c['trigger'] and not c['gates'] and not c['expiry_day'] and lo <= c['t'][:10] <= hi]
    path, rows = paths(), []
    for multiples in (False, True):
        for cap in CAPS:
            r = pd.DataFrame(replay(cands, path, cap, multiples), columns=['day', 'pct', 'risk', 'why'])
            g = r.groupby(pd.to_datetime(r.day).dt.to_period('W')).pct.agg(['sum', 'size'])
            half = 1.96*np.sqrt(((g['sum']-r.pct.mean()*g['size'])**2).sum())/len(r)
            loss = -r.pct[r.pct < 0].sum()
            rows.append(dict(targets='risk multiples' if multiples else "card's", cap='card' if cap is None else f'{100*cap:.0f}%', trades=len(r), won=round(100*(r.pct > 0).mean(), 1),
                             avg=round(r.pct.mean(), 2), low=round(r.pct.mean()-half, 2), high=round(r.pct.mean()+half, 2), pf=round(r.pct[r.pct > 0].sum()/loss, 2),
                             risk=round(r.risk.mean(), 1), worst=round(r.pct.min(), 1), stopped=round(100*(r.why == 'stop').mean())))
    return pd.DataFrame(rows)


if __name__ == '__main__':
    print(table(sys.argv[1]).to_string(index=False))
