"""Swing setups suggested by the public descriptions on swingedge.info, in our own rules, tested as trades.

Written before any result was seen (16 December 2026). Daily candles of the smart money panel, the same periods as
study.py: choices on EARLIER (July 2024 - November 2025), LATER (December 2025 onwards) read once with the choices
fixed. LATER has been read before for other swing lists, so its result is reported as "seen twice".

  Liquid      median traded value of the last 50 sessions at least 6 crore rupees (SwingEdge's published bar), and
              Weinstein stage 2.
  coil        RS 70+, close within 8% of the 50-session high, and the 14-day ATR as % of price in the quietest 10% of
              the share's own last 120 sessions. Trigger: the 10-session high. Stop: the 10-session low.
  reclaim     RS 70+, rising 20-day EMA, a run of 1.5 ATR above it within 10 sessions, then a day whose low touched the
              EMA and closed above it in the upper half of the range. Trigger: that day's high. Stop: its low - 0.1 ATR.
  rsacc       RS 80+ after rising 20+ points in 20 sessions, close not more than 2 ATR above the 20-day EMA.
              Trigger: the day's high. Stop: close - 2 ATR.
  mfi50       RS 60+, the 14-day money flow index crossed up through 50, close above the 20-day EMA. Trigger: the
              day's high. Stop: the 10-session low.
  converge    on 3 or more of: near, pullback, pocket, rsline, volume, coil, reclaim, rsacc, mfi50 the same day.
              Trigger: the day's high. Stop: the 10-session low.
  yardsticks  the app's existing near and pullback lists, with the same trade rules (trigger high, stop 10-session low).
  Trade       a setup counts on its first day in 10 sessions. Within 5 sessions, the first day trading above the
              trigger buys at the trigger (or the open if it opened above); an open more than 3% above the trigger is
              skipped (no chasing), and a stop touched before the trigger cancels it. Risk must be 1-12% of the entry.
              Exit at the stop (or the open if it gapped below), at the target (from the day after entry), or at the
              close of the 20th session. A day touching both counts as the stop. 0.5% costs for the round trip.
  Choices     per setup on EARLIER: target 2R, 3R or none (20 sessions), and the market filter (equal-weight market
              above its 50-day average) on or off; the variant with the best EARLIER average among those with 100+
              trades. Kept as a trade list only if the chosen variant made money on EARLIER and on LATER.
  Failure     risk points at the signal (0-5): extended (close more than 2.5 ATR over the 20-day EMA), weak close
              (lower third of the day), overhead supply (the 52-week high 0-5% above the trigger), distribution (3+
              down days on above-average volume in 10 sessions), weak market. Kept as a warning only if 2+ points did
              clearly worse than 0-1 on EARLIER (0.3% a trade or more, ranges apart) and still worse on LATER.

  Round 2   written after round 1 lost on EARLIER (16 December 2026), before running it: the stop 2 ATR (14-day, at the
            signal) under the trigger instead of the chart level, everything else the same; chosen on EARLIER the same
            way; LATER read once only if a variant made money on EARLIER.

  python -m insights.smart_money.swing_edge_study PANEL.npz OUT.pkl [atr2]
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from insights.smart_money import panel as P, scans as S, trades as T
from insights.smart_money.study import FIRST, market_ok, period, summary

HOLD, WAIT, CHASE = 20, 5, .03
MIN_RISK, MAX_RISK = 1., 12.
SWING_LIQUID = 6e7
SETUPS = ('coil', 'reclaim', 'rsacc', 'mfi50', 'converge', 'near', 'pullback')
TARGETS = (2., 3., None)


def atr(x, n):
    prev = x['c'].shift(1)
    tr = np.maximum(x['h']-x['l'], np.maximum((x['h']-prev).abs(), (x['l']-prev).abs()))
    return tr.rolling(n, min_periods=n).mean()


def mfi(x, n=14):
    tp = (x['h']+x['l']+x['c'])/3
    flow = tp*x['v']
    pos = flow.where(tp > tp.shift(1), 0.).rolling(n, min_periods=n).sum()
    neg = flow.where(tp < tp.shift(1), 0.).rolling(n, min_periods=n).sum()
    return 100-100/(1+pos/neg.replace(0, np.nan))


def signals(t):
    """{setup: (on, trigger, stop)} as days x shares tables, and the failure points."""
    x, rs, st = t['x'], t['rs'], t['stage']
    c, h, l, v = x['c'], x['h'], x['l'], x['v']
    a14 = atr(x, 14)
    atrp = a14/c
    quiet = atrp <= atrp.rolling(120, min_periods=100).quantile(.10)
    ema20 = c.ewm(span=20, adjust=False, min_periods=20).mean()
    liquid = (c*v).rolling(50, min_periods=40).median() >= SWING_LIQUID
    trend = liquid & (st == 2)
    hi10, lo10, hi50 = h.rolling(10).max(), l.rolling(10).min(), h.rolling(50).max()
    rng = (h-l).replace(0, np.nan)
    closepos = (c-l)/rng
    m = mfi(x)
    out = {}
    out['coil'] = (trend & (rs >= 70) & (c >= .92*hi50) & quiet, hi10, lo10)
    ran = (h.rolling(10).max() >= ema20+1.5*a14)
    out['reclaim'] = (trend & (rs >= 70) & (ema20 > ema20.shift(5)) & ran & (l <= ema20) & (c > ema20) & (closepos >= .5), h, l-.1*a14)
    out['rsacc'] = (trend & (rs >= 80) & (rs-rs.shift(20) >= 20) & (c <= ema20+2*a14), h, c-2*a14)
    out['mfi50'] = (trend & (rs >= 60) & (m.shift(1) < 50) & (m >= 50) & (c > ema20), h, lo10)
    old = S.all_lists(t)
    out['near'] = (old['near'] & liquid, h, lo10)
    out['pullback'] = (old['pullback'] & liquid, h, lo10)
    count = sum(old[k].astype(int) for k in ('near', 'pullback', 'pocket', 'rsline', 'volume')) + \
        sum(out[k][0].fillna(False).astype(int) for k in ('coil', 'reclaim', 'rsacc', 'mfi50'))
    out['converge'] = (liquid & (count >= 3), h, lo10)
    down_vol = ((c < c.shift(1)) & (v > v.rolling(50, min_periods=40).mean())).astype(int).rolling(10).sum()
    weak_mkt = ~market_ok(x)['market']
    fail = dict(extended=c > ema20+2.5*a14, weak_close=closepos < 1/3, distribution=down_vol >= 3)
    out = {k: (on.fillna(False).astype(bool), trig, stop) for k, (on, trig, stop) in out.items()}
    return out, fail, weak_mkt, x['high252']


def trade(o, h, l, c, i, j, trigger, stop):
    """Entry index and price, or None."""
    for e in range(i+1, min(i+1+WAIT, len(c))):
        if not np.isfinite(o[e, j]):
            continue
        if l[e, j] <= stop and h[e, j] <= trigger:
            return None                                         # The stop came first.
        if h[e, j] > trigger:
            if o[e, j] > trigger*(1+CHASE):
                return None                                     # Gapped too far: no chasing.
            return e, max(o[e, j], trigger)
    return None


def walk(o, h, l, c, e, j, entry, stop, k):
    risk = entry-stop
    target = entry+k*risk if k else None
    last = min(e+HOLD-1, len(c)-1)
    for z in range(e, last+1):
        if not np.isfinite(l[z, j]):
            continue
        if l[z, j] <= stop:
            return (min(o[z, j], stop) if z > e else stop), z, 'stop'
        if target and z > e and h[z, j] >= target:
            return max(o[z, j], target), z, 'target'
    if last-e < HOLD-1:
        return None                                             # Not finished yet.
    return c[last, j], last, 'time'


def run(panel_path, stop_mode='level', setups=SETUPS, more=None):
    """`more`: extra {setup: (on, trigger, stop)} tables worked out from the same scans (growth_swing.py)."""
    pn = P.Panel.load(panel_path)
    t = S.everything(pn)
    sig, fail, weak_mkt, high252 = signals(t)
    sig.update(more(t) if more else {})
    x = t['x']
    a14 = atr(x, 14).to_numpy()
    o, h, l, c = (x[k].to_numpy() for k in ('o', 'h', 'l', 'c'))
    mkt = x['market'].to_numpy()
    days, symbols = pn.days, pn.symbols
    weak = weak_mkt.to_numpy()
    f = {k: v.fillna(False).to_numpy() for k, v in fail.items()}
    hi = high252.to_numpy()
    rows = []
    for name in setups:
        on, trig, stop = sig[name]
        a, tg, sp = on.to_numpy(), trig.to_numpy(), stop.to_numpy()
        if stop_mode == 'atr2':
            sp = tg-2*a14
        before = np.zeros_like(a)
        for s in range(1, 11):
            before[s:] |= a[:-s]
        for i, j in zip(*np.nonzero(a & ~before)):
            if days[i] < FIRST or period(days[i]) is None or not (np.isfinite(tg[i, j]) and np.isfinite(sp[i, j])):
                continue
            got = trade(o, h, l, c, i, j, tg[i, j], sp[i, j])
            if not got:
                continue
            e, entry = got
            risk = 100*(entry-sp[i, j])/entry
            if not MIN_RISK <= risk <= MAX_RISK:
                continue
            points = int(f['extended'][i, j])+int(f['weak_close'][i, j])+int(f['distribution'][i, j])+int(bool(weak[i])) + \
                int(np.isfinite(hi[i, j]) and tg[i, j] < hi[i, j] <= 1.05*tg[i, j])
            for k in TARGETS:
                w = walk(o, h, l, c, e, j, entry, sp[i, j], k)
                if w is None:
                    continue
                exit_price, z, how = w
                net = 100*(exit_price/entry-1)-T.COST
                rows.append(dict(setup=name, stop_mode=stop_mode, target=k or 0, day=days[i], entry_day=days[e], symbol=symbols[j], period=period(days[i]),
                                 risk=round(risk, 2), net=net, r=net/risk, how=how, held=z-e+1, market_ok=not bool(weak[i]),
                                 fail=points, excess=net-100*(mkt[z]/mkt[e]-1)))
    return pd.DataFrame(rows)


def choose(d):
    """Per setup: the EARLIER variant with the best average among those with 100+ trades."""
    out = {}
    e = d[d.period == 'EARLIER']
    for name in SETUPS:
        best = None
        for k in (2., 3., 0):
            for filt in (False, True):
                x = e[(e.setup == name) & (e.target == k)]
                if filt:
                    x = x[x.market_ok]
                s = summary(x, 'net')
                if s['n'] >= 100 and (best is None or s['mean'] > best[2]['mean']):
                    best = (k, filt, s)
        out[name] = best
    return out


if __name__ == '__main__':
    d = run(sys.argv[1], *(sys.argv[3:4] or ['level']))
    d.to_pickle(sys.argv[2])
    print(len(d), 'trade rows')
