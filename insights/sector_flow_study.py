"""Back-test of the sector-led intraday lists (insights/sector_flow.py) on the saved five-minute candles.

The 120 most-traded F&O shares saved by insights/retest_study.py (Dec 2023 - Dec 2026) are grouped by their NIFTY 500
industry. At a decision time, a sector is 'moving up' when the median member is ahead of the median of all shares by a
margin and most members are up; within it, shares that lead the sector, trade above VWAP with above-usual volume and
have broken the opening range are bought (mirror image for falling sectors, sold). Each variant enters at the next
candle's open, keeps a stop below the VWAP (above, for a sell), and leaves at the target, the stop or 15:15.
Net results take off 0.1% a trade for costs. Variants are compared on EARLIER only; LATER is read once.

Choice written down on 17 December 2026, before LATER was read: one rule for both sides, decided at 10:00 -- a sector
0.6% ahead of (behind) the market median with 75% of its shares up (down); shares leading it, above (below) VWAP with
1.5x usual volume, no opening-range filter; stop beyond the VWAP, out at 15:15 (no target). On EARLIER it made +0.06% a
trade after costs on both sides (buy 552 trades, 95% range -0.07 to +0.17; sell 321 trades, -0.13 to +0.18). Of the 384
versions compared, the best were sell-only versions on about 115 trades; picking them would be fitting noise.

Run:  .venv\\Scripts\\python.exe -m insights.sector_flow_study build   (once, about a minute)
      .venv\\Scripts\\python.exe -m insights.sector_flow_study earlier
      .venv\\Scripts\\python.exe -m insights.sector_flow_study later <variant>   (once, after the choice is written down)
"""
from __future__ import annotations

import csv
import io
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST, ROOT
from insights.retest_study import EARLIER, LATER, folder, load

SLOTS = 75                     # 09:15 to 15:25, five-minute candles.
EXIT_SLOT = 72                 # The 15:15 candle's open: square-off.
COST = .001
MIN_MEMBERS = 4
HOME = Path(ROOT)/'research'/'sector_flow'


def industries(root=None):
    raw = json.loads((Path(root or ROOT)/'nifty500_constituents.json').read_text('utf-8'))['csv']
    return {r['Symbol']: r['Industry'] for r in csv.DictReader(io.StringIO(raw))}


def build(root=None):
    """days x shares x slots arrays of open, high, low, close, volume, saved once to research/sector_flow/panel.npz."""
    home = folder(root).parent
    shares = [x for x in json.loads((home/'shares.json').read_text('utf-8')) if x['segment'] == 'NSE_EQ']
    ind = industries(root)
    shares = [x for x in shares if x['symbol'] in ind]
    frames = {}
    for x in shares:
        f = load(x, root)
        t = f.index
        slot = ((t.hour*60+t.minute)-555)//5
        f = f[(slot >= 0) & (slot < SLOTS)]
        frames[x['symbol']] = f
    days = sorted({d for f in frames.values() for d in f.index.date})
    di = {d: i for i, d in enumerate(days)}
    syms = sorted(frames)
    arr = {k: np.full((len(days), len(syms), SLOTS), np.nan) for k in ('open', 'high', 'low', 'close', 'volume')}
    for j, s in enumerate(syms):
        f = frames[s]
        t = f.index
        r = np.array([di[d] for d in t.date])
        c = ((t.hour*60+t.minute)-555)//5
        for k in arr:
            arr[k][r, j, c] = f[k].to_numpy(float)
    HOME.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(HOME/'panel.npz', days=np.array([d.isoformat() for d in days]), symbols=np.array(syms),
                        sectors=np.array([ind[s] for s in syms]), **arr)
    return len(days), len(syms)


def panel():
    z = np.load(HOME/'panel.npz')
    return {k: z[k] for k in z.files}


def features(P, k):
    """Values at the close of slot k for every day and share."""
    o, h, l, c, v = (P[x] for x in ('open', 'high', 'low', 'close', 'volume'))
    last = np.full(c.shape[:2], np.nan)
    for d in range(c.shape[0]):                          # Previous day's last close.
        row = c[d]
        ok = ~np.isnan(row)
        idx = np.where(ok.any(1), SLOTS-1-np.argmax(ok[:, ::-1], 1), 0)
        last[d] = np.where(ok.any(1), row[np.arange(row.shape[0]), idx], np.nan)
    prev = np.vstack([np.full((1, c.shape[1]), np.nan), last[:-1]])
    tp = (h+l+c)/3
    vv = np.nan_to_num(v[:, :, :k+1])
    vwap = np.nansum(tp[:, :, :k+1]*vv, 2)/np.where(vv.sum(2) > 0, vv.sum(2), np.nan)
    cum = vv.sum(2)
    usual = pd.DataFrame(cum).rolling(20, min_periods=10).median().shift(1).to_numpy()
    opening_hi, opening_lo = np.nanmax(h[:, :, :6], 2), np.nanmin(l[:, :, :6], 2)
    ck = c[:, :, k]
    rng = np.nanmean(h[:, :, :k+1]-l[:, :, :k+1], 2)
    return dict(chg=ck/prev-1, vwap=vwap, rvol=cum/np.where(usual > 0, usual, np.nan), close=ck,
                orh=opening_hi, orl=opening_lo, bar=rng, open0=o[:, :, 0])


def select(F, sectors, d, side, sec_margin, breadth, rvol_min, need_orb, top_sectors=2, per_sector=2):
    """Shares picked on day d: (share index, sector) list, and the sector table."""
    chg = F['chg'][d]
    ok = np.isfinite(chg) & np.isfinite(F['vwap'][d])
    if ok.sum() < 40:
        return [], []
    mkt = np.nanmedian(chg[ok])
    table = []
    for s in np.unique(sectors):
        m = ok & (sectors == s)
        if m.sum() < MIN_MEMBERS:
            continue
        med = float(np.median(chg[m]))
        table.append((s, med-mkt, float(np.mean(chg[m] > 0)), med, m))
    if side > 0:
        good = [t for t in table if t[1] >= sec_margin and t[2] >= breadth]
        good.sort(key=lambda t: -t[1])
    else:
        good = [t for t in table if t[1] <= -sec_margin and t[2] <= 1-breadth]
        good.sort(key=lambda t: t[1])
    out = []
    for s, rel, br, med, m in good[:top_sectors]:
        idx = np.where(m)[0]
        c, vw, rv = F['close'][d, idx], F['vwap'][d, idx], F['rvol'][d, idx]
        cond = ((chg[idx]-med)*side >= 0) & ((c-vw)*side > 0) & (np.nan_to_num(rv) >= rvol_min)
        if need_orb:
            cond &= (c > F['orh'][d, idx]) if side > 0 else (c < F['orl'][d, idx])
        cand = idx[cond]
        cand = cand[np.argsort(-side*chg[cand])][:per_sector]
        out += [(int(j), s) for j in cand]
    return out, table


def trade(P, F, d, j, k, side, target_r, be_at=None):
    """Enter at the open of slot k+1; stop beyond the VWAP (0.35% to 1.5% away); target target_r x risk; out at 15:15."""
    o, h, l, c = (P[x][d, j] for x in ('open', 'high', 'low', 'close'))
    if k+1 >= EXIT_SLOT or not np.isfinite(o[k+1]):
        return None
    e = o[k+1]
    vw = F['vwap'][d, j]
    risk = max(abs(e-vw)+.001*e, .0035*e)
    if risk > .015*e or (e-vw)*side <= 0:
        return None
    stop = e-side*risk
    tgt = e+side*target_r*risk if target_r else None
    moved = False
    for t in range(k+1, EXIT_SLOT):
        hi, lo = h[t], l[t]
        if not np.isfinite(hi):
            continue
        if (lo <= stop) if side > 0 else (hi >= stop):
            x = min(o[t], stop) if side > 0 else max(o[t], stop)
            return side*(x/e-1)
        if tgt is not None and ((hi >= tgt) if side > 0 else (lo <= tgt)):
            return side*(tgt/e-1)
        if be_at and not moved and ((hi >= e+side*be_at*risk) if side > 0 else (lo <= e-side*be_at*risk)):
            stop, moved = e, True
    x = o[EXIT_SLOT] if np.isfinite(o[EXIT_SLOT]) else c[np.where(np.isfinite(c))[0][-1]]
    return side*(x/e-1)


TIMES = {'10:00': 8, '10:30': 14, '11:00': 20, '12:00': 32}
GRID = dict(time=list(TIMES), margin=[.003, .006], breadth=[.6, .75], rvol=[1., 1.5], orb=[False, True],
            exit=[('eod', None, None), ('2R', 2., None), ('2R, stop to entry at 1R', 2., 1.)])


def run(period, only=None, sides=(1, -1)):
    P = panel()
    days = P['days']
    sec = P['sectors']
    lo_, hi_ = period
    use = [d for d in range(len(days)) if lo_ <= days[d] <= hi_]
    Fk = {t: features(P, k) for t, k in TIMES.items()}
    combos = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    if only:
        combos = [c for c in combos if label(c) == only]
    rows = []
    for cb in combos:
        k = TIMES[cb['time']]
        F = Fk[cb['time']]
        for side in sides:
            res = []
            for d in use:
                picks, _ = select(F, sec, d, side, cb['margin'], cb['breadth'], cb['rvol'], cb['orb'])
                for j, _s in picks:
                    r = trade(P, F, d, j, k, side, cb['exit'][1], cb['exit'][2])
                    if r is not None:
                        res.append((days[d], r-COST))
            rows.append(summary(cb, side, res))
    return rows


def label(cb):
    return f"{cb['time']} margin {cb['margin']*100:.1f}% breadth {cb['breadth']:.0%} rvol {cb['rvol']} orb {cb['orb']} exit {cb['exit'][0]}"


def summary(cb, side, res):
    r = np.array([x for _, x in res])
    n = len(r)
    if n < 2:
        return dict(variant=label(cb), side='buy' if side > 0 else 'sell', trades=n)
    by_day = pd.Series(r, index=[d for d, _ in res]).groupby(level=0).mean()
    se = by_day.std(ddof=1)/np.sqrt(len(by_day)) if len(by_day) > 1 else np.nan
    return dict(variant=label(cb), side='buy' if side > 0 else 'sell', trades=n, days=len(by_day), won=round(100*float((r > 0).mean()), 1),
                net=round(100*float(r.mean()), 3), low=round(100*float(by_day.mean()-1.96*se), 3), high=round(100*float(by_day.mean()+1.96*se), 3))


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'earlier'
    if what == 'build':
        print(build())
    else:
        rows = run(EARLIER if what == 'earlier' else LATER, sys.argv[2] if len(sys.argv) > 2 else None)
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME/f'{what}.json').write_text(json.dumps(rows, indent=1), 'utf-8')
        rows = [r for r in rows if r.get('trades', 0) >= 30]
        for r in sorted(rows, key=lambda r: -r['net'])[:25]:
            print(r)
        print('worst:', sorted(rows, key=lambda r: r['net'])[:3])
