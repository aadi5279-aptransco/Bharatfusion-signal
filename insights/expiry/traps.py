"""Expiry-day traps: moments when the expiry tool must not buy an option, and why.

Rules written on 18 December 2026 before any test, at round thresholds that were not tuned. Each rule names the side it
traps: +1 a CE buy, -1 a PE buy, 0 both. On expiry day a trap on the card's side turns the card to NO TRADE; on other days
the traps are shown, not enforced. Five-minute candles of today only, except where a rule says otherwise.

  Fake break of a key level    Within the last 6 candles (30 minutes) price traded above last week's high, yesterday's
                               high or the opening-range high, after closing below it just before; the latest close is
                               back below it. Buying the break (CE) is the trap. The same below the lows (PE).
  Stop hunt at the OI wall     The same through the strike with the most call OI (CE trap) or put OI (PE trap).
  Pinned at the OI wall        The call-OI wall is 0.25% or less above the price: a CE has no room before the writers'
                               strike. The put-OI wall 0.25% or less below: the same for a PE.
  Premium collapse             The ATM straddle has lost 10% or more since the day's first reading while the underlying
                               moved 0.3% or less: option buyers on both sides are losing to time decay.
  Two-sided stop hunt          After the opening range, price traded above its high AND below its low and now closes back
                               inside it: both sides were trapped; a whipsaw day.
  Weaker volume at a new high  One of the last 3 candles made a new high of the day, but the volume spike of that push
  (or low)                     (the largest volume of its 3 candles) is at least 20% smaller than the spike of the push to
                               the previous high: price-volume divergence; buyers are less committed (CE trap). The same
                               at a new low (PE trap). Pushes in the first 15 minutes are not compared (the opening
                               auction's volume is not a push).
  Volume spike not followed    One of the last 8 candles (after the first 15 minutes) traded at least 2.5 times the
                               average volume of the 20 candles before it with a range of at least one ATR(14); at least 2
                               candles have closed since, none beyond its extreme, and the latest close is back past its
                               middle: the spike's direction is the trap.

Volume is the instrument's own (a share) or its futures contract's (an index: Dhan's index candles carry none), matched
to the underlying's candles by time. Candle volume says how much traded, not who was the aggressor.
"""
from __future__ import annotations

from datetime import time as dtime

import numpy as np
import pandas as pd

from insights.config import IST

WINDOW = 6            # candles for a fake break or stop hunt (30 minutes)
PIN = .0025           # pinned at the wall: 0.25%
DECAY, FLAT = -.10, .003
WEAKER = .8           # a push's volume spike 20% smaller
SPIKE, SPIKE_LOOK, SPIKE_BASE = 2.5, 8, 20
SKIP_OPEN = 15        # minutes after the open whose volume is not a push or a spike

# Rules shown but not enforced, decided on EARLIER by insights/expiry/trap_study.decide (18 Dec 2026). On the F&O shares'
# monthly expiry days of Jan 2024 to Nov 2025 the moments "Volume spike not followed" blocked moved 1.76 basis points
# BETTER than all moments over the next hour (standard error 1.16, 2,434 moments), so it is shown and never blocks.
SHOWN_ONLY = ('Volume spike not followed',)

RULES = ('Fake break of a key level', 'Stop hunt at the OI wall', 'Pinned at the OI wall', 'Premium collapse',
         'Two-sided stop hunt', 'Weaker volume at a new extreme', 'Volume spike not followed')


def _trap(rule, side, text, at=None):
    return dict(rule=rule, side=side, text=text, at=at)


def _fmt(x):
    return f'{x:,.2f}'.rstrip('0').rstrip('.')


def fake_break_state(h, l, c, level, side):
    """None when no break of `level` was tried in the window (from inside, just before it); True when the break failed
    (the trap: the latest close is back inside), False when it held. side +1: above, -1: below."""
    n = len(c)
    if level is None or n < WINDOW+1 or not np.isfinite(level):
        return None
    w = slice(n-WINDOW, n)
    if side > 0 and c[n-WINDOW-1] < level and h[w].max() > level:
        return bool(c[-1] < level)
    if side < 0 and c[n-WINDOW-1] > level and l[w].min() < level:
        return bool(c[-1] > level)
    return None


def fake_breaks(h, l, c, level, name, side):
    if not fake_break_state(h, l, c, level, side):
        return None
    w = slice(len(c)-WINDOW, len(c))
    if side > 0:
        return f'Fake break above {name} {_fmt(level)}: price traded to {_fmt(h[w].max())} and closed back below it'
    return f'Fake break below {name} {_fmt(level)}: price traded to {_fmt(l[w].min())} and closed back above it'


def _atr(h, l, c, n=14):
    pc = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h-l, np.maximum(abs(h-pc), abs(l-pc)))
    return float(np.mean(tr[-n:])) if len(tr) else 0.


def push_state(h, l, v, minute, side, open_=555):
    """None unless one of the last 3 candles made a new extreme of the day on `side` (+1 high, -1 low) with an earlier
    extreme, both after the opening 15 minutes, to compare with; else (trap, new index, previous index, previous spike,
    new spike): trap when the new push's volume spike is at least 20% smaller."""
    n = len(h)
    if n < 6 or not np.isfinite(v).all() or v.sum() <= 0:
        return None
    x = h if side > 0 else l
    best = np.maximum.accumulate(x) if side > 0 else np.minimum.accumulate(x)
    new = [k for k in range(max(1, n-3), n) if (x[k] > best[k-1] if side > 0 else x[k] < best[k-1])]
    if not new:
        return None
    j = new[-1]
    if minute[j] < open_+SKIP_OPEN or j < 3:
        return None
    before = x[:j-2]
    p = int(np.argmax(before) if side > 0 else np.argmin(before))
    if minute[p] < open_+SKIP_OPEN:
        return None                                   # the previous extreme came in the opening auction: nothing to compare
    a, b = float(v[max(0, p-2):p+1].max()), float(v[max(0, j-2):j+1].max())
    if a <= 0:
        return None
    return bool(b < WEAKER*a), j, p, a, b


def volume_divergence(h, l, v, minute, open_=555):
    """Traps from a new high (low) on a weaker volume spike than the push to the previous high (low)."""
    out = []
    for side, x in ((1, h), (-1, l)):
        st = push_state(h, l, v, minute, side, open_)
        if st and st[0]:
            _, j, p, a, b = st
            word = 'high' if side > 0 else 'low'
            out.append(_trap('Weaker volume at a new extreme', side,
                             f'New {word} of the day {_fmt(x[j])} on a volume spike {100*(1-b/a):.0f}% smaller than the push to '
                             f'the previous {word} {_fmt(x[p])}: price-volume divergence', j))
    return out


def spike_state(o, h, l, c, v, minute, open_=555, prior=None):
    """None unless one of the last 8 candles (after the opening 15 minutes, with 2 or more candles closed since) was a
    volume spike; else (trap, direction, index, times average) for the latest one: trap when it was not followed."""
    n = len(c)
    pv = np.concatenate([np.asarray(prior, float), v]) if prior is not None and len(prior) else v
    pad = len(pv)-n
    if n < 3 or pv.sum() <= 0:
        return None
    a = _atr(h, l, c)
    got = None
    for i in range(max(0, n-SPIKE_LOOK), n-2):
        if minute[i] < open_+SKIP_OPEN or i+pad < SPIKE_BASE:
            continue
        base = float(np.mean(pv[i+pad-SPIKE_BASE:i+pad]))
        if base <= 0 or v[i] < SPIKE*base or h[i]-l[i] < a or c[i] == o[i]:
            continue
        d = 1 if c[i] > o[i] else -1
        after = c[i+1:]
        mid = (o[i]+c[i])/2
        trap = d > 0 and after.max() <= h[i] and c[-1] < mid or d < 0 and after.min() >= l[i] and c[-1] > mid
        got = (bool(trap), d, i, v[i]/base)
    return got


def spike_not_followed(o, h, l, c, v, minute, open_=555, prior=None):
    """`prior`: volumes of the candles before today's first (yesterday's), for the 20-candle average."""
    st = spike_state(o, h, l, c, v, minute, open_, prior)
    if not st or not st[0]:
        return []
    _, d, i, k = st
    return [_trap('Volume spike not followed', d,
                  f"Volume spike {k:.1f}x average on a {'rising' if d > 0 else 'falling'} candle was not followed: no close "
                  f"beyond its {'high' if d > 0 else 'low'} {_fmt(h[i] if d > 0 else l[i])} and price is back past its middle", i)]


def find(f5, now, *, levels=None, vol=None, walls=None, straddle=None, first=None, opening_minutes=15, open_=555):
    """f5: the underlying's five-minute candles (today's included). vol: five-minute candles carrying volume (the share's
    own, or the index's futures) or None. levels: {'PWH', 'PWL', 'PDH', 'PDL', 'ORH', 'ORL'}. walls: dict(call=strike,
    put=strike). straddle: the ATM straddle now; first: dict(straddle, spot, time) of the day's first reading.
    Returns [dict(rule, side, text, at)]: side +1 traps a CE buy, -1 a PE buy, 0 both."""
    out = []
    if f5 is None or not len(f5):
        return out
    now = pd.Timestamp(now).tz_convert(IST)
    F = f5[f5.index.tz_convert(IST).date == now.date()]
    if not len(F):
        return out
    o, h, l, c = (F[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    minute = np.array([t.hour*60+t.minute for t in F.index.tz_convert(IST)])
    stamp = [t.strftime('%H:%M') for t in F.index.tz_convert(IST)]
    lv = levels or {}
    for name, key, side in (("last week's high", 'PWH', 1), ("yesterday's high", 'PDH', 1), ('the opening-range high', 'ORH', 1),
                            ("last week's low", 'PWL', -1), ("yesterday's low", 'PDL', -1), ('the opening-range low', 'ORL', -1)):
        if key.startswith('OR') and (len(minute) == 0 or minute[0] > open_ or len(F) < opening_minutes//5+WINDOW+1):
            continue
        t = fake_breaks(h, l, c, lv.get(key), name, side)
        if t:
            out.append(_trap('Fake break of a key level', side, t, stamp[-1]))
    w = walls or {}
    for key, side, word in (('call', 1, 'call'), ('put', -1, 'put')):
        k = w.get(key)
        if not k:
            continue
        t = fake_breaks(h, l, c, float(k), f'the {word}-OI wall', side)
        if t:
            out.append(_trap('Stop hunt at the OI wall', side, t.replace('Fake break', 'Stop hunt'), stamp[-1]))
        gap = (k/c[-1]-1)*side
        if 0 <= gap <= PIN:
            out.append(_trap('Pinned at the OI wall', side,
                             f'The {word}-OI wall {_fmt(k)} is only {100*gap:.2f}% away: no room for a '
                             f"{'CE' if side > 0 else 'PE'} before the writers' strike", stamp[-1]))
    if straddle and first and first.get('straddle') and first.get('spot'):
        drop = straddle/first['straddle']-1
        moved = abs(c[-1]/first['spot']-1)
        if drop <= DECAY and moved <= FLAT:
            out.append(_trap('Premium collapse', 0,
                             f"The ATM straddle has lost {abs(100*drop):.0f}% since {first.get('time', 'the first reading')} "
                             f'while price moved only {100*moved:.2f}%: time decay is beating option buyers', stamp[-1]))
    orh, orl = lv.get('ORH'), lv.get('ORL')
    k = opening_minutes//5
    if orh and orl and minute[0] <= open_ and len(F) > k:
        after_h, after_l = h[k:], l[k:]
        if after_h.max() > orh and after_l.min() < orl and orl <= c[-1] <= orh:
            out.append(_trap('Two-sided stop hunt', 0,
                             f'Price broke both the opening-range high {_fmt(orh)} and low {_fmt(orl)} and is back inside: '
                             'both sides were trapped (whipsaw)', stamp[-1]))
    if vol is not None and len(vol):
        V = vol[vol.index.tz_convert(IST).date == now.date()]
        vv = V.volume.reindex(F.index).to_numpy(float) if len(V) else None
        if vv is not None and np.isfinite(vv).sum() >= len(vv)-1 and np.nansum(vv) > 0:
            vv = np.nan_to_num(vv)
            for t in volume_divergence(h, l, vv, minute, open_):
                out.append(dict(t, at=stamp[t['at']]))
            prior = vol[vol.index.tz_convert(IST).date < now.date()].volume.tail(SPIKE_BASE).to_numpy(float)
            for t in spike_not_followed(o, h, l, c, vv, minute, open_, prior):
                out.append(dict(t, at=stamp[t['at']]))
    return out


def against(traps, side, *, every=False):
    """The traps that block a buy on `side` (+1 CE, -1 PE). Rules in SHOWN_ONLY are shown, never block; `every` keeps
    them (the back-test records every rule so that a shown-only rule is still measured)."""
    return [t for t in traps if t['side'] in (0, side) and (every or t['rule'] not in SHOWN_ONLY)]
