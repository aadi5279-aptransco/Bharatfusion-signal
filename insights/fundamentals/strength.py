"""Is the business behind a share strong? One checklist for the Intraday, Swing, Positional and Multibagger lists.

The user, 30 December 2026: show only strong shares, with fundamentals and technicals both checked. The thresholds were taken
from the public pre-buy checklist of stock-analyze.com (ROCE above 15% over 3-5 years, debt to equity under 0.5 or interest
cover above 4, operating cash at least 80% of profit) and from the app's own QGLP import (growth), and written down before
any result was seen; strong_study.py holds what they did on past prices.

Everything can be asked as of a past day: a year counts from 75 days after it ended and a quarter from 45 days (60 for
March), the time companies have to publish. The statements are today's page, so later restatements are in them.
"""
from __future__ import annotations

from datetime import date, timedelta

from insights.fundamentals import analysis as A

MONTHS = dict(Jan=1, Feb=2, Mar=3, Apr=4, May=5, Jun=6, Jul=7, Aug=8, Sep=9, Oct=10, Nov=11, Dec=12)
YEAR_LAG = 75
STRONG, WEAK = .7, .4                    # share of the known checks that must be met
NEEDED = 4                               # known checks below which nothing is said
_f = A._f


def ended(column):
    """The last day of 'Mar 2024', or None (TTM and other headings)."""
    try:
        name, year = str(column).replace(' (S)', '').split()     # (S): standalone, before the group reported as one
        m, y = MONTHS[name], int(year)
    except (KeyError, ValueError):
        return None
    return date(y+(m == 12), m % 12+1, 1)-timedelta(days=1)


def _public(column, quarter):
    d = ended(column)
    return None if d is None else d+timedelta(days=(60 if d.month == 3 else 45) if quarter else YEAR_LAG)


def cut(table, asof, quarter=False):
    """The columns that were public on `asof`. TTM is dropped: it holds quarters that may not have been."""
    cols = (table or {}).get('columns') or []
    keep = [i for i, c in enumerate(cols) if _public(c, quarter) and _public(c, quarter) <= asof]
    return dict(columns=[str(cols[i]).replace(' (S)', '') for i in keep],
                rows={k: [v[i] if i < len(v) else None for i in keep] for k, v in ((table or {}).get('rows') or {}).items()})


def _yoy(xs):
    """Change of the last quarter against the same one a year before, in %; None when the base is not positive."""
    if len(xs) < 5 or not _f(xs[-1]) or not _f(xs[-5]) or xs[-5] <= 0:
        return None
    return round(100*(xs[-1]/xs[-5]-1), 1)


def _mean(xs):
    xs = [x for x in xs if _f(x)]
    return round(sum(xs)/len(xs), 1) if xs else None


def measure(st, asof=None):
    """The figures the checks use, from what was public on `asof` (today when left out)."""
    asof = asof or date.today()
    s = dict(st, **{k: cut(st.get(k), asof) for k in ('profit_loss', 'balance_sheet', 'cash_flow', 'ratios')},
             quarters=cut(st.get('quarters'), asof, True), shareholding=cut(st.get('shareholding'), asof, True))
    if len(s['profit_loss']['columns']) < 3:
        return None
    m = A.metrics(s)
    q = s['quarters']
    sales, profit = A.quarterly(q, 'Sales', 'Revenue'), A.quarterly(q, 'Net Profit')
    hist = m['history']
    last4 = [x for x in profit[-4:] if _f(x)]
    held = A.quarterly(s['shareholding'], 'Promoters')
    fin = bool(m['financial'])
    roe = [h for h in (m.get('roe'), ) if _f(h)]
    return dict(financial=fin, year=(m['years'] or [None])[-1], quarter=(q['columns'] or [None])[-1],
                roce=m['roce'], roce3=_mean([h['roce'] for h in hist[-3:]]), roe=roe[0] if roe else None, roe5=m['roe_avg5'],
                sales3=m['sales_cagr3'], profit3=m['profit_cagr3'], sales5=m['sales_cagr5'], profit5=m['profit_cagr5'],
                q_sales=_yoy(sales), q_profit=_yoy(profit), profit_year=round(sum(last4), 1) if len(last4) == 4 else m['profit'],
                losses3=sum(1 for h in hist[-3:] if _f(h['profit']) and h['profit'] <= 0),
                de=m['debt_equity'], cover=m['interest_cover'], cash=m['cash_conversion'], opm=m['opm'], opm3=m['opm_3y_ago'], payout=m['payout'],
                promoters=held[-1] if held else None, promoters_ch=round(held[-1]-held[-5], 2) if len(held) >= 5 and _f(held[-1]) and _f(held[-5]) else None)


def _any(*xs):
    """True when one is true, None when nothing is known."""
    known = [x for x in xs if x is not None]
    return any(known) if known else None


def _at(x, fn):
    return fn(x) if _f(x) else None


def checks(m):
    """[(what is asked, the figure, met / not met / unknown)] in the order they are read."""
    fin = m['financial']
    out = [('Return on equity 13% or more', m['roe5'], _at(m['roe5'], lambda x: x >= 13))] if fin else [
        ('ROCE 15% or more, 3-year average', m['roce3'], _at(m['roce3'], lambda x: x >= 15)),
        ('Debt under half of equity, or interest covered 4 times', m['de'], _any(_at(m['de'], lambda x: x <= .5), _at(m['cover'], lambda x: x >= 4))),
        ('Cash from operations at least 80% of profit, 5 years', m['cash'], _at(m['cash'], lambda x: x >= .8))]
    return out+[
        ('Sales growing 10% a year or more, 3 years', m['sales3'], _at(m['sales3'], lambda x: x >= 10)),
        ('Profit growing 10% a year or more, 3 years', m['profit3'], _at(m['profit3'], lambda x: x >= 10)),
        ('Latest quarter: profit above a year ago', m['q_profit'], _at(m['q_profit'], lambda x: x > 0)),
        ('No loss in the last 3 years or the last 4 quarters', m['profit_year'], _at(m['profit_year'], lambda x: x > 0 and not m['losses3'])),
        ('Promoters did not sell more than 2 points in a year', m['promoters_ch'], _at(m['promoters_ch'], lambda x: x >= -2))]


def judge(m):
    """STRONG, MIXED, WEAK or UNKNOWN with the checks behind it. A company is never strong when it loses money, earns under
    12% on its capital (10% on equity for lenders) or turned less than half of its profit into cash."""
    if not m:
        return dict(verdict='UNKNOWN', met=0, of=0, checks=[])
    rows = checks(m)
    known = [ok for _, _, ok in rows if ok is not None]
    met = sum(known)
    said = {'Debt under half of equity, or interest covered 4 times':
            ', '.join(f'{name} {v}' for name, v in (('debt ÷ equity', m['de']), ('cover', m['cover'])) if _f(v))}
    out = dict(met=met, of=len(known), checks=[dict(check=a, value=v, ok=ok, **({'text': said[a]} if said.get(a) else {})) for a, v, ok in rows])
    earns = next(ok for a, _, ok in rows if a.startswith('No loss'))
    if len(known) < NEEDED:
        return dict(out, verdict='UNKNOWN')
    if earns is False or met <= WEAK*len(known):
        return dict(out, verdict='WEAK')
    earning = m['roe5'] if m['financial'] else m['roce3']
    sound = _f(earning) and earning >= (10 if m['financial'] else 12) and (m['financial'] or not _f(m['cash']) or m['cash'] >= .5)
    return dict(out, verdict='STRONG' if sound and met >= STRONG*len(known) else 'MIXED')


def compounder(m, peg=None):
    """The multibagger rule: high and lasting ROCE, growth, little debt and real cash. Banks and lenders have no ROCE and are
    judged on return on equity. PEG up to 2 when the price is known."""
    if not m or m['losses3']:
        return False
    ok = lambda x, fn: _f(x) and fn(x)
    grows = ok(m['sales3'], lambda x: x >= 12) and ok(m['profit3'], lambda x: x >= 15)
    cheap = peg is None or 0 < peg <= 2
    if m['financial']:
        return bool(grows and cheap and ok(m['roe5'], lambda x: x >= 15))
    return bool(grows and cheap and ok(m['roce3'], lambda x: x >= 20) and ok(m['roce'], lambda x: x >= 18) and ok(m['cash'], lambda x: x >= .8)
                and (ok(m['de'], lambda x: x <= .5) or ok(m['cover'], lambda x: x >= 4)))
