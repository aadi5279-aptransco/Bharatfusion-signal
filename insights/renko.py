"""Renko bricks from completed one-minute closes, with a box size that fits the instrument and the prices where it turned.

A new brick is drawn only when price has moved a full box, so time without movement takes no room. Turning round needs two
boxes. Only finished candles are used, and a brick never changes once drawn. The brick size and the levels describe the past;
they are not a signal.
"""
import math

import numpy as np
import pandas as pd

STEPS = (1, 2, 2.5, 5, 10)                 # Box sizes people can read: 5, 10, 20, 25, 50, 100 ...
PER_DAY = 30                               # Bricks on a usual day. Fewer hides the swings, more shows the noise.
MEMORY = 5                                 # Sessions used for the size.
SESSIONS = 10                              # Sessions before today used for the levels.
RUN = 2                                    # A turn counts when this many bricks led into it and out of it.
NEAR = 6                                   # Levels shown on each side of the price, at most.
KEEP = 3


def nice(value):
    """The nearest readable size, in proportion."""
    if not math.isfinite(value) or value <= 0:
        raise ValueError('A box size needs price movement')
    power = 10. ** math.floor(math.log10(value))
    return min((s*power for s in STEPS), key=lambda s: abs(math.log(s/value)))


def bricks(close, box):
    """(index of the candle, +1 or -1, bottom, top) for each brick, oldest first. Every edge lies on a multiple of the box."""
    out = []
    if not len(close):
        return out
    edge = round(close[0]/box); side = 0                       # `edge` is the last brick's closing edge, counted in boxes.
    for i, c in enumerate(close):
        at = c/box
        while True:
            up = edge + (1 if side >= 0 else 2)
            down = edge - (1 if side <= 0 else 2)
            if at >= up - 1e-9:
                out.append((i, 1, (up-1)*box, up*box)); edge, side = up, 1
            elif at <= down + 1e-9:
                out.append((i, -1, down*box, (down+1)*box)); edge, side = down, -1
            else:
                break
    return out


def auto_box(frame, per_day=PER_DAY):
    """The readable size that gave about `per_day` bricks on the median session."""
    days = [g.to_numpy(float) for _, g in frame.close.groupby(frame.index.date)]
    last = float(frame.close.iloc[-1])
    count = lambda box: float(np.median([len(bricks(d, box)) for d in days]))
    low, high = last*1e-5, last*.02
    for _ in range(18):                                        # Fewer bricks with a bigger box, so halving finds it.
        mid = math.sqrt(low*high)
        low, high = (mid, high) if count(mid) > per_day else (low, mid)
    return nice(math.sqrt(low*high))


def turns(found, run=RUN):
    """Where the bricks changed direction, as (index in `found`, +1 for a top or -1 for a bottom, price)."""
    runs = []
    for n, (_, side, low, high) in enumerate(found):
        if runs and runs[-1][0] == side:
            runs[-1][2] = n
        else:
            runs.append([side, n, n])
    out = []
    for (side, a, b), (_, c, d) in zip(runs, runs[1:]):
        if b-a+1 >= run and d-c+1 >= run:
            out.append((b, side, found[b][3] if side > 0 else found[b][2]))
    return out


def levels(found, box, last, keep=KEEP):
    """Prices where the bricks turned at least twice. On each side of the price: the nearest, then the near ones with the most turns.
    A side without any has the nearest single turn instead, so that a new high or low is not left without a level."""
    rows = {}
    for n, side, price in turns(found):
        rows.setdefault(round(price/box), []).append((n, side))
    groups = []
    for step in sorted(rows):                                  # Neighbouring prices are one level.
        if groups and step-groups[-1][-1] <= 1 and step-groups[-1][0] <= 2:
            groups[-1].append(step)
        else:
            groups.append([step])
    out = []
    for g in groups:
        hits = [h for step in g for h in rows[step]]
        price = max(g, key=lambda step: (len(rows[step]), -abs(step*box-last)))*box
        out.append(dict(price=round(price, 2), low=round(g[0]*box, 2), high=round(g[-1]*box, 2), touches=len(hits), tops=sum(s > 0 for _, s in hits),
                        bottoms=sum(s < 0 for _, s in hits), last=max(n for n, _ in hits), side='support' if price <= last else 'resistance',
                        grade='Strong' if len(hits) >= 5 else 'Moderate' if len(hits) >= 3 else 'Weak', distance_pct=round(100*(price/last-1), 2)))
    chosen = []
    for side in ('support', 'resistance'):
        near = sorted((x for x in out if x['side'] == side), key=lambda x: abs(x['price']-last))
        again = [x for x in near if x['touches'] > 1][:NEAR]
        chosen += again[:1] + sorted(again[1:], key=lambda x: (-x['touches'], abs(x['price']-last)))[:keep-1] if again else near[:1]
    return sorted(chosen, key=lambda x: -x['price'])
