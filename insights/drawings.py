"""Drawings and a guide for the AI Chart Reader (drawing-engine Phase 3): support and resistance zones, trendlines,
channels, an Andrews pitchfork and Fibonacci, on Dhan's completed candles of the chart's own timeframe.

Everything is built from the swings of insights/technical/smc.py (the Technical Analysis tab's tested rules), with that
tab's swing sizes per timeframe (report.K). The rules are fixed here and were not fitted to any result:

Swings      smc.pivots: a swing high is the highest high of k candles each side (lows the same way), known only k
            candles later. External swings use the wide k, internal swings the narrow one.
Zones       Swing prices (external and internal) within ZONE_JOIN ATR of their neighbour are one zone, at most ZONE_WIDE
            ATR from top to bottom and at least ZONE_MIN ATR. Two swings make a zone; one external swing alone does too.
            Above the price it is resistance, below it support; a zone that price closed through is now on the other
            side (a former resistance below the price is support). A zone that closes went through more than
            MAX_CROSS times since its first swing is not respected and is left out.
Trendlines  Through two external swing lows (rising, support) or two external swing highs (falling, resistance) at least
            MIN_GAP candles apart, with no close between them more than TOL ATR beyond the line. Touches are internal
            swings within TOUCH ATR of the line. The first close more than TOL ATR beyond it after the second anchor
            breaks it; a later candle that reaches back to the line and closes on the broken side is a retest; a close
            back beyond the line on the old side means the break failed. A broken line is drawn only while its break
            holds, and for RECENT_BREAK candles.
Channels    An unbroken trendline and a parallel through the farthest candle on the other side since its first anchor.
            Two or more internal swings touching the parallel make it a channel. A break targets the channel's height
            beyond it (the measured move).
Pitchfork   Andrews' pitchfork on the last three external swings: the median line from the first through the middle of
            the other two, with parallels through them.
Fibonacci   The last external leg in the direction of the trend (smc structure): in an up-trend from the swing low
            before the last swing high to the highest high since, in a down-trend the mirror; with no trend, the last
            leg, stretched to any later extreme (as smc.dealing_range). Retracements 23.6, 38.2, 50, 61.8 and 78.6%,
            extensions 127.2 and 161.8%. OTE is 61.8-78.6%.
Quality     A rule score out of 100, shown with its parts (touches, length, recency, how cleanly price respected it). It is
            not a probability. Breakouts and retests of these drawings were back-tested in Phase 4
            (insights/drawing_study.py): none made money after costs, and higher scores did not do better.

Each drawing has the fields of the spec: name, start and end, boundaries, breakout level, direction, confirmation,
invalidation, target and quality, plus the observation (the swings) it was drawn from. Points are given in chart terms:
the candle's start time (t, IST seconds), how many candles before the last completed one it is (back), and the price.
Only completed candles are used, so a candle still forming never confirms or breaks anything.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from insights.technical import smc, ta
from insights.technical.report import K as SWING_SIZES

VERSION = 'drawings-1'
ZONE_JOIN = .35            # ATR between neighbouring swing prices in one zone
ZONE_WIDE = .8             # ATR, widest zone
ZONE_MIN = .15             # ATR, thinnest zone (a single price is widened to this)
TOL = .1                   # ATR a close must go beyond a line or zone to count
TOUCH = .25                # ATR from a line that counts as a touch
MIN_GAP = 5                # candles between two trendline anchors
RECENT_BREAK = 20          # candles a broken line stays on the chart
NEAR = 8.                  # ATR: zones and lines further from the price are left out
KEEP = 3                   # zones kept on each side of the price
MAX_CROSS = 3              # closes through a zone more often than this: not a zone
LOOK = 8                   # last external swings tried as trendline anchors
FIB_RETRACE = (.236, .382, .5, .618, .786)
FIB_EXTEND = (1.272, 1.618)
MIN_CANDLES = 60
RULES = __doc__


def tf_minutes(tf):
    m = re.fullmatch(r'(\d+)(m|h)', str(tf or ''))
    if m:
        return int(m[1])*(60 if m[2] == 'h' else 1)
    return {'1D': 1440, '1W': 7*1440, '1Mo': 30*1440}.get(tf)


def swing_sizes(tf):
    """(external k, internal k): the Technical Analysis tab's sizes; a timeframe it does not list takes the nearest."""
    named = {'1D': 'daily', '1W': 'weekly', '1Mo': 'monthly'}
    if tf in named:
        return SWING_SIZES[named[tf]]
    if tf in SWING_SIZES:
        return SWING_SIZES[tf]
    m = tf_minutes(tf)
    if m is None:
        raise ValueError(f'Unknown timeframe {tf!r}.')
    return SWING_SIZES['15m'] if m <= 15 else SWING_SIZES['1h'] if m <= 60 else SWING_SIZES['4h']


def _r(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 2)


def _money(v):
    return f'{v:,.2f}'


class _Chart:
    """The candles with what every drawing reads."""

    def __init__(self, f, tf, now_price):
        self.f, self.tf = f, tf
        self.o, self.h, self.l, self.c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
        self.n = len(f)
        self.last = self.n-1
        self.j = np.arange(self.n)
        a = float(f.atr.iloc[-1]) if 'atr' in f else float('nan')
        if not np.isfinite(a) or a <= 0:
            a = float(np.nanmean((f.high-f.low).to_numpy(float)[-14:]))
        self.atr = a
        self.price = float(now_price) if now_price is not None and np.isfinite(now_price) else float(self.c[-1])
        self.intraday = (tf_minutes(tf) or 0) < 1440

    def when(self, i):
        t = self.f.index[int(i)]
        return t.strftime('%d %b %H:%M') if self.intraday else t.strftime('%d %b %Y')

    def point(self, i, price):
        i = int(round(i))
        return dict(t=int(self.f.index[i].timestamp()), at=self.when(i), back=int(self.last-i), price=_r(price))

    def line_points(self, i1, i2, line):
        return dict(p1=self.point(i1, line[int(i1)]), p2=self.point(i2, line[int(i2)]),
                    slope=round(float(line[1]-line[0]), 4))


def _quality(**parts):
    parts = {k: int(round(v)) for k, v in parts.items()}
    return dict(score=int(min(100, sum(parts.values()))), parts=parts,
                note='A rule score out of 100, not a probability; higher scores did not do better in the back-test.')


# ---------------------------------------------------------------------------------------------------------- zones
def _clusters(x, s):
    pts = {}
    for major, group in ((False, s['internal_swings']), (True, s['swings'])):
        for p in group:
            key = (p['i'], p['kind'])
            pts[key] = dict(p, major=major or pts.get(key, {}).get('major', False))
    pts = sorted(pts.values(), key=lambda p: p['price'])
    out = []
    for p in pts:
        cl = out[-1] if out else None
        if cl and p['price']-cl[-1]['price'] <= ZONE_JOIN*x.atr and p['price']-cl[0]['price'] <= ZONE_WIDE*x.atr:
            cl.append(p)
        else:
            out.append([p])
    zones = []
    for cl in out:
        majors = sum(p['major'] for p in cl)
        if len(cl) < 2 and not majors:
            continue
        lo, hi = min(p['price'] for p in cl), max(p['price'] for p in cl)
        if hi-lo < ZONE_MIN*x.atr:
            mid = (hi+lo)/2
            lo, hi = mid-ZONE_MIN*x.atr/2, mid+ZONE_MIN*x.atr/2
        first = min(p['i'] for p in cl)
        side = np.where(x.c[first:] > hi, 1, np.where(x.c[first:] < lo, -1, 0))
        side = side[side != 0]
        breaks = int((np.diff(side) != 0).sum()) if len(side) > 1 else 0
        if breaks > MAX_CROSS:
            continue
        zones.append(dict(lo=lo, hi=hi, pts=sorted(cl, key=lambda p: p['i']), majors=majors, first=first,
                          last_touch=max(p['i'] for p in cl), breaks=breaks, highs=sum(p['kind'] == 'H' for p in cl)))
    return zones


def _zone_drawing(x, z, all_zones):
    p = x.price
    role = 'resistance' if z['lo'] > p else 'support' if z['hi'] < p else 'inside'
    lows = len(z['pts'])-z['highs']
    was = 'resistance' if z['highs'] > lows else 'support' if lows > z['highs'] else None
    name = {'resistance': 'Resistance zone', 'support': 'Support zone', 'inside': 'Zone at the price'}[role]
    if was and role in ('resistance', 'support') and was != role:
        name += f' (former {was})'
    lo, hi = _r(z['lo']), _r(z['hi'])
    above = sorted((o for o in all_zones if o['lo'] > z['hi']), key=lambda o: o['lo'])
    below = sorted((o for o in all_zones if o['hi'] < z['lo']), key=lambda o: -o['hi'])
    up_t = dict(price=_r(above[0]['lo']), basis='the next zone above') if above else None
    dn_t = dict(price=_r(below[0]['hi']), basis='the next zone below') if below else None
    tf = x.tf
    if role == 'resistance':
        brk, direction, target = hi, 1, up_t
        conf = f'A {tf} close above {_money(hi)} breaks it upward.'
        inval = f'After a break, a close back below {_money(lo)} makes it a failed breakout.'
    elif role == 'support':
        brk, direction, target = lo, -1, dn_t
        conf = f'A {tf} close below {_money(lo)} breaks it downward.'
        inval = f'After a break, a close back above {_money(hi)} makes it a failed breakdown.'
    else:
        brk, direction, target = dict(up=hi, down=lo), 0, dict(up=up_t, down=dn_t)
        conf = f'A {tf} close above {_money(hi)} or below {_money(lo)} decides which way it breaks.'
        inval = 'Closes inside the zone decide nothing.'
    one = len(z['pts']) == 1
    kinds = ('high' if one else 'highs') if lows == 0 else ('low' if one else 'lows') if z['highs'] == 0 else 'highs and lows'
    obs = (f"{len(z['pts'])} swing {kinds} between {_money(lo)} and {_money(hi)}: "
           + ', '.join(f"{_money(q['price'])} ({x.when(q['i'])})" for q in z['pts'][-4:])
           + (f"; closes crossed it {z['breaks']} time{'s' if z['breaks'] != 1 else ''} since the first."
              if z['breaks'] else '; no close has crossed it since the first.'))
    age = x.last-z['last_touch']
    dist = (z['lo']-p) if role == 'resistance' else (p-z['hi']) if role == 'support' else 0.
    return dict(type='zone', layer='zones', name=name, role=role, timeframe=tf,
                start=x.point(z['first'], (z['lo']+z['hi'])/2), end=x.point(x.last, (z['lo']+z['hi'])/2),
                boundaries=dict(low=lo, high=hi), breakout_level=brk, direction=direction, status='ACTIVE',
                confirmation=conf, invalidation=inval, target=target,
                triggers=[dict(dir=1, price=hi, slope=0., label=f'the zone top {_money(hi)}', target=(up_t or {}).get('price')),
                          dict(dir=-1, price=lo, slope=0., label=f'the zone bottom {_money(lo)}', target=(dn_t or {}).get('price'))],
                quality=_quality(touches=min(len(z['pts']), 4)*10, major_swing=20 if z['majors'] else 0,
                                 recency=20 if age <= 50 else 10 if age <= 150 else 0,
                                 respected=20 if z['breaks'] == 0 else 10 if z['breaks'] == 1 else 0),
                observation=obs, touches=len(z['pts']), last_touch=x.point(z['last_touch'], z['pts'][-1]['price']),
                distance=dict(atr=round(dist/x.atr, 2), pct=round(100*dist/p, 2)))


def zones(x, s):
    allz = _clusters(x, s)
    near = [z for z in allz if min(abs(z['lo']-x.price), abs(z['hi']-x.price)) <= NEAR*x.atr
            or z['lo'] <= x.price <= z['hi']]
    res = sorted((z for z in near if z['lo'] > x.price), key=lambda z: z['lo'])[:KEEP]
    sup = sorted((z for z in near if z['hi'] < x.price), key=lambda z: -z['hi'])[:KEEP]
    ins = [z for z in near if z['lo'] <= x.price <= z['hi']]
    return [_zone_drawing(x, z, allz) for z in ins+res+sup]


# ---------------------------------------------------------------------------------------------------------- lines
def _break_state(x, line, kind, brk):
    """After a break of a support (kind L) or resistance (H) line: retested, or failed."""
    tol, touch = TOL*x.atr, TOUCH*x.atr
    retest = fail = None
    for k in range(brk+1, x.n):
        lv = line[k]
        if kind == 'L':
            if x.c[k] > lv+tol:
                fail = k
                break
            if retest is None and x.h[k] >= lv-touch and x.c[k] < lv:
                retest = k
        else:
            if x.c[k] < lv-tol:
                fail = k
                break
            if retest is None and x.l[k] <= lv+touch and x.c[k] > lv:
                retest = k
    return retest, fail


def _target_beyond(level, direction, zone_drawings):
    if direction > 0:
        c = sorted((z['boundaries']['low'] for z in zone_drawings if z['boundaries']['low'] > level))
        return dict(price=c[0], basis='the nearest zone above') if c else None
    c = sorted((z['boundaries']['high'] for z in zone_drawings if z['boundaries']['high'] < level), reverse=True)
    return dict(price=c[0], basis='the nearest zone below') if c else None


def _line_candidates(x, s, kind):
    tol = TOL*x.atr
    sw = [p for p in s['swings'] if p['kind'] == kind][-LOOK:]
    inn = [p for p in s['internal_swings'] if p['kind'] == kind]
    sign = 1 if kind == 'L' else -1
    out = []
    for a in range(len(sw)):
        for b in range(a+1, len(sw)):
            A, B = sw[a], sw[b]
            if B['i']-A['i'] < MIN_GAP or sign*(B['price']-A['price']) <= 0:
                continue
            slope = (B['price']-A['price'])/(B['i']-A['i'])
            line = A['price']+slope*(x.j-A['i'])
            seg = slice(A['i'], B['i']+1)
            if (sign*(x.c[seg]-line[seg]) < -tol).any():
                continue                                   # a close beyond the line between its anchors
            after = x.j[B['i']+1:]
            beyond = sign*(x.c[after]-line[after]) < -tol
            brk = int(after[beyond][0]) if beyond.any() else None
            if brk is not None and x.last-brk > RECENT_BREAK:
                continue
            if abs(line[x.last]-x.price) > NEAR*x.atr:
                continue
            end = brk if brk is not None else x.last
            touch = {p['i'] for p in inn if A['i'] <= p['i'] <= end and abs(p['price']-line[p['i']]) <= TOUCH*x.atr}
            touch |= {A['i'], B['i']}
            pierce = int((sign*((x.l if kind == 'L' else x.h)[seg]-line[seg]) < -tol).sum())
            q = _quality(touches=min(len(touch), 5)*8, length=20*min(1., (end-A['i'])/80),
                         recency=20 if x.last-B['i'] <= 40 else 10 if x.last-B['i'] <= 120 else 0,
                         clean=20 if pierce == 0 else 10 if pierce <= 2 else 0)
            out.append(dict(A=A, B=B, slope=slope, line=line, brk=brk, end=end, touch=sorted(touch), pierce=pierce, q=q))
    return out


def _line_drawing(x, c, kind, zone_drawings):
    A, B, line, slope, brk = c['A'], c['B'], c['line'], c['slope'], c['brk']
    tf, tol = x.tf, TOL*x.atr
    nxt = line[x.last]+slope
    sup = kind == 'L'
    name = 'Rising trendline (support)' if sup else 'Falling trendline (resistance)'
    direction = -1 if sup else 1
    word, other = ('below', 'above') if sup else ('above', 'below')
    status, retest_i, fail_i = 'INTACT', None, None
    if brk is not None:
        retest_i, fail_i = _break_state(x, line, kind, brk)
        status = ('BREAK FAILED' if fail_i is not None else 'BROKEN, RETESTED' if retest_i is not None else 'BROKEN')
    if status == 'INTACT':
        conf = (f"A {tf} close {word} {_money(nxt)} breaks it (the line {'rises' if slope > 0 else 'falls'} "
                f"{abs(slope):,.2f} a candle).")
        inval = f'After a break, a close back {other} the line means the break failed.'
    else:
        conf = f'Broken: closed {word} it at {x.when(brk)} ({_money(x.c[brk])}, line {_money(line[brk])}).'
        if retest_i is not None:
            conf += f' Retested at {x.when(retest_i)}: reached the line and closed {word} it.'
        inval = (f'Failed: closed back {other} the line at {x.when(fail_i)}.' if fail_i is not None else
                 f"A close back {other} the line (now {_money(nxt)}) would mean the break failed.")
    obs = (f"Swing {'lows' if sup else 'highs'} {_money(A['price'])} ({x.when(A['i'])}) and {_money(B['price'])} "
           f"({x.when(B['i'])}); {len(c['touch'])} touches; no close {word} the line between them"
           + (f"; {c['pierce']} wick{'s' if c['pierce'] != 1 else ''} through it." if c['pierce'] else '.'))
    return dict(type='trendline', layer='trendlines', name=name, timeframe=tf, start=x.point(A['i'], A['price']),
                end=x.point(B['i'], B['price']), boundaries=[x.line_points(A['i'], B['i'], line)],
                value_now=_r(line[x.last]), next_value=_r(nxt), breakout_level=_r(nxt), direction=direction,
                status=status, confirmation=conf, invalidation=inval,
                target=_target_beyond(nxt, direction, zone_drawings), quality=c['q'], observation=obs,
                triggers=[dict(dir=direction, price=_r(line[x.last]), slope=round(float(slope), 4),
                               label=f"the {name.split(' (')[0].lower()}",
                               target=(_target_beyond(nxt, direction, zone_drawings) or {}).get('price'))],
                touches=len(c['touch']), broken_at=x.point(brk, x.c[brk]) if brk is not None else None,
                retest_at=x.point(retest_i, x.c[retest_i]) if retest_i is not None else None)


def _channel(x, c, kind, s):
    A, line, end = c['A'], c['line'], c['end']
    sup = kind == 'L'
    seg = slice(A['i'], end+1)
    gap = (x.h[seg]-line[seg]) if sup else (x.l[seg]-line[seg])
    off = float(gap.max() if sup else gap.min())
    if abs(off) < ZONE_MIN*x.atr:
        return None
    par = line+off
    other = 'H' if sup else 'L'
    touches = [p for p in s['internal_swings'] if p['kind'] == other and A['i'] <= p['i'] <= end
               and abs(p['price']-par[p['i']]) <= TOUCH*x.atr]
    if len(touches) < 2:
        return None
    upper, lower = (par, line) if sup else (line, par)
    tol, height = TOL*x.atr, abs(off)
    cl = x.c[seg]
    inside = float(np.mean((cl <= upper[seg]+tol) & (cl >= lower[seg]-tol)))
    up_n, dn_n = upper[x.last]+c['slope'], lower[x.last]+c['slope']
    last_c = x.c[x.last]
    status = ('CLOSED ABOVE' if last_c > upper[x.last]+tol else 'CLOSED BELOW' if last_c < lower[x.last]-tol else 'INSIDE')
    slope = c['slope']
    name = 'Rising channel' if slope > 0 else 'Falling channel'
    tf = x.tf
    i2 = c['B']['i']
    return dict(type='channel', layer='channels', name=name, timeframe=tf, start=x.point(A['i'], lower[A['i']]),
                end=x.point(x.last, lower[x.last]),
                boundaries=[x.line_points(A['i'], i2, upper), x.line_points(A['i'], i2, lower)],
                value_now=dict(upper=_r(upper[x.last]), lower=_r(lower[x.last])),
                breakout_level=dict(up=_r(up_n), down=_r(dn_n)), direction=1 if slope > 0 else -1, status=status,
                confirmation=f'A {tf} close above {_money(up_n)} or below {_money(dn_n)} leaves the channel.',
                invalidation='After a break, a close back inside the channel means the break failed.',
                target=dict(up=dict(price=_r(up_n+height), basis='channel height above the top (measured move)'),
                            down=dict(price=_r(dn_n-height), basis='channel height below the bottom (measured move)')),
                triggers=[dict(dir=1, price=_r(upper[x.last]), slope=round(float(slope), 4), label=f'the {name.lower()} top',
                               target=_r(up_n+height)),
                          dict(dir=-1, price=_r(lower[x.last]), slope=round(float(slope), 4), label=f'the {name.lower()} bottom',
                               target=_r(dn_n-height))],
                quality=_quality(touches=min(len(c['touch'])+len(touches), 6)*7, contained=30*inside,
                                 length=28*min(1., (end-A['i'])/80)),
                observation=(f"The {'rising' if slope > 0 else 'falling'} trendline from {x.when(A['i'])} and a parallel "
                             f"{_money(height)} {'above' if sup else 'below'} it, touched by {len(touches)} swing "
                             f"{'highs' if sup else 'lows'}; {100*inside:.0f}% of closes since stayed inside."),
                height=_r(height))


def lines(x, s, zone_drawings):
    out = []
    for kind in ('L', 'H'):
        cands = _line_candidates(x, s, kind)
        intact = [c for c in cands if c['brk'] is None]
        broken = [c for c in cands if c['brk'] is not None and _break_state(x, c['line'], kind, c['brk'])[1] is None]
        for group in (intact, broken):
            if group:
                best = max(group, key=lambda c: (c['q']['score'], c['B']['i']))
                out.append(_line_drawing(x, best, kind, zone_drawings))
                if group is intact:
                    ch = _channel(x, best, kind, s)
                    if ch:
                        out.append(ch)
    return out


# ---------------------------------------------------------------------------------------------------------- pitchfork
def pitchfork(x, s, zone_drawings):
    ext = s['swings']
    if len(ext) < 3:
        return None
    P0, P1, P2 = ext[-3:]
    if P2['i']-P0['i'] < 2*MIN_GAP or P1['i'] == P2['i']:
        return None
    mi, mp = (P1['i']+P2['i'])/2, (P1['price']+P2['price'])/2
    slope = (mp-P0['price'])/(mi-P0['i'])
    up = P0['kind'] == 'L'
    if (slope > 0) != up:
        return None                                        # the middle of the last two swings is on the wrong side
    median = P0['price']+slope*(x.j-P0['i'])
    par1 = P1['price']+slope*(x.j-P1['i'])
    par2 = P2['price']+slope*(x.j-P2['i'])
    upper, lower = (par1, par2) if P1['kind'] == 'H' else (par2, par1)
    tol, last, c = TOL*x.atr, x.last, x.c[x.last]
    status = ('ABOVE THE FORK' if c > upper[last]+tol else 'BELOW THE FORK' if c < lower[last]-tol else
              'UPPER HALF' if c >= median[last] else 'LOWER HALF')
    since = slice(P2['i'], last+1)
    inside = float(np.mean((x.c[since] <= upper[since]+tol) & (x.c[since] >= lower[since]-tol)))
    touches = [p for p in s['internal_swings'] if p['i'] > P2['i'] and abs(p['price']-median[p['i']]) <= TOUCH*x.atr]
    exit_line, direction = (lower, -1) if up else (upper, 1)
    nxt = exit_line[last]+slope
    tf = x.tf
    word = 'below' if up else 'above'
    return dict(type='pitchfork', layer='pitchfork', name=f"Pitchfork ({'rising' if up else 'falling'})", timeframe=tf,
                start=x.point(P0['i'], P0['price']), end=x.point(P2['i'], P2['price']),
                boundaries=[dict(x.line_points(P0['i'], last, median), role='median'),
                            dict(x.line_points(P1['i'] if P1['kind'] == 'H' else P2['i'], last, upper), role='upper'),
                            dict(x.line_points(P2['i'] if P1['kind'] == 'H' else P1['i'], last, lower), role='lower')],
                value_now=dict(median=_r(median[last]), upper=_r(upper[last]), lower=_r(lower[last])),
                breakout_level=_r(nxt), direction=direction, status=status,
                confirmation=f"A {tf} close {word} {_money(nxt)} leaves the fork against its direction.",
                invalidation='After leaving it, a close back inside the fork means the move failed.',
                target=_target_beyond(nxt, direction, zone_drawings),
                median_note=("Andrews' rule, not tested here: price often returns to the median line "
                             f"(now {_money(median[last])})."),
                triggers=[dict(dir=direction, price=_r(exit_line[last]), slope=round(float(slope), 4),
                               label=f"the pitchfork's {'lower' if up else 'upper'} line",
                               target=(_target_beyond(nxt, direction, zone_drawings) or {}).get('price'))],
                quality=_quality(median_touches=min(len(touches), 3)*15, contained=35*inside,
                                 span=20 if P2['i']-P0['i'] >= 20 else 10),
                observation=(f"Swings {_money(P0['price'])} ({x.when(P0['i'])}), {_money(P1['price'])} "
                             f"({x.when(P1['i'])}) and {_money(P2['price'])} ({x.when(P2['i'])}); {100*inside:.0f}% of "
                             f"closes since the last one stayed inside; {len(touches)} swings touched the median."))


# ---------------------------------------------------------------------------------------------------------- fibonacci
def fibonacci(x, s):
    hs = [p for p in s['swings'] if p['kind'] == 'H']
    ls = [p for p in s['swings'] if p['kind'] == 'L']
    if not hs or not ls:
        return None
    H, L = hs[-1], ls[-1]
    before_h = [p for p in ls if p['i'] < H['i']]
    before_l = [p for p in hs if p['i'] < L['i']]
    if s['trend'] > 0 and before_h:                 # the impulse up: the low that started it to the highest high since
        lo_i, lo = before_h[-1]['i'], before_h[-1]['price']
        hi_i = lo_i+int(np.argmax(x.h[lo_i:]))
        hi, up = float(x.h[hi_i]), True
    elif s['trend'] < 0 and before_l:
        hi_i, hi = before_l[-1]['i'], before_l[-1]['price']
        lo_i = hi_i+int(np.argmin(x.l[hi_i:]))
        lo, up = float(x.l[lo_i]), False
    else:
        start = min(H['i'], L['i'])
        hi_i = start+int(np.argmax(x.h[start:]))
        lo_i = start+int(np.argmin(x.l[start:]))
        hi, lo = float(x.h[hi_i]), float(x.l[lo_i])
        up = hi_i > lo_i
    rng = hi-lo
    if rng <= 0 or hi_i == lo_i:
        return None
    end_p, start_p = (hi, lo) if up else (lo, hi)
    sign = 1 if up else -1
    levels = [dict(ratio=r, label=f'{100*r:g}%', kind='retracement', price=_r(end_p-sign*r*rng)) for r in FIB_RETRACE]
    levels = [dict(ratio=0., label='0%', kind='leg end', price=_r(end_p))]+levels+[
        dict(ratio=1., label='100%', kind='leg start', price=_r(start_p))]
    levels += [dict(ratio=e, label=f'{100*e:g}%', kind='extension', price=_r(start_p+sign*e*rng)) for e in FIB_EXTEND]
    depth = (end_p-x.price)*sign/rng
    tf = x.tf
    ext1 = start_p+sign*FIB_EXTEND[0]*rng
    ote = sorted((end_p-sign*.618*rng, end_p-sign*.786*rng))
    with_trend = (up and s['trend'] > 0) or (not up and s['trend'] < 0)
    i0, i1 = (lo_i, hi_i) if up else (hi_i, lo_i)
    return dict(type='fibonacci', layer='fibonacci', name=f"Fibonacci: last leg {'up' if up else 'down'}", timeframe=tf,
                start=x.point(i0, start_p), end=x.point(i1, end_p), boundaries=dict(low=_r(lo), high=_r(hi)),
                levels=levels, ote=dict(low=_r(ote[0]), high=_r(ote[1])), retraced=round(100*depth, 1),
                breakout_level=_r(end_p), direction=sign, status='ACTIVE',
                confirmation=(f"A {tf} close {'above' if up else 'below'} {_money(end_p)} extends the leg "
                              f"(127.2% at {_money(ext1)}, 161.8% at {_money(start_p+sign*1.618*rng)})."),
                invalidation=f"A close {'below' if up else 'above'} {_money(start_p)} (100%) ends this leg.",
                target=dict(price=_r(ext1), basis='127.2% extension'),
                triggers=[dict(dir=sign, price=_r(end_p), slope=0., label=f"the leg's end {_money(end_p)}", target=_r(ext1))],
                quality=_quality(size=40*min(1., rng/x.atr/8), length=20 if abs(i1-i0) >= 10 else 10,
                                 with_trend=20 if with_trend else 0, depth=20 if .382 <= depth <= .786 else 0),
                observation=(f"Leg {'up' if up else 'down'} from {_money(start_p)} ({x.when(i0)}) to {_money(end_p)} "
                             f"({x.when(i1)}), {rng/x.atr:.1f} ATR; price is {100*depth:.0f}% back into it."))


# ---------------------------------------------------------------------------------------------------------- guide
def _tp(t):
    """A target's price, or the nearer of the two for a pattern that may break either way."""
    if not t:
        return None
    if 'price' in t:
        return t['price']
    return (t.get('up') or {}).get('price')


def _guide(x, s, drawings, forming, alerts=()):
    tf, p = x.tf, x.price
    out, watch = [], []
    trend = {1: 'up-trend', -1: 'down-trend'}.get(s['trend'], 'no clear trend yet')
    ev = s['events'][-1] if s['events'] else None
    out.append(f"Structure on {tf}: {trend}"
               + (f"; last {ev['kind']} {'up' if ev['dir'] > 0 else 'down'} through {_money(ev['level'])} at "
                  f"{x.when(ev['t'])}." if ev else '.'))
    zs = [d for d in drawings if d['type'] == 'zone']
    ins = [d for d in zs if d['role'] == 'inside']
    res = [d for d in zs if d['role'] == 'resistance']
    sup = [d for d in zs if d['role'] == 'support']
    where = f"Price {_money(p)}" + (' (candle still forming)' if forming else '')
    if ins:
        b = ins[0]['boundaries']
        out.append(f"{where} is inside a zone {_money(b['low'])}-{_money(b['high'])}: wait for a close out of it.")
    else:
        bits = []
        if res:
            b = res[0]['boundaries']
            bits.append(f"resistance {_money(b['low'])}-{_money(b['high'])} is {res[0]['distance']['pct']:.2f}% above "
                        f"({res[0]['distance']['atr']:.1f} ATR)")
        if sup:
            b = sup[0]['boundaries']
            bits.append(f"support {_money(b['low'])}-{_money(b['high'])} is {sup[0]['distance']['pct']:.2f}% below "
                        f"({sup[0]['distance']['atr']:.1f} ATR)")
        out.append(f"{where}: " + ('; '.join(bits) if bits else 'no zone within 8 ATR') + '.')
    for d in drawings:
        if d['type'] == 'trendline':
            out.append(f"{d['name']} at {_money(d['value_now'])}: {d['status'].lower()}.")
        elif d['type'] == 'channel':
            out.append(f"{d['name']} {_money(d['value_now']['lower'])}-{_money(d['value_now']['upper'])}: "
                       f"{d['status'].lower()}.")
        elif d['type'] == 'pitchfork':
            where = {'ABOVE THE FORK': 'above the fork', 'BELOW THE FORK': 'below the fork'}.get(d['status'],
                                                                                          f"in the {d['status'].lower()}")
            out.append(f"{d['name']}: price {where}; median line {_money(d['value_now']['median'])}.")
        elif d['type'] == 'fibonacci':
            out.append(f"{d['name']}: price {d['retraced']:.0f}% back; OTE {_money(d['ote']['low'])}-"
                       f"{_money(d['ote']['high'])}.")
        elif d['type'] == 'pattern':
            out.append(f"{d['name']}: {d['status'].lower()}; target {_money(_tp(d['target']))}.")
        elif d['type'] == 'harmonic':
            z = d['boundaries']['prz']
            out.append(f"{d['name']}: {d['status'].lower().replace('prz', 'PRZ')} {_money(z['low'])}-{_money(z['high'])}.")

    def add(level, text):
        if level is not None and np.isfinite(level) and level != p:
            watch.append(dict(level=_r(level), side='above' if level > p else 'below',
                              distance_pct=round(100*(level-p)/p, 2), text=text))
    for d in res:
        b = d['boundaries']
        nxt = (d['target'] or {}).get('price')
        add(b['high'], f"close above {_money(b['high'])}: breaks resistance {_money(b['low'])}-{_money(b['high'])}"
            + (f"; next zone {_money(nxt)}" if nxt else ''))
    for d in sup:
        b = d['boundaries']
        nxt = (d['target'] or {}).get('price')
        add(b['low'], f"close below {_money(b['low'])}: breaks support {_money(b['low'])}-{_money(b['high'])}"
            + (f"; next zone {_money(nxt)}" if nxt else ''))
    for d in ins:
        b = d['boundaries']
        add(b['high'], f"close above {_money(b['high'])}: out of the zone upward")
        add(b['low'], f"close below {_money(b['low'])}: out of the zone downward")
    for d in drawings:
        if d['type'] == 'trendline' and d['status'] == 'INTACT':
            add(d['next_value'], f"close {'below' if d['direction'] < 0 else 'above'} {_money(d['next_value'])}: "
                                 f"breaks the {d['name'].split(' (')[0].lower()}")
        elif d['type'] == 'channel' and d['status'] == 'INSIDE':
            add(d['breakout_level']['up'], f"close above {_money(d['breakout_level']['up'])}: leaves the "
                                           f"{d['name'].lower()} upward")
            add(d['breakout_level']['down'], f"close below {_money(d['breakout_level']['down'])}: leaves the "
                                             f"{d['name'].lower()} downward")
        elif d['type'] == 'fibonacci':
            up = d['direction'] > 0
            add(d['breakout_level'], f"close {'above' if up else 'below'} {_money(d['breakout_level'])}: extends the "
                                     f"last leg; 127.2% at {_money(d['target']['price'])}")
        elif d['type'] in ('pattern', 'harmonic') and d['status'] in ('FORMED', 'WAITING FOR THE PRZ', 'IN THE PRZ'):
            for tr in d['triggers']:
                nxt = tr['price']+tr['slope']
                add(nxt, f"close {'above' if tr['dir'] > 0 else 'below'} {_money(nxt)}: "
                         + ('confirms the ' if d['type'] == 'harmonic' else 'breaks the ') + d['name'].split(' (')[0]
                         + (f"; target {_money(tr['target'])}" if tr.get('target') else ''))
    seen, kept = set(), []
    for side in ('above', 'below'):
        for w in sorted((w for w in watch if w['side'] == side), key=lambda w: abs(w['distance_pct'])):
            if w['level'] in seen:
                continue
            seen.add(w['level'])
            if sum(k['side'] == side for k in kept) < 3:
                kept.append(w)
    return dict(price=_r(p), price_basis='the candle still forming' if forming else 'the last completed close',
                summary=out, watch=kept,
                note=(f'Observations from Dhan\'s completed {tf} candles, judged on closes. Not a buy or sell signal: '
                      'breakouts and retests of these drawings were back-tested on 129 instruments (15-minute candles, '
                      'Jan 2024 to Dec 2026) and none made money after costs, so use them as levels to watch.'))


# ---------------------------------------------------------------------------------------------------------- build
def build(candles, tf, *, now_price=None, forming=False):
    """candles: completed candles (open, high, low, close, volume) indexed by start time (IST), oldest first."""
    if candles is None or len(candles) < MIN_CANDLES:
        return dict(ok=True, status='DATA INSUFFICIENT', tf=tf, drawings=[], guide=None,
                    reason=f'{0 if candles is None else len(candles)} completed candles; {MIN_CANDLES} are needed.')
    ke, ki = swing_sizes(tf)
    f = ta.features(candles)
    s = smc.analyse(f, ke, ki)
    x = _Chart(f, tf, now_price)
    zone_d = zones(x, s)
    drawings = zone_d+lines(x, s, zone_d)
    for extra in (pitchfork(x, s, zone_d), fibonacci(x, s)):
        if extra:
            drawings.append(extra)
    from insights import drawing_patterns as DP
    drawings += DP.chart_patterns(x, tf_minutes(tf), zone_d)+DP.harmonics(x, s, zone_d)
    for k, d in enumerate(drawings):
        d['id'] = f"{d['type']}-{k+1}"
        d['source'] = "Dhan candles through BharatSignal; swings by the Technical Analysis tab's rules"
        d['basis'] = 'calculated'
    counts = {}
    for d in drawings:
        counts[d['layer']] = counts.get(d['layer'], 0)+1
    from insights import drawing_alerts as AL
    alerts = AL.recent(drawings, x)
    ev = s['events'][-1] if s['events'] else None
    structure = dict(trend=int(s['trend']), internal=int(s['internal']),
                     last=dict(kind=ev['kind'], dir=int(ev['dir']), level=_r(ev['level']), at=x.when(ev['t'])) if ev else None)
    return dict(ok=True, status='READ', version=VERSION, tf=tf, swings=dict(external_k=ke, internal_k=ki,
                count=len(s['swings']), internal=len(s['internal_swings'])),
                atr=_r(x.atr), last_completed=x.point(x.last, x.c[x.last]), price=_r(x.price), counts=counts,
                structure=structure,
                drawings=drawings, alerts=alerts, guide=_guide(x, s, drawings, forming, alerts),
                notes=['Only completed candles are used: a forming candle never confirms or breaks a drawing.'])


def frame(rows):
    """The chart-link candle rows ({t, o, h, l, c, v}) as a DataFrame indexed by IST start time."""
    from insights.config import IST
    if not rows:
        return None
    f = pd.DataFrame([dict(open=r['o'], high=r['h'], low=r['l'], close=r['c'],
                           volume=np.nan if r.get('v') is None else r['v']) for r in rows],
                     index=pd.to_datetime([r['t'] for r in rows], unit='s', utc=True).tz_convert(IST))
    return f
