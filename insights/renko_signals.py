"""BUY and SELL on the one-minute Renko chart.

Every signal is a turn of the bricks (two boxes the other way), read at the close of a one-minute candle and entered at the
next minute's open. The setups differ in what the turn must come after:

  FLIP     a run of at least three bricks.
  BOUNCE   bricks that ran to a support or resistance line and turned within one box of it.
  RETEST   a run through a line by a box or more, then a pullback that turned within one box of it.
  TREND    a pullback shorter than the run of four or more bricks before it, which had made a new extreme.

The page gives RETEST, and every retest that holds gives a signal. One against the day's move, outside the entry hours or while
another is open is marked weak with the reason, and never changes the others.

Lines are known before the day starts: prices where the bricks turned in the ten sessions before, and the previous day's high
and low. Nothing that comes later changes a signal.
"""
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np

from insights import renko
from insights.strategies import break_retest as rule

VERSION = 'renko-signals-2'
NAMES = dict(FLIP='Bricks turned', BOUNCE='Turned at a line', RETEST='Breakout and retest', TREND='Trend pullback')


@dataclass(frozen=True)
class Plan:
    """How a setup is traded. `floor` is the smallest stop as a share of the price."""
    entry: str
    way: str            # TARGETS: half at 1.5 times the risk, the rest at 2.5. TURN: out when the bricks turn back.
    floor: float
    with_day: bool      # Only in the direction of the day's move since the previous close.


@dataclass(frozen=True)
class Hours:
    first: int = 570
    last_entry: int = 870
    exit: int = 910


PLAN = Plan('RETEST', 'TARGETS', .0025, True)             # Chosen by insights/renko_study.py among 32.
CASH = Hours()
OIL = Hours(first=555, last_entry=22*60+15, exit=23*60+10)


def turns(close, box, start, high, low):
    """Every turn of the bricks from candle `start` on, with the setups it fits. `high` and `low` are those of the day before."""
    found = renko.bricks(close, box)
    before = [b for b in found if b[0] < start]
    lines = [(v['price'], f"{v['side'].capitalize()} tested {v['touches']} times") for v in renko.levels(before, box, float(close[start-1])) if v['touches'] > 1]
    lines += [(high, 'Previous day high'), (low, 'Previous day low')]
    runs = []                                                  # [side, bricks, first edge, last edge]
    out = []
    n = 0
    while n < len(found):
        i, side = found[n][:2]
        new = not runs or runs[-1][0] != side
        while n < len(found) and found[n][0] == i:             # All bricks of one minute are known together.
            _, _, bottom, top = found[n]
            a, b = (bottom, top) if side > 0 else (top, bottom)
            if not runs or runs[-1][0] != side:
                runs.append([side, 0, a, b])
            runs[-1][1] += 1
            runs[-1][3] = b
            n += 1
        if i < start or not new or len(runs) < 4:
            continue
        back, base, old = runs[-2], runs[-3], runs[-5] if len(runs) > 4 else None
        end = back[3]                                          # Where the pullback turned.
        near = [x for x in lines if abs(end-x[0]) <= box*1.001]
        through = [x for x in near if side*(x[0]-base[2]) >= 0 and side*(base[3]-x[0]) >= box*.999]
        fits = {}
        if back[1] >= 3:
            fits['FLIP'] = None
        if near and back[1] >= 2:
            fits['BOUNCE'] = min(near, key=lambda x: abs(end-x[0]))
        if through:
            fits['RETEST'] = min(through, key=lambda x: abs(end-x[0]))
        if base[1] >= 4 and 2 <= back[1] < base[1] and (old is None or side*(base[3]-old[3]) > 0):
            fits['TREND'] = None
        out.append(dict(at=i, side=side, end=end, fits=fits))
    return out


def trades(x, turned, box, plan, hours, previous, final=True, every=False):
    """The signals one could really take: in hours, one at a time. `x` holds the session's and earlier candles as arrays.
    With `every` the others are given too, each with the checks it failed in `weak` and followed on its own."""
    out, free = [], -1
    minute = x.minute
    n = len(x.c)
    for k, t in enumerate(turned):
        i, side = t['at'], t['side']
        known = int(minute[i])+1
        if plan.entry not in t['fits'] or known >= hours.exit:
            continue
        price = float(x.c[i])
        checks = []
        if not hours.first <= known <= hours.last_entry:
            checks.append('it came in the first minutes of the day' if known < hours.first else f'it came after {hours.last_entry//60}:{hours.last_entry % 60:02d}, late in the day')
        if plan.with_day and side*(price-previous) <= 0:
            checks.append(f"price was {'down' if side > 0 else 'up'} on the day")
        if not checks and i < free:
            checks.append('another signal was still open')
        if checks and not every:
            continue
        stop = t['end']-side*box
        if side*(price-stop) < plan.floor*price:
            stop = price-side*plan.floor*price
        line = t['fits'][plan.entry]
        r = dict(kind=plan.entry, side=side, at=i, known=known, entry=price, stop=float(stop), line=line, weak=checks)
        j = i+1
        if j >= n:
            if not final:
                out.append(dict(r, state='NEW'))
            break
        got = targets(x, r, j, hours, final) if plan.way == 'TARGETS' else until_turn(x, r, j, next((u['at'] for u in turned[k+1:] if u['side'] != side), None), hours, final)
        if got is None:
            continue
        out.append(dict(r, **got))
        if not checks:
            free = n+1 if got['state'] == 'OPEN' else got['left']+1
    return out


def targets(x, r, j, hours, final):
    got = rule.follow(SimpleNamespace(o=x.o, h=x.h, l=x.l, c=x.c, minute=x.minute, session=SimpleNamespace(step=1, exit=hours.exit)), r, j, float(x.o[j]), len(x.c), final=final)
    if got is None:
        return None
    entry = float(x.o[j])
    move = 100*got['split']*got['risk']/entry if not got['open'] else 100*r['side']*(float(x.c[-1])/entry-1)
    return dict(state='OPEN' if got['open'] else 'CLOSED', entry=entry, t1=got['t1'], t2=got['t2'], half=got['half'], left=got['exits'][-1] if got['exits'] else None,
                why=got['why'], move=float(move), risk=float(100*got['risk']/entry))


def until_turn(x, r, j, turn, hours, final):
    """Out at the next minute's open after the bricks turn back, at the stop, or when the day's time is up."""
    side, stop, entry = r['side'], r['stop'], float(x.o[j])
    risk = side*(entry-stop)
    if risk <= 0:
        return None
    n = len(x.c)
    row = dict(entry=entry, t1=None, t2=None, half=None, risk=100*risk/entry)
    done = lambda price, at, why: dict(row, state='CLOSED', left=at, why=why, move=float(100*side*(price/entry-1)))
    for k in range(j, n):
        if turn is not None and k == turn+1:
            return done(float(x.o[k]), k, 'TURN')
        if side*((x.l[k] if side > 0 else x.h[k])-stop) <= 0:
            return done(float(x.o[k]) if k > j and side*(x.o[k]-stop) <= 0 else stop, k, 'STOPPED')
        if x.minute[k]+1 >= hours.exit or (final and k == n-1):
            return done(float(x.c[k]), k, 'TIME')
    return dict(row, state='OPEN', left=None, why=None, move=float(100*side*(float(x.c[-1])/entry-1)))


# ---------------------------------------------------------------- what the page shows

RESULT = {'STOPPED': 'Stopped', 'TARGET 2': 'Both targets reached', 'BACK TO ENTRY': 'Target 1, then back to entry'}
SHOWN = 3                                                  # Sessions of signals.


def recent(f, kind, size, live, sessions=SHOWN, fixed=None):
    """Signals of the last sessions, each worked out from what was known that day. `size` counts in the automatic box size;
    `fixed` is a box in points instead, which has no measured past result."""
    from insights import renko_results as past
    from insights import fake_breakout as fb
    hours = OIL if kind == 'commodity' else CASH
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    checked = fb.prepare(o, h, l, c, f['volume'].to_numpy(float) if 'volume' in f else None)
    minute = np.asarray(f.index.hour*60+f.index.minute)
    day = np.asarray(f.index.year*10000+f.index.month*100+f.index.day)
    edge = np.r_[np.flatnonzero(np.r_[True, day[1:] != day[:-1]]), len(f)]
    epoch = f.index.tz_convert('UTC').as_unit('s').asi8
    rows = []
    for k in range(max(renko.SESSIONS, len(edge)-1-sessions), len(edge)-1):
        w, p, s, e = edge[k-renko.SESSIONS], edge[k-1], edge[k], edge[k+1]
        box = fixed if fixed else renko.auto_box(f.iloc[edge[k-renko.MEMORY]:s])*size
        x = SimpleNamespace(o=o[w:e], h=h[w:e], l=l[w:e], c=c[w:e], minute=minute[w:e])
        today = k == len(edge)-2
        for r in trades(x, turns(x.c, box, s-w, float(h[p:s].max()), float(l[p:s].min())), box, PLAN, hours, float(c[s-1]), final=not (today and live), every=True):
            fake = fb.check(checked, w+r['at'], fb.crossing(checked, w+r['at'], r['side'], r['line'][0]), r['side'], r['line'][0], fb.group('1m', kind))
            rows.append(dict(row(r), time=int(epoch[w+r['at']]), known=int(epoch[w+r['at']])+60, box=round(box, 4), today=today, fake=fake))
    from insights.fake_breakout_results import TEXT
    if fixed:
        return dict(version=VERSION, rows=rows[::-1], off=None, tested=[], weak=[], better=None, fake_check=TEXT,
                    untested=f'{fixed:g}-point boxes have not been tested on past data, so there is no measured result for them.')
    tested = past.TESTED[kind if kind in ('index', 'commodity') else 'share', size]
    best = past.BEST.get(kind if kind in ('index', 'commodity') else 'share')
    return dict(version=VERSION, rows=rows[::-1], off=tested['off'], tested=tested['rows'], weak=tested['weak'], better=best if best != size else None, fake_check=TEXT)


def row(r):
    side, entry = r['side'], r['entry']
    risk = side*(entry-r['stop'])
    state = r['state']
    if state == 'CLOSED':
        result = RESULT.get(r['why']) or ('Closed at the end of the day' if r['half'] is None else 'Target 1, rest closed at the end of the day')
    else:
        result = 'Enter at the next minute' if state == 'NEW' else 'Target 1 reached, stop is now the entry price' if r['half'] is not None else 'Open'
    money = lambda v: round(float(v), 2)
    return dict(side='BUY' if side > 0 else 'SELL', title=NAMES[r['kind']], level=money(r['line'][0]), line=r['line'][1], entry=money(entry), stop=money(r['stop']),
                t1=money(entry+side*rule.T1*risk), t2=money(entry+side*rule.T2*risk), risk_pct=money(100*risk/entry), state=state, result=result, weak=r['weak'],
                move_pct=None if state == 'NEW' else money(r['move']))
