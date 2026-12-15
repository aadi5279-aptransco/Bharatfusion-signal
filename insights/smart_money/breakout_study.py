"""Shares before the breakout: a tight, quiet base just under resistance, in an advancing trend. Daily candles of NSE
shares (the gap study's 2,443 shares), the same periods, universe and costs as study.py.

Written before any result was seen (15 December 2026):
  Common    liquid, Weinstein stage 2, RS rating 70 or more, above a rising 50-day average.
  Swing     resistance = the highest high of the 40 sessions before; no new high in the last 10 sessions (a base);
            close 0-4% under the resistance; the last 10 sessions' average true range at most C times the 50-session one
            (volatility contraction); their average volume at most 0.8 times the 50-session one (sellers drying up).
  Positional resistance = the 52-week high; no new high in the last 20 sessions; close 0-8% under it; 20-session ATR at
            most C times the 100-session one; 20-session volume at most 0.9 times the 100-session one; trend template
            6 of 7 or better.
  Footprint optional filter: up-day volume at least 1.2 times down-day volume over 50 sessions (accumulation).
  Results   (a) the list: first appearance, bought at the next close, excess over the average liquid share after 0.5%
            costs, 20 sessions for swing and 60 for positional; (b) the breakout trade: within 20 sessions of the listing,
            bought at the first close above the resistance, stop at the base low (lowest low of the 10 or 20 sessions before
            the listing) on a close, held 20 (swing) or 60 (positional) sessions, 0.5% costs; also how often the breakout came.
  Choices   C = 0.6 or 0.75 and the footprint filter on or off are chosen on EARLIER (July 2024 - November 2025); LATER
            (December 2025 onwards) is read once with the choice fixed. The plain near-high list of study.py is the yardstick.

  python -m insights.smart_money.breakout_study PANEL.npz OUT.pkl
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from insights.smart_money import panel as P, scans as S, trades as T
from insights.smart_money.study import FIRST, period

KINDS = dict(swing=dict(base=40, quiet=10, near=.04, fast=10, slow=50, dry=.8, hold=20),
             positional=dict(base=252, quiet=20, near=.08, fast=20, slow=100, dry=.9, hold=60))
WAIT = 20


def atr(x, n):
    prev = x['c'].shift(1)
    tr = np.maximum(x['h']-x['l'], np.maximum((x['h']-prev).abs(), (x['l']-prev).abs()))
    return tr.rolling(n, min_periods=n).mean()


def setups(t, kind, contraction, footprint):
    """Days x shares: True where a share is a before-the-breakout setup."""
    k = KINDS[kind]
    x, rs, st = t['x'], t['rs'], t['stage']
    c, h, v = x['c'], x['h'], x['v']
    pivot = h.rolling(k['base'], min_periods=k['base']).max().shift(1)
    recent = h.rolling(k['quiet'], min_periods=k['quiet']).max()
    based = recent < pivot
    near = (c < pivot) & (c >= (1-k['near'])*pivot)
    tight = atr(x, k['fast']) <= contraction*atr(x, k['slow'])
    dry = v.rolling(k['fast']).mean() <= k['dry']*v.rolling(k['slow']).mean()
    trend = x['liquid'] & (st == 2) & (rs >= 70) & (c > x['sma50']) & (x['sma50'] > x['sma50'].shift(10))
    if kind == 'positional':
        trend &= t['price_checks'] >= 6
    on = trend & based & near & tight & dry
    if footprint:
        on &= t['acc']['updown'] >= 1.2
    return on.fillna(False).astype(bool), pivot


def events(pn, t, kind, contraction, footprint):
    on, pivot = setups(t, kind, contraction, footprint)
    k = KINDS[kind]
    hold = k['hold']
    days = pn.days
    x = t['x']
    c, l, mkt = x['c'].to_numpy(), x['l'].to_numpy(), x['market'].to_numpy()
    pv = pivot.to_numpy()
    a = on.to_numpy()
    before = np.zeros_like(a)
    for s in range(1, 11):
        before[s:] |= a[:-s]
    out = []
    for i, j in zip(*np.nonzero(a & ~before)):
        if days[i] < FIRST or period(days[i]) is None:
            continue
        row = dict(kind=kind, contraction=contraction, footprint=footprint, day=days[i], symbol=pn.symbols[j], period=period(days[i]))
        b = i+1+hold
        if b < len(days) and np.isfinite(c[i+1, j]) and np.isfinite(c[b, j]):
            row['excess'] = 100*(c[b, j]/c[i+1, j]-1)-T.COST-100*(mkt[b]/mkt[i+1]-1)
        level, floor = pv[i, j], np.nanmin(l[max(0, i-k['quiet']+1):i+1, j])
        for e in range(i+1, min(i+1+WAIT, len(days))):
            if np.isfinite(c[e, j]) and c[e, j] < floor:
                break                                            # The base broke down first.
            if np.isfinite(c[e, j]) and c[e, j] > level:
                row['broke'] = days[e]
                end = min(e+hold, len(days)-1)
                if end-e < hold:
                    row['open'] = True
                exit_k = end
                for z in range(e+1, end+1):
                    if np.isfinite(c[z, j]) and c[z, j] < floor:
                        exit_k = z
                        break
                row['net'] = 100*(c[exit_k, j]/c[e, j]-1)-T.COST
                row['trade_excess'] = row['net']-100*(mkt[exit_k]/mkt[e]-1)
                row['stopped'] = exit_k < end
                break
        out.append(row)
    return out


def run(panel_path):
    pn = P.Panel.load(panel_path)
    t = S.everything(pn)
    rows = []
    for kind in KINDS:
        for cc in (.6, .75):
            for fp in (False, True):
                rows += events(pn, t, kind, cc, fp)
    near = S.all_lists(t)['near']
    return pd.DataFrame(rows), near


if __name__ == '__main__':
    d, _ = run(sys.argv[1])
    d.to_pickle(sys.argv[2])
    print(len(d), 'setups')
