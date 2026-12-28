"""Shares stretched 25% or more from their 20-day average by 09:30: the user's rule, tested before it is shown as a trade.

The user's request (21 December 2026): by 09:30 find the shares 25% or more ABOVE their 20-day moving average to SELL and
25% or more BELOW it to BUY, on top of the existing Intraday and F&O Stocks lists.

Written before any result was seen. Daily candles of every NSE share in the evening build's panel (smart_money/panel.npz,
Sep 2023 - Dec 2026). The panel has no 09:30 price, so the day's OPEN stands in for it (the live list uses the 09:30 price):

  20-day average   the mean of the previous 20 closes (today's close is never used)
  stretch          open / 20-day average - 1; SELL at +25% or more, BUY at -25% or less
  tradeable        20-day average traded value at least 10 crore rupees and price at least 20 rupees, both from the
                   previous 20 sessions; a share that opened at its circuit limit cannot be traded and is not excluded
                   here, so results for SELL may be flattering

Added the same day, after the first run and before the live list: the panel is not adjusted for splits and bonuses, so a
share that halved overnight looked 50% below its average (CHOICEIN on 18 Dec 2026). An opening at 1/2, 1/3, 2/3, 1/4, 1/5
or 1/10 of the previous close (within 3%) is taken as a split or bonus and the closes before it are scaled by that ratio.

Corrected on 28 December 2026: the scaling was applied to the closes but not to the opens, so every day BEFORE a later split
compared a raw open with a scaled-down average. CHOICEIN and SBCL made 753 false SELL trades that way. clean() now puts every
price of a day on one scale. split_ratio() also takes out jumps that are not on the list of usual splits: BOSCHLTD's 1-for-20
(23 Dec 2026), a demerger and four bad days in JSWDULUX (33 more false trades). The win rates did not change (57% and 54%);
the averages went from +0.60% to +0.65% and from +0.36% to +0.39% a trade. The same day: shares within 1% of a 5/10/20% circuit at the open (the band guessed from the last 60
sessions) closed locked against the trade 66% / 73% of the time on EARLIER / LATER, those 1-7% away 35% / 33%, the others
7.5% / 7.1%. A locked trade cannot be closed, which this test does not see, so the live list marks the first group DO NOT
TRADE and warns on the second.

Trades, net of costs:
  INTRADAY   in at the open, out at the close (0.1% round trip)
  SWING5     in at the open, out at the close four sessions later (0.5% round trip)
  SWING10    out nine sessions later (0.5%)
Each also as WITH the stretch (BUY the stretched-up share, SELL the stretched-down one), to see which way the edge, if
any, runs. The user's rule is AGAINST the stretch (mean reversion). The variant is chosen on EARLIER (2024-01-01 to
2025-11-30) by the average net result per trade with at least 100 trades and must also have a profit factor of 1.1;
LATER (2025-12-01 to 2026-12-18) is read once afterwards.

  python -m insights.smart_money.stretch_study
"""
from __future__ import annotations

import os

import numpy as np

STRETCH = .25
MIN_VALUE = 10.          # crore rupees a day, 20-session average
MIN_PRICE = 20.
COSTS = {'INTRADAY': .1, 'SWING5': .5, 'SWING10': .5}
HOLD = {'INTRADAY': 0, 'SWING5': 4, 'SWING10': 9}
SPLIT = '2025-11-30'
END = '2026-12-18'         # the later period stays the one that was read, however much newer the panel is
PANEL = os.path.expanduser('~/.bharatsignal-insights/smart_money/panel.npz')


def load(path=PANEL):
    with np.load(path, allow_pickle=False) as z:
        return {k: (z[k].astype(str) if k in ('days', 'symbols') else z[k].astype(float)) for k in z.files}


SPLITS = (1/2, 1/3, 2/3, 1/4, 1/5, 1/10, 1/20, 1/50, 1/100)


def split_ratio(gap):
    """The scale change in an overnight price ratio, or 1. for an ordinary move. Within 3% of a usual split or bonus it is that
    ratio. Any other jump below 0.6 or above 1.6 is no market move either (price bands end at 20%): a demerger (ROSSELLIND,
    Sep 2024) or a bad day in the data (JSWDULUX, four single days at a tenth of its price), taken out as it is."""
    if not np.isfinite(gap) or gap <= 0:
        return 1.
    for s in SPLITS:
        if abs(gap-s) <= .03*s:
            return s
        if s <= .5 and abs(gap*s-1) <= .03:
            return 1/s
    return float(gap) if gap < .6 or gap > 1.6 else 1.


def adjusted(o, c):
    """Closes with splits, bonuses and data jumps taken out: split_ratio() of each opening against the previous close scales
    every close before it. A big move that a market can make is left as it is."""
    c = c.copy()
    with np.errstate(divide='ignore', invalid='ignore'):
        gap = o[1:]/c[:-1]
    for i, j in zip(*np.nonzero((gap < .7) | (gap > 1.6))):
        c[:i+1, j] *= split_ratio(gap[i, j])
    return c


def clean(p):
    """The panel with every price of a day on one scale: open, high and low are scaled by the same split ratio as that day's
    close. `raw` keeps the traded close, for the value and price filters.

    Without this the days BEFORE a split compared a raw open with a scaled-down average (28 Dec 2026: CHOICEIN and SBCL
    made 753 false SELL trades that way, see the note at the top)."""
    if 'raw' in p:
        return p
    c = adjusted(p['open'], p['close'])
    with np.errstate(divide='ignore', invalid='ignore'):
        f = c/p['close']
    f = np.where(np.isfinite(f), f, 1.)
    return dict(p, raw=p['close'], close=c, **{k: p[k]*f for k in ('open', 'high', 'low') if k in p})


def signals(p):
    """(day index, share index, stretch, side AGAINST the stretch) of every tradeable stretched open."""
    p = clean(p)
    o, c, raw, v = p['open'], p['close'], p['raw'], p['volume']
    n = len(p['days'])
    out = []
    for i in range(20, n):
        ma = np.nanmean(c[i-20:i], axis=0)
        value = np.nanmean(raw[i-20:i]*v[i-20:i], axis=0)/1e7
        ok = (value >= MIN_VALUE) & (raw[i-1] >= MIN_PRICE) & np.isfinite(o[i]) & (ma > 0)
        dev = o[i]/ma-1
        for j in np.nonzero(ok & (np.abs(dev) >= STRETCH))[0]:
            out.append((i, int(j), float(dev[j]), 'SELL' if dev[j] > 0 else 'BUY'))
    return out


def trade(p, i, j, side, hold, cost):
    o, c = p['open'], p['close']
    k = i+hold
    if k >= len(p['days']) or not (np.isfinite(o[i, j]) and np.isfinite(c[k, j])) or o[i, j] <= 0:
        return np.nan
    r = c[k, j]/o[i, j]-1
    return 100*(r if side == 'BUY' else -r)-cost


def summary(x):
    x = np.asarray([v for v in x if np.isfinite(v)])
    if not len(x):
        return dict(n=0)
    rng = np.random.default_rng(7)
    boot = [rng.choice(x, len(x)).mean() for _ in range(2000)]
    gain, loss = x[x > 0].sum(), -x[x < 0].sum()
    return dict(n=int(len(x)), mean=round(float(x.mean()), 3), low=round(float(np.percentile(boot, 2.5)), 3),
                high=round(float(np.percentile(boot, 97.5)), 3), won=int(round(100*(x > 0).mean())),
                pf=round(float(gain/loss), 2) if loss > 0 else None)


def run(p=None):
    p = clean(p or load())
    days = p['days']
    sig = [s for s in signals(p) if '2024-01-01' <= days[s[0]] <= END]
    rows = []
    for period in ('EARLIER', 'LATER'):
        mine = [s for s in sig if (days[s[0]] <= SPLIT) == (period == 'EARLIER')]
        for kind in COSTS:
            for way in ('AGAINST', 'WITH'):
                for side in ('BUY', 'SELL', 'BOTH'):
                    res = []
                    for i, j, dev, against in mine:
                        trade_side = against if way == 'AGAINST' else ('BUY' if against == 'SELL' else 'SELL')
                        if side != 'BOTH' and against != side:
                            continue
                        res.append(trade(p, i, j, trade_side, HOLD[kind], COSTS[kind]))
                    rows.append(dict(period=period, kind=kind, way=way, signal=side, **summary(res)))
    return rows


if __name__ == '__main__':
    for r in run():
        print(r)
