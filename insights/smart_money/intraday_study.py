"""The intraday smart money rule on one-minute candles of the shares collected for the retest study.

Written before the results were seen (15 December 2026):
  At the check time, a share is a BUY when yesterday's RS rating was 70 or more, it trades above the session VWAP, its day
  change beats the average of the collected shares by 0.5 point or more, and its volume since the open is at least
  `pace` times its average over the same minutes of the previous 20 sessions. SELL is the mirror: RS 30 or less, under
  VWAP, 0.5 point worse than the average, the same volume test. Entry at the next minute's open, stop at the session
  low (high for SELL) up to the check, exit at the 15:15 close. Costs 0.1% of the price for the round trip.
  Check time 10:15 or 11:15 and pace 1.5 or 2 are chosen on EARLIER (2024-01-01 to 2025-11-30) and read once on LATER.
  Days with fewer than 300 minutes are left out. The same rule without the RS condition is shown beside it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from insights.smart_money import panel as P, scans as S

COST = .1
IST = 19800


def minutes(home):
    """Per share: day, minute of the session (0 = 09:15) and the candle."""
    shares = {x['id']: x['symbol'] for x in json.loads((home/'shares.json').read_text('utf-8')) if x.get('segment') == 'NSE_EQ'}
    out = {}
    for f in sorted((home/'min1').glob('EQ-*.npz')):
        sid = f.stem[3:]
        if sid not in shares:
            continue
        with np.load(f, allow_pickle=False) as z:
            t = z['time']+IST
            d = pd.DataFrame(dict(day=pd.to_datetime(t//86400, unit='D').strftime('%Y-%m-%d'), m=(t % 86400)//60-555,
                                  o=z['open'], h=z['high'], l=z['low'], c=z['close'], v=z['volume']))
        out[shares[sid]] = d[(d.m >= 0) & (d.m <= 375)]
    return out


def setups(data, rs, check, pace_days=20):
    rows = []
    for sym, d in data.items():
        if sym not in rs.columns:
            continue
        for day, g in d.groupby('day', sort=True):
            if len(g) < 300:
                continue
            rows.append((sym, day, g))
    return rows


def run(out, check_times=(60, 120), paces=(1.5, 2.0)):
    home = Path(os.path.expanduser('~/.bharatsignal-insights/research/retest_study'))
    data = minutes(home)
    pn = P.Panel.load(Path(out)/'panel.npz')
    t = S.light(pn)
    rs = t['rs']
    days_all = list(pn.days)
    rows = []
    for sym, d in data.items():
        if sym not in rs.columns:
            continue
        g = d.groupby('day', sort=True)
        prev_close, hist = None, []
        for day, x in g:
            if len(x) < 300:
                prev_close = float(x.c.iloc[-1]) if len(x) else prev_close
                continue
            m = x.m.to_numpy()
            o, h, l, c, v = (x[k].to_numpy() for k in 'ohlcv')
            vol_at = {ct: v[m < ct].sum() for ct in check_times}
            if prev_close and day in rs.index:
                k = days_all.index(day)
                r = rs.iat[k-1, rs.columns.get_loc(sym)] if k > 0 else np.nan
                for ct in check_times:
                    before = m < ct
                    after = m >= ct
                    if before.sum() < ct*.8 or after.sum() < 100:
                        continue
                    typ = (h+l+c)/3
                    vwap = (typ[before]*v[before]).sum()/max(v[before].sum(), 1)
                    price = c[before][-1]
                    usual = [hv[ct] for hv in hist[-20:]]
                    pace = vol_at[ct]/np.mean(usual) if len(usual) >= 10 and np.mean(usual) > 0 else np.nan
                    exit_k = np.flatnonzero(m <= 360)[-1]
                    a = np.flatnonzero(after)[0]
                    rows.append(dict(symbol=sym, day=day, check=ct, rs=r, change=100*(price/prev_close-1), above=price > vwap, pace=pace,
                                     entry=o[a], low=l[before].min(), high=h[before].max(), path_low=l[a:exit_k+1].min(), path_high=h[a:exit_k+1].max(),
                                     exit=c[exit_k]))
            hist.append(vol_at)
            prev_close = float(c[-1])
    d = pd.DataFrame(rows)
    d['market'] = d.groupby(['day', 'check']).change.transform('mean')
    d['rel'] = d.change-d.market
    d['period'] = np.where(d.day <= '2025-11-30', 'EARLIER', 'LATER')
    d = d[d.day >= '2024-01-01']
    d.to_pickle(Path(out)/'intraday.pkl')
    return d


def trades(d, check, pace, side, use_rs=True):
    if side == 'BUY':
        on = (d.check == check) & d.above & (d.rel >= .5) & (d.pace >= pace)
        if use_rs:
            on &= d.rs >= 70
        x = d[on]
        stopped = x.path_low <= x.low
        out = np.where(stopped, x.low/x.entry-1, x.exit/x.entry-1)
    else:
        on = (d.check == check) & ~d.above & (d.rel <= -.5) & (d.pace >= pace)
        if use_rs:
            on &= d.rs <= 30
        x = d[on]
        stopped = x.path_high >= x.high
        out = np.where(stopped, 1-x.high/x.entry, 1-x.exit/x.entry)
    x = x.assign(net=100*out-COST)
    return x


def summary(x):
    if not len(x):
        return dict(n=0)
    g = x.groupby('day').net.agg(['sum', 'size'])
    mean = g['sum'].sum()/g['size'].sum()
    spread = 1.96*np.sqrt(((g['sum']-mean*g['size'])**2).sum())/g['size'].sum()
    return dict(n=len(x), mean=round(mean, 3), low=round(mean-spread, 3), high=round(mean+spread, 3), won=int(round(100*(x.net > 0).mean())))


if __name__ == '__main__':
    d = run(sys.argv[1])
    e = d[d.period == 'EARLIER']
    for side in ('BUY', 'SELL'):
        for ct in (60, 120):
            for pace in (1.5, 2.0):
                print('EARLIER', side, ct, pace, 'with RS', summary(trades(e, ct, pace, side)), 'without RS', summary(trades(e, ct, pace, side, False)))
