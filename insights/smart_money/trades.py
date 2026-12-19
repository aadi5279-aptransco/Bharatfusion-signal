"""Entries, stops and trailing exits of the setups that have them, followed on daily candles.

Entry is the open after the signal's close. A day that opens below the stop exits at that open, a day that touches it
exits at the stop. A trailing exit is a close under the trailing average, sold at the next open.
VCP: stop under the last pullback; once the 50-day EMA is above the entry, out on the first close under it.
10 EMA box: stop under the box; out on the first close under the 10-day EMA.
Darvas box: stop under the box; out on the first close under the 21-day EMA (that site gives no exit; this is ours).
"""
from __future__ import annotations

import numpy as np

COST = .5                     # Per cent of the price for a round trip: brokerage, taxes, charges and slippage.
LONGEST = 250                 # Sessions.
TRAIL = dict(vcp='ema50', ema10='ema10', darvas='ema21')


def follow(o, h, l, c, line, entry_i, stop, kind, delay=None, longest=LONGEST):
    """One trade from the open of `entry_i`. `line` is the trailing average, or None for a fixed holding time.
    `delay` (VCP as published) waits until the line is above the entry before it is used. None if it cannot be entered."""
    n = len(c)
    if entry_i >= n or not np.isfinite(o[entry_i]):
        return None
    entry = float(o[entry_i])
    if entry <= stop:
        return None
    if delay is None:
        delay = kind == 'vcp'
    active = not delay
    for k in range(entry_i, min(n, entry_i+longest)):
        if k > entry_i and o[k] <= stop:
            return dict(entry=entry, entry_i=entry_i, exit=float(o[k]), exit_i=k, why='Stopped', stop=stop)
        if l[k] <= stop:
            return dict(entry=entry, entry_i=entry_i, exit=float(min(stop, o[k])), exit_i=k, why='Stopped', stop=stop)
        if line is None:
            continue
        if not active and np.isfinite(line[k]) and line[k] > entry:
            active = True
        if active and np.isfinite(line[k]) and c[k] < line[k]:
            if k+1 < n:
                return dict(entry=entry, entry_i=entry_i, exit=float(o[k+1]), exit_i=k+1, why='Closed under the trailing average', stop=stop)
            return dict(entry=entry, entry_i=entry_i, exit=None, exit_i=None, why='Sell at the next open', stop=stop, open=True)
    last = min(n, entry_i+longest)-1
    if last == n-1 and n-entry_i < longest:
        return dict(entry=entry, entry_i=entry_i, exit=float(c[last]), exit_i=last, why='Still open', stop=stop, open=True)
    return dict(entry=entry, entry_i=entry_i, exit=float(c[last]), exit_i=last, why='Time limit', stop=stop)


def net(trade):
    """Per cent after costs."""
    return 100*(trade['exit']/trade['entry']-1)-COST
