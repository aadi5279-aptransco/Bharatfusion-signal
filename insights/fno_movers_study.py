"""Which F&O shares go on to make a big move, and can its direction be told? (the user, 30 December 2026)

Written down before any result was seen. 120 F&O shares, five-minute candles, Dec 2023 - Dec 2026 (sector_flow_study.py's panel).
At a decision time every share gets a score from what is known then; the eight highest a day are taken.
  usual    the share's average day's range of the last 20 sessions, %                     (volatility alone: the yardstick)
  volume   usual x square root of its volume against usual for the time
  move     usual x how far it is from the median share, in its usual ranges
  both     usual x square root of volume x (1 + that distance)
Measured after the decision, to 15:15: the range still made (high to low, %), how often the best excursion one way reached 2%, and
the direction: the side of the move so far, held to 15:15, % right and average result before costs. 'fresh' keeps shares that broke
the first 30 minutes' range that way with 1.5 times volume or more and are on that side of VWAP.
Chosen on EARLIER (to 30 Nov 2025) by the range still made; LATER read once.

  python -m insights.fno_movers_study EARLIER | LATER
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from insights import sector_flow_study as F
from insights.strong_study import SPLIT, table

TOP = 8
TIMES = {3: '09:35', 5: '09:45', 8: '10:00', 14: '10:30', 23: '11:15'}


def run(period):
    I = F.panel()
    days = I['days'].astype(str)
    o, h, l, c = (I[k] for k in ('open', 'high', 'low', 'close'))
    keep = (days <= SPLIT) if period == 'EARLIER' else (days > SPLIT)
    full = 100*(np.nanmax(h, 2)-np.nanmin(l, 2))/c[:, :, 0]
    usual = pd.DataFrame(full).rolling(20, min_periods=15).mean().shift(1).to_numpy()
    out = []
    for k, name in TIMES.items():
        f = F.features(I, k)
        chg = 100*f['chg']
        lead = (chg-np.nanmedian(chg, 1, keepdims=True))/usual
        enter = o[:, :, k+1]
        hi, lo = np.nanmax(h[:, :, k+1:F.EXIT_SLOT], 2), np.nanmin(l[:, :, k+1:F.EXIT_SLOT], 2)
        left, end = 100*(hi-lo)/enter, 100*(o[:, :, F.EXIT_SLOT]/enter-1)
        side = np.sign(lead)
        best = np.where(side > 0, 100*(hi/enter-1), 100*(1-lo/enter))
        vol = np.sqrt(np.clip(f['rvol'], .2, 25))
        scores = dict(usual=usual, volume=usual*vol, move=usual*np.abs(lead), both=usual*vol*(1+np.abs(lead)))
        ok = keep[:, None] & np.isfinite(left) & np.isfinite(end) & np.isfinite(usual) & np.isfinite(f['rvol']) & np.isfinite(lead)
        fresh = (f['rvol'] >= 1.5) & (np.where(side > 0, f['close'] > f['orh'], f['close'] < f['orl']) if k > 6 else True) & (side*(f['close']-f['vwap']) > 0)
        base = dict(time=name, all_left=round(np.nanmean(left[ok]), 2))
        for s, x in scores.items():
            top = np.argsort(-np.where(ok, x, -np.inf), 1)[:, :TOP]
            m = np.zeros_like(ok)
            np.put_along_axis(m, top, True, 1)
            m &= ok
            d = np.nonzero(m)[0]
            t = table(dict(r=(side*end)[m], w=d//5), 'r', 'w')
            g = m & fresh
            u = table(dict(r=(side*end)[g], w=np.nonzero(g)[0]//5), 'r', 'w')
            out.append(dict(base, score=s, left=round(left[m].mean(), 2), times=round(left[m].mean()/base['all_left'], 2), own=round((left[m]/usual[m]).mean(), 2), hit2=int(round(100*(best[m] >= 2).mean())),
                            right=t['won'], avg=t['mean'], low=t['low'], high=t['high'], fresh_n=u['n'], fresh_right=u.get('won'), fresh_avg=u.get('mean'), fresh_low=u.get('low'), fresh_high=u.get('high')))
    return pd.DataFrame(out)


if __name__ == '__main__':
    pd.set_option('display.width', 220, 'display.max_columns', 30)
    print(run(sys.argv[1]).to_string(index=False))
