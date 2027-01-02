"""Do the seven pre-entry checks (entry_check.py) pick better option trades? NIFTY weekly options, 2024 to December 2026.

Written down on 30 December 2026 before any result was seen:
  Trades    the expiry tool's own past setups (expiry/study.py, already worked out and saved): an entry trigger, no gate against
            it, a premium stop and targets, the real option candles, brokerage, taxes and half a per cent spread. Expiry days
            are left out, as in the live tool. One trade at a time, two a day.
  Checks    1 direction, 2 option chain (ATM-4 to ATM+4, against yesterday and the last hour), 3 FII and PRO (the report known
            that morning), 4 price action, 6 volatility (India VIX of the day before and of the open; the option's IV and
            decay) and 7 risk plan are read with the live code. 5 (futures build-up) has no history at Dhan: not tested.
            So at most six can say YES.
  Compared  every setup; the setups with none of the checks against them; and those with at least 3, 4 and 5 YES as well. Each
            check on its own too, to see which of them help.
  Periods   EARLIER to 30 Nov 2025 decides how many YES to ask for; LATER is then read once. The same option trades were
            studied on both periods before, so LATER is not fresh.

30 December 2026, after EARLIER and before LATER was read: the option candles were repaired first (strike_oi_study.repair). On EARLIER
the setups with no check against them and at least 3 YES did best (+2.6% of the premium a trade, 335 trades, profit factor 1.17,
every setup -0.8%), so that is the rule read on LATER, with the setup's own stop and with the stop at most 15% away (stop_study.py).

LATER, read once: -2.0% a trade (183 trades, 21% won, profit factor 0.81): the rule failed. In both periods the setups the
volatility check was against lost most (-7.1%, 191 trades; -6.0%, 105 trades).

  python -m insights.expiry.entry_check_study build <folder of NSE participant files> <vix.npz>
  python -m insights.expiry.entry_check_study EARLIER | LATER
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, time
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import buildup as BU, entry_check as EC, study as Y

OUT = Y.HOME/'entry_checks.json'
_L = {}


def flows(folder, days, expiry):
    """trading day -> what FII and PRO had done by the evening before."""
    from insights import participant_trend as T
    from insights.participant_trend_study import load
    oi = load(folder)
    reports = sorted(oi)
    ends = sorted({e.isoformat() for e in expiry.values()})
    out = {}
    for d in days:
        known = [x for x in reports if x < d]
        past = [e for e in ends if e < d]
        if len(known) < 2 or not past or (pd.Timestamp(d)-pd.Timestamp(known[-1])).days > 6:
            continue
        start, last = past[-1], known[-1]
        if last > start and start in oi:
            out[d] = EC.flow_of(T.changes(oi[start], oi[last]), f'Since the expiry of {start}', last)
        elif last == start:
            out[d] = EC.flow_of(T.changes(oi[known[-2]], oi[last]), 'Futures only', last, futures_only=True)
    return out


def chain_sides():
    """(day, bar) -> the live board's side from the option candles, for each day with the one before it."""
    from insights.expiry import buildup_study as BS
    pan = BS.panels()
    days, out = sorted(pan), {}
    for a, b in zip(days, days[1:]):
        prev, x = BS.previous(pan[a]), pan[b]
        for i in range(5, 63, 3):
            legs = BS.legs_at(x, i, 'day', prev)
            if not legs:
                continue
            day = BU.window(legs, 'yesterday')
            hl = BS.legs_at(x, i, 'hour', None)
            hour = BU.window(hl, 'an hour ago') if hl else None
            if not day:
                continue
            p, q = day['side'], hour['side'] if hour else None
            side = p if p != 'NEUTRAL' and q in (None, 'NEUTRAL', p) else q if p == 'NEUTRAL' and q in ('BULLISH', 'BEARISH') else 'SIDEWAYS' if p == 'NEUTRAL' else 'MIXED'
            out[f'{b.date()} {i}'] = side
    return out


def _start(extra):
    Y._init()
    _L.update(extra)


def _day(job):
    """The states of the checks for every saved setup of one day."""
    from insights.expiry import chain as CH, price as PR
    day, cands = job
    out, seen = [], {}
    exp = datetime.fromisoformat(day).date()
    exp = Y._G['expiry'].get(exp)
    for c in cands:
        t = pd.Timestamp(c['t'])
        if c['t'] not in seen:
            P = PR.analyse(Y._raw(t), None, t.to_pydatetime(), 555, True)
            years = max((datetime.combine(exp, time(15, 30), IST)-t.to_pydatetime()).total_seconds(), 600)/(365*86400)
            tab = CH.table(Y._legs(t, P['price']), P['price'], years) if P.get('available') else dict(rows=[])
            seen[c['t']] = (P, tab, years)
        P, tab, years = seen[c['t']]
        s = 1 if c['side'] == 'CE' else -1
        row = next((r for r in tab['rows'] if r['strike'] == c['strike']), None) or {}
        leg = row.get(c['side'].lower()) or {}
        side = _L['chain'].get(f"{day} {(t.hour*60+t.minute-555)//5-1}")
        built = dict(available=side is not None, side=side)
        rr = (c['targets'][1]-c['entry'])/max(.05, c['entry']-c['stop'])
        rows = [EC.direction(P.get('regimes'), s), EC.chain(built, s), EC.participants(_L['flow'].get(day), s), EC.price_action(P.get('smc5'), P.get('smc15'), s),
                EC.volatility(_L['vix'].get(day), None, leg, years*365, s), dict(name=EC.NAMES[6], state=EC.YES if rr >= 1.5 else EC.NO, text='')]
        out.append(dict(c, states=[r['state'] for r in rows]))
    return out


def build(folder, vix):
    Y._init()
    days = [d.isoformat() for d in sorted(Y._G['expiry'])]
    z = np.load(vix)
    vd, vo, vc = z['day'].astype(str), z['open'], z['close']
    views = {}
    for d in days:
        i = int(np.searchsorted(vd, d))
        if i > 60 and i < len(vd) and vd[i] == d:
            views[d] = EC.vix_view(list(vc[:i]), float(vo[i]))
    extra = dict(flow=flows(folder, days, Y._G['expiry']), vix=views, chain=chain_sides())
    print('days', len(days), 'with FII/PRO', len(extra['flow']), 'VIX', len(views), 'chain readings', len(extra['chain']), flush=True)
    jobs = {}
    for name in ('EARLIER', 'LATER'):
        for c in json.loads((Y.HOME/f'{name}_candidates.json').read_text('utf-8')):
            if c['trigger'] and not c['gates'] and not c['expiry_day']:
                jobs.setdefault(c['t'][:10], []).append(c)
    got = []
    with ProcessPoolExecutor(2, initializer=_start, initargs=(extra,)) as pool:
        for i, r in enumerate(pool.map(_day, sorted(jobs.items()), chunksize=4)):
            got += r
            if i % 100 == 99:
                print(i+1, 'of', len(jobs), 'days', flush=True)
    OUT.write_text(json.dumps(got), 'utf-8')
    print(len(got), 'setups')


def result(period, rows):
    Y._G or Y._init()
    ce, pe = Y.by_day(Y._G['ce']), Y.by_day(Y._G['pe'])
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[period]
    mine = [c for c in rows if lo <= c['t'][:10] <= hi]
    v = dict(cut=0, need_trigger=True)
    yes = lambda c: sum(x == EC.YES for x in c['states'])
    clean = lambda c: EC.NO not in c['states']
    groups = {'every setup': lambda c: True, 'none against': clean, **{f'none against, {k}+ YES': (lambda c, k=k: clean(c) and yes(c) >= k) for k in (3, 4, 5)}}
    names = [EC.NAMES[i] for i in (0, 1, 2, 3, 5, 6)]
    for i, n in enumerate(names):
        groups[f'{n}: YES'] = lambda c, i=i: c['states'][i] == EC.YES
        groups[f'{n}: NO'] = lambda c, i=i: c['states'][i] == EC.NO
    out = []
    for name, on in groups.items():
        r = Y.stats(Y.play([c for c in mine if on(c)], v, ce, pe), (lo, hi), v)
        out.append(dict(group=name, trades=r['trades'], won=r.get('win_rate'), pf=r.get('profit_factor'), avg=r.get('expectancy')))
    return pd.DataFrame(out)


def chosen(period, rows, need=3, caps=(None, .20, .15, .10, .08)):
    """The chosen rule with each stop: trades, % won, average, its 95% range (a week is one draw) and profit factor."""
    from insights.expiry import stop_study as SS
    Y._G or Y._init()
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[period]
    path, out = SS.paths(), []
    for name, on in (('every setup', lambda c: True), (f'none against, {need}+ YES', lambda c: EC.NO not in c['states'] and sum(x == EC.YES for x in c['states']) >= need)):
        mine = [c for c in rows if lo <= c['t'][:10] <= hi and on(c)]
        for cap in caps:
            r = pd.DataFrame(SS.replay(mine, path, cap, False), columns=['day', 'pct', 'risk', 'why'])
            g = r.groupby(pd.to_datetime(r.day).dt.to_period('W')).pct.agg(['sum', 'size'])
            half = 1.96*np.sqrt(((g['sum']-r.pct.mean()*g['size'])**2).sum())/len(r)
            out.append(dict(group=name, stop='own' if cap is None else f'{100*cap:.0f}%', trades=len(r), won=round(100*(r.pct > 0).mean()), avg=round(r.pct.mean(), 2), low=round(r.pct.mean()-half, 2),
                            high=round(r.pct.mean()+half, 2), pf=round(r.pct[r.pct > 0].sum()/-r.pct[r.pct < 0].sum(), 2)))
    return pd.DataFrame(out)


if __name__ == '__main__':
    if sys.argv[1] == 'build':
        build(sys.argv[2], sys.argv[3])
    else:
        print(result(sys.argv[1], json.loads(OUT.read_text('utf-8'))).to_string(index=False))
        print(chosen(sys.argv[1], json.loads(OUT.read_text('utf-8'))).to_string(index=False))
