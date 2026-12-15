"""Which reading of the FII / DII / Pro / Retail changes pointed the right way for NIFTY. Run once; results in participant_trend_results.py.

Written before the results were seen (15 December 2026):
  Data     NSE participant-wise open interest reports, one a trading day; NIFTY closes from the stored one-minute candles.
  Day      the changes of day d against the NIFTY close of d+1 over d.
  Expiry   the running total from the last report before the expiry window to day d against the NIFTY close on the
           expiry day over d (d before the expiry only).
  Rules    R1 FII futures: the sign of FII's net index futures change.
           R2 FII delta: futures + half of (calls - puts) for FII.
           R3 Smart against retail: R2 for FII and Pro together minus R2 for Retail.
           R4 Actions: FII and Pro, +1 for each bought future, bought call or sold put, -1 for each opposite, from -6 to 6;
              Bullish at 2 or more, Bearish at -2 or less.
  Measure  the NIFTY move in the trend's direction (points of per cent), with its 95% range, and how often it was right.
  Choose   on EARLIER (to 30 November 2025) the rule with the best average for the expiry view; read LATER once.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights import participant_trend as T
from insights.nse_participants import parse_csv

EARLIER_END = '2025-11-30'
TUESDAY_FROM = date(2025, 9, 1)


def past_weeks(trading_days):
    """Research only, for the years before verified dates were stored: the last session of each week up to its
    scheduled NIFTY weekly settlement day (Thursday, Tuesday from 1 September 2025), which moves to the session before
    when that day is a holiday. The app itself uses only verified dates."""
    weeks = {}
    for d in sorted(trading_days):
        monday = d-timedelta(days=d.weekday())
        scheduled = monday+timedelta(days=1 if monday+timedelta(days=1) >= TUESDAY_FROM else 3)
        if d <= scheduled:
            weeks[monday] = d
    return sorted(weeks.values())


def load(folder):
    out = {}
    for f in sorted(Path(folder).glob('oi_*.csv')):
        d = f.stem[3:]
        day = date(int(d[:4]), int(d[4:6]), int(d[6:]))
        try:
            rows = parse_csv(f.read_bytes(), 'oi', day)
        except ValueError:
            continue
        out[day.isoformat()] = rows
    return out


def nifty_closes():
    with np.load(os.path.expanduser('~/.bharatsignal-insights/research/retest_study/min1/IDX-13.npz'), allow_pickle=False) as z:
        t = z['time']+19800
        d = pd.DataFrame(dict(day=pd.to_datetime(t//86400, unit='D').strftime('%Y-%m-%d'), m=(t % 86400)//60-555, c=z['close']))
    d = d[(d.m >= 0) & (d.m <= 375)]
    return d.groupby('day').c.last()


def delta(row):
    return (row.get('future') or 0)+.5*((row.get('call') or 0)-(row.get('put') or 0))


def rules(c):
    fii = c.get('FII') or {}
    r1 = np.sign(fii.get('future') or 0)
    r2 = delta(fii)
    smart = delta(c.get('FII') or {})+delta(c.get('PRO') or {})
    r3 = smart-delta(c.get('CLIENT') or {})
    s = T.score(c)
    return dict(R1=r1, R2=np.sign(r2), R3=np.sign(r3), R4=1 if s >= 2 else -1 if s <= -2 else 0)


def run(folder):
    oi = load(folder)
    close = nifty_closes()
    days = [d for d in sorted(oi) if d in close.index]
    rows = []
    for i in range(1, len(days)-1):
        c = T.changes(oi[days[i-1]], oi[days[i]])
        nxt = 100*(close[days[i+1]]/close[days[i]]-1)
        rows.append(dict(view='day', day=days[i], move=nxt, **rules(c)))
    for start, end, expiry in T.cycles(days, [str(x) for x in past_weeks([date.fromisoformat(d) for d in days])]):
        if expiry not in close.index:
            continue
        inside = [d for d in days if start < d < expiry]
        for d in inside:
            c = T.changes(oi[start], oi[d])
            rows.append(dict(view='expiry', day=d, move=100*(close[expiry]/close[d]-1), **rules(c)))
    out = pd.DataFrame(rows)
    out['period'] = np.where(out.day <= EARLIER_END, 'EARLIER', 'LATER')
    return out


def summary(d, rule):
    x = d[d[rule] != 0]
    if not len(x):
        return dict(n=0)
    signed = x[rule]*x.move
    g = signed.groupby(pd.to_datetime(x.day).dt.to_period('W')).agg(['sum', 'size'])
    mean = g['sum'].sum()/g['size'].sum()
    spread = 1.96*np.sqrt(((g['sum']-mean*g['size'])**2).sum())/g['size'].sum()
    return dict(n=int(len(x)), mean=round(float(mean), 3), low=round(float(mean-spread), 3), high=round(float(mean+spread), 3),
                right=int(round(100*(signed > 0).mean())), bullish=int((x[rule] > 0).sum()))


if __name__ == '__main__':
    d = run(sys.argv[1])
    d.to_pickle(Path(sys.argv[2]))
    print('days', d[d.view == 'day'].day.min(), d.day.max(), len(d[d.view == 'day']))
    for view in ('day', 'expiry'):
        for rule in ('R1', 'R2', 'R3', 'R4'):
            print('EARLIER', view, rule, summary(d[(d.view == view) & (d.period == 'EARLIER')], rule))
