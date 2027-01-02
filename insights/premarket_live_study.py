"""Replay of the Pre-Market tab's live confirmations on past days (the user, 22 Dec 2026: check the pre-market BUY and SELL
stocks before and after the open and fix the gaps in finding them).

Written before any result was seen. The live record had settled 53 of these signals: 37.7% won, -0.25 R a trade.

Data: five-minute candles of the shares collected for the retest study (research/retest_study/min5, Dec 2023 - Dec 2026)
and the evening build's daily panel. Each day D:
  watchlist     strategies.premarket.evaluate on the daily candles up to D-1 for every share, ranked by
                strategies.premarket.rank (the live code): the candidates, the top 10 gainers and the top 10 losers
  confirmation  premarket_followthrough.assess, the live function unchanged, at every five-minute cutoff from 09:30 to
                11:00 with the last 20 sessions of five-minute candles, fifteen-minute candles built from them and the
                daily candles up to D-1; the first plan of each strategy per share and day is taken
  trade         in at the next five-minute bar's open, out at the plan's stop, its target 1 (the live Track Record exit)
                or 15:05; a bar that touches both counts as the stop; 0.1% round-trip costs
Questions, answered on EARLIER (2024-01-01 to 2025-11-30) only: does the live set make money after costs, and which of
these pre-written variants does: each strategy alone; BUY only or SELL only; entries by 10:00 only; side WITH the list
(a gainer bought, a loser sold) only. A variant must have 100+ trades and a profit factor of 1.1 on EARLIER; LATER
(2025-12-01 to 2026-12-18) is read once for the choice.

Before the full run: 20 days of five-minute candles (the live check reads 20) and fifteen-minute candles built from them
(the live check now does the same; they matched Dhan's exactly). The context-only daily checks are skipped (see
quiet_context; 13 plans on 4 test days came out the same). A 4-share trial on Nov-Dec 2026 (LATER) was seen while fixing
a time-zone bug: 21 trades, nearly all losers; no rule was changed because of it.

RESULT (22 Dec 2026, EARLIER only; 119 shares, 466 sessions):
  live set              12,627 trades  -0.040% a trade  44% won  PF 0.93
  BUY only               7,474         -0.073%          42%      0.87
  SELL only              5,153         +0.007%          47%      1.01
  entries by 10:00       7,091         -0.022%          44%      0.96
  the list's side        5,556         -0.041%          45%      0.93
  one strategy alone    PF 0.89 to 0.97 (the daily + 15m momentum query: 77 trades, PF 1.17, under 100 trades)
No variant passed, so nothing was chosen and LATER was not read. The live setups are marked watch-only with these
numbers (premarket_followthrough.BACKTEST); the live record had said the same (37.7% won, -0.25 R).

  python -m insights.premarket_live_study OUT.pkl
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HOME = Path(os.path.expanduser('~/.bharatsignal-insights'))
STUDY = HOME/'research'/'retest_study'
COST = .1
SPLIT = '2025-11-30'
STEPS = [(9, m) for m in range(30, 60, 5)] + [(10, m) for m in range(0, 60, 5)] + [(11, 0)]


def holidays():
    from insights.exchange_calendar import closures
    out = set()
    for y in (2023, 2024, 2025, 2026):
        try:
            out |= set(closures(y))
        except Exception:
            pass
    return out


def shares():
    rows = json.loads((STUDY/'shares.json').read_text('utf-8'))
    return [r for r in rows if r.get('segment') == 'NSE_EQ' and (STUDY/'min5'/f"EQ-{r['id']}.npz").exists()]


def five(sid):
    with np.load(STUDY/'min5'/f'EQ-{sid}.npz', allow_pickle=False) as z:
        idx = pd.to_datetime(z['time'], unit='s', utc=True).tz_convert('Asia/Kolkata')
        return pd.DataFrame({k: z[k].astype(float) for k in ('open', 'high', 'low', 'close', 'volume')}, index=idx).sort_index()


def daily_panel():
    with np.load(HOME/'smart_money'/'panel.npz', allow_pickle=False) as z:
        days = pd.DatetimeIndex(pd.to_datetime(z['days'].astype(str))).tz_localize('Asia/Kolkata')
        syms = list(z['symbols'].astype(str))
        cols = {k: z[k].astype(float) for k in ('open', 'high', 'low', 'close', 'volume')}
    return days, syms, cols


def daily_of(sym, days, syms, cols):
    if sym not in syms:
        return None
    j = syms.index(sym)
    f = pd.DataFrame({k: cols[k][:, j] for k in cols}, index=days).dropna()
    return f[f.close > 0]


def watchlists(share_rows, days, syms, cols, start='2024-01-01'):
    """{day: {symbol: 'candidate'|'gainer'|'loser'}} from the live ranking on the daily candles up to the day before."""
    from insights.strategies.premarket import evaluate, rank
    dailies = {r['symbol']: daily_of(r['symbol'], days, syms, cols) for r in share_rows}
    out = {}
    for d in days[days >= pd.Timestamp(start, tz='Asia/Kolkata')]:
        now = d.replace(hour=8)
        rows = []
        for sym, f in dailies.items():
            if f is None:
                continue
            part = f[f.index < d]
            if len(part) < 60:
                continue
            try:
                r = evaluate(part, sym, now)
            except Exception:
                r = None
            if r:
                rows.append(r)
        if not rows:
            continue
        ranked = rank(rows, now.isoformat(), limit=10)
        tag = {}
        for x in ranked.get('losers', []):
            tag[x['symbol']] = 'loser'
        for x in ranked.get('gainers', []):
            tag[x['symbol']] = 'gainer'
        for x in ranked.get('candidates', []):
            tag.setdefault(x['symbol'], 'candidate')
        out[str(d.date())] = tag
    return out


def trade(bars, entry_at, plan):
    """Net % and R of one plan: in at the open of the first bar after entry_at, stop or target 1, out by 15:05."""
    after = bars[bars.index > entry_at]
    after = after[after.index.date == entry_at.date()]
    if after.empty:
        return None
    buy = plan['direction'] == 'BUY'
    price = float(after.open.iloc[0])
    stop, target = float(plan['sl']), float(plan['t1'])
    risk = (price - stop) if buy else (stop - price)
    if risk <= 0 or (target - price if buy else price - target) <= 0:
        return None
    out = None
    for t, b in after.iterrows():
        if (b.low <= stop) if buy else (b.high >= stop):
            out = stop if (b.open > stop if buy else b.open < stop) else float(b.open)
            break
        if (b.high >= target) if buy else (b.low <= target):
            out = target
            break
        if t.hour * 60 + t.minute >= 15 * 60 + 5:
            out = float(b.close)
            break
    if out is None:
        out = float(after.close.iloc[-1])
    gross = (out / price - 1) if buy else (1 - out / price)
    return dict(net=100 * gross - COST, r=(gross * price - COST / 100 * price) / risk)


def quiet_context():
    """assess() also runs six daily-chart checks (swing, Positional templates, Gann wave) that it only lists as context:
    they never add or remove a plan, and they took about three quarters of its time. Skipped in this study's processes."""
    from types import SimpleNamespace
    import insights.premarket_followthrough as PF
    none = lambda *a, **k: []
    PF.daily_setups = PF.r1_setups = none
    PF.swing = SimpleNamespace(scan=none)
    PF.swing_opportunities = SimpleNamespace(evaluate=none)
    PF.swing_guide = SimpleNamespace(evaluate=none)
    PF.swing_gann_wave = SimpleNamespace(assess=none)


def one(job):
    """All watchlist days of one share."""
    from datetime import datetime
    from insights.config import IST
    quiet_context()
    from insights.premarket_followthrough import assess
    sym, sid, days_tags, cal = job['symbol'], job['id'], job['days'], job['holidays']
    bars = five(sid)
    days, syms, cols = daily_panel()
    daily = daily_of(sym, days, syms, cols)
    if daily is None or bars.empty:
        return []
    from insights.premarket_followthrough import fifteen_from
    fifteen_all = fifteen_from(bars)
    item = dict(symbol=sym, ticker=sym, id=sid, segment='NSE_EQ', kind='stock', instrument='EQUITY')
    out = []
    for day, tag in days_tags.items():
        d = pd.Timestamp(day, tz='Asia/Kolkata')
        window = bars[(bars.index >= d - pd.Timedelta(days=20)) & (bars.index < d + pd.Timedelta(days=1))]
        f15 = fifteen_all[(fifteen_all.index >= d - pd.Timedelta(days=20)) & (fifteen_all.index < d + pd.Timedelta(days=1))]
        dd = daily[daily.index < d]
        taken = set()
        for h, m in STEPS:
            cutoff = datetime(d.year, d.month, d.day, h, m, tzinfo=IST)      # the live code's own time zone object
            try:
                row = assess(window, dd, f15, item, cutoff, cal)
            except Exception:
                continue
            for plan in row.get('signals') or []:
                key = plan['strategy'] + plan['direction']
                if key in taken:
                    continue
                taken.add(key)
                res = trade(window, pd.Timestamp(cutoff) - pd.Timedelta(minutes=5), plan)
                if res:
                    out.append(dict(day=day, symbol=sym, list=tag, strategy=plan['strategy'], side=plan['direction'],
                                    at=f'{h:02d}:{m:02d}', **res))
    return out


def run(workers=8):
    cal = holidays()
    rows = shares()
    days, syms, cols = daily_panel()
    wl = watchlists(rows, days, syms, cols)
    jobs = []
    for r in rows:
        mine = {day: tags[r['symbol']] for day, tags in wl.items() if r['symbol'] in tags}
        if mine:
            jobs.append(dict(symbol=r['symbol'], id=r['id'], days=mine, holidays=cal))
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(one, jobs, chunksize=1))
    d = pd.DataFrame([x for p in parts for x in p])
    if len(d):
        d['period'] = np.where(d.day <= SPLIT, 'EARLIER', 'LATER')
    return d


def summary(x):
    n = x.net.dropna()
    if not len(n):
        return dict(n=0)
    gain, loss = n[n > 0].sum(), -n[n < 0].sum()
    return dict(n=int(len(n)), mean=round(float(n.mean()), 3), won=int(round(100 * (n > 0).mean())),
                pf=round(float(gain / loss), 2) if loss > 0 else None, r=round(float(x.r.mean()), 3))


if __name__ == '__main__':
    d = run()
    d.to_pickle(sys.argv[1])
    print(len(d), 'trades', d.groupby('period').size().to_dict() if len(d) else {})
