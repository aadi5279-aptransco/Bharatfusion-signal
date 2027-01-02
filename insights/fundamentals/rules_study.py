"""The user's investing rules (rules.py) and the three questions of the hold check (owners.py) on past prices. Written down before any result was seen, 2 January 2027:

  Shares    today's F&O shares whose company page is saved. The other saved pages were read because those shares led recently, which would flatter every result.
            Companies that failed or were dropped are missing, so every group is compared with the average of the SAME shares over the same days.
  Statements as they were public on the day (a year after 75 days, a quarter after 45 or 60). Today's page, so later restatements are in them.
  Days      the first session of every month; bought at that close and held 250 sessions. EARLIER: starts December 2023 to November 2024. LATER: starts December 2024 to
            December 2025, read once. The months overlap, so there are really two or three independent years here: this can show a direction, not prove it.
  Popular   among the 100 most traded shares of the 50 sessions before (the NIFTY 100 of a past day is not kept). Industry as it is named today.
  P/E       that day's price over the last four published quarters' profit per share; the page keeps twelve quarters, so for most days of EARLIER it is the last full
            year's (repaired after the first run of EARLIER, where the P/E was not known for three days in four; LATER had not been read).
  Read      each rule alone (met against not met), companies that meet all but one or more, all but two, and fewer; the questions of the hold check: all three, two, fewer.
  Use       the lists follow the user's rules whatever the result is; the result is written on them. No rule is changed after this.

READ on 2 January 2027, a year's change against the average of the same shares, EARLIER | LATER (rule met; not met):
  popular   +8.1% | +6.5%;  -12.3% | -9.2%     helped in every one of the 25 months      cyclical  +2.3% | +0.6%;   -4.9% | -2.0%    helped both times
  growing   -1.4% | -0.2%;   -3.4% | -1.4%     helped a little both times                pe        -5.7% | +3.0%;   +2.7% | -1.4%    mixed (30% falls in LATER: 8% against 19%)
  debt      +3.9% | -3.4%;    0.0% | +3.0%     mixed                                     roe       -2.0% | -5.5%;   -0.9% | +4.3%    did not help
  cash      -2.1% | -3.8%;  +10.3% | +9.2%     did not help
  all met   -1.5% (22 cases) | -5.3% (29): too few; one short -1.2% (422) | +2.7% (473); two short -0.4% | -4.1%; fewer -3.9% | +1.1%
  the hold check's three questions: all three -4.7% (246) | +3.1% (386); two -0.6% | -2.1%; one -4.9% | -3.4%
  The list follows all seven rules because the user asked for them; its order does not use this result. Watch-only.

  python -m insights.fundamentals.rules_study EARLIER | LATER
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import numpy as np

from insights.config import ROOT
from insights.fundamentals import analysis as A, rules as R

HOLD = 250
STARTS = dict(EARLIER=('2023-12', '2024-11'), LATER=('2024-12', '2025-12'))


def asof(st, day):
    """A report's metrics, P/E aside, from what was public on the day: what owners.questions needs."""
    from insights.fundamentals.strength import cut
    s = dict(st, **{k: cut(st.get(k), day) for k in ('profit_loss', 'balance_sheet', 'cash_flow', 'ratios')}, quarters=cut(st.get('quarters'), day, True))
    if len(s['profit_loss']['columns']) < 4:
        return None
    profit = A.quarterly(s['quarters'], 'Net Profit')
    grew = round(100*(profit[-1]/profit[-5]-1), 1) if len(profit) >= 5 and A._f(profit[-1]) and A._f(profit[-5]) and profit[-5] > 0 else None
    return dict(metrics=A.metrics(s), quarter=dict(profit=grew))


def cases(when):
    from insights.fundamentals.owners import _passed, questions
    from insights.strong_study import pages
    with np.load(Path(ROOT)/'smart_money'/'panel.npz', allow_pickle=False) as z:
        days, symbols, c, v = z['days'].astype(str), z['symbols'].astype(str), z['close'].astype(float), z['volume'].astype(float)
    col, st, out = {str(s): j for j, s in enumerate(symbols)}, pages(), []
    first = {}
    for i, d in enumerate(days):
        first.setdefault(d[:7], i)
    a, b = STARTS[when]
    for month, i in first.items():
        if not a <= month <= b or i < 20:
            continue
        end = min(i+HOLD, len(days)-1)
        if end-i < HOLD-15:
            continue
        value = np.nan_to_num(np.nanmedian((c*v)[max(0, i-50):i], axis=0))
        busy = {str(symbols[j]) for j in np.argsort(-value)[:100]}
        day, rows = date.fromisoformat(days[i]), []
        for s, x in st.items():
            j = col.get(s)
            if j is None or not np.isfinite(c[i, j]) or not np.isfinite(c[end, j]):
                continue
            m, q = R.measure(x, day), asof(x, day)
            if not m or not q:
                continue
            pe = c[i, j]/m['eps'] if A._f(m['eps']) and m['eps'] else None
            got = R.checks(m, x.get('sector'), x.get('industry'), (s in busy, ''), pe)
            peg = pe/m['profit3'] if A._f(pe) and pe > 0 and A._f(m['profit3']) and m['profit3'] > 0 else None
            asked = [_passed(cs) for *_, cs in questions(dict(q, valuation=dict(pe=pe, peg=peg)))]
            rows.append(dict(symbol=s, month=month, change=min(300., 100*(c[end, j]/c[i, j]-1)), fell=100*(np.nanmin(c[i:end+1, j])/c[i, j]-1) <= -30, rules={r['key']: r['ok'] for r in got},
                             short=len(got)-sum(r['ok'] is True for r in got), known=all(r['ok'] is not None for r in got), yes=sum(x is True for x in asked) if None not in asked else None))
        mean = np.mean([r['change'] for r in rows]) if rows else 0
        for r in rows:
            r['excess'] = r['change']-mean
        out += rows
    return out


def figures(rows):
    if not rows:
        return 'none'
    months = {}
    for r in rows:
        months.setdefault(r['month'], []).append(r['excess'])
    means = [np.mean(x) for x in months.values()]
    return f"n {len(rows):5d}  {np.mean([r['excess'] for r in rows]):+6.1f}% against the average share  middle {np.median([r['excess'] for r in rows]):+6.1f}%  fell 30% {100*np.mean([r['fell'] for r in rows]):3.0f}%  months ahead {sum(m > 0 for m in means)} of {len(means)}"


if __name__ == '__main__':
    when = sys.argv[1] if len(sys.argv) > 1 else ''
    if when not in STARTS:
        sys.exit(__doc__)
    rows = cases(when)
    print(when, len(rows), 'cases,', len({r['symbol'] for r in rows}), 'shares; average change', round(float(np.mean([r['change'] for r in rows])), 1))
    for k in ('growing', 'cyclical', 'popular', 'debt', 'roe', 'cash', 'pe'):
        print(f'{k:9s} met    ', figures([r for r in rows if r['rules'].get(k) is True]))
        print(f'{"":9s} not met', figures([r for r in rows if r['rules'].get(k) is False]))
    full = [r for r in rows if r['known']]
    for name, test in (('all', lambda n: n == 0), ('one short', lambda n: n == 1), ('two short', lambda n: n == 2), ('fewer', lambda n: n > 2)):
        print(f'{name:17s}', figures([r for r in full if test(r['short'])]))
    for n in (3, 2, 1, 0):
        print(f'{n} of 3 questions ', figures([r for r in rows if r['yes'] == n]))
