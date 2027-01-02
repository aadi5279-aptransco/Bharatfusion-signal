"""Is an option trade better when every tool of Index Options points the same way? NIFTY weekly options, January 2024 to December 2026.

Written down on 1 January 2027 before any result was seen (the user: "for the selected instrument provide entry, SL1, SL2 and three targets, no false
signals, only after pure analysis").
  Trades    the expiry tool's saved past setups (study.py), as in entry_check_study.py: an entry trigger, no gate against it, not an expiry day,
            the real option candles (repaired), brokerage, taxes and half a per cent spread; one trade at a time, two a day.
  Tools     expiry    the setup itself, with its score of the parts that have a history
            strike    the strike reading at the money at that moment with the live weights (the Technical Analysis part has no history)
            held      the strike reading on the same side for the last three five-minute candles as well
            smart     the call and put buildup on the same side
            checks    none of the six testable checks against it, three or more for it
  Exits     one     the stop at most 15% of the option price away (stops.py), stop to the entry after T1 and to T1 after T2, out at T3 or 15:15
            two     SL1 at most 15%: half out; SL2 at most 25%: the rest; at T1 half of what is left, at T2 half again, the rest at T3
  Periods   EARLIER to 30 November 2025 chooses the group and the exit; LATER is read once. The same trades were studied on both before, so
            LATER is not fresh.

RESULT, 1 January 2027, per cent of the premium a trade after costs (trades, profit factor); LATER read once:
                                         EARLIER                                LATER
    out at SL1 with everything / two stops
    expiry tool alone                    -0.05 (643, 1.00) / -1.25             -0.78 (344, 0.92) / -2.36
    strike reading                       -2.47 (349, 0.77) / -3.66             +0.80 (184, 1.07) / -1.64
    smart money                          -0.66 (540, 0.93) / -1.53             -1.41 (275, 0.87) / -2.07
    checks                               +3.25 (353, 1.36) / +0.47             -2.50 (190, 0.75) / -2.86
    strike + smart + checks              +1.67 (153, 1.17) / +0.13             +0.61 (100, 1.06) / -1.08
    strike held + smart + checks         +1.06 (128, 1.12) / +0.87             +2.59 (81, 1.27) / -0.09
  (Two stops: since the live check of that day SL2 is at least 1.3 times as far as SL1; on EARLIER the last line is then +0.80 instead of +0.87.)
  Close stops (1 January 2027, after live Crude Oil showed a stop 2.8% away). Setups of the expiry tool alone whose own stop is closer than 8%: -3.45% (22) on
  EARLIER, -0.99% (22) on LATER; between 8 and 15%: -2.33% (190) and -7.64% (109); 15% or more: +1.13% (431) and +2.75% (213). A wider stop for the close ones did
  not help. agree.ROOM asks for 8%: it takes nothing from the calls in the signal times (none had a closer one). Asking for 15% made those calls worse on EARLIER
  (+3.12%, 35 trades, against +4.63%, 47) and better only on LATER, so it is not used.
  No tool is good on its own in both periods; all of them together were above zero in both, with everything out at SL1. That is the rule of agree.py. The 95%
  ranges include zero (-3.6 to +5.7 and -6.0 to +11.1), so it is a lead, not proof. By time of day: timing_study.py.

  python -m insights.expiry.agree_study build
  python -m insights.expiry.agree_study EARLIER | LATER
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import numpy as np
import pandas as pd

from insights.expiry import entry_check as EC, stops as ST, study as Y
from insights.expiry.agree import ROOM
from insights.technical import option_math as OM, strike_oi as SO, strike_oi_study as W

OUT = Y.HOME/'agree_readings.json'
_D = {}
LIVE = W.VARIANTS[0]


def _start():
    d = W.load()
    _D.update(ce=d['CALL'], pe=d['PUT'], days=sorted(set(d['CALL'].index.date)))


def _day(job):
    """{minute: side of the strike reading} for the minutes wanted on one day and the two candles before each."""
    day, minutes = job
    day = date.fromisoformat(day)
    i = _D['days'].index(day) if day in _D['days'] else 0
    if not i:
        return day.isoformat(), {}
    prev = _D['days'][i-1]
    since = min(prev, day-timedelta(days=8))
    ce, pe = W.recent_rows(_D['ce'], since, day), W.recent_rows(_D['pe'], since, day)
    a, b = ce[ce.index.date == prev], pe[pe.index.date == prev]
    a, b = a[a.index == a.index.max()], b[b.index == b.index.max()]
    if not len(a) or not len(b):
        return day.isoformat(), {}
    spot = float(a.spot.iloc[0])
    k0 = round(spot/50)*50
    if (a[a.strike == k0].close.sum()+b[b.strike == k0].close.sum())/spot < .002:      # a new contract since yesterday
        return day.isoformat(), {}
    closes = {}
    for k in set(a.strike) & set(b.strike):
        x, y = a[a.strike == k].iloc[0], b[b.strike == k].iloc[0]
        closes[float(k)] = ((float(x.close), float(x.oi)), (float(y.close), float(y.oi)))
    want = {m-5*s for m in minutes for s in range(3)}
    real, W.pd.date_range = W.pd.date_range, lambda *x, **y: [t for t in real(*x, **y) if t.hour*60+t.minute in want]
    try:
        got = W.day_signals(day, ce, pe, closes)
    finally:
        W.pd.date_range = real
    return day.isoformat(), {t.hour*60+t.minute: W.decide(parts, LIVE) for t, k, parts, *_ in got}


def build():
    rows = json.loads((Y.HOME/'entry_checks.json').read_text('utf-8'))
    jobs = {}
    for c in rows:
        jobs.setdefault(c['t'][:10], set()).add(int(c['t'][11:13])*60+int(c['t'][14:16]))
    out = {}
    with ProcessPoolExecutor(4, initializer=_start) as pool:
        for i, (d, got) in enumerate(pool.map(_day, [(d, sorted(m)) for d, m in sorted(jobs.items())], chunksize=8)):
            out[d] = got
            if i % 150 == 149:
                print(i+1, 'of', len(jobs), flush=True)
    OUT.write_text(json.dumps(out), 'utf-8')
    print(len(out), 'days')


def walk_two(o, h, l, c, minute, e, sl1, sl2, t):
    """(result as a multiple of the entry, candles held): half out at SL1, all at SL2; half of the rest at T1 and at T2, the rest at T3."""
    left, got, stage, half, stop = 1., 0., 0, False, sl2
    for i in range(len(o)):
        if minute[i] >= 915:
            return (got+left*o[i])/e, i
        if stage == 0 and not half and l[i] <= sl1:
            half = True
            got += .5*(min(o[i], sl1) if i else sl1)
            left = .5
        if l[i] <= stop:
            return (got+left*(min(o[i], stop) if i else stop))/e, i
        while stage < 3 and h[i] >= t[stage]:
            stage += 1
            part = left if stage == 3 else left/2
            got += part*t[stage-1]
            left -= part
            if stage == 3:
                return got/e, i
            stop = e if stage == 1 else t[0]
    return (got+left*c[-1])/e, len(o)-1


def replay(cands, path, two):
    from insights.expiry.stop_study import walk
    out, day, busy, n = [], None, -1, 0
    for c in cands:
        d, m = c['t'][:10], int(c['t'][11:13])*60+int(c['t'][14:16])
        if d != day:
            day, busy, n = d, -1, 0
        got = path.get((d, float(c['strike']), c['side']))
        if n >= Y.MAX_PER_DAY or m < busy or got is None:
            continue
        t, o, h, l, cl = got
        i = int(np.searchsorted(t, m))
        if i >= len(t) or not c['stop'] < o[i] < c['targets'][0]:
            continue
        fill = o[i]
        sl1, sl2 = ST.pair(fill, c['stop'])
        if two:
            x, held = walk_two(o[i:], h[i:], l[i:], cl[i:], t[i:], fill, sl1, sl2, c['targets'])
        else:
            px, held, _ = walk(o[i:], h[i:], l[i:], cl[i:], t[i:], fill, max(c['stop'], .85*fill), c['targets'])
            x = px/fill
        cost = OM.round_cost(fill, c['lot'], 'NSE', .005*fill)/(fill*c['lot'])
        out.append((d, 100*(x-1-cost)))
        n += 1
        busy = t[i+held]+5
    return out


def groups(read):
    at = lambda c, back=0: read.get(c['t'][:10], {}).get(str(int(c['t'][11:13])*60+int(c['t'][14:16])-5*back))
    strike = lambda c: at(c) == c['side']
    held = lambda c: all(at(c, k) == c['side'] for k in range(3))
    smart = lambda c: c['states'][1] == EC.YES
    checks = lambda c: EC.NO not in c['states'] and sum(x == EC.YES for x in c['states']) >= 3
    score = lambda c: c['score'] >= 65
    room = lambda c: c['entry'] > 0 and (c['entry']-c['stop'])/c['entry'] >= ROOM
    return {'expiry tool alone': lambda c: True, 'score 65+': score, 'strike': strike, 'strike held': held, 'smart money': smart, 'checks': checks,
            'strike + smart': lambda c: strike(c) and smart(c), 'strike + checks': lambda c: strike(c) and checks(c), 'smart + checks': lambda c: smart(c) and checks(c),
            'strike + smart + checks': lambda c: strike(c) and smart(c) and checks(c), 'strike held + smart + checks': lambda c: held(c) and smart(c) and checks(c),
            'expiry tool alone, room': room, 'expiry tool alone, close stop': lambda c: not room(c), 'all agree, room': lambda c: held(c) and smart(c) and checks(c) and room(c),
            'all agree, close stop': lambda c: held(c) and smart(c) and checks(c) and not room(c),
            'all four, score 65+': lambda c: strike(c) and smart(c) and checks(c) and score(c)}


def table(period, window=None, only=None):
    """window: entries between these minutes of the day only."""
    from insights.expiry import stop_study as SS
    Y._G or Y._init()
    rows = json.loads((Y.HOME/'entry_checks.json').read_text('utf-8'))
    read = json.loads(OUT.read_text('utf-8'))
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[period]
    path, out = SS.paths(), []
    for name, on in groups(read).items():
        if only and not any(w in name for w in only):
            continue
        mine = [c for c in rows if lo <= c['t'][:10] <= hi and on(c) and (window is None or window[0] <= int(c['t'][11:13])*60+int(c['t'][14:16]) < window[1])]
        for two in (False, True):
            r = pd.DataFrame(replay(mine, path, two), columns=['day', 'pct'])
            if len(r) < 5:
                out.append(dict(group=name, exit='two stops' if two else 'one stop', trades=len(r)))
                continue
            g = r.groupby(pd.to_datetime(r.day).dt.to_period('W')).pct.agg(['sum', 'size'])
            half = 1.96*np.sqrt(((g['sum']-r.pct.mean()*g['size'])**2).sum())/len(r)
            out.append(dict(group=name, exit='two stops' if two else 'one stop', trades=len(r), won=round(100*(r.pct > 0).mean()), avg=round(r.pct.mean(), 2), low=round(r.pct.mean()-half, 2),
                            high=round(r.pct.mean()+half, 2), pf=round(r.pct[r.pct > 0].sum()/-r.pct[r.pct < 0].sum(), 2)))
    return pd.DataFrame(out)


if __name__ == '__main__':
    if sys.argv[1] == 'build':
        build()
    else:
        pd.set_option('display.width', 200)
        print(table(sys.argv[1], *(((585, 645), ('all agree', 'strike held + smart')) if sys.argv[2:] == ['signals'] else ())).to_string(index=False))
