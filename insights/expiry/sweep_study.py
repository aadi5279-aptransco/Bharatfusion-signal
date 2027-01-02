"""Back-test of the steady call of Index Options (sweep.py), 31 December 2026. The ten conditions are the user's; their sizes (candles, ATR,
volume) were written down first and are the ones in sweep.Rule. One call at a time, at most three a day, nothing after sweep.NSE.last.

  index    the call on the underlying: half out at SL1, the rest at SL2, stop to the entry after T1 and to T1 after T2, out at T3 or the
           end. In R, the average distance of the two stops; no costs.
  options  NIFTY's at-the-money weekly option from Dhan's repaired candles, bought at the next candle's open, levels by Black's formula at its
           own IV, SL1 at most 15% and SL2 at most 25% of the premium, half of what is left out at T1 and T2, all costs, no expiry days.
           The two caps and the booking were the best of nine combinations on EARLIER.
  crude    the January 2027 future's five-minute candles, 10 November to 31 December 2026, thinly traded until mid-December.

RESULT                                               calls    won     average
  EARLIER (2024-01 to 2025-11), no volume in the data
    four indices, nine conditions                      156    34%     +0.04 R (t 0.4)
    NIFTY options after costs                           26    31%     -0.2% of the premium
    without the retest, 8: four indices                348    43%     +0.15 R (t 2.3)     one of eleven variations, so not proof
    without the retest, 8: NIFTY options                60    42%     +6.6% (t 1.1)
  LATER (2025-12 to 2026-12), read once, volume known
    four indices, all ten                               13    54%     +0.19 R (t 0.6)     about three a year on each index
    without the retest, 8: four indices                 46    43%     +0.20 R (t 1.1)
    without the retest, 8: NIFTY options                 6    50%     +4.9% (t 0.4)
  CRUDE, all ten                                         8    12%     -0.38 R (t -0.8)    1 of 8 made money
Not proven anywhere: too few calls. Compared with before, though, the leading side on Crude used to change 8 to 34 times a session.

    python -m insights.expiry.sweep_study EARLIER | LATER
    python -m insights.expiry.sweep_study CRUDE five_minute_candles.pkl
"""
from __future__ import annotations

import sys
from datetime import datetime, time

import numpy as np
import pandas as pd

from insights import retest_study as RS
from insights.expiry import study as Y, sweep as W
from insights.option_math import price as black
from insights.technical import option_math as OM, strike_oi_study as ST

INDICES = dict(NIFTY='13', BANKNIFTY='25', SENSEX='51', MIDCPNIFTY='442')
PERIODS = dict(EARLIER=('2024-01-01', '2025-11-30'), LATER=('2025-12-01', '2026-12-11'), CRUDE=('2026-11-10', '2026-12-31'))
RULES = {'all ten': W.Rule(), 'without the retest': W.without(8)}


def calls(f, market, rule, lo, hi):
    """(session, its arrays, call) of every call from `lo` to `hi`."""
    m = f.index.hour*60+f.index.minute
    b = W.prepare(f[(m >= market.opens) & (m < market.closes)], market)
    for k, d in enumerate(pd.Series(b['index'].normalize()).drop_duplicates()):
        if k and lo <= str(d)[:10] <= hi:
            w = np.flatnonzero((b['codes'] >= k-3) & (b['codes'] <= k))
            part = {x: (y[w] if isinstance(y, (np.ndarray, pd.DatetimeIndex)) else y) for x, y in b.items()}
            for x in W.one_at_a_time(part, k, rule):
                yield d, part, x


def in_r(got):
    out = []
    for _, _, x in got:
        r = .5*abs(x['entry']-x['sl1'])+.5*abs(x['entry']-x['sl2'])
        out.append(x['outcome']['points']/r)
    return out


def option_trade(g, minute, fill, sl1, sl2, targets):
    o, h, l, c = (g[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    left, got, stage, half = 1., 0., 0, False
    for i in range(len(o)):
        if minute[i] >= W.NSE.out:
            return got+left*o[i]
        stop = sl2 if stage == 0 else fill if stage == 1 else targets[0]
        if stage == 0 and not half and l[i] <= sl1:
            got, left, half = got+.5*(min(o[i], sl1) if i else sl1), left-.5, True
        if l[i] <= stop:
            return got+left*(min(o[i], stop) if i else stop)
        while stage < 3 and h[i] >= targets[stage]:
            stage += 1
            if stage == 3:
                return got+left*targets[2]
            got, left = got+left*.5*targets[stage-1], left*.5
    return got+left*c[-1]


def options(got):
    out, day = [], None
    for d, b, x in got:
        expiry, s, strike = Y._G['expiry'].get(d.date()), x['side'], round(x['entry']/50)*50.
        f = Y._G['ce' if s > 0 else 'pe']
        if d != day:
            day, today = d, {}
        g = today.setdefault((s, strike), f[(f.index >= d) & (f.index < d+pd.Timedelta(days=1)) & (f.strike == strike)])
        minute, t = (g.index.hour*60+g.index.minute).to_numpy(), int(b['minute'][x['bar']])+5
        i = int(np.searchsorted(minute, t))
        if expiry is None or expiry == d.date() or i >= len(minute) or minute[i] != t:
            continue
        g, minute = g.iloc[i:], minute[i:]
        fill, iv = float(g.open.iloc[0]), float(g.iv.iloc[0])/100 if g.iv.iloc[0] > 0 else .12
        years = (datetime.combine(expiry, time(15, 30))-datetime.combine(d.date(), time(t//60, t % 60))).total_seconds()/(365*86400)
        name = 'CE' if s > 0 else 'PE'
        worth = lambda u: max(.05, fill+black(u, strike, max(years-.05/365, years*.1), iv, name)-black(x['entry'], strike, years, iv, name))
        sl1, sl2 = max(worth(x['sl1']), fill*.85), max(worth(x['sl2']), fill*.75)
        lot = ST.lot_on(d.date())
        px = option_trade(g, minute, fill, sl1, min(sl1, sl2), [worth(p) for p in x['targets']])
        out.append(100*(px/fill-1)-100*OM.round_cost(fill, lot, 'NSE', .005*fill)/(fill*lot))
    return out


def line(name, v, unit):
    v = np.array(v, float)
    if len(v):
        print(f"{name:42s} {len(v):4d} calls, {100*(v > 0).mean():3.0f}% won, average {v.mean():+.2f}{unit}, t {v.mean()/(v.std(ddof=1)/len(v)**.5) if len(v) > 2 else 0:+.1f}")


def run(period, path=None):
    lo, hi = PERIODS[period]
    if period == 'CRUDE':
        f = pd.read_pickle(path)
        f = f['2027-01-19'] if isinstance(f, dict) else f
        for name, rule in RULES.items():
            line('Crude, '+name, in_r(calls(f[f.index >= '2026-11-09'], W.MCX, rule, lo, hi)), ' R')
        return
    Y._init()
    for name, rule in RULES.items():
        r = []
        for index, sid in INDICES.items():
            f = RS.load(dict(id=sid, instrument='INDEX')).copy()
            f = f[f.index < pd.Timestamp(hi, tz=f.index.tz)+pd.Timedelta(days=1)]
            if period == 'EARLIER':
                f['volume'] = 0.                         # Dhan has index volume only from December 2025
            got = list(calls(f, W.NSE, rule, lo, hi))
            r += in_r(got)
            if index == 'NIFTY':
                line(f'NIFTY options, {name}', options(got), '%')
        line(f'Four indices, {name}', r, ' R')


if __name__ == '__main__':
    run(*sys.argv[1:3])
