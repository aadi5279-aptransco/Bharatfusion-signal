"""Splits, bonuses and other scale changes in daily prices: one rule for the price table, the lists and the live checks.

NSE's daily file leaves the previous close as it was traded when a share splits (BOSCHLTD 1-for-20 on 23 Dec 2026, SBCL
1-for-3 and CHOICEIN 1-for-2 the same month), so the change of scale is read from the price itself: today's open against the
last close. Price bands end at 20%, so an opening below 0.6 or above 1.6 times the last close is not a market move.

A small bonus (1:3, 1:4, 1:5 and the like, an opening at 0.71 to 0.91) looks like an ordinary fall: those come from NSE's
corporate-actions list (actions.py). The price rule stays for what the list leaves out, and for days it could not be read.
"""
from __future__ import annotations

import numpy as np

SPLITS = (1/2, 1/3, 1/4, 1/5, 1/10, 1/20, 1/50, 1/100)
USUAL = np.array(SPLITS+tuple(1/s for s in SPLITS))
DEMERGER = 0.                  # An announced demerger: the size of the change is not announced, the opening shows it.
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


def announced(notice, gap):
    """The scale change on the day of an announced split or bonus. `notice` is NSE's ratio (0.8 for a 1:4 bonus), DEMERGER, or
    None when nothing was announced; `gap` is the opening against the last close."""
    seen = gap is not None and np.isfinite(gap) and gap > 0
    if notice is None:
        return split_ratio(gap)
    if notice == DEMERGER:
        return float(gap) if seen and gap < 1 else 1.
    if not seen:
        return float(notice)
    left = gap/notice
    if .8 <= gap <= 1.2 and not .8 <= left <= 1.2:
        return 1.                      # The price did not follow: the ex-date moved, or the last close is adjusted already.
    return float(notice*split_ratio(left))


def number(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) and v > 0 else None


def split_today(close, q, notice=None):
    """The ratio of a split or bonus that takes effect today, or 1. The price table ends yesterday, so its prices and volumes
    are still on the old scale. An announced change (`notice`, actions.today) counts first; otherwise it is read from the
    exchange's adjusted previous close, or else from today's open.

    Only for a table that ends BEFORE today: after the evening build its last close is already on the new scale."""
    close = number(close)
    if not close:
        return 1.
    if notice is not None:
        first = number(q.get('day_open')) or number(q.get('last_price'))
        return announced(notice, first/close if first else None)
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
