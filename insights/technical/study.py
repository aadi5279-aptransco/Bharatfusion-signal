"""Back-test of the Technical Analysis tab's swing and positional plans on the saved NSE daily table.

Every 5th session, for every share trading at least Rs 20 crore a day on average (20 sessions) at a price of Rs 50 or more,
the tab's own planner (report.daily_plans) is run on the candles known that evening. Each plan with levels becomes an order:
  market    (price already in the zone): bought or sold at the next open
  limit     (price away from the zone): filled when price trades at the entry within 5 sessions (swing) or 10 (positional);
            an open already beyond the stop cancels it
Then: the stop first if a candle touches both; one third at T1 (stop to entry), one third at T2 (stop to T1), the rest at T3,
or the close of session 20 (swing) or 60 (positional). 0.5% costs a trade. One trade at a time per share and style.
Daily candles only: the live tab also reads 1-hour and 4-hour candles, so "Confirmed" never appears here. The monthly chart
needs 24 months and the table starts in September 2023, so positional plans used weekly and daily charts until mid-2025.
Variants are chosen on EARLIER (July 2024 to November 2025); LATER (December 2025 on) is read once with the chosen one.

    python -m insights.technical.study EARLIER          # or LATER
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST, ROOT

COST = .5
PERIODS = dict(EARLIER=('2024-07-01', '2025-11-28'), LATER=('2025-12-01', '2026-12-16'))
HOLD = dict(swing=20, positional=60)
WAIT = dict(swing=5, positional=10)
WINDOW = 520


def play(f, k, p, mode='zone', widen=1.):
    """One plan made on the evening of row k of daily candles f, played forward. Returns a dict, or None if never filled.

    mode 'zone'    a limit order at the plan's entry (a market order when price was already in the zone)
         'confirm' wait for price to trade into the zone, then buy (sell) at the next open after a daily close back beyond
                   the plan's conservative entry (just past the zone's near edge)
    widen          the stop's distance beyond the zone edge, times this
    """
    side, entry, stop = p['side'], p['entry'], p['stop']
    tg = list(p['targets'])
    zlo, zhi = p['zlo'], p['zhi']
    if not entry or not stop or len(tg) < 3 or zlo is None:
        return None
    edge = zlo if side > 0 else zhi
    stop = edge-side*widen*abs(edge-stop)
    o, h, l, c = (f[x].to_numpy(float) for x in ('open', 'high', 'low', 'close'))
    n = len(c)
    style = p['style']
    fill = None
    if mode == 'confirm':
        touched = False
        for j in range(k+1, min(n-1, k+1+WAIT[style])):
            if (c[j]-stop)*side <= 0:
                break
            touched = touched or ((l[j] <= zhi) if side > 0 else (h[j] >= zlo))
            if touched and (c[j]-p['conservative'])*side > 0:
                if (o[j+1]-stop)*side > 0:
                    fill, price = j+1, o[j+1]
                break
    elif p.get('order') == 'market':
        j = k+1
        if j < n and (o[j]-stop)*side > 0:
            fill, price = j, o[j]
    else:
        for j in range(k+1, min(n, k+1+WAIT[style])):
            if (o[j]-stop)*side <= 0:
                break
            if (l[j] <= entry) if side > 0 else (h[j] >= entry):
                fill, price = j, (min(o[j], entry) if side > 0 else max(o[j], entry))
                break
    if fill is None:
        return None
    r = abs(price-stop)
    if r <= 0 or (tg[0]-price)*side <= 0:
        return None
    left, got, cur, hit = 1., 0., stop, 0
    end = min(n-1, fill+HOLD[style])
    j = fill
    while True:
        if (l[j] <= cur) if side > 0 else (h[j] >= cur):
            px = (min(o[j], cur) if side > 0 else max(o[j], cur)) if j > fill else cur
            got += left*(px-price)*side
            left = 0.
            how = 'stop' if hit == 0 else f'T{hit} then stop'
            break
        if j > fill:
            while hit < 3 and ((h[j] >= tg[hit]) if side > 0 else (l[j] <= tg[hit])):
                part = left if hit == 2 else 1/3
                got += part*(tg[hit]-price)*side
                left -= part
                cur = price if hit == 0 else tg[hit-1]
                hit += 1
            if left <= 1e-9:
                how = 'T3'
                break
        if j >= end:
            got += left*(c[j]-price)*side
            how = 'time' if hit == 0 else f'T{hit} then time'
            break
        j += 1
    net = 100*got/price-COST
    return dict(fill=int(fill), exit=int(j), r=round((got-COST/100*price)/r, 3), net=round(net, 3), how=how, days=int(j-fill))


def work(task):
    """The tab's plans for one share on every decision evening (levels only; played forward later)."""
    from insights.technical.report import daily_plans
    sym, days, arr, dlv, picks = task
    f = pd.DataFrame(arr, columns=['open', 'high', 'low', 'close', 'volume'], index=pd.DatetimeIndex(pd.to_datetime(days)).tz_localize(IST))
    out = []
    for k in picks:
        lo = max(0, k+1-WINDOW)
        d = f.iloc[lo:k+1]
        now = datetime.fromisoformat(days[k]+'T20:00:00').replace(tzinfo=IST)
        try:
            plans = daily_plans(d, now, (list(days[lo:k+1]), dlv[lo:k+1]))
        except Exception as exc:                          # A bad share must not stop the run; it is counted.
            out.append(dict(sym=sym, day=str(days[k]), error=type(exc).__name__))
            continue
        for p in plans:
            if p.get('entry') is None:
                continue
            z = p.get('zone') or {}
            out.append(dict(sym=sym, day=str(days[k]), date=str(days[k]), style=p['style'], side=p['side'], status=p['status'],
                            order=p.get('order'), align=p.get('alignment'), conf=p.get('confidence'), rr2=p['rr'][1] if p.get('rr') else None,
                            zone=z.get('name'), zlo=z.get('low'), zhi=z.get('high'), entry=p['entry'], stop=p['stop'],
                            conservative=p.get('conservative'), targets=[t['price'] for t in p['targets']], risk=p.get('risk_pct')))
    return out


def tasks(period, step=5):
    from insights.smart_money.panel import Panel
    pn = Panel.load(Path(ROOT)/'smart_money'/'panel.npz')
    a, b = PERIODS[period]
    days = pn.days.astype(str)
    picks_all = [i for i in range(len(days)) if a <= days[i] <= b][::step]
    close, vol = pn.data['close'], pn.data['volume']
    value = pd.DataFrame(close*vol).rolling(20, min_periods=15).mean().to_numpy()/1e7
    out = []
    for j, s in enumerate(pn.symbols.astype(str)):
        ok = [i for i in picks_all if np.isfinite(close[i, j]) and close[i, j] >= 50 and np.isfinite(value[i, j]) and value[i, j] >= 20 and i >= 250]
        if not ok:
            continue
        arr = np.column_stack([pn.data[n][:, j] for n in ('open', 'high', 'low', 'close', 'volume')])
        good = np.isfinite(arr).all(1) & (arr[:, 3] > 0)
        idx = np.flatnonzero(good)
        remap = {int(i): r for r, i in enumerate(idx)}
        picks = [remap[i] for i in ok if i in remap]
        if picks:
            out.append((s, days[idx], arr[idx], pn.data['delivery'][idx, j], picks))
    return out


def pick(rows, keep):
    """One trade at a time per share and style: a plan is taken only when the previous one has ended."""
    busy, out = {}, []
    for r in sorted(rows, key=lambda r: (r['day'], r['sym'])):
        if not keep(r):
            continue
        key = (r['sym'], r['style'])
        if busy.get(key, '') >= r['day']:
            continue
        if 'net' in r:
            busy[key] = r['exit_day']
            out.append(r)
        else:
            busy[key] = r['day']                          # An unfilled order still blocks its own day only.
    return out


def stats(rows):
    if not rows:
        return dict(n=0)
    net = np.array([r['net'] for r in rows])
    rr = np.array([r['r'] for r in rows])
    boot = np.random.default_rng(7).choice(net, (2000, len(net))).mean(1)
    return dict(n=len(rows), won=int(round(100*(net > 0).mean())), mean=round(float(net.mean()), 2), median=round(float(np.median(net)), 2),
                r=round(float(rr.mean()), 2), low=round(float(np.percentile(boot, 5)), 2), high=round(float(np.percentile(boot, 95)), 2),
                days=round(float(np.mean([r['days'] for r in rows])), 1))


def market_up(pn):
    """Day -> whether the equal-weight market of liquid shares closed above its 50-day average (the app's market filter)."""
    close, vol = pn.data['close'], pn.data['volume']
    value = pd.DataFrame(close*vol).rolling(20, min_periods=15).mean().to_numpy()/1e7
    ret = pd.DataFrame(close).pct_change(fill_method=None).to_numpy()
    ok = (value >= 20) & np.isfinite(ret)
    daily = np.where(ok, ret, np.nan)
    with np.errstate(invalid='ignore'):
        mean = np.nanmean(np.where(np.isfinite(daily), np.clip(daily, -.2, .2), np.nan), 1)
    idx = pd.Series(np.nancumsum(np.nan_to_num(mean))+0., index=pn.days.astype(str)).apply(np.exp)
    return (idx > idx.rolling(50).mean()).to_dict()


def plans(period):
    folder = Path(ROOT)/'research'/'technical_study'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/f'{period}_plans.json'
    if path.exists():
        return json.loads(path.read_text('utf-8'))
    jobs = tasks(period)
    rows = []
    with ProcessPoolExecutor(10) as pool:
        for got in pool.map(work, jobs, chunksize=4):
            rows += got
    path.write_text(json.dumps(rows), 'utf-8')
    return rows


FILTERS = {
    'all': lambda r, up: r['status'] != 'No trade',
    'with market': lambda r, up: r['status'] != 'No trade' and (up.get(r['day'], True) == (r['side'] > 0)),
    'blocks/FVG zones': lambda r, up: r['status'] != 'No trade' and r['zone'] in ('Buy zone', 'Sell zone'),
    'pullback zones': lambda r, up: r['status'] != 'No trade' and r['zone'] in ('Bullish pullback zone', 'Bearish pullback zone'),
    'buys with market': lambda r, up: r['status'] != 'No trade' and r['side'] > 0 and up.get(r['day'], True),
    'blocks/FVG with market': lambda r, up: r['status'] != 'No trade' and r['zone'] in ('Buy zone', 'Sell zone') and (up.get(r['day'], True) == (r['side'] > 0)),
    'refused plans': lambda r, up: r['status'] == 'No trade',
}
MODES = (('zone', 1.), ('zone', 2.), ('zone', 3.), ('confirm', 1.), ('confirm', 2.), ('confirm', 3.))


def run(period, only=None):
    """Every filter x entry mode x stop width on `period`; `only` = [(style, filter, mode, widen)] to read just those."""
    from insights.smart_money.panel import Panel
    t0 = time.time()
    rows = [r for r in plans(period) if 'error' not in r]
    pn = Panel.load(Path(ROOT)/'smart_money'/'panel.npz')
    up = market_up(pn)
    days = pn.days.astype(str)
    at = {d: i for i, d in enumerate(days)}
    col = {s: j for j, s in enumerate(pn.symbols.astype(str))}
    frames = {}

    def frame(sym):
        if sym not in frames:
            j = col[sym]
            arr = np.column_stack([pn.data[n][:, j] for n in ('open', 'high', 'low', 'close', 'volume')])
            good = np.flatnonzero(np.isfinite(arr).all(1) & (arr[:, 3] > 0))
            frames[sym] = (pd.DataFrame(arr[good], columns=['open', 'high', 'low', 'close', 'volume']), {int(i): r for r, i in enumerate(good)}, days[good])
        return frames[sym]
    combos = only or [(st, fl, m, w) for st in ('swing', 'positional') for fl in FILTERS for m, w in MODES]
    out = {}
    for st, fl, m, w in combos:
        keep = FILTERS[fl]
        played = []
        for r in rows:
            if r['style'] != st or not keep(r, up):
                continue
            f, remap, dlist = frame(r['sym'])
            k = remap.get(at.get(r['day'], -1))
            if k is None:
                continue
            sim = play(f, k, r, m, w)
            if sim:
                sim['exit_day'] = str(dlist[sim['exit']])
                played.append(dict(r, **sim, k=k))
        taken = pick(played, lambda r: True)
        out[f'{st} | {fl} | {m} | stop x{w:g}'] = stats(taken)
    report = dict(period=period, span=PERIODS[period], plans=len(rows), minutes=round((time.time()-t0)/60, 1), results=out)
    folder = Path(ROOT)/'research'/'technical_study'
    (folder/f'{period}.json').write_text(json.dumps(report, indent=1), 'utf-8')
    return report


if __name__ == '__main__':
    rep = run(sys.argv[1] if len(sys.argv) > 1 else 'EARLIER')
    print(json.dumps({k: v for k, v in rep.items() if k != 'results'}))
    for k, v in rep['results'].items():
        print(f'{k:62s} {v}')
