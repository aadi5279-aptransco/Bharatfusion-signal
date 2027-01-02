"""Is a company's growth speeding up? The user's query for swing trades (31 December 2026):

    sales growth of the last twelve months (TTM) above the yearly sales growth of the last three years, and a TTM net profit above zero

The user wanted it from Chartink. Its terms do not allow showing its results in another program, so the app asks the same question of the company
pages it already keeps (fundamentals/book.py), and CHARTINK below asks it on Chartink itself. On 31 December 2026 both gave the same answer
for 19 of 20 large shares (Coal India differed: consolidated against standalone figures can).

TTM growth is the last four quarters against the four before them. Older quarters are not on the page, so they are worked back from the
page's own year-on-year growth of each quarter (whole per cents, so the result can be half a point off). The three-year rate is the yearly
growth between the last full year and the one three years before. Everything can be asked as of a past day, with what was public then.
"""
from __future__ import annotations

from datetime import date

from insights.fundamentals import analysis as A
from insights.fundamentals.strength import cut

_f = A._f
# Paste the two lines one after the other into "Magic filters" on chartink.com/screener. The first is TTM growth > 3-year growth written without a
# cube root: (TTM/TTM a year ago) cubed, times the sales of three years ago, against the sales of the last year. Checked there on 31 December 2026.
CHARTINK = ('quarterly sum(net sales,4) * quarterly sum(net sales,4) * quarterly sum(net sales,4) * 3 years ago yearly net sales greater than '
            '4 quarters ago sum(net sales,4) * 4 quarters ago sum(net sales,4) * 4 quarters ago sum(net sales,4) * yearly net sales',
            'TTM Net profit greater than 0')


def _row(table, *names):
    for k, v in ((table or {}).get('rows') or {}).items():
        if any(k.lower().startswith(n) for n in names):
            return v
    return []


def ttm(values, yoy):
    """(sum of the last four quarters, its growth on the four before in %), None when a quarter is missing."""
    last, g = values[-4:], yoy[-4:]
    if len(last) < 4 or not all(_f(x) for x in last):
        return None, None
    before = values[-8:-4]
    if len(before) < 4 or not all(_f(x) for x in before):
        before = [x/(1+y/100) for x, y in zip(last, g)] if len(g) == 4 and all(_f(y) and y > -100 for y in g) else []
    base = sum(before)
    return sum(last), round(100*(sum(last)/base-1), 1) if before and base > 0 else None


def measure(st, asof=None):
    """dict(sales_ttm, sales3, profit_ttm, profit_growth, quarter, year, passes) from what was public on `asof` (left out: all of the page); None when a part is unknown."""
    asof = asof or date.max                          # today: all that is on the page is public
    q, y = cut(st.get('quarters'), asof, True), cut(st.get('profit_loss'), asof)
    sales, profit = _row(q, 'sales', 'revenue'), _row(q, 'net profit')
    _, growth = ttm(sales, _row(q, 'yoy sales'))
    earned, profit_growth = ttm(profit, [])
    year = [v for v in _row(y, 'sales', 'revenue') if _f(v)]
    cols = y['columns']
    three = A.cagr(year[-4], year[-1], 3) if len(year) >= 4 and len(cols) >= 4 and len(year) == len(cols) and int(cols[-1].split()[-1])-int(cols[-4].split()[-1]) == 3 else None
    if growth is None or three is None or earned is None:
        return None
    return dict(sales_ttm=growth, sales3=three, profit_ttm=round(earned, 1), profit_growth=profit_growth, quarter=q['columns'][-1], year=cols[-1], passes=bool(growth > three and earned > 0))
