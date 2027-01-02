"""The ladder of levels for the next session. Levels that fall together are one line with all their names: the more of them, the more traders look at it."""
from __future__ import annotations

import math

from insights.nextday import model as M

NEAR = .12                            # expected moves within which levels count as one
FAR = 2.3                             # expected moves from the close that are still shown
STRONG = dict(PDH=2, PDL=2, PWH=2, PWL=2, PMH=2, PML=2, wall=2, line=2, zone=2, ema=1, pivot=1, fib=1, round=1, liquidity=1, pain=1, quarter=1, vwap=1)


def _f(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def pivots(h, l, c):
    """Classic floor pivots and the central pivot range (CPR) from the last session."""
    p, bc = (h+l+c)/3, (h+l)/2
    tc = 2*p-bc
    lo, hi = min(bc, tc), max(bc, tc)
    return dict(P=p, BC=lo, TC=hi, R1=2*p-l, S1=2*p-h, R2=p+(h-l), S2=p-(h-l), R3=h+2*(p-l), S3=l-2*(h-p), width=100*(hi-lo)/p)


def rounds(close, step):
    base = math.floor(close/step)
    return [(base+k)*step for k in range(-3, 5)]


def ladder(close, s, size, items):
    """items: [(price, name, group)]. Returns (above, below), the nearest first: dict(price, names, strength, distance_pct, chance)."""
    rows = sorted((float(p), name, STRONG.get(group, 1)) for p, name, group in items if _f(p) and p > 0 and abs(math.log(p/close)) <= FAR*s)
    groups = []
    for p, name, w in rows:
        if groups and math.log(p/groups[-1][0][0]) <= NEAR*s:
            groups[-1].append((p, name, w))
        else:
            groups.append([(p, name, w)])
    out = []
    for g in groups:
        price = sum(p*w for p, _, w in g)/sum(w for *_, w in g)
        names = list(dict.fromkeys(n for _, n, _ in sorted(g, key=lambda x: -x[2])))
        out.append(dict(price=round(price, 2), names=names, strength=sum(w for *_, w in g), distance_pct=round(100*(price/close-1), 2), chance=round(100*M.touched(size, math.log(price/close), s))))
    above, below = [x for x in out if x['price'] > close], [x for x in reversed(out) if x['price'] <= close]
    return thin(above), thin(below)


def thin(rows, keep=6):
    """The strongest of them, in the order of the distance."""
    best = sorted(rows, key=lambda x: -x['strength'])[:keep]
    return [x for x in rows if x in best]


def key(rows, s, least=.3, most=1.3):
    """The level that decides a side: the first one named by several methods that is far enough to be more than noise (.3 expected moves), else the strongest within reach."""
    far = lambda x: abs(math.log(1+x['distance_pct']/100))/s
    reach = [x for x in rows if least <= far(x) <= most]
    for strength in (3, 2):
        for x in reach:
            if x['strength'] >= strength:
                return x
    return max(reach, key=lambda x: x['strength']) if reach else next((x for x in rows if far(x) >= least), rows[-1] if rows else None)
