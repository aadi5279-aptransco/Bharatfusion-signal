"""How good is the next-day forecast? Written down before any result was seen, 2 January 2027.

  Data      daily candles of NIFTY 50 and SENSEX, Bank Nifty, India VIX, S&P 500, Nasdaq, US VIX, US 10-year yield, Brent crude, Nikkei and Hang Seng (public chart data), sessions from
            2011: the opening prices before are not reliable.
  Knowledge EVENING: what the index, Bank Nifty and India VIX show after the close. MORNING: also the US session that ended in the night, yields and crude to that time, and the opening
            prices of Tokyo and Hong Kong, all before 9:00 in India.
  Asked     cc    will it close above the last close?            oc     will it close above its own opening price? (the part that can still be traded after the open)
            up    a close 0.35 expected moves or more above      down   the same below; between them the day is sideways
            range the expected size of the day; a band for its high and low that should hold 80% of the days; how often a level at a distance is touched
  Method    ridge logistic regression, ridge 10, 100, 1000 or 10000, on the evening features, the world features, or both; a small LightGBM (depth 3, 31 leaves at most, 200 trees, rate .02,
            200 cases a leaf) as the challenger. Size: a regression on the average day of 1, 5 and 22 sessions and India VIX.
  EARLIER   2014 to November 2025, each year told by a model fitted on the years before it only. The version with the lowest log loss is taken, one for EVENING and one for MORNING, the same
            for both indices (average of the two). It counts as better than nothing only when its log loss beats the plain share of up days of the years before.
  LATER     December 2025 to December 2026, read once, with the model fitted on 2011 to November 2025 (model.json, which the app uses).
  Shown     hit rate against always saying the more frequent side, log loss gain, the hit rate on days with a chance of 55% and more, whether said chances come true, band coverage.
  Use       the app shows the chances as they are. Where a question has no gain over the plain share, the app says "no edge" and does not call a direction from it.

EARLIER, 2014 to November 2025, 2,926 sessions, NIFTY | SENSEX:
  EVENING cc    right 53.1% | 53.0% against 52.9% | 52.6% for the plain share; on the 453 | 381 days with a chance of 55% and more 59.8% | 60.1%     a small edge, on clear days only
  MORNING cc    right 63.3% | 63.6%; on clear days (2,412 | 2,390) 65.5% | 65.9%                                                                   an edge, and most of it is the gap
  oc            right 53.2% | 53.7%, exactly the plain share, in the evening and in the morning                                                    no edge: nothing here tells where it goes after
                                                                                                                                                the open
  range         the 80% band held 77 to 85% of the days of every year (both indices); the size misses by 31% against 46% for a plain average
LATER, December 2025 to December 2026, 268 sessions, read once on 2 January 2027 (this period is used now: nothing may be tuned on it), NIFTY | SENSEX:
  EVENING cc    right 46.3% | 43.7% against 48.9% | 47.4%                     no edge: the small one of the earlier years is gone, so the app calls no direction from the close alone
  MORNING cc    right 61.6% | 61.6%; on clear days 62.8% | 62.1%; where it said 69% it happened on 72% | 68%                                       the edge holds
  oc            right 50.7% | 54.9%, again exactly the plain share                                                                               no edge
  range         the 80% band held 74.3% | 73.5% of the days
Added after LATER had been read, one fixed version each, nothing chosen on the result (EARLIER, then LATER):
  NIGHT cc      US session, yields and crude known, Asia not: right 59.4% | 58.9%, then 57.8% | 59.0%
  OPEN          side of a gap of 0.2% and more right 88.6% | 90.4%, then 84.4% | 85.9% in the MORNING (85.1% | 87.9%, then 77.2% | 76.0% at NIGHT); the opening price missed by 0.28% | 0.26%,
                then 0.32% | 0.36% of the index (no forecast: 0.39% | 0.36%, then 0.42% | 0.44%); its band, made for 80% of the days, held only 69% | 61% of them in LATER
  After a gap   (to November 2025) small gaps up were filled on 78% of days, middle ones 49%, large ones 24%; going on beyond the open was about a coin toss

  LightGBM was better by 2 points of log loss in 1,000 for the MORNING (44.3 against 42.2), which changes no day worth speaking of; the ridge is used, because its reasons can be shown.

  python -m insights.nextday.study EARLIER | FIT | LATER | NIGHT | OPEN
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.nextday import model as M, world as W

HOME = Path(ROOT)/'nextday'/'study'
SPLIT = pd.Timestamp('2025-11-30')
FIRST, YEARS = pd.Timestamp('2011-01-01'), range(2014, 2026)
SETS = dict(EVENING=dict(evening=M.TECH), MORNING=dict(both=M.TECH+M.WORLD, world=M.WORLD))
NIGHT = tuple(k for k in M.TECH+M.WORLD if k not in M.ASIA)
RIDGES = (10, 100, 1000, 10000)


def data():
    """index -> its table. The download is kept, so every step sees the same candles."""
    HOME.mkdir(parents=True, exist_ok=True)
    out = {}
    files = {k: HOME/f'{k}.csv' for k in W.CODES}
    if not all(p.exists() for p in files.values()):
        got, bad = W.gather(since='19 years')
        if bad:
            raise SystemExit(f'Not all markets answered: {bad}')
        for k, x in got.items():
            x.to_csv(files[k])
    markets = {k: pd.read_csv(p, index_col=0, parse_dates=True) for k, p in files.items()}
    for name in ('NIFTY', 'SENSEX'):
        t = M.rows(name, markets)
        out[name] = t[(t.index >= FIRST) & np.isfinite(t[['c', 'h', 'l', 'o', 'r20', 'd200']]).all(axis=1)]
    return out


def loss(p, y):
    p = np.clip(p, 1e-4, 1-1e-4)
    return float(-(y*np.log(p)+(1-y)*np.log(1-p)).mean())


def told(t, names, kind, target):
    """Each year of EARLIER told by the years before: DataFrame(p, base, y)."""
    out = []
    for year in YEARS:
        past, now = t[t.index < f'{year}-01-01'], t[(t.index.year == year) & (t.index <= SPLIT)]
        fit = M.fit_size(past)
        s = lambda d: M.sigmas(fit, d)
        sp, sn = (s(past), s(now)) if target in ('up', 'down') else (None, None)
        yp, yn = M.answer(past, target, sp), M.answer(now, target, sn)
        a, b = M.table(past, names), M.table(now, names)
        if kind == 'tree':
            import lightgbm as lgb
            g = lgb.train(dict(objective='binary', learning_rate=.02, max_depth=3, num_leaves=31, min_data_in_leaf=200, bagging_fraction=.8, bagging_freq=1, feature_fraction=.7, seed=1, verbose=-1, num_threads=4),
                          lgb.Dataset(a, yp), num_boost_round=200)
            p = g.predict(b)
        else:
            p = M.chance(M.fit_way(a, yp, kind), b)
        out.append(pd.DataFrame(dict(p=p, base=yp.mean(), y=yn), index=now.index))
    return pd.concat(out)


def score(d):
    side = np.where(d.base >= .5, 1, 0)
    sure = (d.p >= .55) | (d.p <= .45)
    return dict(n=len(d), gain=round(1000*(loss(d.base, d.y)-loss(d.p, d.y)), 2), hit=round(100*((d.p >= .5) == (d.y == 1)).mean(), 1), plain=round(100*(side == d.y).mean(), 1), sure=int(sure.sum()),
                sure_hit=round(100*((d.p >= .5) == (d.y == 1))[sure].mean(), 1) if sure.any() else None)


def said(d, cuts=(0, .4, .45, .5, .55, .6, 1)):
    """Do the chances come true? Of the days told p, how many were up."""
    g = d.groupby(pd.cut(d.p, cuts), observed=True)
    return {f'{int(100*k.left)}-{int(100*k.right)}%': (len(x), round(100*x.p.mean()), round(100*x.y.mean())) for k, x in g}


def ranges(past, now):
    """Coverage of the 80% band, and whether the touch chances come true, on days the size model has not seen."""
    fit = M.fit_size(past)
    s = M.sigmas(fit, now)
    ok = np.isfinite(s)
    t, s = now[ok], s[ok]
    k = fit['k80']
    plain = np.exp(M.size_of(past)).mean()
    real = np.exp(M.size_of(t)).to_numpy()
    touch = {}
    for d in (.25, .5, .75, 1., 1.5):                                            # levels d sigma away
        touch[d] = (round(100*M.touched(fit, d*1., 1.)), round(100*float((t.h >= d*s).mean())), round(100*M.touched(fit, -d*1., 1.)), round(100*float((t.l <= -d*s).mean())))
    return dict(n=len(t), gaps={k: (v['n'], round(100*v['filled']), round(100*v['went_on'])) for k, v in M.fit_gaps(t, s).items()}, band=round(100*float(((t.h <= k*s) & (t.l >= -k*s)).mean()), 1), width=round(100*float((2*k*s).mean()), 2), error=round(100*float(np.abs(np.log(real/s)).mean()), 1),
                plain=round(100*float(np.abs(np.log(real/plain)).mean()), 1), touch=touch)


def earlier():
    T, best = data(), {}
    for when, sets in SETS.items():
        for target in M.TARGETS:
            rows = []
            for name, names in sets.items():
                for kind in RIDGES+('tree',):
                    got = [score(told(t, names, kind, target)) for t in T.values()]
                    rows.append((np.mean([g['gain'] for g in got]), name, kind, got))
            rows.sort(key=lambda r: -r[0])
            best[when, target] = next(r for r in rows if r[2] != 'tree')[1:3]                       # a tree that wins is not used: see RESULT
            print(f'{when:8s}{target:5s}', ' | '.join(f'{n} {k} {g:+.2f}' for g, n, k, _ in rows[:4]), '| worst', f'{rows[-1][1]} {rows[-1][2]} {rows[-1][0]:+.2f}')
            for i, x in zip(T, rows[0][3]):
                print('            ', i, x)
    for i, t in T.items():
        r = [ranges(t[t.index < f'{y}-01-01'], t[(t.index.year == y) & (t.index <= SPLIT)]) for y in YEARS]
        print(i, 'range: 80% band held', [x['band'] for x in r], 'width %', [x['width'] for x in r], 'error', round(np.mean([x['error'] for x in r]), 1), 'against', round(np.mean([x['plain'] for x in r]), 1))
    (HOME/'choice.json').write_text(json.dumps({f'{a}:{b}': list(v) for (a, b), v in best.items()}))
    return best


def night():
    """The third reading, added after LATER was read: the US session is known and Asia has not opened (every weekend). One version, the ridge of the MORNING (100), nothing chosen."""
    T = data()
    for target in M.TARGETS:
        for i, t in T.items():
            past, now = t[t.index <= SPLIT], t[t.index > SPLIT]
            size = M.fit_size(past)
            w = M.fit_way(M.table(past, NIGHT), M.answer(past, target, M.sigmas(size, past)), 100)
            d = pd.DataFrame(dict(p=M.chance(w, M.table(now, NIGHT)), base=M.answer(past, target, M.sigmas(size, past)).mean(), y=M.answer(now, target, M.sigmas(size, now))), index=now.index)
            print('NIGHT', target, i, 'EARLIER', score(told(t, NIGHT, 100, target)), 'LATER', score(d))


def opening():
    """The likely opening price, added with the NIGHT reading: ridge 100, NIGHT and MORNING knowledge, nothing chosen. Error against saying that it opens at the last close."""
    T = data()
    for when, names in (('NIGHT', NIGHT), ('MORNING', M.TECH+M.WORLD)):
        for i, t in T.items():
            for period, pairs in (('EARLIER', [(t[t.index < f'{y}-01-01'], t[(t.index.year == y) & (t.index <= SPLIT)]) for y in YEARS]), ('LATER', [(t[t.index <= SPLIT], t[t.index > SPLIT])])):
                got = []
                for past, now in pairs:
                    size = M.fit_size(past)
                    s, n = M.sigmas(size, past), M.sigmas(size, now)
                    w, lo, hi = M.fit_open(M.table(past, names), (past.o/s).to_numpy())
                    p = np.c_[np.ones(len(now)), M.table(now, names)]@w
                    got.append(pd.DataFrame(dict(y=100*now.o, p=100*p*n, lo=100*(p+lo)*n, hi=100*(p+hi)*n)))
                d = pd.concat(got)
                big = d.p.abs() >= .2
                print('OPEN', when, i, period, 'misses by', round(d.y.sub(d.p).abs().mean(), 3), '% against', round(d.y.abs().mean(), 3), '| right side', round(100*(np.sign(d.p) == np.sign(d.y)).mean(), 1), '%, when 0.2% or more is expected',
                      round(100*(np.sign(d.p) == np.sign(d.y))[big].mean(), 1), f'% of {big.sum()} | band held', round(100*((d.y >= d.lo) & (d.y <= d.hi)).mean(), 1))


def fit_all():
    """model.json from 2011 to November 2025 with the chosen versions."""
    T, out = data(), {}
    choice = json.loads((HOME/'choice.json').read_text())
    for i, t in T.items():
        past = t[t.index <= SPLIT]
        size = M.fit_size(past)
        s = M.sigmas(size, past)
        parts = {}
        for key, (name, kind) in {**choice, **{f'NIGHT:{k}': ('night', 100) for k in M.TARGETS}}.items():
            when, target = key.split(':')
            names = NIGHT if when == 'NIGHT' else SETS[when][name]
            a, y = M.table(past, names), M.answer(past, target, s)
            w = M.fit_way(a, y, kind)
            parts.setdefault(when, {})[target] = dict(names=list(names), w=[round(float(x), 5) for x in w], mean=[round(float(x), 4) for x in a.mean(0)], base=round(float(y.mean()), 4))
        size = {k: ([round(float(v), 5) for v in x] if isinstance(x, list) else round(float(x), 5)) for k, x in size.items()}
        for when, names in (('NIGHT', NIGHT), ('MORNING', M.TECH+M.WORLD)):
            w, lo, hi = M.fit_open(M.table(past, names), (past.o/s).to_numpy())
            parts[when]['open'] = dict(names=list(names), w=[round(float(x), 5) for x in w], low=round(lo, 4), high=round(hi, 4))
        out[i] = dict(size=size, gaps=M.fit_gaps(past[np.isfinite(s)], s[np.isfinite(s)]), **parts)
    M.FILE.write_text(json.dumps(dict(fitted='2011 to November 2025', index=out), indent=1), 'utf-8')
    print('written', M.FILE, M.FILE.stat().st_size)


def later():
    T, m = data(), M.load()['index']
    for i, t in T.items():
        now, past = t[t.index > SPLIT], t[t.index <= SPLIT]
        s = M.sigmas(m[i]['size'], now)
        for when in SETS:
            for target in M.TARGETS:
                p = m[i][when][target]
                d = pd.DataFrame(dict(p=M.chance(np.asarray(p['w']), M.table(now, p['names'])), base=p['base'], y=M.answer(now, target, s)), index=now.index)
                print(i, when, target, score(d), said(d) if target in ('cc', 'oc') else '')
        print(i, 'range', ranges(past, now))


if __name__ == '__main__':
    dict(EARLIER=earlier, NIGHT=night, OPEN=opening, FIT=fit_all, LATER=later).get(sys.argv[1] if len(sys.argv) > 1 else '', lambda: print(__doc__))()
