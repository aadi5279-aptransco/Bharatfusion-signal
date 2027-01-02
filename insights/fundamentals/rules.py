"""The user's rules for investing (2 January 2027), asked of the company pages the app keeps:

  Growing companies                                     sales and profit up 10% a year or more over 3 years
  Do not invest in cyclical or commodity business       by the company's industry (CYCLICAL below): its profit follows a price or a cycle it does not set
  Not in popular stocks                                 not in the NIFTY 100 and not among the 100 most traded shares
  Low debt companies                                    debt at most half of equity
  High ROE for last 10 years                            15% or more on average, and under 10% in one year at most
  CFO > 80% of PAT for 10 years cumulative              all cash from operations of the ten years against all profit of the ten years
  PE < 30                                               price over the profit per share of the last four quarters, and above zero

A company that misses one rule narrowly (NEAR) is shown after those that meet all, with the rule it misses. Popular and cyclical are yes or no: there is no narrow miss.

Banks and lenders borrow as their business and their operating cash is their lending, so low debt and cash are not asked of them. Everything can be asked as of a past
day, with what was public then. What these rules did on past prices: rules_study.py.
"""
from __future__ import annotations

from datetime import date

from insights.fundamentals import analysis as A
from insights.fundamentals.strength import cut

_f = A._f
NEAR = dict(growth=7, debt=.75, roe=12, cash=.65, pe=40)   # how far a rule may be missed and still be a narrow miss
YEARS, LEAST = 10, 7                       # years asked for; fewer than seven known years say nothing
# The source's industries whose profit follows a commodity price or an economic cycle. A company inside one can be an exception: the rule is the user's.
CYCLICAL_SECTORS = {'Automobiles', 'Agricultural, Commercial & Construction Vehicles', 'Cement & Cement Products', 'Consumable Fuels', 'Diversified Metals', 'Ferrous Metals', 'Non - Ferrous Metals',
                    'Gas', 'Metals & Minerals Trading', 'Minerals & Mining', 'Oil', 'Petroleum Products', 'Realty', 'Textiles & Apparels', 'Paper, Forest & Jute Products', 'Other Construction Materials',
                    'Power', 'Construction'}
CYCLICAL = {'Edible Oil', 'Sugar', 'Tea & Coffee', 'Commodity Chemicals', 'Petrochemicals', 'Carbon Black', 'Dyes And Pigments', 'Industrial Gases', 'Fertilizers', 'Iron & Steel Products', 'Castings & Forgings',
            'Electrodes & Refractories', 'Airline', 'Shipping', 'Ship Building & Allied Services', 'Hotels & Resorts', 'Stockbroking & Allied', 'Dredging', 'Aluminium', 'Copper', 'Zinc', 'Other Agricultural Products',
            'Tyres & Rubber Products', 'Cement & Cement Products', 'Plywood Boards/ Laminates', 'Meat Products including Poultry', 'Seafood', 'Trading & Distributors', 'Commodity Trading'}


def cyclical(sector, industry):
    """(is it, its name); (None, None) when the industry is not known."""
    if not sector and not industry:
        return None, None
    return bool(sector in CYCLICAL_SECTORS or industry in CYCLICAL or industry in CYCLICAL_SECTORS), industry or sector


def measure(st, asof=None):
    """The ten-year figures from what was public on `asof` (left out: all of the page)."""
    asof = asof or date.max
    s = dict(st, **{k: cut(st.get(k), asof) for k in ('profit_loss', 'balance_sheet', 'cash_flow', 'ratios')}, quarters=cut(st.get('quarters'), asof, True))
    if len(s['profit_loss']['columns']) < 4:
        return None
    m = A.metrics(s)
    pl, bs, cf = (A.Statements(s[k]) for k in ('profit_loss', 'balance_sheet', 'cash_flow'))
    profit, cash = dict(zip(pl.years, pl('Net Profit'))), dict(zip(cf.years, cf('Cash from Operating Activity')))
    equity = {y: (a or 0)+(b or 0) for y, a, b in zip(bs.years, bs('Equity Capital'), bs('Reserves')) if _f(a) or _f(b)}
    roe = []
    for before, y in zip(bs.years, bs.years[1:]):
        e0, e1, p = equity.get(before), equity.get(y), profit.get(y)
        if _f(p) and _f(e0) and _f(e1) and e0+e1 > 0:
            roe.append(round(200*p/(e0+e1), 1))
        elif _f(p) and _f(e1) and e1 <= 0:
            roe.append(-100.)                                  # the losses have eaten the equity: no return to speak of
    both = [(cash[y], profit[y]) for y in pl.years[-YEARS:] if _f(cash.get(y)) and _f(profit.get(y))]
    eps = A.quarterly(s['quarters'], 'EPS in Rs')[-4:]
    eps = sum(eps) if len(eps) == 4 and all(_f(x) for x in eps) else A.last(pl('EPS in Rs'))       # the page keeps twelve quarters: before them, the last full year
    roe = roe[-YEARS:]
    return dict(financial=bool(m['financial']), year=pl.years[-1], sales3=m['sales_cagr3'], profit3=m['profit_cagr3'], de=m['debt_equity'],
                roe=round(sum(roe)/len(roe), 1) if len(roe) >= LEAST else None, roe_low=min(roe) if len(roe) >= LEAST else None, roe_weak=sum(x < 10 for x in roe) if len(roe) >= LEAST else None, roe_years=len(roe),
                cash=round(sum(c for c, _ in both)/sum(p for _, p in both), 2) if len(both) >= LEAST and sum(p for _, p in both) > 0 else None, cash_years=len(both),
                eps=round(eps, 2) if _f(eps) else None)


def _at(x, test):
    return bool(test(x)) if _f(x) else None


def checks(m, sector, industry, popular, pe):
    """[dict(key, check, value, text, ok)]; ok None: not known. Questions that do not fit a lender are left out. popular: (is it, why) or None."""
    cyc, name = cyclical(sector, industry)
    grow = None if not _f(m['sales3']) or not _f(m['profit3']) else m['sales3'] >= 10 and m['profit3'] >= 10
    num = lambda v, unit='': '' if not _f(v) else f'{v:g}{unit}'
    out = [dict(key='growing', check='Growing: sales and profit up 10% a year or more, 3 years', text=f"sales {num(m['sales3'], '%')}, profit {num(m['profit3'], '%')}" if grow is not None else '', ok=grow),
           dict(key='cyclical', check='Not a cyclical or commodity business', text=name or '', ok=None if cyc is None else not cyc),
           dict(key='popular', check='Not a popular share', text=(popular or (None, ''))[1] or '', ok=None if popular is None or popular[0] is None else not popular[0])]
    if not m['financial']:
        out.append(dict(key='debt', check='Low debt: at most half of equity', text=num(m['de'], ' of equity'), ok=_at(m['de'], lambda x: x <= .5)))
    out.append(dict(key='roe', check='High ROE for 10 years: 15% or more on average, under 10% in one year at most',
                    text=f"{num(m['roe'], '%')} over {m['roe_years']} years, lowest {num(m['roe_low'], '%')}" if _f(m['roe']) else f"only {m['roe_years']} years known", ok=None if not _f(m['roe']) else m['roe'] >= 15 and m['roe_weak'] <= 1))
    if not m['financial']:
        out.append(dict(key='cash', check='Cash from operations above 80% of profit, 10 years together', text=f"{100*m['cash']:.0f}% over {m['cash_years']} years" if _f(m['cash']) else '', ok=_at(m['cash'], lambda x: x > .8)))
    out.append(dict(key='pe', check='P/E under 30', text=num(round(pe, 1)) if _f(pe) else '', ok=_at(pe, lambda x: 0 < x < 30)))
    near = dict(growing=min(m['sales3'], m['profit3']) >= NEAR['growth'] if grow is not None else False, debt=_f(m['de']) and m['de'] <= NEAR['debt'],
                roe=_f(m['roe']) and m['roe'] >= NEAR['roe'] and m['roe_weak'] <= 2, cash=_f(m['cash']) and m['cash'] >= NEAR['cash'], pe=_f(pe) and 0 < pe <= NEAR['pe'])
    for r in out:
        r['near'] = r['ok'] is False and bool(near.get(r['key']))
    return out


def judge(rows):
    met, known = sum(r['ok'] is True for r in rows), sum(r['ok'] is not None for r in rows)
    return dict(met=met, known=known, of=len(rows), all=met == len(rows), near=met == len(rows)-1 and any(r['near'] for r in rows), missed=[r['key'] for r in rows if r['ok'] is False], unknown=[r['key'] for r in rows if r['ok'] is None])
