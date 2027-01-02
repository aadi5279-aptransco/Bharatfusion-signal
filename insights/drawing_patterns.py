"""Chart patterns and harmonic patterns as drawings for the AI Chart Reader (drawing-engine Phase 4).

Chart patterns  The shapes of the shared pattern package (patterns/charts.py: confirmed pivots and prior candles only,
                the same definitions as every other tab): double and triple tops and bottoms, head and shoulders,
                rectangles, triangles, wedges, flags, pennants, cup and handle, rounding bottom, VCP and Darvas box.
                One-candle shapes (NR4, NR7, inside bar) and the opening-range breakout are left out: they are levels,
                not formations, and the period levels already draw the opening range. Breakout level = the pattern's
                trigger line, invalidation = its stop, target = the measured move (the pattern's height beyond the
                trigger).
Harmonics       XABCD on the external swings of insights/technical/smc.py, with the published ratio ranges (Carney):
                  Gartley    B 0.618 XA        D 0.786 XA          CD 1.272-1.618 BC
                  Bat        B 0.382-0.5 XA    D 0.886 XA          CD 1.618-2.618 BC
                  Butterfly  B 0.786 XA        D 1.27-1.618 XA     CD 1.618-2.24 BC
                  Crab       B 0.382-0.618 XA  D 1.618 XA          CD 2.24-3.618 BC
                  AB=CD      C 0.618-0.786 AB  CD = AB (1.272-1.618 BC)
                C always retraces 0.382-0.886 of AB. A single ratio is allowed RATIO_TOL either side. The potential
                reversal zone (PRZ) is where the D level from XA and the CD projection from BC overlap. Once C is a
                confirmed swing the pattern is "waiting for the PRZ"; a close inside it is "in the PRZ"; a close back
                out on the reversal side confirms it ("held"); a close beyond its far side cancels it ("failed").
                Targets are 38.2% and 61.8% of the A-to-D leg, with D taken as the PRZ middle.

Quality scores are rule scores out of 100 with their parts, not probabilities. Phase 4's back-test
(insights/drawing_study.py) measures the breakouts and reversals after costs.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from patterns import Bar, Context, PatternConfig
from patterns.charts import detect
from patterns.math import atr_series

FORMATIONS = ('Double Top', 'Double Bottom', 'Triple Top', 'Triple Bottom', 'Head and Shoulders',
              'Inverse Head and Shoulders', 'Rounding Bottom', 'Rising Wedge', 'Falling Wedge', 'Bull Flag', 'Bear Flag',
              'Bull Pennant', 'Bear Pennant', 'Ascending Triangle', 'Descending Triangle', 'Symmetrical Triangle',
              'Rectangle', 'Cup and Handle', 'VCP', 'Darvas Box')
RATIO_TOL = .05          # a single published ratio may be this much either side (0.618 -> 0.568-0.668)
C_RANGE = (.382, .886)
HARMONICS = {            # B of XA, D of XA, CD of BC
    'Gartley': ((.618, .618), (.786, .786), (1.272, 1.618)),
    'Bat': ((.382, .5), (.886, .886), (1.618, 2.618)),
    'Butterfly': ((.786, .786), (1.27, 1.618), (1.618, 2.24)),
    'Crab': ((.382, .618), (1.618, 1.618), (2.24, 3.618)),
}
KEEP_PATTERNS = 3
KEEP_HARMONICS = 2
CFG = PatternConfig()


def _money(v):
    return f'{v:,.2f}'


def _q(**parts):
    parts = {k: int(round(v)) for k, v in parts.items()}
    return dict(score=int(min(100, sum(parts.values()))), parts=parts,
                note='A rule score out of 100, not a probability.')


def _bars(f, minutes):
    step = pd.Timedelta(minutes=minutes or 1)
    vol = f.volume.fillna(0.).to_numpy(float) if 'volume' in f else np.zeros(len(f))
    return tuple(Bar(t.to_pydatetime(), (t+step).to_pydatetime(), float(o), float(h), float(l), float(c), float(v))
                 for t, o, h, l, c, v in zip(f.index, f.open.to_numpy(float), f.high.to_numpy(float),
                                              f.low.to_numpy(float), f.close.to_numpy(float), vol))


# ---------------------------------------------------------------------------------------------------- chart patterns
def chart_patterns(x, minutes, zone_target):
    """x: drawings._Chart. Returns pattern drawings (the latest shape of each name and direction)."""
    b = _bars(x.f[['open', 'high', 'low', 'close', 'volume']], minutes)
    if len(b) < CFG.volume_period+3:
        return []
    atr = atr_series(b, CFG.atr_period)[-2]
    if not atr or atr <= 0:
        return []
    found = {}
    for s in detect(b, x.tf, atr, CFG, Context()):
        if s.name in FORMATIONS:
            found.setdefault((s.name, s.start), []).append(s)
    out = []
    t = x.last
    tol = .1*x.atr
    for (name, start), group in found.items():
        group = list({s.sign: s for s in reversed(group)}.values())   # one per direction (the first found)
        both = len(group) == 2
        lines = group[0].lines
        bounds = []
        if lines:
            for role, slope, icept in lines:
                line = slope*x.j+icept
                bounds.append(dict(x.line_points(start, t, line), role=role))
        else:
            for s in group:
                for role, lv in (('trigger', s.trigger), ('stop', s.stop)):
                    if not any(abs(bd['p1']['price']-lv) < 1e-9 for bd in bounds):
                        bounds.append(dict(x.line_points(start, t, np.full(x.n, lv)), role=role))
        trig = []
        for s in group:
            slope = next((sl for role, sl, _ in lines if role == ('resistance' if s.sign > 0 else 'support')), None)
            if slope is None:
                slope = next((sl for role, sl, _ in lines if role == 'neckline'), 0.)
            # Setup.trigger is the boundary's value on the last candle (t)
            trig.append(dict(dir=s.sign, price=round(float(s.trigger), 2), slope=round(float(slope), 4),
                             label=f"{name} {'top' if s.sign > 0 else 'bottom'} line" if lines else f'{name} trigger',
                             stop=round(float(s.stop), 2), height=round(float(s.height), 2),
                             target=round(float(s.trigger+slope+s.sign*s.height), 2)))
        c = x.c[t]
        broke = [tr for tr in trig if tr['dir']*(c-tr['price']) > tol]
        status = ('BROKE OUT ' + ('UP' if broke[0]['dir'] > 0 else 'DOWN')) if broke else 'FORMED'
        tf = x.tf
        nxt = {tr['dir']: tr['price']+tr['slope'] for tr in trig}
        if both:
            brk = dict(up=round(nxt[1], 2), down=round(nxt[-1], 2))
            direction = 0
            target = dict(up=dict(price=round(nxt[1]+trig[0]['height'], 2), basis='measured move (pattern height)'),
                          down=dict(price=round(nxt[-1]-trig[0]['height'], 2), basis='measured move (pattern height)'))
            conf = f'A {tf} close above {_money(nxt[1])} or below {_money(nxt[-1])} breaks it.'
            inval = 'After a break, a close back inside the pattern means it failed.'
        else:
            tr = trig[0]
            d = tr['dir']
            brk, direction = round(nxt[d], 2), d
            target = dict(price=round(nxt[d]+d*tr['height'], 2), basis='measured move (pattern height)')
            conf = f"A {tf} close {'above' if d > 0 else 'below'} {_money(nxt[d])} confirms the breakout."
            inval = f"A close {'below' if d > 0 else 'above'} {_money(tr['stop'])} cancels the pattern."
        g0 = group[0]
        age = t-g0.end
        h_atr = g0.height/x.atr
        out.append(dict(type='pattern', layer='patterns', name=name + (' (either way)' if both else ''),
                        timeframe=tf, start=x.point(start, x.c[start]), end=x.point(min(g0.end, t), x.c[min(g0.end, t)]),
                        boundaries=bounds, breakout_level=brk, direction=direction, status=status,
                        confirmation=conf, invalidation=inval, target=target, triggers=trig,
                        quality=_q(size=40*min(1., h_atr/4), length=30*min(1., (g0.end-start)/40),
                                   fresh=30 if age <= 10 else 15 if age <= 30 else 0),
                        observation=(f"{name} from the shared pattern rules (confirmed pivots, prior candles only): "
                                     f"{x.when(start)} to {x.when(min(g0.end, t))}, height {_money(g0.height)} "
                                     f"({h_atr:.1f} ATR); breakout level {_money(trig[0]['price'])}, invalid beyond "
                                     f"{_money(trig[0]['stop'])}.")))
    out.sort(key=lambda d: -d['quality']['score'])
    return out[:KEEP_PATTERNS]


# ---------------------------------------------------------------------------------------------------- harmonics
def _within(v, lo, hi, tol=RATIO_TOL):
    return lo-tol <= v <= hi+tol


def _err(v, lo, hi):
    return 0. if lo <= v <= hi else min(abs(v-lo), abs(v-hi))


def _fit(X, A, B, C):
    """Every harmonic name X, A, B, C fit, with its PRZ (low, high) and how far the ratios are from the book."""
    xa, ab, bc = A-X, B-A, C-B                   # signed legs
    if xa == 0 or ab == 0 or bc == 0:
        return []
    up = xa > 0                                   # X low, A high: a bullish pattern (D is a low)
    r_ab = -ab/xa
    r_bc = -bc/ab
    if not (r_ab > 0 and r_bc > 0 and _within(r_bc, *C_RANGE)):
        return []
    out = []
    for name, (b_r, d_r, cd_r) in HARMONICS.items():
        if not _within(r_ab, *b_r):
            continue
        d_lo = A-(d_r[1]+RATIO_TOL)*xa             # D from XA (for up: below A)
        d_hi = A-(d_r[0]-RATIO_TOL)*xa
        p_lo = C+(cd_r[1])*(-bc) if up else C-cd_r[0]*bc
        p_hi = C+(cd_r[0])*(-bc) if up else C-cd_r[1]*bc
        lo, hi = max(min(d_lo, d_hi), min(p_lo, p_hi)), min(max(d_lo, d_hi), max(p_lo, p_hi))
        if lo >= hi:
            continue
        err = _err(r_ab, *b_r)+_err(r_bc, *C_RANGE)
        out.append(dict(name=name, prz=(lo, hi), err=err, up=up, ratios=dict(AB_XA=round(r_ab, 3), BC_AB=round(r_bc, 3))))
    return out


def _abcd(A, B, C):
    ab, bc = B-A, C-B
    if ab == 0 or bc == 0:
        return None
    r_bc = -bc/ab
    if not (r_bc > 0 and _within(r_bc, .618, .786)):
        return None
    up = ab < 0                                   # A high, B low ... D low: bullish
    d = C+ab                                      # CD = AB
    proj = sorted((C-1.272*bc, C-1.618*bc))
    lo, hi = max(min(d*1, d-.05*abs(ab)), proj[0]), min(d+.05*abs(ab), proj[1])
    if lo >= hi:
        lo, hi = sorted((d-.05*abs(ab), d+.05*abs(ab)))
    return dict(name='AB=CD', prz=(lo, hi), err=_err(r_bc, .618, .786), up=up, ratios=dict(BC_AB=round(r_bc, 3)))


def _harmonic_drawing(x, pts, fit, zone_target):
    """pts: the swings (X, A, B, C) or (A, B, C) as smc swing dicts."""
    tf, tol = x.tf, .1*x.atr
    C = pts[-1]
    lo, hi = fit['prz']
    up = fit['up']                                # bullish: D is a low, the reversal is up
    d = 1 if up else -1
    since = slice(C['at'], x.last+1)              # from the candle where C became known
    cl = x.c[since]
    inside = (cl >= lo-tol) & (cl <= hi+tol)
    entered = np.flatnonzero(inside)
    status, at = 'WAITING FOR THE PRZ', None
    through = np.flatnonzero(d*(cl-(lo if up else hi)) < -tol)
    if not len(entered) and len(through):            # went straight through the PRZ without a close inside it
        status, at = 'FAILED', C['at']+int(through[0])
    elif len(entered):
        k0 = C['at']+int(entered[0])
        after = x.c[k0:]
        held = np.flatnonzero(d*(after-(hi if up else lo)) > tol)
        failed = np.flatnonzero(d*(after-(lo if up else hi)) < -tol)
        first_h = int(held[0]) if len(held) else None
        first_f = int(failed[0]) if len(failed) else None
        if first_f is not None and (first_h is None or first_f < first_h):
            status, at = 'FAILED', k0+first_f
        elif first_h is not None:
            status, at = 'HELD', k0+first_h
        else:
            status, at = 'IN THE PRZ', k0
    span = C['i']-pts[0]['i']
    if status == 'WAITING FOR THE PRZ' and x.last-C['i'] > max(30, span):
        return None                               # the PRZ was never reached in a pattern's own length: stale
    if status == 'FAILED' and x.last-at > 20:
        return None
    A = pts[-3]
    dmid = (lo+hi)/2
    t1 = dmid+d*.382*abs(A['price']-dmid)
    t2 = dmid+d*.618*abs(A['price']-dmid)
    edge = hi if up else lo
    far = lo if up else hi
    labels = 'XABC' if len(pts) == 4 else 'ABC'
    ideal = 40*max(0., 1-fit['err']/(2*RATIO_TOL))
    return dict(type='harmonic', layer='harmonics', name=f"{'Bullish' if up else 'Bearish'} {fit['name']}", timeframe=tf,
                start=x.point(pts[0]['i'], pts[0]['price']), end=x.point(C['i'], C['price']),
                boundaries=dict(points=[dict(x.point(p['i'], p['price']), label=lab) for p, lab in zip(pts, labels)],
                                prz=dict(low=round(lo, 2), high=round(hi, 2))),
                breakout_level=round(edge, 2), direction=d, status=status,
                confirmation=(f"Price inside the PRZ {_money(lo)}-{_money(hi)}, then a {tf} close "
                              f"{'above' if up else 'below'} {_money(edge)}, confirms the reversal."),
                invalidation=f"A close {'below' if up else 'above'} {_money(far)} (past the PRZ) cancels it.",
                target=dict(price=round(t1, 2), basis='38.2% of A to D (D = PRZ middle)', t2=round(t2, 2)),
                triggers=[dict(dir=d, price=round(edge, 2), slope=0., label=f"{fit['name']} PRZ {'top' if up else 'bottom'}",
                               kind='reversal', target=round(t1, 2))],
                ratios=fit['ratios'], status_at=x.point(at, x.c[at]) if at is not None else None,
                quality=_q(ratios=ideal, prz=20 if hi-lo <= x.atr else 10 if hi-lo <= 2*x.atr else 0,
                           size=20*min(1., abs(A['price']-pts[-2]['price'])/x.atr/6),
                           state=20 if status in ('HELD', 'IN THE PRZ') else 0),
                observation=('Swings ' + ', '.join(lab + ' ' + _money(p['price']) + ' (' + x.when(p['i']) + ')'
                                                   for p, lab in zip(pts, labels)) + '; '
                             + ', '.join(k.replace('_', '/') + ' ' + str(v) for k, v in fit['ratios'].items())
                             + f'; PRZ {_money(lo)}-{_money(hi)}.'))


def harmonics(x, s, zone_target=None):
    ext = s['swings']
    out = []
    for back in (0, 1):                           # the newest swings, and the set before the newest swing
        seq = ext[:len(ext)-back] if back else ext
        if len(seq) >= 4:
            X, A, B, C = seq[-4:]
            for fit in _fit(X['price'], A['price'], B['price'], C['price']):
                d = _harmonic_drawing(x, [X, A, B, C], fit, zone_target)
                if d:
                    out.append(d)
        if len(seq) >= 3:
            A, B, C = seq[-3:]
            fit = _abcd(A['price'], B['price'], C['price'])
            if fit:
                d = _harmonic_drawing(x, [A, B, C], fit, zone_target)
                if d:
                    out.append(d)
    seen, keep = set(), []
    for d in sorted(out, key=lambda d: -d['quality']['score']):
        key = (d['name'], d['boundaries']['prz']['low'])
        if key not in seen:
            seen.add(key)
            keep.append(d)
    return keep[:KEEP_HARMONICS]
