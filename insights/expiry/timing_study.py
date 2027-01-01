"""At what times do the indices move, and when does a bought option only lose time value? (The user, 1 January 2027.)

  Movement   the high-to-low range of every half hour against the average half hour of the same day, and its share of the day's volume (index volume is known
             from December 2025), on five-minute candles of the five indices, EARLIER to 30 November 2025 and LATER; Crude Oil on its January 2027 contract.
  Decay      NIFTY's at-the-money straddle bought at each quarter hour and held for 30 minutes, without costs, and how often the better of its two options was 15%
             up at some moment in between; no expiry days.
  Trades     the past trades of agree_study.py by the time of their entry.

RESULT. The picture is the same in both periods for all five indices (timing.PROFILE): 09:15 to 09:45 moves twice the average half hour, 09:45 to 10:45 1.0 to 1.4 times,
11:15 to 14:15 0.8 to 0.9, 14:45 to 15:15 1.0 to 1.1, and the volume follows (14 to 17% of the day in the first half hour, 14% in the one from 14:45). Crude moves 1.1 to 1.4
times from 18:30 to 22:30 and 1.1 to 1.3 times from 14:00 to 15:00, and half as much before 11:00.
  The straddle loses 0.1 to 1.1% in 30 minutes at almost every time of the day. One of the two options gains 15% within 30 minutes on 70 to 95% of the days at 09:15 to 09:45,
  on 55 to 66% at 10:00 and on 41 to 51% between 11:00 and 13:15.
  Trades on which every tool agreed (strike reading held, smart money, checks; out at SL1):     EARLIER                       LATER
    09:45 to 10:45                                                                          +4.6% (47, 30% won)           +9.5% (27, 33% won)
    10:45 to 13:15                                                                          -0.8% (92, 22%)               +2.3% (67, 19%)
    13:15 to 14:15                                                                          -2.6% (35, 23%)               -1.3% (21, 24%)
  The expiry tool's setups alone: +1.9% / -1.3%, -2.1% / +0.6%, -1.9% / -3.2%. So calls wait for 09:45 to 10:45; the time was chosen on EARLIER.

    python -m insights.expiry.timing_study            the movement table of every index
    python -m insights.expiry.timing_study trades     the trades by time
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from insights import retest_study as RS
from insights.expiry import study as Y, timing as TM

INDICES = dict(NIFTY='13', BANKNIFTY='25', FINNIFTY='27', MIDCPNIFTY='442', SENSEX='51')
PERIODS = dict(EARLIER=('2024-01-01', '2025-11-30'), LATER=('2025-12-01', '2026-12-31'))
CRUDE = dict(EARLIER=('2026-09-15', '2026-10-31'), LATER=('2026-11-01', '2026-12-11'))


def movement(f, lo, hi, opens, closes, step=30):
    """One row a half hour: size against the day's average, share of volume, days."""
    m = f.index.hour*60+f.index.minute
    day = f.index.strftime('%Y-%m-%d')
    f = f[(m >= opens) & (m < closes) & (day >= lo) & (day <= hi)]
    slot = (f.index.hour*60+f.index.minute-opens)//step
    g = f.groupby([f.index.date, slot])
    size = 1e4*(g.high.max()-g.low.min())/g.open.first()
    size = size[size.groupby(level=0).transform('size') >= 10]                  # not the one-hour special sessions
    v = g.volume.sum()
    share = 100*v/v.groupby(level=0).transform('sum').replace(0, np.nan)
    rel = size/size.groupby(level=0).transform('mean')
    return pd.DataFrame(dict(size=rel.groupby(level=1).mean().round(2), volume=share.groupby(level=1).mean().round(1), days=rel.groupby(level=1).size()))


def table(name):
    crude = name == 'CRUDEOIL'
    f = RS.load(dict(id='576264', instrument='FUTCOM') if crude else dict(id=INDICES[name], instrument='INDEX'))
    a, b = (540, 1435) if crude else (555, 930)
    out = {p: movement(f, lo, hi, a, b) for p, (lo, hi) in (CRUDE if crude else PERIODS).items()}
    t = pd.DataFrame(dict(EARLIER=out['EARLIER']['size'], LATER=out['LATER']['size'], volume=out['LATER'].volume))
    t.index = [TM.clock(a+30*i) for i in t.index]
    return t


def trades():
    from insights.expiry import agree_study as A, stop_study as SS
    Y._G or Y._init()
    rows, groups = json.loads((Y.HOME/'entry_checks.json').read_text('utf-8')), A.groups(json.loads(A.OUT.read_text('utf-8')))
    path, out = SS.paths(), []
    at = lambda c: int(c['t'][11:13])*60+int(c['t'][14:16])
    for period, (lo, hi) in dict(EARLIER=Y.EARLIER, LATER=Y.LATER).items():
        for g in ('expiry tool alone', 'strike + smart + checks', 'strike held + smart + checks'):
            for a, b in ((585, 645), (645, 795), (795, 870)):
                r = np.array([x[1] for x in A.replay([c for c in rows if lo <= c['t'][:10] <= hi and a <= at(c) < b and groups[g](c)], path, False)])
                if len(r) > 5:
                    out.append(dict(period=period, group=g, entry=f'{TM.clock(a)}-{TM.clock(b)}', trades=len(r), won=round(100*(r > 0).mean()), avg=round(r.mean(), 2), pf=round(r[r > 0].sum()/-r[r < 0].sum(), 2)))
    return pd.DataFrame(out)


if __name__ == '__main__':
    pd.set_option('display.width', 220)
    if sys.argv[1:] == ['trades']:
        print(trades().to_string(index=False))
    else:
        for n in (*INDICES, 'CRUDEOIL'):
            print(n, '\n', table(n).T.to_string())
