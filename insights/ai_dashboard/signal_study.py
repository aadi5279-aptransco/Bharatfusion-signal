"""What the chart signals of signals.py did on past candles. Runs the page's own code, share by share.

EARLIER (January 2024 to November 2025) chose the rule and the smallest stops. LATER (December 2025 to December 2026) was read
once, after that. Costs of a round trip, slippage included: same day .10% for shares and .04% for index futures; for days
.36% for a bought share, .20% for a share sold in futures and .06% for an index.

  python -m insights.ai_dashboard.signal_study EARLIER      needs the candles of insights/retest_study.py
"""
from concurrent.futures import ProcessPoolExecutor
import sys

import numpy as np
import pandas as pd

from insights import retest_study as past
from insights.config import IST
from insights.gap_study import folder as daily_home

from . import signals

PERIODS = dict(EARLIER=past.EARLIER, LATER=past.LATER)
SAME_DAY = dict(share=.10, index=.04)
NIFTY = dict(id='13', instrument='INDEX')


def joined(f, step):
    """Candles of `step` minutes on the 09:15 grid."""
    m = np.asarray(f.index.hour*60+f.index.minute)
    f = f[(m >= 555) & (m < 930)]
    m = m[(m >= 555) & (m < 930)]
    if not len(f):
        return f
    key = np.asarray(f.index.normalize().asi8)+(m-555)//step
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    last = np.r_[first[1:], len(f)]-1
    return pd.DataFrame(dict(open=f.open.to_numpy()[first], high=np.maximum.reduceat(f.high.to_numpy(), first), low=np.minimum.reduceat(f.low.to_numpy(), first),
                             close=f.close.to_numpy()[last], volume=np.add.reduceat(f.volume.to_numpy(), first)), index=f.index[first]-pd.to_timedelta((m[first]-555) % step, unit='min'))


def candles(x, tf):
    if tf == '1d' and x['instrument'] == 'EQUITY':
        with np.load(daily_home()/'daily'/(x['id']+'.npz')) as z:
            return pd.DataFrame({k: z[k].astype(float) for k in ('open', 'high', 'low', 'close', 'volume')}, index=pd.to_datetime(z['day'].astype(str)).tz_localize(IST))
    if tf in ('1m', '3m'):
        with np.load(past.folder().parent/'min1'/past.name(x)) as z:
            f = pd.DataFrame({k: z[k] for k in ('open', 'high', 'low', 'close', 'volume')}, index=pd.to_datetime(z['time'], unit='s', utc=True).tz_convert(IST))
    else:
        f = past.load(x)
    return joined(f, {'60m': 60, '1d': 375}.get(tf) or signals.DAY[tf])


def one(job):
    x, tf, (start, end) = job
    kind = 'index' if x['instrument'] == 'INDEX' else 'share'
    a, b = pd.Timestamp(start, tz=IST), pd.Timestamp(end, tz=IST)+pd.Timedelta(days=1)
    try:
        f = candles(x, tf)
        market = candles(NIFTY, tf) if kind == 'share' and tf in signals.DAY else None
    except OSError:
        return []
    f = f[f.index < b]
    if tf in signals.DAY:
        early = a-pd.Timedelta(days=45)
        f = f[f.index >= early]
        market = None if market is None else market[(market.index >= early) & (market.index < b)]
    if len(f) < 300:
        return []
    rows = signals.same_day(f, tf, kind, market)[0] if tf in signals.DAY else signals.swing(f, tf)[0]
    out = []
    for r in rows:
        at = pd.Timestamp(r['time'], unit='s', tz='UTC').tz_convert(IST)
        if r['state'] == 'CLOSED' and a <= at < b:
            cost = SAME_DAY[kind] if tf in signals.DAY else .06 if kind == 'index' else .36 if r['side'] == 'BUY' else .20
            out.append(dict(share=x['symbol'], kind=kind, tf=tf, rule=r['kind'], side=r['side'], at=at, risk=r['risk_pct'], gross_r=r['r'] if r['risk_pct'] else np.nan,       # A trade that opened at its own stop has no distance to count in.
                            net_r=r['r']-cost/r['risk_pct'] if r['risk_pct'] else np.nan, net=(r['r']*r['risk_pct'] if r['risk_pct'] else r['move_pct'])-cost, strong=r.get('strong'), trend=r['trend'], weak=bool(r['weak'])))
    return out


def run(period, frames=('3m', '5m', '15m', '60m', '1d'), workers=9):
    todo = [x for x in past.universe() if x['instrument'] != 'FUTCOM']
    with ProcessPoolExecutor(workers) as pool:
        return pd.DataFrame([r for part in pool.map(one, [(x, tf, PERIODS[period]) for tf in frames for x in todo]) for r in part])


def summary(g):
    """Average per trade after costs, with its 95% range. Trades of one day (one week for those held longer) count as one draw."""
    local = g['at'].dt.tz_localize(None)
    when = local.dt.date if g.tf.iloc[0] in signals.DAY else local.dt.to_period('W')
    s = g.groupby(when).net.agg(['sum', 'size'])
    mean = s['sum'].sum()/s['size'].sum()
    spread = 1.96*np.sqrt(((s['sum']-mean*s['size'])**2).sum())/s['size'].sum()
    return dict(trades=len(g), won=round(100*(g.net > 0).mean()), net=round(mean, 3), low=round(mean-spread, 3), high=round(mean+spread, 3), net_r=round(g.net_r.mean(), 2), gross_r=round(g.gross_r.mean(), 2))


if __name__ == '__main__':
    d = run(sys.argv[1], tuple(sys.argv[2].split(',')) if len(sys.argv) > 2 else ('3m', '5m', '15m', '60m', '1d'))
    if len(sys.argv) > 3:
        d.to_pickle(sys.argv[3])
    for key, g in d.groupby(['weak', 'kind', 'tf']):
        print('weak' if key[0] else 'all checks', *key[1:], summary(g))
    d = d[~d.weak]
    for name in ('strong', 'side', 'rule', 'trend'):
        for key, g in d[d[name].notna()].groupby(['kind', 'tf', name]):
            print(name, *key, summary(g))
