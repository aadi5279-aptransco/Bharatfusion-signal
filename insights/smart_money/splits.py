"""Splits, bonuses and other scale changes in daily prices: one rule for the price table, the lists and the live checks.

NSE's daily file leaves the previous close as it was traded when a share splits (BOSCHLTD 1-for-20 on 23 Dec 2026, SBCL
1-for-3 and CHOICEIN 1-for-2 the same month), so the change of scale is read from the price itself: today's open against the
last close. Price bands end at 20%, so an opening below 0.6 or above 1.6 times the last close is not a market move.

What it cannot see: a small bonus (1:3, 1:4, 1:5 and the like, an opening at 0.71 to 0.91) looks like an ordinary fall.
"""
from __future__ import annotations

import numpy as np

SPLITS = (1/2, 1/3, 1/4, 1/5, 1/10, 1/20, 1/50, 1/100)
USUAL = np.array(SPLITS+tuple(1/s for s in SPLITS))
SNAP = .1                      # A jump this close to a usual split is that split; the rest is the day's own move.


def split_ratio(gap):
    """The scale change in an overnight price ratio, or 1. for an ordinary move.

    2/3 (a 1:2 bonus) counts within 3%. Below 0.6 or above 1.6 it is the nearest usual split within 10%, or else the jump as
    it is: a demerger (ROSSELLIND, Sep 2024) or a bad day in the data (JSWDULUX, single days at a tenth of its price)."""
    if gap is None or not np.isfinite(gap) or gap <= 0:
        return 1.
    if .6 <= gap <= 1.6:
        return 2/3 if abs(gap-2/3) <= .02 else 1.
    near = float(USUAL[np.argmin(np.abs(np.log(gap/USUAL)))])
    return near if abs(gap/near-1) <= SNAP else float(gap)


def number(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) and v > 0 else None


def split_today(close, q):
    """The ratio of a split or bonus that takes effect today, or 1. The price table ends yesterday, so its prices and volumes
    are still on the old scale. Read from the exchange's adjusted previous close, or else from today's open.

    Only for a table that ends BEFORE today: after the evening build its last close is already on the new scale."""
    close = number(close)
    if not close:
        return 1.
    for v in (number(q.get('previous_close')), number(q.get('day_open'))):
        if v and split_ratio(v/close) != 1.:
            return split_ratio(v/close)
    return 1.


def change_today(close, q, ratio=None):
    """Today's change in %, measured on today's scale when a split takes effect today."""
    ratio = split_today(close, q) if ratio is None else ratio
    before, last = number(q.get('previous_close')), number(q.get('last_price'))
    if ratio == 1. or not last or (before and split_ratio(before/float(close)) != 1.):
        return q.get('change_pct')                     # No split, or the exchange has adjusted the previous close already.
    return round(100*(last/(float(close)*ratio)-1), 3)
