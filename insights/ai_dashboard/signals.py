"""BUY and SELL signals on the Stock Research chart, for every timeframe.

The rule is the one behind the option retest signals (insights/strategies/break_retest.py): price closes beyond a watched
level, comes back to it, holds it, and a candle closes in the new direction. A breakout that fails within three candles is a
trap and gives the opposite signal after its own retest.

  1m, 3m, 5m, 15m   levels of the day: previous day, five days, opening range, tested prices. Closed the same day.
  60m, 1d           swing highs and lows. Held for days.

Every retest that holds gives a signal. One that fails a check (against NIFTY, a share that hardly moves, late in the day,
another signal still open) is given too, marked weak with the reason, and never changes the others.

A signal is known when its candle closes and is entered at the next candle's open. Later candles never move or remove it.
What these signals did on past prices is in signal_results.py, and the page shows it beside them.
"""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights.config import IST
from insights.strategies import break_retest as rule

from .structure import atr
from .traps import pivots

VERSION = 'chart-signals-2'
DAY = {'1m': 1, '3m': 3, '5m': 5, '15m': 15}
FLOOR = dict(share=.01, index=.005)           # Smallest stop, as a share of the price. Costs swallow a smaller one.
SWING = {'60m': SimpleNamespace(n=4, age=150, hold=35, floor=.025), '1d': SimpleNamespace(n=5, age=120, hold=20, floor=.02)}
NAMES = dict(BREAK='Breakout and retest', TRAP='Trap reversal after retest')
KEEP = 25                                     # Older multi-day signals can differ once the start of the history moves on.
ACTIVE = .015                                 # A share must already be this far up (BUY) or down (SELL) on the day.
BUSY = 1.5                                    # First fifteen minutes' volume against a usual day: a strong signal.
SHOWN = {'1m': 3, '3m': 3, '5m': 5, '15m': 5}  # Trading days of signals.
BACK = {'1m': 5, '3m': 5, '5m': 7, '15m': 7}   # Days before the signal's day that its tested prices come from. One-minute history covers eight days:
USUAL = {'1m': 5, '3m': 5, '5m': 14, '15m': 14}  # with a longer look back, a signal of yesterday would change as the history moves on.


# ---------------------------------------------------------------- same-day signals

def chart(df, tf, kind):
    step = DAY[tf]
    session = replace(rule.CASH, step=step, range_bars=max(2, 15//step), floor=FLOOR[kind])
    return rule.Chart(df, session)


def quiet(r, x, i):
    """Signals of shares that are not really moving that day did worse, so they are weak."""
    move = r['side']*x.move[i]
    if not np.isfinite(move):
        return ["the day's move is not known"]
    if move >= ACTIVE:
        return []
    ahead, behind = ('up', 'down') if r['side'] > 0 else ('down', 'up')
    return [f"the share was {'only '+ahead if move >= 0 else behind} {abs(100*move):.1f}% on the day; it needs to be {100*ACTIVE:g}% {ahead}"]


def opening(x, days):
    """First fifteen minutes' volume of each day, against the median of the `days` before it."""
    first = np.array([x.v[a:b][x.minute[a:b] < x.session.opens+15].sum() for a, b in zip(x.starts, x.ends)])
    usual = pd.Series(first).rolling(days, min_periods=5).median().shift(1).to_numpy()
    with np.errstate(divide='ignore', invalid='ignore'):
        return np.where(usual > 0, first/usual, np.nan)


def same_day(df, tf, kind, market=None, sessions=None):
    """Signals of the last `sessions` trading days. `market` is NIFTY on the same timeframe: a share is not traded against it."""
    x = chart(df, tf, kind)
    x.fake_group = 'index-day' if kind == 'index' else 'share-day'
    busy = opening(x, USUAL[tf])
    nifty = chart(market, tf, 'index') if market is not None else None
    found, waiting = [], []
    for k in range(max(1, len(x.days)-(sessions or len(x.days))), len(x.days)):
        last = k == len(x.days)-1
        done = not last or x.minute[-1]+x.session.step >= x.session.exit
        rows, kept, _ = rule.trades(x, x, k, tested(x, k, BACK[tf]), final=done, market=nifty, also=quiet)
        today = [dict(row(x, r), volume=money(busy[k]), strong=bool(busy[k] >= BUSY) if nifty is not None else None) for r in rows if not r.get('skip')]
        found += sorted(today+weak(x, rows, kept, int(x.ends[k]), done), key=lambda r: r['at'])
        if last:
            end = len(x.c)-1
            waiting = [dict(wait(x, r), blocked=rule.against(r, x, end, nifty)+quiet(r, x, end) if nifty is not None else [])
                       for r in kept if r['state'] == 'WAITING' and r['kind'] in rule.KINDS and x.minute[-1] < x.session.last_entry]
    return found, waiting


def weak(x, rows, kept, end, done):
    """The other retests of the day that held, each with the check it failed and followed on its own."""
    why = {(r['at'], r['side']): r.get('skip') for r in rows}
    held = [(r['fill'], end if r['trade']['open'] else r['trade']['exits'][-1]) for r in rows if r.get('trade')]
    out = []
    for r in kept:
        key = (r['at'], r['side'])
        if r['state'] != 'SIGNAL' or r['kind'] not in rule.KINDS or (key in why and not why[key]):
            continue
        i = r['at']+1
        ready = int(x.minute[r['at']])+x.session.step
        if ready >= x.session.exit:
            continue
        checks = why.get(key) or ([f"it came after {x.session.last_entry//60}:{x.session.last_entry % 60:02d}, late in the day"] if ready > x.session.last_entry else ['another signal was still open'] if any(a < i <= b for a, b in held) else [])
        why[key] = None                                          # One signal for one candle, even if several levels broke.
        if i >= end:
            if not done:
                out.append(row(x, dict(r, fill=None, trade=None), checks))
            continue
        gone = x.minute[i] != ready
        got = None if gone else rule.follow(x, r, i, float(x.o[i]), end, final=done)
        if got is None:
            out.append(row(x, dict(r, fill=None, trade=None, missed='is missing' if gone else 'opened beyond the stop'), checks))
            continue
        out.append(row(x, dict(r, fill=i, fill_price=float(x.o[i]), trade=got), checks))
    return out


def tested(x, k, days):
    from .traps import levels
    g = x.fifteen(int(x.starts[k]), 25*days)                     # Twenty-five fifteen-minute candles a day.
    return [t for t in levels(g) if t['touches'] >= 3] if len(g) >= 60 else []


# ---------------------------------------------------------------- signals held for days

def series(df, floor, step=0):
    """The whole chart as one long session."""
    o, h, l, c, v = (df[k].to_numpy(float) for k in ('open', 'high', 'low', 'close', 'volume'))
    line = lambda n: pd.Series(c).ewm(span=n, adjust=False).mean().to_numpy()
    usual = pd.Series(v).rolling(20, min_periods=10).median().shift(1).to_numpy()
    with np.errstate(divide='ignore', invalid='ignore'):
        rvol = np.where(usual > 0, v/usual, np.nan)
    size = atr(df).to_numpy(copy=True)
    size[:14] = np.nan
    return SimpleNamespace(o=o, h=h, l=l, c=c, v=v, atr=size, e20=line(20), e50=line(50), e60=line(50), e150=line(150), rvol=rvol, index=df.index,
                           minute=np.zeros(len(df), int), session=SimpleNamespace(floor=floor, step=step, exit=10**6, range_bars=0))


def swing(df, tf):
    """Breaks, traps and retests of confirmed swing highs and lows. One that comes while another is open is weak."""
    s = SWING[tf]
    x = series(df, s.floor, 60 if tf == '60m' else 0)
    x.fake_group = 'hour' if tf == '60m' else 'daily'
    end = len(x.c)
    if end < 60:
        return [], []
    sides = {up: rule.Side(x, up) for up in (True, False)}
    points = [p for p in pivots(x.h, x.l, s.n) if p[1]+1 < end and np.isfinite(x.atr[p[1]])]
    out = []
    for at, known, side, price in points:
        touches = 1+sum(q[2] == side and q[1] < known and known-q[0] <= s.age and abs(q[3]-price) <= .5*x.atr[known] for q in points)
        level = dict(price=price, names=['Swing high' if side > 0 else 'Swing low'], start=known+1, weight=touches)
        stop = min(end, known+1+s.age)
        for r in rule.walk(x, sides[side > 0], level, known+1, stop):
            if r['state'] == 'WAITING' and stop < end:
                continue                                         # The level had grown too old, nothing is pending.
            out.append(r)
    best = {}
    for r in out:                                                # Several levels broken by one move are one signal.
        if r['state'] != 'SIGNAL':
            continue
        key = (r['at'], r['side'])
        if key not in best or (rule.ORDER[r['kind']], -r['level']['weight']) < (rule.ORDER[best[key]['kind']], -best[key]['level']['weight']):
            best[key] = r
    found = []
    free = -1
    for (i, _), r in sorted(best.items()):
        plan = rule.plan(x, r, [])
        if plan is None:
            continue
        r = dict(r, **plan)
        checks = ['another signal was still open'] if i+1 < free else []
        if i+1 >= end:
            found.append(row(x, dict(r, fill=None, trade=None), checks))
            continue
        till = min(end, i+1+s.hold)
        got = follow(x, r, i+1, till, done=till == i+1+s.hold)
        if got is None:
            found.append(row(x, dict(r, fill=None, trade=None, missed='opened beyond the stop'), checks))
            continue
        found.append(row(x, dict(r, fill=i+1, fill_price=float(x.o[i+1]), trade=got), checks))
        if not checks:
            free = end+1 if got['open'] else got['exits'][-1]+1
    pending = {}
    for r in out:
        if r['state'] == 'WAITING':
            key = (r['broke'], r['kind'], r['side'])
            if key not in pending or r['level']['weight'] > pending[key]['level']['weight']:
                pending[key] = r
    return found, [wait(x, r) for r in pending.values()]


def follow(x, r, i, end, done):
    """The same exits as the day signals: half at target 1, the rest at target 2 or back at the entry, or when time is up."""
    return rule.follow(x, r, i, float(x.o[i]), end, final=done)


# ---------------------------------------------------------------- what the page shows

def stamp(x, i):
    return int(x.index[i].timestamp())


def known(x, i):
    """When the candle closed. A daily signal carries its date, an hourly one ends with the session."""
    step, start = x.session.step, x.index[i]
    return int(min(start+pd.Timedelta(minutes=step), start.normalize()+pd.Timedelta(hours=15, minutes=30)).timestamp()) if step else int(start.timestamp())


def money(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 2)


RESULT = {'STOPPED': 'Stopped', 'TARGET 2': 'Both targets reached', 'BACK TO ENTRY': 'Target 1, then back to entry'}


def fake(x, r):
    """The fake-breakout check of insights/fake_breakout.py, a mark beside the signal that never changes it."""
    from insights import fake_breakout as fb
    p = getattr(x, 'fake_check', None)
    if p is None:
        p = fb.prepare(x.o, x.h, x.l, x.c, x.v)
        try:
            x.fake_check = p
        except AttributeError:
            pass
    return fb.check(p, r['at'], r['broke'], r['side'], float(r['level']['price']), getattr(x, 'fake_group', 'share-day'))


def row(x, r, checks=()):
    i = r['at']
    sign = r['side']
    trade = r.get('trade')
    entry = r['fill_price'] if trade else r['entry']
    risk = sign*(entry-r['stop'])
    out = dict(side='BUY' if sign > 0 else 'SELL', kind=r['kind'], title=NAMES[r['kind']], time=stamp(x, i), known=known(x, i), level=money(r['level']['price']), names=r['level']['names'],
               broke_at=stamp(x, r['broke']), retest_at=None if r['touch'] is None else stamp(x, r['touch']), entry=money(entry), stop=money(r['stop']),
               t1=money(entry+sign*rule.T1*risk), t2=money(entry+sign*rule.T2*risk), risk_pct=round(100*risk/entry, 2), trend=bool(r['trend']), at=i, weak=list(checks),
               fake=fake(x, r))
    if r.get('missed'):
        return dict(out, state='MISSED', result='No entry, the next candle '+r['missed'], move_pct=None, r=None, exits=[])
    if not trade:
        return dict(out, state='NEW', result='Enter at the next candle', move_pct=None, r=None, exits=[])
    exits = trade['exits']
    late = 'Closed at the end of the day' if x.session.range_bars else 'Closed, time was up'
    if trade['open']:
        now = float(x.c[-1])
        return dict(out, state='OPEN', result='Target 1 reached, stop is now the entry price' if trade['half'] is not None else 'Open',
                    move_pct=round(100*sign*(now/entry-1), 2), r=round(sign*(now-entry)/risk, 2), exits=[stamp(x, j) for j in exits])
    return dict(out, state='CLOSED', result=RESULT.get(trade['why']) or (late if trade['half'] is None else 'Target 1, then '+late[0].lower()+late[1:]),
                move_pct=round(float(trade['split']*100*risk/entry), 2), r=round(float(trade['split']), 2), exits=[stamp(x, j) for j in exits])


def wait(x, r):
    return dict(side='BUY' if r['side'] > 0 else 'SELL', kind=r['kind'], title=NAMES[r['kind']], level=money(r['level']['price']), names=r['level']['names'],
                broke_at=stamp(x, r['broke']), stage=r.get('stage'), blocked=[])


def empty(tf, share, note=None):
    from . import signal_results as past
    from insights.fake_breakout_results import TEXT
    tested = past.TESTED.get(('share' if share else 'index', tf))
    return dict(version=VERSION, rows=[], waiting=[], tested=tested, off=tested['off'] if tested else None, note=note, held='same day' if tf in DAY else 'days', limit=None if tf in DAY else SWING[tf].hold,
                fake_check=TEXT)


def read(df, tf, share, market=None):
    """What Stock Research shows for one chart: the newest signals, what waits for a retest, and the measured results.
    `off` is the warning above them where the rule lost money."""
    out = empty(tf, share)
    if tf in DAY:
        rows, waiting = same_day(df, tf, 'share' if share else 'index', market if share else None, sessions=SHOWN[tf])
        if share and market is None:                             # Still given, but nobody can say whether the market is with them.
            for r in rows:
                r['weak'] = ['NIFTY could not be read, so the market was not checked']
    else:
        rows, waiting = swing(df, tf)
    seen = {}
    for w in waiting:                                            # Neighbouring levels broken together are one watch.
        seen.setdefault((w['side'], w['kind'], w['broke_at']), w)
    end = len(df)-1
    for r in rows:
        r['age'] = end-r.pop('at')
    return dict(out, rows=rows[-KEEP:][::-1], waiting=list(seen.values())[-6:])
