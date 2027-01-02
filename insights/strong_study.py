"""Do strong fundamentals AND strong technicals pick better shares? The test behind the Strong stocks lists.

The user, 30 December 2026: Intraday should show only the most probable momentum shares on both sides, Swing and Positional
only strong shares, Multibagger the best 3 to 5-year growth companies with high ROCE; fundamentals and technicals checked.

Written down before any result was seen:
  Shares       today's F&O shares whose company page was read (30 Dec, before any result: the shares read first for today's
               lists were left out). Companies that failed or were dropped are missing, which flatters every average. Each group is therefore compared with
               the average of the SAME shares over the same days.
  Statements   as they were public on the day (fundamentals/strength.py: a year after 75 days, a quarter after 45 or 60).
  EARLIER / LATER   chosen on signals to 30 Nov 2025; from 1 Dec 2025 read once afterwards. Other lists have been tested on
               this later year before, so it is not fresh.

  intraday     120 F&O shares, five-minute candles. At a decision time a share is a momentum BUY when it is ahead of the
               median share by `lead` times its usual day's range, above its VWAP, on `rvol` times its usual volume for the
               time; SELL is the mirror. In at the next candle's open, stop beyond the VWAP (0.35% to 1.5%), out at 15:15,
               0.1% costs, the best three a side a day by lead x volume. Gates tried: RS rating of the evening before (70+ to
               buy, 30- to sell) and the fundamentals verdict (strong to buy, not strong to sell).
  lists        every fifth session. TREND = stage 2, RS 70+, price checks 6 of 7 or more. STRONG = the fundamentals verdict.
               Bought at the next close and held 20 (swing) or 60 (positional) sessions, 0.5% costs, against the average of
               all the shares. RSI(14) 40-65 at entry (the public checklist) is tried on top.
  long         every 1 July 2018-2023. COMPOUNDER = strength.compounder (ROCE 20%+, growth, cash, little debt). Price growth of
               the next 3 and 5 years against the average of all the shares; and how well the next 3 years' profit growth can be
               told from the last years (fitted on starts to 2020, checked on 2021-2023).

CHOSEN on EARLIER, 30 December 2026, before LATER was read (among versions with 300 trades or more, by profit factor):
  intraday  decided at 10:30, one usual range or more ahead of the median. BUY on 1.5 times the usual volume and a STRONG business
            (502 trades, +0.080%, PF 1.18; without the business check +0.020%, PF 1.04). SELL on 3 times the usual volume, no
            other check (336 trades, +0.118%, PF 1.23).
  lists     nothing beat the average share: STRONG -0.75% in 20 sessions and -1.30% in 60 after costs, TREND+STRONG -0.72% and -0.85%,
            TREND without STRONG +0.19% and +1.46%. The user asked for strong businesses in an up-trend, so TREND+STRONG is shown and
            LATER is read for the record.
  long      COMPOUNDER 17.1% a year over 3 years against 23.5% for all (59 cases). The same: read for the record.
  growth    the model misses by as much as saying the same for everyone (13.8 against 13.5 points): no forecast a company is shown.

  python -m insights.strong_study intraday|lists|long EARLIER|LATER     (long takes a folder of daily closes as well)
  python -m insights.strong_study growth <folder of daily closes>
"""
from __future__ import annotations

import itertools
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.fundamentals import strength as X

SPLIT = '2025-11-30'
PAGES = Path(ROOT)/'fundamentals'/'pages'
CODE = dict(STRONG=2, MIXED=1, WEAK=0, UNKNOWN=-1)


def pages(only=None):
    """symbol -> its statements. The test uses the F&O shares only: the other pages were read first for the shares that lead today,
    and today's leaders would flatter every result."""
    if only is None:
        from insights.smart_money.stretch_swing_study import fno_now
        only = fno_now()
    out = {}
    for p in sorted(PAGES.glob('*.json')):
        if p.stem not in only:
            continue
        try:
            out[p.stem] = json.loads(p.read_text('utf-8'))['statements']
        except (OSError, ValueError, KeyError):
            continue
    return out


def verdicts(st, symbols, days):
    """days x shares: the fundamentals verdict that was public on each day. It only changes when a period becomes public."""
    out = np.full((len(days), len(symbols)), -1, np.int8)
    for j, s in enumerate(symbols):
        if s not in st:
            continue
        cols = {(c, q) for k, q in (('profit_loss', False), ('quarters', True)) for c in (st[s].get(k) or {}).get('columns') or []}
        change = sorted({str(d) for d in (X._public(c, q) for c, q in cols) if d})
        starts = [days[0]]+[d for d in change if days[0] < d <= days[-1]]
        for a, b in zip(starts, starts[1:]+['9999']):
            i, k = np.searchsorted(days, a), np.searchsorted(days, b)
            if i < k:
                out[i:k, j] = CODE[X.judge(X.measure(st[s], date.fromisoformat(days[i])))['verdict']]
    return out


def table(rows, value, week):
    """Mean with a 95% range, a week counting as one draw."""
    x, w = np.asarray(rows[value], float), np.asarray(rows[week])
    ok = np.isfinite(x)
    x, w = x[ok], w[ok]
    if len(x) < 2:
        return dict(n=len(x))
    g = pd.DataFrame(dict(x=x, w=w)).groupby('w')['x'].agg(['sum', 'size'])
    m = x.mean()
    half = 1.96*np.sqrt(((g['sum']-m*g['size'])**2).sum())/len(x)
    loss = -x[x < 0].sum()
    return dict(n=len(x), mean=round(m, 3), low=round(m-half, 3), high=round(m+half, 3), won=int(round(100*(x > 0).mean())),
                pf=round(x[x > 0].sum()/loss, 2) if loss > 0 else None)


# ------------------------------------------------------------------------------------------------- intraday
def study_panel():
    from insights.smart_money import panel as P
    return P.repair(P.from_gap_study(Path(ROOT)/'research'/'gap_study'))[0]


def intraday(period):
    from insights import sector_flow_study as F
    from insights.smart_money import scans as S
    I = F.panel()
    days, syms = I['days'].astype(str), I['symbols'].astype(str)
    pn = study_panel()
    x = S.basics(pn)
    rs = S.rs_rating(x)
    day_range = ((x['h']-x['l'])/x['c']).rolling(20, min_periods=15).mean()
    known = np.searchsorted(pn.days, days)-1                                   # the evening before
    pick = [list(pn.symbols).index(s) if s in set(pn.symbols) else -1 for s in syms]
    get = lambda t: np.where((known[:, None] >= 0) & (np.array(pick)[None] >= 0), t.to_numpy()[np.maximum(known, 0)][:, pick], np.nan)
    rs, usual = get(rs), get(day_range)
    fund = verdicts(pages(), syms, days)
    print('shares with statements', int((fund.max(0) >= 0).sum()), 'of', len(syms))
    o, h, l, c = (I[k] for k in ('open', 'high', 'low', 'close'))
    keep = (days <= SPLIT) if period == 'EARLIER' else (days > SPLIT)
    out = []
    for k in (8, 14, 23):                                                       # decided at 10:00, 10:30 and 11:15
        f = F.features(I, k)
        mkt = np.nanmedian(f['chg'], 1, keepdims=True)
        lead, enter = (f['chg']-mkt)/usual, o[:, :, k+1]
        for side in (1, -1):
            gap = np.clip(side*(enter-f['vwap'])/enter, .0035, .015)
            stop = enter*(1-side*gap)
            worst = (l if side > 0 else h)[:, :, k+1:F.EXIT_SLOT]
            hit = (worst <= stop[:, :, None]) if side > 0 else (worst >= stop[:, :, None])
            res = np.where(hit.any(2), -gap, side*(o[:, :, F.EXIT_SLOT]/enter-1))
            slot = np.where(hit.any(2), hit.argmax(2), 0)
            opened = np.take_along_axis(o[:, :, k+1:F.EXIT_SLOT], slot[:, :, None], 2)[:, :, 0]
            through = hit.any(2) & (slot > 0) & ((opened <= stop) if side > 0 else (opened >= stop))
            res = np.where(through, side*(opened/enter-1), res)-F.COST
            base = (side*(f['close']-f['vwap']) > 0) & np.isfinite(res) & keep[:, None]
            for ld, rv, g_rs, g_f in itertools.product((.5, 1.), (1.5, 3.), (0, 1), (0, 1)):
                on = base & (side*lead >= ld) & (f['rvol'] >= rv)
                if g_rs:
                    on &= (rs >= 70) if side > 0 else (rs <= 30)
                if g_f:
                    on &= (fund == 2) if side > 0 else (fund >= 0) & (fund < 2)
                score = np.where(on, side*lead*f['rvol'], -np.inf)
                top = np.argsort(-score, 1)[:, :3]
                r = np.take_along_axis(res, top, 1)[np.isfinite(np.take_along_axis(score, top, 1))]
                d = np.repeat(np.arange(len(days)), 3)[np.isfinite(np.take_along_axis(score, top, 1)).ravel()]
                out.append(dict(side='BUY' if side > 0 else 'SELL', time={8: '10:00', 14: '10:30', 23: '11:15'}[k], lead=ld, rvol=rv, rs=g_rs, fund=g_f,
                                **table(dict(r=100*r, w=d//5), 'r', 'w')))
    return pd.DataFrame(out)


# --------------------------------------------------------------------------------------- swing and positional
def rsi(c, n=14):
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1/n, adjust=False, min_periods=n).mean(), (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    return 100-100/(1+up/dn.replace(0, np.nan))


def lists(period):
    from insights.smart_money import scans as S
    st = pages()
    pn = study_panel()
    t = S.everything(pn)
    x = t['x']
    days, syms = pn.days.astype(str), pn.symbols.astype(str)
    fund = verdicts(st, syms, days)
    known, liquid = fund >= 0, (x['value'] >= 5e7).to_numpy()
    c = x['c'].to_numpy()
    trend = ((t['stage'] == 2) & (t['rs'] >= 70) & (t['price_checks'] >= 6)).to_numpy()
    r = rsi(x['c'].ffill(limit=5)).to_numpy()
    calm, rs = (r >= 40) & (r <= 65), t['rs'].to_numpy()
    out = []
    for i in range(0, len(days)-1, 5):
        if not '2024-06-01' <= days[i] or (days[i] <= SPLIT) != (period == 'EARLIER'):
            continue
        for hold in (20, 60):
            if i+1+hold >= len(days):
                continue
            ret = 100*(c[i+1+hold]/c[i+1]-1)
            base = known[i] & liquid[i] & np.isfinite(ret)
            if base.sum() < 60:
                continue
            avg = np.nanmean(np.clip(ret[base], -60, 150))
            for name, on in (('all', base), ('TREND', base & trend[i]), ('STRONG', base & (fund[i] == 2)), ('WEAK', base & (fund[i] == 0)),
                             ('TREND+STRONG', base & trend[i] & (fund[i] == 2)), ('TREND, not strong', base & trend[i] & (fund[i] < 2)),
                             ('TREND+STRONG, RSI 40-65', base & trend[i] & (fund[i] == 2) & calm[i]), ('TREND+STRONG, RSI over 65', base & trend[i] & (fund[i] == 2) & (r[i] > 65)),
                             ('TREND+STRONG, top 10 by RS', None)):
                if on is None:
                    j = np.flatnonzero(base & trend[i] & (fund[i] == 2))
                    j = j[np.argsort(-rs[i][j])][:10]
                else:
                    j = np.flatnonzero(on)
                out += [dict(group=name, hold=hold, excess=ret[q]-avg-(.5 if name != 'all' else 0), net=ret[q]-.5, block=i//hold) for q in j]
    d = pd.DataFrame(out)
    rows = [dict(group=g, hold=h, **table(q, 'excess', 'block'), net=round(q['net'].mean(), 2)) for (h, g), q in d.groupby(['hold', 'group'], sort=False)]
    return pd.DataFrame(rows)


def stops(period):
    """TREND+STRONG bought at the next open with a stop of 1, 1.5, 2 or 3 average daily ranges (ATR) or none, sold at the stop (or the open
    below it) or at the close of the 20th (swing) or 60th (positional) session; 0.5% costs. A share is bought again only after it was sold.
    Asked for on 30 Dec 2026 ("always keep min SL"); the size is chosen on EARLIER by the average trade."""
    from insights.smart_money import scans as S
    from insights.smart_money.strong_tech import atr
    st = pages()
    pn = study_panel()
    t = S.everything(pn)
    x = t['x']
    days, syms = pn.days.astype(str), pn.symbols.astype(str)
    fund = verdicts(st, syms, days)
    on = ((t['stage'] == 2) & (t['rs'] >= 70) & (t['price_checks'] >= 6)).to_numpy() & (fund == 2) & (x['value'] >= 5e7).to_numpy()
    calm = rsi(x['c'].ffill(limit=5)).to_numpy()
    a = atr(x).to_numpy()
    o, l, c = (x[k].to_numpy() for k in ('o', 'l', 'c'))
    rows = []
    for kind, hold in (('swing', 20), ('positional', 60)):
        mask = on & (calm >= 40) & (calm <= 65) if kind == 'swing' else on
        for k in (1., 1.5, 2., 3., None):
            got = []
            for j in np.flatnonzero(mask.any(0)):
                free = 0
                for i in np.flatnonzero(mask[:, j]):
                    if i < free or not '2024-06-01' <= days[i] or (days[i] <= SPLIT) != (period == 'EARLIER') or i+hold >= len(days) or not np.isfinite(o[i+1, j]):
                        continue
                    e = o[i+1, j]
                    stop = e-k*a[i, j] if k else -1.
                    end, px = i+hold, None
                    for z in range(i+1, i+hold+1):
                        if np.isfinite(l[z, j]) and l[z, j] <= stop:
                            px, end = (min(o[z, j], stop) if z > i+1 else stop), z
                            break
                    if px is None:
                        q = c[i+1:i+hold+1, j]
                        q = q[np.isfinite(q)]
                        if not len(q):
                            continue
                        px = q[-1]
                    got.append(dict(r=100*(px/e-1)-.5, w=i//hold))
                    free = end+1
            rows.append(dict(kind=kind, stop='none' if k is None else f'{k:g} ATR', **table(pd.DataFrame(got), 'r', 'w')))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------------- three to five years
def _profit(st, year):
    from insights.fundamentals import analysis as A
    p = A.Statements(X.cut(st.get('profit_loss'), date.today()))
    v = dict(zip(p.years, p('Net Profit')))
    return v.get(f'Mar {year}')


def cohorts(folder):
    st, out = pages(), []
    for s, page in st.items():
        f = Path(folder)/f'{s}.npz'
        if not f.exists():
            continue
        z = np.load(f)
        d, c = z['day'].astype(str), z['close']
        for y in range(2018, 2027):
            day = f'{y}-07-01'
            i = np.searchsorted(d, day)
            if i < 200 or i >= len(d) or d[i] > f'{y}-07-15':
                continue
            m = X.measure(page, date(y, 7, 1))
            if not m or m['year'] != f'Mar {y}':
                continue
            row = dict(symbol=s, year=y, compounder=X.compounder(m), verdict=X.judge(m)['verdict'], above200=bool(c[i] > c[i-200:i].mean()),
                       off_high=c[i]/c[max(0, i-250):i+1].max()-1, **{k: m[k] for k in ('roce3', 'roce', 'roe5', 'sales3', 'profit3', 'cash', 'de', 'payout', 'opm', 'opm3', 'financial')})
            for n in (3, 5):
                k = np.searchsorted(d, f'{y+n}-07-01')
                if k < len(d):
                    row[f'cagr{n}'] = 100*((c[k]/c[i])**(1/n)-1)
            a, b = _profit(page, y), _profit(page, y+3)
            if a and b and a > 0:
                row['growth3'] = 100*((b/a)**(1/3)-1) if b > 0 else -100.
            out.append(row)
    return pd.DataFrame(out)


def long(folder, period):
    d = cohorts(folder)
    d = d[d.year <= 2020] if period == 'EARLIER' else d[d.year > 2020]
    rows = []
    for n in (3, 5):
        q = d[np.isfinite(d.get(f'cagr{n}', np.nan))].copy()
        if not len(q):
            continue
        q['excess'] = q[f'cagr{n}']-q.groupby('year')[f'cagr{n}'].transform('mean')
        for name, on in (('all', q.symbol != ''), ('COMPOUNDER', q.compounder), ('COMPOUNDER above its 200-day average', q.compounder & q.above200),
                         ('ROCE 20%+ alone', q.roce3 >= 20), ('STRONG', q.verdict == 'STRONG'), ('WEAK', q.verdict == 'WEAK')):
            g = q[on]
            if len(g):
                rows.append(dict(years=n, group=name, n=len(g), companies=g.symbol.nunique(), cagr=round(g[f'cagr{n}'].mean(), 1), median=round(g[f'cagr{n}'].median(), 1),
                                 excess=round(g.excess.mean(), 1), beat=int(round(100*(g.excess > 0).mean())), doubled=int(round(100*(g[f'cagr{n}'] >= 100*(2**(1/n)-1)).mean())),
                                 lost=int(round(100*(g[f'cagr{n}'] < 0).mean()))))
    return pd.DataFrame(rows)


FEATURES = ('sales3', 'profit3', 'roce3', 'reinvest', 'margin')


def _x(d):
    x = pd.DataFrame(dict(sales3=d.sales3.clip(-10, 50), profit3=d.profit3.clip(-30, 80), roce3=d.roce3.fillna(d.roe5).clip(0, 60),
                          reinvest=(d.roe5.clip(0, 40)*(1-d.payout.clip(0, 100).fillna(20)/100)), margin=(d.opm-d.opm3).clip(-15, 15)))
    return x.fillna(x.median())


def growth(folder):
    """How well the next 3 years' profit growth can be told. A ridge regression on five figures known at the start, fitted on 1 July 2018-2020,
    is compared on 2021-2023 with saying the same (median) growth for everyone and with 'the past 3 years go on'."""
    d = cohorts(folder)
    d = d[np.isfinite(d.get('growth3', np.nan))].copy()
    d['y'] = d.growth3.clip(-60, 120)
    a, b = d[d.year <= 2020], d[(d.year > 2020) & (d.year <= 2023)]
    xa, xb = _x(a), _x(b)
    mu, sd = xa.mean(), xa.std()
    z = ((xa-mu)/sd).to_numpy()
    w = np.linalg.solve(z.T @ z+10*np.eye(z.shape[1]), z.T @ (a.y-a.y.median()).to_numpy())
    b = b.assign(told=a.y.median()+((xb-mu)/sd).to_numpy() @ w, past=b.profit3.clip(-30, 80).fillna(a.y.median()))
    print('fitted on', len(a), 'company-years, checked on', len(b), dict(zip(FEATURES, np.round(w, 1))))
    err = lambda t: round(float((b.y-t).abs().median()), 1)
    print('median miss, points a year: model', err(b.told), '| the same for all', err(a.y.median()), '| the past goes on', err(b.past), '| rank correlation', round(b.told.corr(b.y, method='spearman'), 2))
    for name, q in (('fitted', a.assign(told=a.y.median()+z @ w)), ('checked', b)):
        q = q.assign(third=pd.qcut(q.told, 3, labels=['low', 'middle', 'high']))
        print(name, q.groupby('third', observed=True).y.describe(percentiles=[.25, .5, .75])[['count', '25%', '50%', '75%']].round(0).to_string())
    c = b[b.compounder]
    print('compounders checked:', len(c), c.y.quantile([.25, .5, .75]).round(0).tolist(), '| all:', b.y.quantile([.25, .5, .75]).round(0).tolist())
    ca = a[a.compounder]
    print('compounders fitted:', len(ca), ca.y.quantile([.25, .5, .75]).round(0).tolist(), '| all:', a.y.quantile([.25, .5, .75]).round(0).tolist())


if __name__ == '__main__':
    pd.set_option('display.width', 220, 'display.max_rows', 400, 'display.max_columns', 40)
    kind, period = sys.argv[1], sys.argv[2]
    if kind == 'intraday':
        t = intraday(period)
        print(t.sort_values(['side', 'mean'], ascending=[True, False]).to_string(index=False))
    elif kind == 'stops':
        print(stops(period).to_string(index=False))
    elif kind == 'growth':
        growth(period)
    elif kind == 'lists':
        print(lists(period).to_string(index=False))
    else:
        print(long(sys.argv[3], period).to_string(index=False))
