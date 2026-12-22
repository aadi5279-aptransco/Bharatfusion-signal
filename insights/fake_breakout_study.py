"""Which warnings tell a fake breakout from a real one? Measured on the chart signals of signals.py.

Every closed chart signal of a period is collected with the measures of fake_breakout.measure, taken on the signal's own
candle, and with its result after costs (the same costs as signal_study.py). EARLIER (January 2024 to November 2025) chose
the warnings and how many of them mark a signal "Avoid". LATER (December 2025 to December 2026) had already been read for
the chart signals themselves, so it is only a check of the chosen rule, read once and never used to change it.

  python -m insights.fake_breakout_study EARLIER [frames] [out.pkl] [workers]
"""
from concurrent.futures import ProcessPoolExecutor
import sys

import numpy as np
import pandas as pd

from insights import fake_breakout as fb
from insights import retest_study as past
from insights.ai_dashboard import signal_study as study
from insights.ai_dashboard import signals
from insights.config import IST


def one(job):
    x, tf, (start, end) = job
    kind = 'index' if x['instrument'] == 'INDEX' else 'share'
    a, b = pd.Timestamp(start, tz=IST), pd.Timestamp(end, tz=IST)+pd.Timedelta(days=1)
    try:
        f = study.candles(x, tf)
        market = study.candles(study.NIFTY, tf) if kind == 'share' and tf in signals.DAY else None
    except OSError:
        return []
    f = f[f.index < b]
    if tf in signals.DAY:
        early = a-pd.Timedelta(days=45)
        f = f[f.index >= early]
        market = None if market is None else market[(market.index >= early) & (market.index < b)]
    if len(f) < 300:
        return []
    if tf in signals.DAY:
        rows = signals.same_day(f, tf, kind, market)[0]
        chart = signals.chart(f, tf, kind)
    else:
        rows = signals.swing(f, tf)[0]
        chart = signals.series(f, signals.SWING[tf].floor, 60 if tf == '60m' else 0)
    p = fb.prepare(chart.o, chart.h, chart.l, chart.c, chart.v)
    where = {int(t.timestamp()): k for k, t in enumerate(chart.index)}
    out = []
    for r in rows:
        at = pd.Timestamp(r['time'], unit='s', tz='UTC').tz_convert(IST)
        if r['state'] != 'CLOSED' or not a <= at < b or r['broke_at'] not in where:
            continue
        side = 1 if r['side'] == 'BUY' else -1
        m = fb.measure(p, r['at'], where[r['broke_at']], side, float(r['level']))
        if m is None:
            continue
        cost = study.SAME_DAY[kind] if tf in signals.DAY else .06 if kind == 'index' else .36 if side > 0 else .20
        net = (r['r']*r['risk_pct'] if r['risk_pct'] else r['move_pct'])-cost
        out.append(dict(m, share=x['symbol'], kind=kind, tf=tf, rule=r['kind'], side=r['side'], at=at, net=net, weak=bool(r['weak']),
                        stopped=r['result'] == 'Stopped'))
    return out


def run(period, frames=('3m', '5m', '15m', '60m', '1d'), workers=4):
    todo = [x for x in past.universe() if x['instrument'] != 'FUTCOM']
    with ProcessPoolExecutor(workers) as pool:
        return pd.DataFrame([r for part in pool.map(one, [(x, tf, study.PERIODS[period]) for tf in frames for x in todo]) for r in part])


def flags(d):
    """Each warning of fake_breakout.WARNINGS, raised only where the signal's chart group uses it."""
    grp = [fb.group(tf, kind) for tf, kind in zip(d.tf, d.kind)]
    out = pd.DataFrame(index=d.index)
    for key, (name, op, line, _) in fb.WARNINGS.items():
        v = d[name]
        hit = (v < line) if op == '<' else (v > line) if op == '>' else (v >= line)
        used = pd.Series([key in fb.GROUPS[g][0] for g in grp], index=d.index)
        out[key] = hit & v.notna() & used
    return out


def avoided(d):
    f = flags(d)
    limit = pd.Series([fb.GROUPS[fb.group(tf, kind)][1] for tf, kind in zip(d.tf, d.kind)], index=d.index)
    return limit.notna() & (f.sum(axis=1) >= limit.fillna(99))


def mean(g):
    """Average after costs with its 95% range; trades of one day (one week for multi-day charts) count as one draw."""
    if not len(g):
        return dict(trades=0)
    local = g['at'].dt.tz_localize(None)
    when = local.dt.date if g.tf.iloc[0] in signals.DAY else local.dt.to_period('W')
    s = g.groupby(when).net.agg(['sum', 'size'])
    m = s['sum'].sum()/s['size'].sum()
    spread = 1.96*np.sqrt(((s['sum']-m*s['size'])**2).sum())/s['size'].sum()
    return dict(trades=len(g), won=round(100*(g.net > 0).mean()), stopped=round(100*g.stopped.mean()), net=round(m, 3), low=round(m-spread, 3), high=round(m+spread, 3))


def report(d):
    off = avoided(d)
    for (kind, tf), g in d.groupby(['kind', 'tf']):
        print(kind, tf, 'all  ', mean(g))
        print(kind, tf, 'kept ', mean(g[~off[g.index]]))
        print(kind, tf, 'avoid', mean(g[off[g.index]]))


if __name__ == '__main__':
    frames = tuple(sys.argv[2].split(',')) if len(sys.argv) > 2 and sys.argv[2] else ('3m', '5m', '15m', '60m', '1d')
    d = run(sys.argv[1], frames, int(sys.argv[4]) if len(sys.argv) > 4 else 4)
    if len(sys.argv) > 3:
        d.to_pickle(sys.argv[3])
    report(d)
