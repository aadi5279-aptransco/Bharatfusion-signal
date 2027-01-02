"""Back-test of the user's two swing strategies and the Bollinger squeeze screen (smart_money/own_setups.py).

Written down on 1 January 2027 before any result was seen.
  Data      the app's daily panel of every NSE share (splits taken out). EARLIER 1 July 2024 - 30 November 2025 chooses, LATER from
            1 December 2025 is read once with the choice. That year was read before for other swing lists, so it is not fresh.
  Trade     a signal counts on its first day in `gap` sessions. Within WAIT sessions the first day trading above the trigger buys at the
            trigger, or at the open when that is above it; an open more than 3% above is skipped; a stop touched first cancels it. Risk must be
            0.5 to 12% of the entry (15% for the squeeze). Out at the stop (the open when it gapped), at the target from the next day on, on a
            close under the trailing average (sold at the next open), or at the close of the last session. 0.5% costs for the round trip.
  inside    as the user wrote it: windows of 5, 10 and 20 sessions after the cross; the day's 3 or 5 strongest industries
  pullback  as the user wrote it: the cross above the 21 EMA after a close under it, after a touch, or either
  Both      filters: none; stage 2 with RS 70 or more; the average share above its 50-day average; both. Target 2R, 3R or none; 20 sessions;
            with and without a trailing exit on a close under the 21 EMA
  squeeze   stops: the 20-day average, the day's low, the lower band, 2 ATR; filters as above; 60 sessions; target 3R, or none; trailing exit on
            a close under the 20-day average, the 50-day average, or none
  Choice    the best average on EARLIER with 100 trades or more. It is called a trade only if it made money on EARLIER and on LATER; the
            average of all its variants is shown beside it, because the best of many looks better than it is.

EARLIER, 1 January 2027: every version of all three lost. As written: inside -1.34% (window 10, 3 sectors, 3R, 291 trades), pullback -1.04% (3,425), squeeze
-2.54% (205). The best versions of this round: -0.38%, -0.66%, -1.41%.

  REPAIR    written after that and before LATER was read, on EARLIER only: the entry at the first touch of the trigger or at the open after the first
            close above it; the stop as written, or at least 2 or 3 ATR(14) under the trigger; shares trading 6 or 50 crore a day; stage 2 with RS 70 or
            more, with and without the market filter; the signal day on 1.5 times the usual volume (an inside day: on less than usual), or within 10% of
            the 52-week high; 10 or 20 sessions (squeeze 20 or 60); no target, 1.5R or 3R; with and without the trailing exit. 1,296 versions of each.
  Also      both swing rules on one-hour candles of the 200 most traded shares of 2023 (ema3_study.py), 432 versions: about zero, the best +0.17% and +0.08%
            a trade. Not used.

RESULT, average net per cent a trade (trades, won), LATER read once on 1 January 2027 after the choice:
                          as written, 3R                            the best repair of EARLIER
               EARLIER             LATER                 EARLIER             LATER
    inside     -0.71 (851, 24%)    -0.97 (701, 20%)      +0.78 (113, 49%)    -0.68 (138, 43%)     stage 2 and RS 70+, bought after a close above the high, 2 ATR stop
    pullback   -1.01 (3,465, 26%)  -0.88 (2,584, 25%)    +0.24 (237, 49%)    -1.44 (172, 42%)     1.5 times the usual volume, 50 crore a day, 3 ATR stop, 1.5R
    squeeze    -2.56 (202, 16%)    -2.08 (181, 20%)      -0.20 (115, 31%)    -1.79 (116, 27%)     within 10% of the 52-week high, 2 ATR stop, out under the 20-day average
  The screen names no stop: "as written" uses the signal day's low. Nothing made money in both periods: watch only. The close stops do the damage (three in four
  trades are stopped), and the repairs that looked good on the first period did not last.

  python -m insights.own_setups_study EARLIER
  python -m insights.own_setups_study REPAIR
  python -m insights.own_setups_study LATER
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.sector_flow import industry_map
from insights.smart_money import own_setups as OS, panel as P, scans as S
from insights.smart_money.study import EARLIER, LATER, market_ok

COST, WAIT, CHASE = .5, 5, .03
CHOICE = Path(ROOT)/'smart_money'/'own_setups_choice.json'
SWING = dict(hold=20, risk=(.5, 12.), gap=5)
POSITIONAL = dict(hold=60, risk=(.5, 15.), gap=10)


def trades(a, on, trigger, stop, lo, hi, *, hold, risk, gap, line=None, targets=(None,), confirm=False):
    """Every trade for each target: rows of (i, j, entry day, exit day, net %, R, how). a: dict of arrays o h l c. confirm: buy at the open after the first
    close above the trigger instead of at its first touch."""
    o, h, l, c = a['o'], a['h'], a['l'], a['c']
    n = len(c)
    before = np.zeros_like(on)
    for s in range(1, gap+1):
        before[s:] |= on[:-s]
    out = {k: [] for k in targets}
    for i, j in zip(*np.nonzero(on & ~before)):
        if not lo <= i < hi:
            continue
        tg, sp = trigger[i, j], stop[i, j]
        if not (np.isfinite(tg) and np.isfinite(sp)) or sp >= tg:
            continue
        e = None
        for d in range(i+1, min(i+1+WAIT, n-1 if confirm else n)):
            if not np.isfinite(o[d, j]):
                continue
            if confirm:
                if l[d, j] <= sp:
                    break
                if c[d, j] > tg:
                    if np.isfinite(o[d+1, j]) and sp < o[d+1, j] <= tg*(1+CHASE):
                        e, entry = d+1, o[d+1, j]
                    break
                continue
            if l[d, j] <= sp and h[d, j] <= tg:
                break
            if h[d, j] > tg:
                if o[d, j] <= tg*(1+CHASE):
                    e, entry = d, max(o[d, j], tg)
                break
        if e is None:
            continue
        r = 100*(entry-sp)/entry
        if not risk[0] <= r <= risk[1]:
            continue
        for k in targets:
            got = _walk(o, h, l, c, e, j, entry, sp, entry+k*(entry-sp) if k else None, hold, line)
            if got:
                net = 100*(got[0]/entry-1)-COST
                out[k].append((i, j, e, got[1], net, net/r, got[2]))
    return out


def _walk(o, h, l, c, e, j, entry, stop, target, hold, line):
    n = len(c)
    last = e+hold-1
    for z in range(e, min(last, n-1)+1):
        if not np.isfinite(l[z, j]):
            continue
        if l[z, j] <= stop:
            return (min(o[z, j], stop) if z > e else stop), z, 'stop'
        if target and z > e and h[z, j] >= target:
            return max(o[z, j], target), z, 'target'
        if line is not None and z > e and np.isfinite(line[z, j]) and c[z, j] < line[z, j]:
            for q in range(z+1, min(z+4, n)):
                if np.isfinite(o[q, j]):
                    return o[q, j], q, 'trail'
            return None
    return (c[last, j], last, 'time') if last < n and np.isfinite(c[last, j]) else None


def stats(rows, days, mkt):
    if len(rows) < 2:
        return dict(n=len(rows))
    d = pd.DataFrame(rows, columns=['i', 'j', 'e', 'z', 'net', 'r', 'how'])
    d['week'] = pd.to_datetime([str(days[i]) for i in d.i]).to_period('W')
    d['excess'] = d.net-100*(mkt[d.z]/mkt[d.e]-1)
    g = d.groupby('week').net.agg(['sum', 'size'])
    half = 1.96*np.sqrt(((g['sum']-d.net.mean()*g['size'])**2).sum())/len(d)
    loss = -d.net[d.net < 0].sum()
    return dict(n=len(d), won=round(100*float((d.net > 0).mean())), mean=round(float(d.net.mean()), 2), low=round(float(d.net.mean()-half), 2), high=round(float(d.net.mean()+half), 2),
                pf=round(float(d.net[d.net > 0].sum()/loss), 2) if loss else None, r=round(float(d.r.mean()), 2), excess=round(float(d.excess.mean()), 2), held=round(float((d.z-d.e+1).mean()), 1),
                how={k: round(100*v) for k, v in d.how.value_counts(normalize=True).items()})


def setup():
    pn = P.Panel.load(Path(ROOT)/'smart_money'/'panel.npz')
    t = S.everything(pn)
    p = OS.parts(t, industry_map(ROOT))
    x = t['x']
    arr = {k: x[k].to_numpy() for k in 'ohlc'}
    ok = pd.DataFrame(np.repeat(market_ok(x)['market'].to_numpy()[:, None], len(pn.symbols), 1), index=x['c'].index, columns=x['c'].columns)
    strong = (t['stage'] == 2) & (t['rs'] >= 70)
    filters = dict(none=pd.DataFrame(True, index=ok.index, columns=ok.columns), strong=strong, market=ok, both=strong & ok)
    lines = {'none': None, 'ema21': p['e21'].to_numpy(), 'sma20': OS.bands(p)[0].to_numpy(), 'sma50': x['sma50'].to_numpy()}
    return pn, p, arr, {k: v.to_numpy() for k, v in filters.items()}, lines, x['market'].to_numpy()


def variants(p):
    """name -> (strategy, settings, (on, trigger, stop))."""
    for w in (5, 10, 20):
        for top in (3, 5):
            yield 'inside', dict(window=w, top=top), OS.inside(p, w, top)
    for cross in ('close', 'touch', 'any'):
        yield 'pullback', dict(cross=cross), OS.pullback(p, cross)
    for stop in ('mid', 'low', 'lower', 'atr'):
        yield 'squeeze', dict(stop=stop), OS.squeeze(p, stop)


_G = {}


def _ready():
    pn, p, arr, filters, lines, mkt = setup()
    c, h = p['c'], p['h']
    v = pd.DataFrame(pn.data['volume'], index=c.index, columns=c.columns)
    value, usual = (c*v).rolling(50, min_periods=40).median(), v.rolling(50, min_periods=40).mean()
    _G.update(pn=pn, p=p, arr=arr, filters=filters, lines=lines, mkt=mkt, liquid={6: (value >= 6e7).to_numpy(), 50: (value >= 5e8).to_numpy()},
              extra={'none': np.ones(c.shape, bool), 'volume': (v >= 1.5*usual).to_numpy(), 'quiet': (v < usual).to_numpy(), 'high': (c >= .9*h.rolling(252, min_periods=200).max()).to_numpy()})


def _repair(job):
    name, atr, confirm, crore, f, extra, hold, period = job
    _G or _ready()
    p = _G['p']
    on, tg, sp = OS.squeeze(p, 'atr') if name == 'squeeze' and atr else OS.rule(name, p)
    on, tg, sp = on.to_numpy() & _G['filters'][f] & _G['liquid'][crore] & _G['extra'][extra], tg.to_numpy(), sp.to_numpy()
    if atr:
        sp = np.minimum(sp, tg-atr*p['a14'].to_numpy())
    lo, hi = (int(np.searchsorted(_G['pn'].days, d, side=s)) for d, s in zip(dict(EARLIER=EARLIER, LATER=LATER)[period], ('left', 'right')))
    out = []
    for ln in ('none', 'sma20' if name == 'squeeze' else 'ema21'):
        got = trades(_G['arr'], on, tg, sp, lo, hi, line=_G['lines'][ln], targets=(None, 1.5, 3.), confirm=confirm, hold=hold, risk=(.5, 15.), gap=10 if name == 'squeeze' else 5)
        for k, rows in got.items():
            out.append(dict(name=name, atr=atr, confirm=confirm, crore=crore, filter=f, extra=extra, hold=hold, line=ln, target=k or 0, **stats(rows, _G['pn'].days, _G['mkt'])))
    return out


def repair():
    from concurrent.futures import ProcessPoolExecutor
    jobs = [(n, a, c, cr, f, x, h, 'EARLIER') for n in OS.PLAN for a in (0, 2., 3.) for c in (False, True) for cr in (6, 50) for f in ('none', 'strong', 'both')
            for x in ('none', 'quiet' if n == 'inside' else 'volume', 'high') for h in ((20, 60) if n == 'squeeze' else (10, 20))]
    with ProcessPoolExecutor(5, initializer=_ready) as pool:
        d = pd.DataFrame([r for part in pool.map(_repair, jobs, chunksize=6) for r in part])
    pick = {}
    for name, g in d.groupby('name', sort=False):
        ok = g[g.n >= 100].sort_values('mean', ascending=False)
        print(f"\n{name}: {len(ok)} versions with 100+ trades, average {ok['mean'].mean():+.2f}%, {int((ok['mean'] > 0).sum())} above zero")
        print(ok.drop(columns=['name', 'how']).head(6).to_string(index=False))
        b = ok.iloc[0]
        pick[name] = {k: b[k].item() if hasattr(b[k], 'item') else b[k] for k in ('atr', 'confirm', 'crore', 'filter', 'extra', 'hold', 'line', 'target')}
    (CHOICE.with_name('own_setups_repair.json')).write_text(json.dumps(pick, indent=1), 'utf-8')
    print(pick)


def both(period):
    """The chosen repair beside the rule as written (its own stop, the first touch, no filter; 3R)."""
    pick = json.loads(CHOICE.with_name('own_setups_repair.json').read_text('utf-8'))
    rows = []
    for name, c in pick.items():
        hold = 60 if name == 'squeeze' else 20
        written = [x for x in _repair((name, 0, False, 6, 'none', 'none', hold, period)) if x['line'] == 'none' and x['target'] == 3.]
        got = [x for x in _repair((name, c['atr'], c['confirm'], c['crore'], c['filter'], c['extra'], c['hold'], period)) if x['line'] == c['line'] and x['target'] == c['target']]
        rows += [dict(x, version=v) for v, xs in (('as written', written), ('repaired', got)) for x in xs]
    print(period, '\n', pd.DataFrame(rows)[['name', 'version', 'n', 'won', 'mean', 'low', 'high', 'pf', 'r', 'excess', 'held', 'how']].to_string(index=False))


def run(period):
    pn, p, arr, filters, lines, mkt = setup()
    lo, hi = (int(np.searchsorted(pn.days, d, side=s)) for d, s in zip(EARLIER if period == 'EARLIER' else LATER, ('left', 'right')))
    chosen = json.loads(CHOICE.read_text('utf-8')) if period == 'LATER' else None
    out = []
    for name, setting, (on, tg, sp) in variants(p):
        rule = POSITIONAL if name == 'squeeze' else SWING
        for f, mask in filters.items():
            for ln in (('none', 'sma20', 'sma50') if name == 'squeeze' else ('none', 'ema21')):
                got = trades(arr, on.to_numpy() & mask, tg.to_numpy(), sp.to_numpy(), lo, hi, line=lines[ln], targets=(None, 3.) if name == 'squeeze' else (None, 2., 3.), **rule)
                for k, rows in got.items():
                    out.append(dict(name=name, **setting, filter=f, line=ln, target=k or 0, **stats(rows, pn.days, mkt)))
    d = pd.DataFrame(out)
    return d, chosen


def main(period):
    pd.set_option('display.width', 250, 'display.max_columns', 30)
    if period == 'REPAIR':
        return repair()
    if period == 'LATER':
        both('EARLIER')
        return both('LATER')
    d, chosen = run(period)
    pd.set_option('display.width', 220, 'display.max_columns', 30, 'display.max_rows', 200)
    show = ['filter', 'line', 'target', 'n', 'won', 'mean', 'low', 'high', 'pf', 'r', 'excess', 'held']
    keys = dict(inside=['window', 'top'], pullback=['cross'], squeeze=['stop'])
    pick = {}
    for name, g in d.groupby('name', sort=False):
        ok = g[g.n >= 100]
        print(f'\n{name}: {len(g)} variants, {len(ok)} with 100+ trades, average of their averages {ok["mean"].mean():+.2f}%, {100*(ok["mean"] > 0).mean():.0f}% of them above zero')
        plain = g[(g['filter'] == 'none') & (g.line == 'none')]
        print('as written:\n', plain[keys[name]+show].to_string(index=False))
        if period == 'EARLIER':
            best = ok.sort_values('mean', ascending=False)
            print('best:\n', best[keys[name]+show].head(8).to_string(index=False))
            b = best.iloc[0]
            pick[name] = {k: (int(b[k]) if k in ('window', 'top') else float(b[k]) if k == 'target' else b[k]) for k in keys[name]+['filter', 'line', 'target']}
        else:
            c = chosen[name]
            m = g
            for k, v in c.items():
                m = m[m[k] == v]
            print('chosen on EARLIER:', c, '\n', m[show+['how']].to_string(index=False))
    if pick:
        CHOICE.write_text(json.dumps(pick, indent=1), 'utf-8')
        print('\nchosen', pick)


if __name__ == '__main__':
    main(sys.argv[1])
