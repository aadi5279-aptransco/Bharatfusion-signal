"""Who holds the share, and why: the extra layer on a fundamental report that helps to decide whether to keep a share.

From the user's post of 2 January 2027 (Cupid fell 53% in a month while "mutual funds held it"): index funds hold what the index contains, whatever the price, so
their holding says nothing about the business. The layer therefore
  1. splits the mutual funds' holding of the company's own filing into the part of index funds and the part managers chose (fund_book.py, filings.py);
  2. never counts a holding of any fund as a reason to hold; who holds it can only warn;
  3. asks the three questions of the post's last line, QGARP: is it a quality business, does it grow, is the price reasonable? (report figures only);
  4. names what would change the answer.

The decision (written rules, 2 January 2027): a question is passed when two thirds of its known checks are met.
  HOLD           all three passed and no counted warning
  CHECK FIRST    two passed with at most one counted warning, or all three with one or two
  NOT SUPPORTED  one or none passed, two with both warnings on, or the company lost money in the last four quarters
Counted are the two signs that said the same in both periods of owners_study.py (COUNTED); the others are shown, not counted. The three questions themselves did worse than
the average share on starts of 2024 and better on starts of 2025 (rules_study.py): a check-list for your own judgement, not a forecast.
"""
from __future__ import annotations

from datetime import date, timedelta

from insights.fundamentals.analysis import _f

INDEX_ONLY, CHOSEN = .8, 2.                       # share of the funds' holding that is index money; % of the company chosen by managers
COUNTED = ('CROWD', 'TREND')
RESULT = dict(
    line='Tested on 500 shares drawn by lot, filings of 2023 to 2026: shares that fund managers had chosen did no better than others. A holding of funds is no reason to hold.',
    rows=[dict(name='Chosen by fund managers (2% or more)', earlier='+3.7% against +6.3%', later='+5.8% against +5.7%', said='no advantage'),
          dict(name='Held by index funds only', earlier='middle share -3.0% (14 cases)', later='middle share -11.3% (16 cases)', said='few cases, poor both times'),
          dict(name='Shareholders up 50% in a year', earlier='33% fell 30% or more, others 25%', later='40%, others 22%', said='deep falls more often: counted'),
          dict(name='Under its 200-day average', earlier='+2.8% against +7.2%', later='+1.4% against +12.4%', said='lower average: counted'),
          dict(name='Managers added 1 point or more in a year', earlier='+4.5% against +3.0%', later='+7.6% against +5.2%', said='a little better: shown only'),
          dict(name='Promoters sold 2 points, or pledged 10%', earlier='mixed', later='mixed', said='turned round: shown only'),
          dict(name='Quality, growth and price all passed', earlier='-4.7% in a year against the average share', later='+3.1%', said='not reliable: a check-list')],
    note='Change in 120 sessions after the filing was published, against the middle share of the draw, compared within the same size. The last row is one year on F&O shares. EARLIER: filings to March 2025; '
         'LATER: September 2025 and March 2026, read once.')
KINDS = dict(NONE='No mutual fund holds it', INDEX='Held by index funds, not by choice', LITTLE='Hardly any active fund has chosen it', CHOSEN='Active fund managers have chosen it')


def parts(f, book):
    """The funds' holding (% of the company) split into index funds and the rest, on the day of the book."""
    mf, issuer = f['pct'].get('mf', 0.), f.get('issuer')
    price = (book or {}).get('price', {}).get(issuer)
    index = None
    if book and issuer:
        from insights.fundamentals.fund_book import index_part
        rows, crore = index_part(book, issuer)
        if price and f.get('shares'):
            index = min(round(100*crore*1e7/(price*f['shares']), 3), mf)
        elif not crore:
            index = 0.
    active = round(mf-index, 3) if index is not None else None
    if mf < .05:
        group = 'NONE'
    elif active is None:
        group = None
    elif index >= INDEX_ONLY*mf:
        group = 'INDEX'
    else:
        group = 'CHOSEN' if active >= CHOSEN else 'LITTLE'
    return dict(mf=mf, index=index, active=active, group=group)


def said(day):
    """'2026-09-30' -> '30 September 2026'."""
    d = date.fromisoformat(str(day))
    return f'{d.day} {d:%B %Y}'


def _ch(a, b):
    return round(a-b, 2) if _f(a) and _f(b) else None


def signs(now, year, part, was, rk, price):
    """[(sign, met / not met / unknown, what it says)]"""
    n1, n0 = (now.get('holders') or {}).get('total'), ((year or {}).get('holders') or {}).get('total')
    crowd = round(100*(n1/n0-1)) if n0 and n1 else None
    sold = _ch(now['pct'].get('promoters'), (year or {}).get('pct', {}).get('promoters'))
    act = _ch(part['active'], (was or {}).get('active'))
    pledged, dma = now.get('pledged'), (rk or {}).get('dma200')
    return [('CROWD', None if crowd is None else crowd >= 50, None if crowd is None else f'Shareholders {"up" if crowd >= 0 else "down"} {abs(crowd)}% in a year, from {n0:,} to {n1:,}'
             + ('. A crowd of new small holders arrived: many buyers are already in.' if crowd >= 50 else '.')),
            ('PLEDGE', None if pledged is None else pledged >= 10, None if pledged is None else f'Promoters have pledged {pledged:.1f}% of their shares.' + (' Lenders can sell them when the price falls.' if pledged >= 10 else '')),
            ('SOLD', None if sold is None else sold <= -2, None if sold is None else f'Promoters hold {now["pct"].get("promoters", 0):.1f}%, {sold:+.1f} points in a year.'),
            ('FUNDS', None if act is None else act <= -1, None if act is None else f'Fund managers hold about {part["active"]:.1f}% by their own choice, {act:+.1f} points in a year.'
             + (' Shares they added to did a little better in both test periods.' if act >= 1 else '')),
            ('TREND', None if not _f(dma) or not _f(price) else price < dma, None if not _f(dma) or not _f(price) else f'The price is {abs(100*(price/dma-1)):.0f}% {"under" if price < dma else "above"} its 200-day average.')]


def _check(text, value, ok, unit=''):
    return dict(check=text, value=round(value, 2) if _f(value) else None, unit=unit, ok=None if ok is None else bool(ok))


def _when(x, test):
    return test(x) if _f(x) else None


def questions(r):
    """Quality, growth and price from the report: [(key, question, checks)]."""
    m, v, q = r.get('metrics') or {}, r.get('valuation') or {}, r.get('quarter') or {}
    fin = bool(m.get('financial'))
    capital = m.get('roe_avg5') if fin else m.get('roce_avg5')
    safe = None if fin else (None if not _f(m.get('debt_equity')) and not _f(m.get('interest_cover')) else (_f(m.get('debt_equity')) and m['debt_equity'] <= .5) or (_f(m.get('interest_cover')) and m['interest_cover'] >= 4))
    hist = [h['profit'] for h in (m.get('history') or [])[-3:] if _f(h.get('profit'))]
    quality = [_check('Return on equity 13% or more, 5-year average' if fin else 'ROCE 15% or more, 5-year average', capital, _when(capital, lambda x: x >= (13 if fin else 15)), '%'),
               _check('No yearly loss in the last 3 years', min(hist) if hist else None, min(hist) > 0 if hist else None, ' crore in the lowest year')]
    if not fin:
        quality[1:1] = [_check('Cash from operations at least 80% of profit, 5 years', 100*m['cash_conversion'] if _f(m.get('cash_conversion')) else None, _when(m.get('cash_conversion'), lambda x: x >= .8), '%'),
                        _check('Debt under half of equity, or interest covered 4 times', m.get('debt_equity'), safe, ' debt ÷ equity')]
    growth = [_check('Sales growing 10% a year or more, 3 years', m.get('sales_cagr3'), _when(m.get('sales_cagr3'), lambda x: x >= 10), '%'),
              _check('Profit growing 10% a year or more, 3 years', m.get('profit_cagr3'), _when(m.get('profit_cagr3'), lambda x: x >= 10), '%'),
              _check('Latest quarter: profit above a year ago', q.get('profit'), _when(q.get('profit'), lambda x: x > 0), '%')]
    pe, peer = v.get('pe'), v.get('peer_pe')
    price = [_check('P/E under 30, or not above its peers', pe, None if not _f(pe) else 0 < pe < 30 or (_f(peer) and 0 < pe <= peer)),
             _check('PEG 2 or less (P/E against profit growth)', v.get('peg'), _when(v.get('peg'), lambda x: 0 < x <= 2)),
             _check('Price not more than 20% above the fair value', v.get('upside'), _when(v.get('upside'), lambda x: x >= -20), '% to fair value')]
    return [('quality', 'Quality: is it a good business?', quality), ('growth', 'Growth: is it growing?', growth), ('price', 'Reasonable price: what do I pay for it?', price)]


def _passed(checks):
    known = [c['ok'] for c in checks if c['ok'] is not None]
    return None if len(known) < 2 else sum(known) >= 2/3*len(known)-1e-9


def decide(asked, warned, loss):
    """(decision, why) from the three answers and the number of counted warnings."""
    known = [a for a in asked if a is not None]
    yes = sum(known)
    if len(known) < 3:
        return 'UNKNOWN', 'Not enough published figures to answer the three questions.'
    if loss:
        return 'NOT SUPPORTED', 'The company lost money over the last four quarters.'
    if yes == 3:
        return ('HOLD', 'Quality, growth and price all pass, and neither warning is on.') if not warned else ('CHECK FIRST', f'Quality, growth and price all pass, but {"a warning is" if warned == 1 else "two warnings are"} on.')
    tail = '' if not warned else ', and a warning is on.' if warned == 1 else ', and two warnings are on.'
    if yes == 2:
        return 'CHECK FIRST' if warned < 2 else 'NOT SUPPORTED', 'Two of the three questions pass'+(tail or '.')
    return 'NOT SUPPORTED', ('Only one of the three questions passes' if yes else 'None of the three questions passes')+(tail or '.')


def quarter_end_before(d):
    """The last quarter end on or before a day."""
    y, m = d.year, (d.month-1)//3*3+1
    end = date(y, m, 1)-timedelta(days=1)
    return d if (d+timedelta(days=1)).day == 1 and d.month % 3 == 0 else end


def check(r, filings, quarter=None, year=None, latest=None, before=None, traded=None, dma200=None):
    """The whole layer for a report. filings: newest first (now, a quarter ago, a year ago); quarter and year: the fund books of the newest filing's quarter and of
    the one a year before; latest and before: the two newest months; traded: average rupees a day, crore; dma200: the evening table's average when the report has no prices."""
    from insights.fundamentals import fund_book as F
    now = filings[0]
    ago = next((f for f in filings[1:] if f['quarter'][5:] == now['quarter'][5:]), None)
    issuer, price, rk = now.get('issuer'), r.get('price'), r.get('risk_stats') or {}
    if not _f(rk.get('dma200')):
        rk = dict(rk, dma200=dma200)
    part = parts(now, quarter)
    was = parts(ago, year) if ago and year else None
    out = dict(symbol=r['symbol'], quarter=now['quarter'], published=now['published'], funds=(now.get('holders') or {}).get('mf', 0), holders=(now.get('holders') or {}).get('total'),
               pct={k: now['pct'].get(k, 0.) for k in ('promoters', 'mf', 'insurance', 'pension', 'aif', 'foreign', 'small')}, mf_change=_ch(now['pct'].get('mf', 0.), ago['pct'].get('mf', 0.)) if ago else None,
               named=now.get('funds', [])[:5], **{k: part[k] for k in ('index', 'active', 'group')}, kind=KINDS.get(part['group'], 'Index funds not read yet'))
    if latest and issuer:
        rows, crore = F.index_part(latest, issuer)
        mine, left, read = F.chosen(latest, issuer, before)
        then = latest['price'].get(issuer)
        swing = round(sum(x['crore'] for x in rows if x['momentum']), 1)
        out['month'] = dict(asof=latest['month'], indices=rows[:8], more=max(0, len(rows)-8), crore=crore, price=then, change=round(100*(price/then-1), 1) if _f(price) and then else None,
                            worth=round(crore*price/then, 1) if _f(price) and then else None, momentum=swing, days=round(swing/traded, 1) if swing and _f(traded) and traded > 0 else None,
                            chosen=mine[:10], chosen_n=len(mine), left=left[:5], read=read, houses=latest['read'], covered=latest['covered'], sizes_of=latest['sizes_of'])
    sg = signs(now, ago, part, was, rk, price)
    out['signs'] = [dict(key=k, on=on, text=t, counted=k in COUNTED) for k, on, t in sg if t]
    warned = sum(1 for k, on, _ in sg if on and k in COUNTED)
    qs = questions(r)
    asked = [_passed(c) for *_, c in qs]
    out['questions'] = [dict(key=k, text=t, ok=a, checks=c) for (k, t, c), a in zip(qs, asked)]
    loss = _f((r.get('metrics') or {}).get('profit_ttm')) and r['metrics']['profit_ttm'] <= 0
    out['warnings'] = warned
    out['decision'], out['why'] = decide(asked, warned, loss)
    out['story'] = story(out)
    out['change'] = would_change(out, r)
    out['tested'] = RESULT
    return out


def story(o):
    """What the owners say, in plain sentences."""
    say = []
    if not o['funds'] or o['group'] == 'NONE':
        say.append(f"Mutual funds hold almost nothing of it ({o['pct']['mf']:.2f}% on {said(o['quarter'])}).")
    elif o['group'] is None:
        say.append(f"{o['funds']} mutual funds held {o['pct']['mf']:.2f}% on {said(o['quarter'])}. How much of that is index funds is not known yet.")
    else:
        share = round(100*o['index']/o['pct']['mf']) if o['pct']['mf'] else 0
        say.append(f"{o['funds']} mutual fund{'s' if o['funds'] != 1 else ''} held {o['pct']['mf']:.2f}% on {said(o['quarter'])}; about {min(share, 100)}% of that is index funds.")
        say.append({'INDEX': 'They own it because an index contains it. That is no opinion on the business, and no reason to hold it.',
                    'LITTLE': f"Fund managers chose only about {o['active']:.1f}% of the company themselves. That is no support.",
                    'CHOSEN': f"Fund managers chose about {o['active']:.1f}% of the company themselves. They can still be wrong, and they can wait longer than you."}[o['group']])
    m = o.get('month')
    if m:
        say.append(f"Of {m['read']} actively managed share funds read for {said(m['asof'])}, {m['chosen_n'] or 'none'} hold{'s' if m['chosen_n'] < 2 else ''} it"
                   + (f", the largest as {m['chosen'][0]['pct']:.1f}% of the fund." if m['chosen'] else '.'))
        if m['crore'] and m['change'] is not None and m['change'] <= -10:
            say.append(f"The index funds' ₹{m['crore']:,.0f} crore of {said(m['asof'])} would be ₹{m['worth']:,.0f} crore at today's price.")
        if m['momentum'] >= 1:
            say.append(f"₹{m['momentum']:,.0f} crore of it sits in indices chosen by past price strength"+(f", about {m['days']:.1f} days of trading" if m['days'] and m['days'] >= 1 else ', less than a day of trading' if m['days'] else '')
                       +'. A share that falls leaves them at the next review, and the funds must sell.')
    return say


def would_change(o, r):
    """What to watch: the first failed check of each question and the warnings that are on."""
    out = []
    for q in o['questions']:
        bad = next((c for c in q['checks'] if c['ok'] is False), None)
        if bad:
            out.append(bad['check'])
    if o['signs'] and any(s['key'] == 'TREND' and s['on'] for s in o['signs']):
        out.append('A close back above the 200-day average')
    return out
