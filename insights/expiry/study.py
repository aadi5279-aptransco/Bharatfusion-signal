"""Back-test of the expiry tool on NIFTY's weekly options, 2024 to December 2026.

What is tested: the live engine's own price-action half, unchanged: the regimes, SMC structure, liquidity, sweeps,
breakout checks, divergence, radar, trap gates, the entry trigger and the premium levels (setup.decide). It runs every
fifteen minutes from 09:45 to 14:15 on the NIFTY five-minute candles known at that moment (15m, 30m and 1h are built from
them; daily from earlier sessions). No 1m or 3m candles, so the 3m/5m execution bias uses the 5m only.

What is not: futures OI and the full option chain (positioning, PCR, walls, migration, gamma) have no history in Dhan's
data, so those two parts (30 of the 100 points) are left at zero and the score is read on the 70 points that can be
measured: a variant buys when that score clears its cut. The live tool needs 75 of 100 with all parts present, so live
signals are stricter than any variant here.

The trade: the CE or PE at the ATM strike of that moment (Dhan's expired-option candles, /charts/rollingoption, strikes
ATM-2 to ATM+2 or wider), bought at the next candle's open when that is below target 1 and above the stop; then the
card's premium stop and targets (stop to entry after T1, to T1 after T2, out at T3), or 15:15. One trade at a time,
at most two a day. Costs: brokerage, taxes and fees, and half a per cent of the premium for the spread
(option_math.round_cost). Expiry days: NIFTY weekly expiry was on Thursday until 31 August 2025 and on Tuesday since,
on the trading day before when that day was a holiday.

Variants are chosen on EARLIER only and the choice is written to choice.json before LATER is read once.

EARLIER (2024-01-01 to 2025-11-30, written 17 Dec 2026 before LATER was read): every cut lost after costs. The chosen
cut 60 made 621 trades, 16.7% won, profit factor 0.45, -7.9% of the premium per trade; on expiry days -19.6%, on other
days -5.9%. The direction itself has almost no edge: 60 minutes after an ungated signal NIFTY had moved its way 52.8% of
the time, by +0.9 basis points on average, less than an ATM option's costs and time decay. Also tried on EARLIER only,
all losing: no expiry days (-5.9%), no expiry days and no sweep-reversal trigger (-5.3%), the same between 10:15 and
13:30 (-4.5%), cut 65 (-6.2%), breakout-retest only (-7.0%). None was adopted: the live tool stays watch-only.

    python -m insights.expiry.study EARLIER
    python -m insights.expiry.study LATER
"""
from __future__ import annotations

import json
import math
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST, ROOT

HOME = Path(ROOT)/'expiry'/'study'
EARLIER, LATER = ('2024-01-01', '2025-11-30'), ('2025-12-01', '2026-12-11')
FIRST, LAST, SQUARE = time(9, 45), time(14, 15), time(15, 15)
STEP = 50.
VARIANTS = [dict(cut=c, need_trigger=True) for c in (55, 60, 65, 70, 75)]
MAX_PER_DAY = 2
MEASURED = ('htf', 'structure', 'liquidity', 'volume', 'gamma_iv', 'data', 'execution')
_G = {}


# ------------------------------------------------------------------------------------------------------------- data
def expiry_days(days):
    """NIFTY weekly expiry for each trading day in `days` (sorted dates): Thursday to 31 Aug 2025, Tuesday after,
    moved to the trading day before when that weekday was a holiday."""
    trading = sorted(set(days))
    have, last = set(trading), trading[-1] if trading else None
    out = {}
    for d in trading:
        wd = 3 if d <= date(2025, 8, 31) else 1
        e = d+timedelta(days=(wd-d.weekday()) % 7)
        if e <= last:                                   # Past the saved data the scheduled weekday is kept.
            while e not in have and e > d:
                e -= timedelta(days=1)
        out[d] = e
    return out


def _init():
    from insights import retest_study as RS
    from insights.technical import strike_oi_study as ST
    idx = RS.load(dict(id='13', instrument='INDEX'))
    opt = ST.load()
    _G.update(idx=idx, ce=opt['CALL'], pe=opt['PUT'])
    n = pd.Series(1, index=idx.index).groupby(idx.index.date).sum()
    days = sorted(d for d, k in n.items() if k >= 60)      # Full sessions only: a one-hour Muhurat session is not an expiry day.
    _G['expiry'] = expiry_days(days)


def _raw(t):
    from insights.technical import data as DA
    f = _G['idx']
    now = t.to_pydatetime()
    w = f[(f.index < t) & (f.index >= t-pd.Timedelta(days=30))]
    h = f[(f.index < t) & (f.index >= t-pd.Timedelta(days=85))]
    d = f[(f.index < t.normalize()) & (f.index >= t-pd.Timedelta(days=460))]
    daily = d.groupby(d.index.normalize()).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'), close=('close', 'last'),
                                               volume=('volume', 'sum'))
    m15 = DA.bucket(w, 15, now, 555, 930)
    return {'5m': w, '15m': m15, '30m': DA.bucket(m15, 30, now, 555, 930), '1h': DA.bucket(h, 60, now, 555, 930), 'daily': daily}


def _legs(t, spot):
    """Pseudo option-chain rows (Dhan's field names) for ATM-2..ATM+2 from the last candle before t: premiums and IV are
    real; OI change is left flat because the chain's history is not available."""
    k0 = round(spot/STEP)*STEP
    rows = {}
    for side, f in (('CE', _G['ce']), ('PE', _G['pe'])):
        day = f[(f.index < t) & (f.index >= t.normalize())]
        for k in (k0+STEP*i for i in range(-2, 3)):
            x = day[day.strike == k]
            if not len(x):
                continue
            r = x.iloc[-1]
            c = float(r.close)
            rows.setdefault(k, {})[side] = dict(security_id=f'{side}{int(k)}', last_price=c, previous_close_price=c, oi=float(r.oi),
                                                previous_oi=float(r.oi), volume=float(r.volume), top_bid_price=round(c*.9975, 2),
                                                top_ask_price=round(c*1.0025, 2), implied_volatility=float(r.iv) if r.iv > 0 else None)
    return {k: v for k, v in rows.items() if len(v) == 2}


def candidates(day):
    """Every 15 minutes on one day: the card the live code would show, reduced to what the trade needs."""
    from insights.expiry import chain as CH, diverge as DIV, price as PR, radar as RD, setup as SU
    from insights.technical import strike_oi_study as ST
    if not _G:
        _init()
    out = []
    exp = _G['expiry'].get(day)
    if exp is None:
        return out
    fut = dict(available=False, reason='No futures OI history')
    for t in pd.date_range(datetime.combine(day, FIRST, IST), datetime.combine(day, LAST, IST), freq='15min'):
        raw = _raw(t)
        if raw['5m'] is None or len(raw['5m']) < 60 or raw['5m'].index[-1].date() != day:
            continue
        P = PR.analyse(raw, None, t.to_pydatetime(), 555, True)
        if not P.get('available'):
            continue
        spot = P['price']
        years = max((datetime.combine(exp, time(15, 30), IST)-t.to_pydatetime()).total_seconds(), 600)/(365*86400)
        rows = _legs(t, spot)
        if not rows:
            continue
        tab = CH.table(rows, spot, years)
        ch = dict(table=tab, walls={}, pcr={}, bias=dict(score=0., buckets={}), atm=CH.atm_view(tab, spot, years), gamma={},
                  iv_rank=None, migration=None, pinning=None)
        rows_d = DIV.table(P['frames']['A'], None, fut, None, True)
        radar = RD.scan(P, fut, ch, None)
        trap = RD.traps(P, fut, ch)
        data = dict(chain_fresh=True, candles_fresh=True, futures_oi=False, greeks=True)
        ctx = dict(now=t.to_pydatetime(), spot=spot, opt_spot=spot, basis=0., expiry=exp.isoformat(), years=years, lot=ST.lot_on(day),
                   exchange='NSE', live=True, days_left=years*365, kind='index', chart_stop=True)
        c = SU.decide('NIFTY', 'index', P, fut, ch, radar, trap, rows_d, data, ctx)
        if not c.get('components') or not c.get('levels'):
            continue
        comp = {x['key']: x for x in c['components']}
        got = sum(comp[k]['points'] for k in MEASURED if k in comp)
        top = sum(comp[k]['max'] for k in MEASURED if k in comp)
        o, lv = c['option'], c['levels']
        out.append(dict(t=t.isoformat(), side=c['side'], strike=o['strike'], score=round(100*got/top, 1), full=c['score'],
                        gates=c['gates'], trigger=lv.get('trigger'), stop=lv['stop'], targets=lv['targets'], entry=lv['entry'],
                        expiry_day=exp == day, lot=ST.lot_on(day)))
    return out


# ------------------------------------------------------------------------------------------------------------- trades
def by_day(f):
    """{(date, strike): candles} so a trade's path is found without scanning every candle."""
    return {k: g for k, g in f.groupby([f.index.date, f.strike])}


def play(cands, v, ce, pe):
    """`ce` and `pe` are by_day() maps."""
    from insights.technical import option_math as OM
    trades = []
    by_day = {}
    for c in cands:
        by_day.setdefault(c['t'][:10], []).append(c)
    for day, cs in sorted(by_day.items()):
        busy_until, n = None, 0
        for c in cs:
            t = pd.Timestamp(c['t'])
            if n >= MAX_PER_DAY or (busy_until is not None and t < busy_until):
                continue
            if c['score'] < v['cut'] or c['gates'] or (v['need_trigger'] and not c['trigger']):
                continue
            f = (ce if c['side'] == 'CE' else pe).get((t.date(), c['strike']))
            if f is None:
                continue
            f = f[f.index >= t]
            if not len(f):
                continue
            fill = float(f.open.iloc[0])
            if fill <= c['stop'] or fill >= c['targets'][0]:
                continue
            lv = dict(stop=c['stop'], targets=c['targets'])
            out, why = walk(f, fill, lv)
            cost = OM.round_cost(fill, c['lot'], 'NSE', .005*fill)
            net = (out-fill)*c['lot']-cost
            trades.append(dict(t=c['t'], side=c['side'], strike=c['strike'], fill=fill, exit=out, why=why, lot=c['lot'], cost=cost,
                               net=round(net, 2), pct=round(100*net/(fill*c['lot']), 2), score=c['score'], trigger=c['trigger'],
                               expiry_day=c['expiry_day'], hour=t.hour))
            n += 1
            ended = f.index[min(len(f)-1, _exit_bar(f, fill, lv))]
            busy_until = ended+pd.Timedelta(minutes=5)
    return trades


def walk(f, entry, lv):
    stop, tg, stage = lv['stop'], lv['targets'], 0
    for t, r in f.iterrows():
        if t.time() >= SQUARE:
            return float(r.open), 'square-off'
        if r.low <= stop:
            return stop, 'stop' if stage == 0 else f'trail after T{stage}'
        while stage < 3 and r.high >= tg[stage]:
            stage += 1
            if stage == 3:
                return tg[2], 'T3'
            stop = entry if stage == 1 else tg[0]
    return (float(f.close.iloc[-1]), 'data ended') if len(f) else (entry, 'no data')


def _exit_bar(f, entry, lv):
    stop, tg, stage = lv['stop'], lv['targets'], 0
    for i, (t, r) in enumerate(f.iterrows()):
        if t.time() >= SQUARE or r.low <= stop:
            return i
        while stage < 3 and r.high >= tg[stage]:
            stage += 1
            if stage == 3:
                return i
            stop = entry if stage == 1 else tg[0]
    return len(f)-1


def stats(trades, period, variant):
    if not trades:
        return dict(period=f'{period[0]} to {period[1]}', variant=variant, trades=0, note='No trades.')
    pct = np.array([t['pct'] for t in trades])
    net = np.array([t['net'] for t in trades])
    curve = np.cumsum(net)
    dd = float(np.max(np.maximum.accumulate(np.concatenate([[0.], curve]))[1:]-curve)) if len(curve) else 0.
    wins, losses = net[net > 0], net[net <= 0]
    by = {}
    for t in trades:
        for k in (t['side'], 'Expiry day' if t['expiry_day'] else 'Non-expiry day', f"{t['hour']:02d}:00", f"Trigger: {t['trigger']}"):
            by.setdefault(k, []).append(t['pct'])
    return dict(period=f'{period[0]} to {period[1]}', variant=variant, trades=len(trades), win_rate=round(100*len(wins)/len(net), 1),
                avg_win=round(float(pct[pct > 0].mean()), 2) if (pct > 0).any() else None,
                avg_loss=round(float(pct[pct <= 0].mean()), 2) if (pct <= 0).any() else None,
                profit_factor=round(float(wins.sum()/abs(losses.sum())), 2) if losses.sum() else None,
                expectancy=round(float(pct.mean()), 2), net_rupees_1lot=round(float(net.sum()), 0), max_dd=round(dd, 0),
                max_dd_note='rupees on one lot, closed trades in order',
                exits={k: int(sum(1 for t in trades if t['why'] == k)) for k in sorted({t['why'] for t in trades})},
                by={k: dict(n=len(v), win=round(100*sum(p > 0 for p in v)/len(v), 1), avg=round(float(np.mean(v)), 2)) for k, v in sorted(by.items())})


# ------------------------------------------------------------------------------------------------------------- run
def run(name, workers=4):
    period = dict(EARLIER=EARLIER, LATER=LATER)[name]
    HOME.mkdir(parents=True, exist_ok=True)
    if name == 'LATER' and not (HOME/'choice.json').exists():
        raise SystemExit('Run EARLIER first: the variant must be chosen there.')
    if name == 'LATER' and (HOME/'later.json').exists():
        raise SystemExit('LATER was already read once; its result is in later.json.')
    cache = HOME/f'{name}_candidates.json'
    if cache.exists():
        cands = json.loads(cache.read_text('utf-8'))
    else:
        _init()
        days = [d for d in sorted(_G['expiry']) if period[0] <= d.isoformat() <= period[1]]
        t0 = clock.time()
        cands = []
        with ProcessPoolExecutor(workers, initializer=_init) as pool:
            for i, got in enumerate(pool.map(candidates, days, chunksize=4)):
                cands.extend(got)
                if i % 50 == 49:
                    print(f'{i+1} of {len(days)} days, {len(cands)} readings, {clock.time()-t0:.0f} s', flush=True)
        cache.write_text(json.dumps(cands), 'utf-8')
    if not _G:
        _init()
    ce, pe = by_day(_G['ce']), by_day(_G['pe'])
    if name == 'EARLIER':
        results = []
        for v in VARIANTS:
            results.append(stats(play(cands, v, ce, pe), period, v))
        ok = [r for r in results if r['trades'] >= 40]
        best = max(ok, key=lambda r: r['expectancy']) if ok else results[0]
        (HOME/'variants.json').write_text(json.dumps(results, indent=1), 'utf-8')
        (HOME/'choice.json').write_text(json.dumps(dict(variant=best['variant'], chosen=datetime.now(IST).isoformat(timespec='seconds'),
                                                         on=period, expectancy=best['expectancy'])), 'utf-8')
        out = dict(best, note=_note(best, 'EARLIER'), readings=len(cands))
        (HOME/'earlier.json').write_text(json.dumps(out, indent=1), 'utf-8')
        for r in results:
            print(r['variant'], r['trades'], r.get('win_rate'), r.get('profit_factor'), r.get('expectancy'), r.get('net_rupees_1lot'))
        return out
    v = json.loads((HOME/'choice.json').read_text('utf-8'))['variant']
    r = stats(play(cands, v, ce, pe), period, v)
    out = dict(r, note=_note(r, 'LATER'), readings=len(cands))
    (HOME/'later.json').write_text(json.dumps(out, indent=1), 'utf-8')
    print(v, r['trades'], r.get('win_rate'), r.get('profit_factor'), r.get('expectancy'), r.get('net_rupees_1lot'))
    return out


def _note(r, name):
    if not r.get('trades'):
        return 'No trades in this period.'
    good = (r.get('expectancy') or 0) > 0 and (r.get('profit_factor') or 0) > 1.1
    return (f"{name}: price-action half only (futures OI and the chain have no history). "
            + ('It made money after costs here.' if good else 'It did not make money after costs here, so the tool stays watch-only: '
               'use its cards as a checklist, not as a signal to trade blindly.'))


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1] if len(sys.argv) > 1 else 'EARLIER'), indent=1)[:3000])
