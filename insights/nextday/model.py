"""The tested part of the next-day analysis: the chance of an up day, a bigger move up or down, the range to expect, and how often a level is touched.

A ridge logistic regression on what a trader looks at, written out so that it can be read: no black box. The coefficients (model.json) were fitted on sessions of 2011 to
November 2025 and are not changed by anything the app sees later. What they are worth is in study.py and shown beside every number.

Three readings: EVENING uses the index, Bank Nifty and India VIX after the close. NIGHT adds the US session, yields and crude (at weekends that is Friday's US session). MORNING adds how Tokyo and Hong Kong opened. Most of what the world tells is the opening gap, and nobody can trade a gap that has happened; so the move after the open has its own chance (oc)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from insights.nextday import world as W

FILE = Path(__file__).with_name('model.json')
TECH = ('r1', 'r5', 'r20', 'd20', 'd50', 'd200', 'rsi', 'macd', 'trend', 'adx', 'clv', 'body', 'rng', 'streak', 'vix', 'dvix', 'bank', 'high', 'monday', 'turn')
WORLD = ('spx', 'ndx', 'usvix', 'us10y', 'crude', 'nikkei', 'hsi')
ASIA = ('nikkei', 'hsi')
TARGETS = ('cc', 'oc', 'up', 'down')             # close above the last close; close above the open; a move of BIG sigma up; the same down
BIG = .35                                        # in units of the expected move: below it a day counts as sideways
LIMIT = 4.
TEXT = dict(r1='the last session', r5='the last week', r20='the last month', d20='the 20-day average', d50='the 50-day average', d200='the 200-day average', rsi='RSI (14)', macd='MACD', trend='Supertrend',
            adx='ADX with the trend', clv='where it closed in the day', body='the last candle', rng='the size of the last day', streak='days in a row', vix='the level of India VIX', dvix='the change of India VIX',
            bank='Bank Nifty against the index', high='the distance from the year\'s high', monday='Monday', turn='the turn of the month', spx='the US market', ndx='US technology shares', usvix='the US VIX',
            us10y='US bond yields', crude='crude oil', nikkei='Tokyo\'s opening', hsi='Hong Kong\'s opening')


def technical(x, vix=None, bank=None):
    """The evening features of every session, each scaled so that 1 is a usual size."""
    o, h, l, c = (x[k].astype(float) for k in ('open', 'high', 'low', 'close'))
    ret = np.log(c/c.shift(1))
    sd = ret.ewm(span=30, adjust=False, min_periods=20).std()
    tr = np.maximum(h-l, np.maximum((h-c.shift(1)).abs(), (l-c.shift(1)).abs()))
    atr = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    up, dn = h.diff(), -l.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.), c.index).ewm(alpha=1/14, adjust=False, min_periods=14).mean()/atr
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.), c.index).ewm(alpha=1/14, adjust=False, min_periods=14).mean()/atr
    adx = ((plus-minus).abs()/(plus+minus)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    d = c.diff()
    g, s = d.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean(), (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    ema = lambda n: c.ewm(span=n, adjust=False, min_periods=n).mean()
    line = ema(12)-ema(26)
    f = pd.DataFrame(index=c.index)
    f['r1'], f['r5'], f['r20'] = ret/sd, np.log(c/c.shift(5))/sd/5**.5, np.log(c/c.shift(20))/sd/20**.5
    for n in (20, 50, 200):
        f[f'd{n}'] = np.log(c/c.rolling(n).mean())/sd/n**.5*2
    f['rsi'] = (g/(g+s)*100-50)/12
    f['macd'] = (line-line.ewm(span=9, adjust=False, min_periods=9).mean())/atr*4
    f['trend'] = supertrend(h, l, c, atr)
    f['adx'] = np.sign(plus-minus)*adx*3
    f['clv'] = ((2*c-h-l)/(h-l).replace(0, np.nan)).fillna(0)
    f['body'] = (c-o)/atr
    f['rng'] = (tr/atr.shift(1)-1)
    run = np.sign(ret).fillna(0)
    f['streak'] = run.groupby((run != run.shift()).cumsum()).cumcount().add(1).clip(upper=5)*run/2.5
    f['high'] = np.log(c/h.rolling(250, min_periods=200).max())/sd/5
    if vix is not None:
        v = np.log(vix.close.reindex(c.index).ffill(limit=5))
        f['vix'], f['dvix'] = (v-v.rolling(250, min_periods=120).median())*3, v.diff()*15
    else:
        f['vix'] = f['dvix'] = np.nan
    f['bank'] = (np.log(bank.close/bank.close.shift(1)).reindex(c.index)-ret)/sd*1.5 if bank is not None else np.nan
    f.attrs['sd'] = sd
    return f


def supertrend(h, l, c, atr, mult=3.):
    mid, n = (h+l)/2, len(c)
    hi, lo, cl, a = (mid+mult*atr).to_numpy(), (mid-mult*atr).to_numpy(), c.to_numpy(), np.full(n, np.nan)
    side, top, bot = 1., np.nan, np.nan
    for i in range(n):
        if not np.isfinite(hi[i]):
            continue
        top = hi[i] if not np.isfinite(top) or hi[i] < top or cl[i-1] > top else top
        bot = lo[i] if not np.isfinite(bot) or lo[i] > bot or cl[i-1] < bot else bot
        side = 1. if cl[i] > top else -1. if cl[i] < bot else side
        a[i] = side
    return pd.Series(a, c.index)


def calendar(day, last):
    """Monday (or the first session after a break of three days) and the turn of the month, for the session to come."""
    day, last = pd.Timestamp(day), pd.Timestamp(last)
    return dict(monday=float((day-last).days >= 3), turn=float(day.day <= 3 or (day+pd.Timedelta(days=4)).month != day.month))


def overnight(markets, last, day):
    """What the world did between the close of `last` and the morning of `day`, scaled."""
    g = lambda k: W.since_close(markets.get(k), last, day)
    spx = g('SPX')
    return dict(spx=spx/1., ndx=(g('NASDAQ')-spx)/.6, usvix=g('USVIX')/8, us10y=g('US10Y')/2, crude=g('CRUDE')/2, nikkei=W.asia_open(markets.get('NIKKEI'), day)/.8, hsi=W.asia_open(markets.get('HANGSENG'), day)/1.)


def rows(name, markets):
    """One row a session: what was known before it, and what it did."""
    x = markets[name]
    f, v = known(name, markets)
    out = []
    for i in range(250, len(x)-1):
        last, day = x.index[i], x.index[i+1]
        c, n = x.close.iloc[i], x.iloc[i+1]
        out.append(dict(before(f, v, markets, i, day), day=day, last=last, prev=c, o=np.log(n.open/c), h=np.log(n.high/c), l=np.log(n.low/c), c=np.log(n.close/c)))
    return pd.DataFrame(out).set_index('day')


def known(name, markets):
    return technical(markets[name], markets.get('VIX'), markets.get('BANKNIFTY')), volatility(markets[name], markets.get('VIX'))


def before(f, v, markets, i, day):
    """Everything known before the session `day`, when row i is the last finished one."""
    last = f.index[i]
    return {**{k: f[k].iloc[i] for k in TECH if k in f}, **calendar(day, last), **overnight(markets, last, day), **{k: v[k].iloc[i] for k in v}}


# ------------------------------------------------------------------------------------------------------------------ how far
def volatility(x, vix=None):
    """Features of the next day's size: the average day of 1, 5 and 22 sessions and India VIX, as logs."""
    c = x.close.shift(1)
    size = np.sqrt(np.log(x.high/x.low)**2/(4*np.log(2))+np.log(x.open/c)**2).clip(lower=1e-4)
    out = dict(v1=np.log(size), v5=np.log(size.rolling(5).mean()), v22=np.log(size.rolling(22).mean()))
    out['vv'] = np.log(vix.close.reindex(x.index).ffill(limit=5)/100/250**.5) if vix is not None else pd.Series(np.nan, x.index)
    return out


SIZE = ('v1', 'v5', 'v22', 'vv')


def size_of(t):
    return np.log(np.sqrt((t.h-t.l)**2/(4*np.log(2))+t.o**2).clip(lower=1e-4))


def fit_size(t):
    a = np.c_[np.ones(len(t)), t[list(SIZE)].to_numpy()]
    good = np.isfinite(a).all(1)
    w = np.linalg.lstsq(a[good], size_of(t)[good].to_numpy(), rcond=None)[0]
    sigma = np.exp(a@w)
    z = t[good].assign(s=sigma[good])
    hi, lo = (z.h/z.s).to_numpy(), (z.l/z.s).to_numpy()
    grid = [round(x, 2) for x in np.arange(0, 4.01, .1)]
    # k: the band of k sigma up and down that held 80% of the days whole
    both = np.maximum(hi, -lo)
    return dict(w=[float(x) for x in w], grid=grid, above=[float((hi >= g).mean()) for g in grid], below=[float((-lo >= g).mean()) for g in grid],
                high=[float(np.quantile(hi, q)) for q in (.1, .5, .9)], low=[float(np.quantile(-lo, q)) for q in (.1, .5, .9)], k80=float(np.quantile(both, .8)))


def sigma(fit, row):
    a = [row[k] for k in SIZE]
    return float(np.exp(fit['w'][0]+sum(w*x for w, x in zip(fit['w'][1:], a)))) if all(np.isfinite(a)) else None


def sigmas(fit, t):
    return np.exp(fit['w'][0]+t[list(SIZE)].to_numpy(float)@np.asarray(fit['w'][1:]))


GAPS = (.15, .5, 1., 9.)                          # size of an opening gap in expected moves: none below .15, then small, middle, large


def fit_gaps(t, s):
    """What followed an opening gap: side and size -> dict(n, filled: the last close was traded again, went_on: closed beyond the open)."""
    g, out = (t.o/s).to_numpy(), {}
    for side, sign in (('up', 1), ('down', -1)):
        for lo, hi, name in zip(GAPS, GAPS[1:], ('small', 'middle', 'large')):
            x = t[(sign*g >= lo) & (sign*g < hi)]
            out[f'{side} {name}'] = dict(n=len(x), filled=round(float((x.l <= 0).mean() if sign > 0 else (x.h >= 0).mean()), 3), went_on=round(float((sign*(x.c-x.o) > 0).mean()), 3))
    return out


def gap_name(gap, s):
    """'up small' ... or None for no gap to speak of. gap: log of the open over the last close."""
    z = abs(gap)/s
    return None if z < GAPS[0] else ('up ' if gap > 0 else 'down ')+('small' if z < GAPS[1] else 'middle' if z < GAPS[2] else 'large')


def touched(fit, distance, s):
    """The chance that a level `distance` (log, + above and - below the last close) is traded in the session, from how often past days went that far."""
    z = abs(distance)/s
    return float(np.interp(z, fit['grid'], fit['above' if distance >= 0 else 'below']))


# ----------------------------------------------------------------------------------------------------------------- which way
def fit_open(a, t, ridge=100):
    """The opening gap (log) in units of the expected move: ridge least squares, and how far off it usually is (the middle 80%)."""
    b, y = np.c_[np.ones(len(a)), a], t
    w = np.linalg.solve(b.T@b+np.diag(np.r_[1e-9, np.full(a.shape[1], float(ridge))]), b.T@y)
    off = y-b@w
    return w, float(np.quantile(off, .1)), float(np.quantile(off, .9))


def table(t, names):
    a = t[list(names)].to_numpy(float)
    return np.clip(np.nan_to_num(a, nan=0.), -LIMIT, LIMIT)                       # unknown counts as usual


def fit_way(a, y, ridge):
    """Ridge logistic regression by Newton's method: intercept and weights."""
    a = np.c_[np.ones(len(a)), a]
    w, p = np.zeros(a.shape[1]), np.r_[0., np.full(a.shape[1]-1, ridge)]
    w[0] = np.log(y.mean()/(1-y.mean()))
    for _ in range(50):
        q = 1/(1+np.exp(-a@w))
        step = np.linalg.solve((a*(q*(1-q))[:, None]).T@a+np.diag(p+1e-9), a.T@(y-q)-p*w)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def chance(w, a):
    return 1/(1+np.exp(-(w[0]+a@w[1:])))


def answer(t, target, s=None):
    if target == 'cc':
        return (t.c > 0).to_numpy(float)
    if target == 'oc':
        return (t.c > t.o).to_numpy(float)
    return ((t.c >= BIG*s) if target == 'up' else (t.c <= -BIG*s)).to_numpy(float)


def load():
    return json.loads(FILE.read_text('utf-8'))


def why(part, row, names, n=5):
    """The features that move the chance most, the strongest first: (feature, push in percentage points near 50%)."""
    a = table(pd.DataFrame([row]), names)[0]
    w = np.asarray(part['w'][1:])
    push = (a-np.asarray(part['mean']))*w*25
    order = np.argsort(-np.abs(push))[:n]
    return [(names[i], round(float(push[i]), 1)) for i in order if abs(push[i]) >= .3]
