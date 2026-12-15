"""What each scan, setup and the ranking model did on past prices. Run once; the results go to results.py.

Written before the results were seen (15 December 2026):
  Periods   EARLIER: signals from 1 July 2024 to 30 November 2025 choose anything that needs choosing.
            LATER: 1 December 2025 to the end of the data, read once with everything fixed.
  Universe  shares with an average traded value of one crore rupees a day over 20 sessions. Today's NSE list only:
            companies that were delisted are missing, which flatters every result a little.
  Lists     a share counts on the first session it joins a list (not on it in the ten sessions before). It is bought
            at the next session's close and judged 20 and 60 sessions later against the average liquid share over the
            same days, after 0.5% costs.
  Setups    VCP, 10 EMA box and Darvas box are followed as trades with their stops and trailing exits (trades.py).
  Ranges    95%, with all signals of one week counted as one draw.
  Keep      a list is shown with its measured result whatever it is; the tabs lead with what did best in both periods.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from insights.smart_money import panel as P, scans as S, trades as T

EARLIER = ('2024-07-01', '2025-11-30')
LATER = ('2025-12-01', '2026-12-31')
FIRST = '2024-06-01'
HOLD = (20, 60)


def period(day):
    return 'EARLIER' if EARLIER[0] <= day <= EARLIER[1] else 'LATER' if LATER[0] <= day <= LATER[1] else None


def _patterns(job):
    path, days = job
    pn = P.Panel.load(path)
    t = S.light(pn)
    return {d: S.pattern_lists(pn, t, d) for d in days}


def patterns(path, days, workers=3):
    chunks = [(str(path), list(days[i::workers])) for i in range(workers)]
    out = {}
    with ProcessPoolExecutor(workers) as pool:
        for part in pool.map(_patterns, chunks):
            out.update(part)
    return out


def summary(rows, key='excess'):
    """Average with its 95% range; all signals of one week are one draw."""
    if not len(rows):
        return dict(n=0)
    g = rows.groupby(pd.to_datetime(rows['day']).dt.to_period('W'))[key].agg(['sum', 'size'])
    mean = g['sum'].sum()/g['size'].sum()
    spread = 1.96*np.sqrt(((g['sum']-mean*g['size'])**2).sum())/g['size'].sum()
    return dict(n=int(len(rows)), mean=round(float(mean), 2), low=round(float(mean-spread), 2), high=round(float(mean+spread), 2),
                won=int(round(100*(rows[key] > 0).mean())))


def list_events(pn, t, lists, pats):
    """First appearances on every list, with their 20 and 60-session results."""
    c = t['x']['c'].to_numpy()
    mkt = t['x']['market'].to_numpy()
    days = pn.days
    out = []
    names = list(lists)+['vcp', 'darvas', 'ema10']
    for name in names:
        if name in lists:
            on = lists[name].to_numpy()
        else:
            on = np.zeros(c.shape, bool)
            col = {s: j for j, s in enumerate(pn.symbols)}
            for d, rows in pats.items():
                i = int(np.searchsorted(days, d))
                for s, info in rows[name].items():
                    if name != 'vcp' or info['state'] == 'VCP':
                        on[i, col[s]] = True
        before = np.zeros_like(on)
        for k in range(1, 11):
            before[k:] |= on[:-k]
        first = on & ~before
        for i, j in zip(*np.nonzero(first)):
            if days[i] < FIRST or period(days[i]) is None:
                continue
            row = dict(scan=name, day=days[i], symbol=pn.symbols[j], period=period(days[i]))
            for hold in HOLD:
                a, b = i+1, i+1+hold
                if b < len(days) and np.isfinite(c[a, j]) and np.isfinite(c[b, j]):
                    row[f'ret{hold}'] = 100*(c[b, j]/c[a, j]-1)-T.COST
                    row[f'excess{hold}'] = row[f'ret{hold}']-100*(mkt[b]/mkt[a]-1)
            out.append(row)
    return pd.DataFrame(out)


def setup_trades(pn, t, pats):
    """VCP, 10 EMA box and Darvas box as trades."""
    x = t['x']
    o, h, l, c = (pn.data[n] for n in ('open', 'high', 'low', 'close'))
    lines = {n: x[n].to_numpy() for n in ('ema10', 'ema21', 'ema50')}
    col = {s: j for j, s in enumerate(pn.symbols)}
    out, busy = [], {}
    for d in sorted(pats):
        i = int(np.searchsorted(pn.days, d))
        for kind in ('vcp', 'ema10', 'darvas'):
            for s, info in pats[d][kind].items():
                j = col[s]
                if busy.get((kind, s), -1) >= i:
                    continue
                if kind == 'vcp':
                    if info['state'] != 'VCP':
                        continue
                    pivot, stop = info['pivot'], info['stop']
                    brk = next((k for k in range(i, min(i+11, len(c))) if c[k, j] > pivot), None)
                    if brk is None or np.nanmin(l[i:brk+1, j]) <= stop:
                        continue
                else:
                    brk, stop = i, info['bottom']
                    if kind == 'darvas' and info['tall'] > .15:
                        continue
                if period(pn.days[brk]) is None:
                    continue
                tr = T.follow(o[:, j], h[:, j], l[:, j], c[:, j], lines[T.TRAIL[kind]][:, j], brk+1, stop, kind)
                if tr is None:
                    continue
                busy[(kind, s)] = tr['exit_i'] if tr.get('exit_i') is not None else len(c)
                if tr.get('exit') is None:
                    continue
                out.append(dict(scan=kind, day=pn.days[brk], symbol=s, period=period(pn.days[brk]), net=T.net(tr), days=(tr['exit_i'] or len(c))-tr['entry_i'],
                                why=tr['why'], risk=100*(tr['entry']-tr['stop'])/tr['entry'], open=bool(tr.get('open'))))
    return pd.DataFrame(out)


def run(out_dir, workers=3):
    out_dir = Path(out_dir)
    pn = P.from_gap_study(Path(os.path.expanduser('~/.bharatsignal-insights/research/gap_study')))
    path = out_dir/'panel.npz'
    pn.save(path)
    pn = P.Panel.load(path)
    t = S.everything(pn)
    lists = S.all_lists(t)
    days = [d for d in pn.days if d >= FIRST]
    pats = patterns(path, days, workers)
    ev = list_events(pn, t, lists, pats)
    tr = setup_trades(pn, t, pats)
    ev.to_pickle(out_dir/'events.pkl')
    tr.to_pickle(out_dir/'trades.pkl')
    pd.to_pickle(pats, out_dir/'patterns.pkl')
    return ev, tr


if __name__ == '__main__':
    ev, tr = run(sys.argv[1])
    for (name, per), g in ev.groupby(['scan', 'period']):
        print(name, per, '20d', summary(g.dropna(subset=['excess20']), 'excess20'), '60d', summary(g.dropna(subset=['excess60']), 'excess60'))
    for (name, per), g in tr.groupby(['scan', 'period']):
        print('TRADE', name, per, summary(g, 'net'), 'days', round(g.days.mean()), 'open', int(g.open.sum()))


def model_study(out_dir, picks=20, every=20):
    """Walk forward: retrain every `every` sessions on all finished labels, then hold the top `picks` for 20 sessions.
    Compared with the top `picks` by RS rating alone and with the average liquid share."""
    from insights.smart_money import model as M
    out_dir = Path(out_dir)
    pn = P.Panel.load(out_dir/'panel.npz')
    t = S.everything(pn)
    f = M.measures(t)
    excess, y_rank = M.target(t)
    days = [d for d in pn.days if d >= '2024-12-01' and period(d)]
    liquid = t['x']['liquid']
    out, model, trained = [], None, None
    for k, d in enumerate(days):
        if k % every == 0:
            model, used = M.train_until(t, f, y_rank, d)
            trained = d
            print('trained up to', d, 'on', used, 'sessions', flush=True)
        if k % M.EVERY:
            continue
        sc = M.score(model, f, d, liquid)
        if len(sc) < 100:
            continue
        ex = excess.loc[d]
        rs = t['rs'].loc[d].dropna()
        top = sc.sort_values(ascending=False).index[:picks]
        rs_top = rs.sort_values(ascending=False).index[:picks]
        both = ex.reindex(sc.index)
        ic = pd.Series(sc.values).corr(pd.Series(both.values), method='spearman')
        out.append(dict(day=d, period=period(d), model=100*ex.reindex(top).mean()-T.COST, rs=100*ex.reindex(rs_top).mean()-T.COST,
                        bottom=100*ex.reindex(sc.sort_values().index[:picks]).mean()-T.COST, ic=ic, trained=trained))
    d = pd.DataFrame(out).dropna(subset=['model'])
    d.to_pickle(out_dir/'model.pkl')
    return d


EXITS = dict(published=None, ema21=('ema21', False, T.LONGEST), ema50=('ema50', False, T.LONGEST), hold60=(None, False, 60))
FILTERS = ('none', 'breadth', 'market')


def market_ok(x):
    """Two market filters known at each close: half the liquid shares above their 50-day average, or the
    equal-weight average of liquid shares above its own 50-day average."""
    return dict(none=pd.Series(True, index=x['c'].index), breadth=x['breadth'] >= .5,
                market=x['market'] > x['market'].rolling(50, min_periods=50).mean())


def exit_study(out_dir):
    """Every setup with every exit and market filter: trades as in setup_trades, the exit and filter varied."""
    out_dir = Path(out_dir)
    pn = P.Panel.load(out_dir/'panel.npz')
    pats = pd.read_pickle(out_dir/'patterns.pkl')
    x = S.basics(pn)
    ok = {k: v.to_numpy() for k, v in market_ok(x).items()}
    o, h, l, c = (pn.data[n] for n in ('open', 'high', 'low', 'close'))
    lines = {n: x[n].to_numpy() for n in ('ema10', 'ema21', 'ema50')}
    col = {s: j for j, s in enumerate(pn.symbols)}
    out = []
    for exit_name, spec in EXITS.items():
        for filt in FILTERS:
            busy = {}
            for d in sorted(pats):
                i = int(np.searchsorted(pn.days, d))
                for kind in ('vcp', 'ema10', 'darvas'):
                    for s, info in pats[d][kind].items():
                        j = col[s]
                        if busy.get((kind, s), -1) >= i:
                            continue
                        if kind == 'vcp':
                            if info['state'] != 'VCP':
                                continue
                            pivot, stop = info['pivot'], info['stop']
                            brk = next((k for k in range(i, min(i+11, len(c))) if c[k, j] > pivot), None)
                            if brk is None or np.nanmin(l[i:brk+1, j]) <= stop:
                                continue
                        else:
                            brk, stop = i, info['bottom']
                            if kind == 'darvas' and info['tall'] > .15:
                                continue
                        if period(pn.days[brk]) is None or not ok[filt][brk]:
                            continue
                        if spec is None:
                            tr = T.follow(o[:, j], h[:, j], l[:, j], c[:, j], lines[T.TRAIL[kind]][:, j], brk+1, stop, kind)
                        else:
                            name, delay, longest = spec
                            tr = T.follow(o[:, j], h[:, j], l[:, j], c[:, j], lines[name][:, j] if name else None, brk+1, stop, kind, delay, longest)
                        if tr is None:
                            continue
                        busy[(kind, s)] = tr['exit_i'] if tr.get('exit_i') is not None else len(c)
                        if tr.get('exit') is None:
                            continue
                        out.append(dict(exit=exit_name, filter=filt, scan=kind, day=pn.days[brk], symbol=s, period=period(pn.days[brk]), net=T.net(tr),
                                        days=(tr['exit_i'] or len(c))-tr['entry_i'], open=bool(tr.get('open'))))
    d = pd.DataFrame(out)
    d.to_pickle(out_dir/'exits.pkl')
    return d


def filter_lists(out_dir):
    """The lists' 60-session results with each market filter."""
    out_dir = Path(out_dir)
    pn = P.Panel.load(out_dir/'panel.npz')
    x = S.basics(pn)
    ok = {k: v for k, v in market_ok(x).items()}
    ev = pd.read_pickle(out_dir/'events.pkl')
    rows = []
    for filt in FILTERS:
        g = ev[ev['day'].map(ok[filt]).astype(bool)].copy()
        g['filter'] = filt
        rows.append(g)
    return pd.concat(rows)
