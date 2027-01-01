"""Does the Institutional Expiry Intelligence (intel.py) pick option trades that make money? NIFTY weekly options, January 2024 to December 2026.

Written down on 1 January 2027 before any result was seen.
  What       the live code itself (intel.read), every fifteen minutes from 09:45 to 14:45, on what was known at that moment: index candles, the option prices, open
             interest and IV of the strikes within four of the money (Dhan's expired options, repaired: strike_oi_study), yesterday's close of the same contract,
             the day's earlier readings. Volume: the contracts traded in these options, because past futures have no history at Dhan.
  Missing    futures open interest, India VIX, breadth of the index members, the order book: named as missing, left out of their engine as in the live tool.
  Trade      the option intel.read chose (or the one at the money), bought at the next candle's open below target 1; out at SL1 with everything (at most 15%), the stop
             at the entry after target 1 and at target 1 after target 2, out at target 3 or 15:15; brokerage, taxes and half a per cent for the spread; one trade at a
             time, two a day.
  Variants   score 60, 65, 70, 75, 80 x core steps 0, 3, 4, 5 x the strike by quality or at the money: 40. All gates on but two that are looked at separately:
             expiry day and the quiet time.
  Choice     EARLIER (to 30 November 2025), days that are not expiry days: the best average of those with 60 trades or more. It counts as good with a profit factor of
             1.1 or more. LATER (from December 2025) is then read once for the choice and for the guide's own numbers (70 points, 5 steps). LATER was used for other
             option rules before, so it is not fresh.
  Expiry     the same two rules on expiry days, which the guide is about and the app does not trade since 18 December 2026.

EARLIER, 1 January 2027 (9,870 readings, per cent of the premium a trade after costs), before LATER was worked out:
  Every one of the 40 variants lost. Best with 60 trades or more: 60 points, 4 steps, the strike at the money, -0.95% (386 trades, profit factor 0.91). The guide's own 70
  points and 5 steps: -2.06% (221, 0.82); with 80 points -3.75% (159, 0.68). A higher score did worse, and so did each step of the core chain when it said YES
  (positioning -2.8 against -2.6, sweep -2.5 against -1.9, volume -3.0 against -1.5, the option's answer -2.7 against -1.5): when everything has confirmed, the move has
  mostly run and the option is dear. On expiry days: 70 points and 5 steps -3.57% (51, 0.79), 60 points -5.31% (100).
  Repairs tried on EARLIER only: buying 5, 8 or 12% cheaper within half an hour was worse (-2.8 to -7.2%); only the index's signal time (09:45 to 10:45) brought it to zero
  (70 points, 4 steps: +0.20%, 112 trades, 1.02); the plan of the four tools (agree.py) in the signal time made +4.63% (47, 1.58), and those of its trades with 70 points or more
  here +5.29% (35, 1.55).
To be read once on LATER, decided now: (1) the best of the 40, (2) the guide's 70 points and 5 steps, (3) 70 points and 4 steps in the signal time, (4) the four tools with 70 points
or more in the signal time, (5) the four tools alone there, and (2) on expiry days.

LATER, read once on 1 January 2027 (EARLIER in brackets; per cent of the premium a trade, trades, profit factor):
  (1) best of the 40                         +1.59% (196, 1.16)   (-0.95%, 386, 0.91)
  (2) the guide: 70 points, 5 steps          +3.83% (118, 1.42)   (-2.06%, 221, 0.82)
  (3) 70 points, 4 steps, 09:45 to 10:45     +2.13% (57, 1.21)    (+0.20%, 112, 1.02)
  (4) four tools with 70 points, 09:45-10:45 +6.76% (21, 1.90)    (+5.29%, 35, 1.55)
  (5) four tools alone, 09:45 to 10:45       +9.46% (27, 2.26)    (+4.63%, 47, 1.58)
      the guide on expiry days              -13.26% (29, 0.21)    (-3.57%, 51, 0.79)
  The guide's rules alone lost in one period and made money in the other: not reliable, and not good enough on EARLIER by the rule written down above. Above zero in both
  are only the trades that the plan of the four tools confirms as well; the 95% ranges still include zero. On expiry days the loss of LATER is beyond chance (-21 to -5%).
What the live tool does with it: a CE or PE on an index needs the guide's candidate AND the confirmed plan (intel.settle). Steps: four of six; on EARLIER four did better than
  five in the signal time (+0.20 against -0.06%) and with the plan and all gates (+9.7%, 23 trades, against +6.7%, 17). No option is bought on expiry day. Shares: not tested.

  python -m insights.expiry.intel_study build EARLIER | LATER
  python -m insights.expiry.intel_study EARLIER | LATER
"""
from __future__ import annotations

import json
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, time

import numpy as np
import pandas as pd

from insights.config import IST
from insights.expiry import buildup as BU, chain as CH, diverge as DIV, intel as IN, price as PR, radar as RD, study as Y, traps as TR
from insights.technical import option_math as OM

CUTS, STEPS = (60, 65, 70, 75, 80), (0, 3, 4, 5)
LAST = time(14, 45)
SIGNALS = (585, 645)                     # the index's signal time (timing.py)
APART = ('Expiry day', 'Quiet time')
_X = {}


def _start():
    Y._init()
    idx, ce, pe = Y._G['idx'], Y._G['ce'], Y._G['pe']
    vol = ce.groupby(level=0).volume.sum().add(pe.groupby(level=0).volume.sum(), fill_value=0)
    _X['idx'] = idx.assign(volume=vol.reindex(idx.index).fillna(0.))
    _X['days'] = {s: {d: g for d, g in f.groupby(f.index.date)} for s, f in (('CE', ce), ('PE', pe))}
    iv = ce[(ce.strike-ce.spot).abs() <= 25].iv
    last = iv[iv > 0].groupby(iv[iv > 0].index.date).last()
    _X['iv'] = (list(last.index), last.to_numpy(float))
    _X['order'] = sorted(Y._G['expiry'])


def _snaps(day):
    """{candle start: {strike: {side: candle}}} of one day."""
    out = {}
    for side in ('CE', 'PE'):
        f = _X['days'][side].get(day)
        if f is None:
            return {}
        cols = [f[k].to_numpy(float) for k in ('strike', 'close', 'oi', 'volume', 'iv')]
        total = {}
        for t, k, c, oi, v, iv in zip(f.index, *cols):
            total[k] = total.get(k, 0.)+v
            out.setdefault(t, {}).setdefault(k, {})[side] = (c, oi, total[k], iv if iv > 0 else None)
    return {t: {k: x for k, x in rows.items() if len(x) == 2} for t, rows in out.items()}


def _yesterday(day):
    """{(side, strike): (close, oi)} of the same contract at the last close, or {} after an expiry."""
    i = _X['order'].index(day)
    if not i or Y._G['expiry'][_X['order'][i-1]] != Y._G['expiry'][day]:
        return {}
    got = {}
    for side in ('CE', 'PE'):
        f = _X['days'][side].get(_X['order'][i-1])
        if f is not None:
            for k, g in f.groupby('strike'):
                got[side, float(k)] = (float(g.close.iloc[-1]), float(g.oi.iloc[-1]))
    return got


def _compact(rows):
    return [[k, x['CE'][1], x['PE'][1], x['CE'][0], x['PE'][0], x['CE'][2], x['PE'][2], x['CE'][3], x['PE'][3]] for k, x in sorted(rows.items())]


def _raw(t):
    raw = Y._raw(t)
    f = _X['idx']
    w = f[(f.index < t) & (f.index >= t-pd.Timedelta(days=12))]
    from insights.technical import data as DA
    return raw, {'5m': w, '15m': DA.bucket(w, 15, t.to_pydatetime(), 555, 930)}


def _levels(x):
    lv = x.get('levels')
    return None if not lv else dict(strike=x['contract']['strike'], entry=lv['entry'], stop=lv.get('chart_stop', lv['stop']), targets=lv['targets'], trigger=lv['trigger'])


def day_readings(day):
    if not _X:
        _start()
    exp, snaps, old, out = Y._G['expiry'].get(day), _snaps(day), _yesterday(day), []
    if exp is None or not snaps:
        return out
    fut, first = dict(available=False, reason='No futures OI history'), None
    order = sorted(snaps)
    for t in pd.date_range(datetime.combine(day, time(9, 45), IST), datetime.combine(day, LAST, IST), freq='15min'):
        known = [x for x in order if x < t]
        if len(known) < 4:
            continue
        raw, vol = _raw(t)
        if raw['5m'] is None or len(raw['5m']) < 60 or raw['5m'].index[-1].date() != day:
            continue
        P = PR.analyse(raw, vol, t.to_pydatetime(), 555, True)
        if not P.get('available'):
            continue
        spot, years = P['price'], max((datetime.combine(exp, time(15, 30), IST)-t.to_pydatetime()).total_seconds(), 600)/(365*86400)
        rows = {}
        for k, x in snaps[known[-1]].items():
            for side in ('CE', 'PE'):
                c, oi, v, iv = x[side]
                was = old.get((side, k))
                rows.setdefault(k, {})[side] = dict(security_id=f'{side}{int(k)}', last_price=c, previous_close_price=was and was[0], oi=oi, previous_oi=was and was[1], volume=v,
                                                    top_bid_price=round(c*.9975, 2), top_ask_price=round(c*1.0025, 2), implied_volatility=iv)
        if len(rows) < 5:
            continue
        tab = CH.table(rows, spot, years)
        walls, atm, pc = CH.walls(tab['rows'], spot, tab['step']), CH.atm_view(tab, spot, years), CH.pcr(tab['rows'], tab['atm'], tab['step'])
        # A reading is named by the moment it was known: the close of its candle.
        past = [dict(ts=x.timestamp()+300, spot=float(_X['idx'].close.get(x, np.nan)), rows=_compact(snaps[x])) for x in known]
        now_rows = past[-1]['rows']
        if first is None:
            f0 = past[1]
            first = dict(straddle=None, spot=f0['spot'], time='09:25', rows=f0['rows'])
            at = min(f0['rows'], key=lambda r: abs(r[0]-f0['spot']))
            first['straddle'] = at[3]+at[4]
        s0, r0 = CH.snapshot_walls(first['rows'], first['spot'])
        s1, r1 = (walls.get('support') or {}).get('strike'), (walls.get('resistance') or {}).get('strike')
        ce0, pe0 = sum(r[1] for r in first['rows']), sum(r[2] for r in first['rows'])
        mg = dict(support_shift=(s1-s0) if s0 and s1 else None, resistance_shift=(r1-r0) if r0 and r1 else None, pcr_from=round(pe0/ce0, 3) if ce0 else None, text='the walls moved')
        days, ivs = _X['iv']
        i = int(np.searchsorted(np.array(days, dtype='datetime64[D]'), np.datetime64(day)))
        hist = ivs[max(0, i-252):i]
        rank = dict(percentile=round(100*float((hist <= atm['iv']).mean()), 1) if len(hist) >= 20 and atm.get('iv') else None)
        ch = dict(table=tab, walls=walls, pcr=dict(pc, previous=pc.get('previous') if old else None), bias=CH.bias(tab['rows'], tab['atm'], tab['step']), atm=atm, gamma={}, iv_rank=rank,
                  migration=mg, pinning=CH.pinning(tab, spot, years*365))
        hour = next((x for x in reversed(past) if past[-1]['ts']-x['ts'] >= 3300), past[0])
        try:
            built = BU.guide(tab, walls, spot, now_rows, hour['rows'], 'an hour ago', expiry_day=exp == day, live=True)
        except Exception:
            built = {}
        if not built.get('available'):
            legs = BU._legs_from_snaps(now_rows, hour['rows'], tab['atm'], tab['step'])
            built = dict(hour=BU.window(legs, 'an hour ago') if legs else None)
        V = P['frames']['V']
        radar = RD.scan(P, fut, ch, V)
        vol5 = V.get('5m', {}).get('f') if V else vol['5m']
        xt = TR.find(P['frames']['A']['5m']['f'], t, levels=P['levels'], vol=vol['5m'], walls=dict(call=r1, put=s1), straddle=atm.get('straddle'), first=first)
        ctx = dict(name='NIFTY', kind='index', now=t.to_pydatetime(), live=True, spot=spot, opt_spot=spot, years=years, lot=_lot(day), exchange='NSE', expiry=exp.isoformat(),
                   expiries=[], expiry_day=exp == day, data=dict(chain_fresh=True, candles_fresh=True), past=past, vol=vol5 if vol5 is not None else vol['5m'], breadth=None, vix=None, event=None, close=930)
        best = IN.read(P, ch, fut, radar, {}, xt, built, ctx)
        flat = IN.read(P, ch, fut, radar, {}, xt, built, dict(ctx, at_the_money=True))
        if not best.get('available'):
            continue
        out.append(dict(t=t.isoformat(), side=best['side'], score=best['scores'][best['side']], other=min(best['scores'].values()), steps=best['steps'][best['side']],
                        core=[x['state'] for x in best['core']], regime=best['regime']['name'], expiry_day=exp == day, lot=ctx['lot'],
                        engines={x['key']: x[best['side']]['points'] for x in best['engines']}, gates=best['gates'], best=_levels(best),
                        atm=_levels(flat) if flat['side'] == best['side'] else None, flat_gates=flat['gates']))
    return out


def _lot(day):
    from insights.technical import strike_oi_study as ST
    return ST.lot_on(day)


def build(name, workers=9):
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[name]
    Y._init()
    days, t0, out = [d for d in sorted(Y._G['expiry']) if lo <= d.isoformat() <= hi], clock.time(), []
    with ProcessPoolExecutor(workers, initializer=_start) as pool:
        for i, got in enumerate(pool.map(day_readings, days, chunksize=3)):
            out += got
            if i % 60 == 59:
                print(f'{i+1} of {len(days)} days, {len(out)} readings, {clock.time()-t0:.0f} s', flush=True)
    (Y.HOME/f'intel_{name}.json').write_text(json.dumps(out), 'utf-8')
    print(len(out), 'readings', round(clock.time()-t0), 's')


def replay(cands, path):
    from insights.expiry.stop_study import walk
    out, day, busy, n = [], None, -1, 0
    for c, lv in cands:
        d, m = c['t'][:10], int(c['t'][11:13])*60+int(c['t'][14:16])
        if d != day:
            day, busy, n = d, -1, 0
        got = path.get((d, float(lv['strike']), c['side']))
        if n >= Y.MAX_PER_DAY or m < busy or got is None:
            continue
        t, o, h, l, cl = got
        i = int(np.searchsorted(t, m))
        if i >= len(t) or not lv['stop'] < o[i] < lv['targets'][0]:
            continue
        px, held, why = walk(o[i:], h[i:], l[i:], cl[i:], t[i:], o[i], max(lv['stop'], .85*o[i]), lv['targets'])
        out.append(dict(day=d, minute=m, side=c['side'], regime=c['regime'], why=why, pct=100*(px/o[i]-1-OM.round_cost(o[i], c['lot'], 'NSE', .005*o[i])/(o[i]*c['lot']))))
        n += 1
        busy = t[i+held]+5
    return pd.DataFrame(out, columns=['day', 'minute', 'side', 'regime', 'why', 'pct'])


def stats(r):
    if len(r) < 5:
        return dict(trades=len(r))
    g = r.groupby(pd.to_datetime(r.day).dt.to_period('W')).pct.agg(['sum', 'size'])
    half = 1.96*np.sqrt(((g['sum']-r.pct.mean()*g['size'])**2).sum())/len(r)
    lost, curve = -r.pct[r.pct < 0].sum(), r.pct.cumsum()
    return dict(trades=len(r), won=round(100*(r.pct > 0).mean()), avg=round(r.pct.mean(), 2), low=round(r.pct.mean()-half, 2), high=round(r.pct.mean()+half, 2),
                pf=round(r.pct[r.pct > 0].sum()/lost, 2) if lost else None, drawdown=round((curve.cummax()-curve).max()))


def picks(rows, cut, steps, strike='best', expiry=False, window=None):
    """The readings a rule would buy, with the levels to trade."""
    out = []
    for c in rows:
        m = int(c['t'][11:13])*60+int(c['t'][14:16])
        lv, gates = (c['best'], c['gates']) if strike == 'best' else (c['atm'], c['flat_gates'])
        if c['expiry_day'] != expiry or c['score'] < cut or c['steps'] < steps or not lv or any(not g.startswith(APART) for g in gates) or window and not window[0] <= m < window[1]:
            continue
        out.append((c, lv))
    return out


def table(name):
    from insights.expiry import stop_study as SS
    Y._G or Y._init()
    rows, path, out = json.loads((Y.HOME/f'intel_{name}.json').read_text('utf-8')), SS.paths(), []
    for strike in ('best', 'atm'):
        for cut in CUTS:
            for k in STEPS:
                out.append(dict(strike=strike, cut=cut, steps=k, **stats(replay(picks(rows, cut, k, strike), path))))
    return pd.DataFrame(out), rows, path


def parts(r):
    """One line for each group of trades: side, regime and time of day."""
    hour = r.minute//60
    return {**{k: stats(g) for k, g in r.groupby('side')}, **{k: stats(g) for k, g in r.groupby('regime')}, **{f'{h:02d}:00': stats(g) for h, g in r.groupby(hour)}}


def with_tools(name, cut, window=SIGNALS):
    """The trades of the four-tool plan (agree_study.py) whose side has at least `cut` points here; cut 0: all of them."""
    from insights.expiry import agree_study as A, stop_study as SS
    Y._G or Y._init()
    mine = {c['t']: c for c in json.loads((Y.HOME/f'intel_{name}.json').read_text('utf-8'))}
    lo, hi = dict(EARLIER=Y.EARLIER, LATER=Y.LATER)[name]
    on = A.groups(json.loads(A.OUT.read_text('utf-8')))['strike held + smart + checks']

    def points(c):
        x = mine.get(c['t'])
        return 0 if x is None else x['score'] if x['side'] == c['side'] else x['other']
    got = [c for c in json.loads((Y.HOME/'entry_checks.json').read_text('utf-8')) if lo <= c['t'][:10] <= hi and on(c) and points(c) >= cut
           and window[0] <= int(c['t'][11:13])*60+int(c['t'][14:16]) < window[1]]
    return pd.DataFrame(A.replay(got, SS.paths(), False), columns=['day', 'pct'])


def chosen(name):
    """The rules named above, on one period."""
    from insights.expiry import stop_study as SS
    Y._G or Y._init()
    rows, path = json.loads((Y.HOME/f'intel_{name}.json').read_text('utf-8')), SS.paths()
    return [dict(name=n, **stats(r)) for n, r in (
        ('best of 40: 60 points, 4 steps, at the money', replay(picks(rows, 60, 4, 'atm'), path)), ("the guide: 70 points, 5 steps", replay(picks(rows, 70, 5), path)),
        ('70 points, 4 steps, 09:45 to 10:45', replay(picks(rows, 70, 4, window=SIGNALS), path)), ('four tools with 70 points, 09:45 to 10:45', with_tools(name, 70)),
        ('four tools alone, 09:45 to 10:45', with_tools(name, 0)), ('the guide on expiry days', replay(picks(rows, 70, 5, expiry=True), path)))]


if __name__ == '__main__':
    if sys.argv[1] == 'build':
        build(sys.argv[2])
    elif sys.argv[1] == 'chosen':
        print(pd.DataFrame(chosen(sys.argv[2])).to_string(index=False))
    else:
        pd.set_option('display.width', 200)
        t, rows, path = table(sys.argv[1])
        print(t.to_string(index=False))
