"""The report in the user's format: title, Introduction, Steps 1-6, Conclusion, Monitoring and Review.

Each section is a list of blocks: {'h': subheading}, {'p': text}, {'ul': [items]} or {'table': {'head': [...], 'rows': [[...]]}}.
Sections that need current news (economy, regulation, management, analyst ratings) say what the numbers show and leave
the rest to the AI write-up, which is clearly marked; nothing is invented here.
"""
from __future__ import annotations

from statistics import median

from insights.fundamentals.analysis import _f, num, pct, rupees

NEWS = 'Current economic data, policy and news are not held by the app: use "Write the AI analyst report" for this part (it searches the web and cites its sources).'
WORD = {'BUY': 'Buy', 'SELL': 'Sell', 'HOLD': 'Hold'}


def _ret(x):
    if not x or not _f(x.get('total')):
        return 'not enough history'
    return f"{pct(x['total'])} (CAGR: {pct(x['cagr'])})"


def _med(peers, key):
    v = [p[key] for p in peers if _f(p.get(key))]
    return median(v) if v else None


def build(r):
    m, v, sh, rk, peers = r['metrics'], r['valuation'], r['shareholding'], r.get('risk_stats') or {}, r.get('peers') or []
    ret = r.get('returns') or {}
    name = r.get('name') or r['symbol']
    out = []
    first = '. '.join((r.get('about') or '').split('. ')[:3]).strip()
    size = f"₹{r['top']['Market Cap']:,.0f} crore" if _f(r['top'].get('Market Cap')) else 'unknown'
    intro = [{'p': (first+('.' if first and not first.endswith('.') else '')+' ') +
              f"{name} is in {r.get('sector') or 'its sector'} ({r.get('industry') or r.get('peer_group') or 'industry not published'}). "
              f"By market value ({size}) it ranks #{r['rank']} of {len(peers)+1} listed peers"
              + (f", with {r['peer_share']}% of the peer group's latest-quarter sales." if _f(r.get('peer_share')) else '.')}]
    for y in (1, 2, 5):
        row = ret.get(y) or ret.get(str(y)) or {}
        ind = row.get('industry') or {}
        intro.append({'h': f'{y}-Year Return:'})
        intro.append({'ul': [f"Company: {_ret(row.get('company'))}",
                             f"Industry: {_ret(ind)}" + (f" — average of {ind['peers']} listed peers" if ind.get('peers') else ''),
                             f"Nifty Index: {_ret(row.get('nifty'))}"]})
    intro.append({'ul': [f"Industry Trend: {WORD[r['industry_rating']]} — " + ('; '.join(r['industry_why']) or 'not enough peer data') + '.',
                         f"Company: {WORD[r['rating']]} — {r['rating_why']}" +
                         (f" Model estimate of the next year's return: {pct(r['expected_return'])} (growth + dividend + a third of the gap to fair value)." if _f(r.get('expected_return')) else '')]})
    out.append(dict(title='Introduction', blocks=intro))

    n1 = (ret.get(1) or ret.get('1') or {}).get('nifty', {}).get('total')
    eco = [{'h': 'Global Economic Indicators'},
           {'p': (f"Foreign institutions hold {sh['fii']:.1f}% of {name} ({'+' if (sh.get('fii_change4q') or 0) >= 0 else ''}{sh.get('fii_change4q') or 0:.1f} points in a year): "
                  "their flows follow global interest rates and the dollar, so a global risk-off phase would show here first. " if _f(sh.get('fii')) else '') + NEWS},
           {'h': 'Indian Economic Indicators'},
           {'p': (f"The NIFTY 50 returned {pct(n1)} over the last year. " if _f(n1) else '') +
                 (f"Domestic institutions hold {sh['dii']:.1f}% ({'+' if (sh.get('dii_change4q') or 0) >= 0 else ''}{sh.get('dii_change4q') or 0:.1f} points in a year), a read on Indian savings flowing into the sector. " if _f(sh.get('dii')) else '') + NEWS}]
    out.append(dict(title='Step 1: Global and National Economic Analysis', blocks=eco))

    sg, pg = _med(peers, 'sales_q_growth'), _med(peers, 'profit_q_growth')
    i1 = (ret.get(1) or ret.get('1') or {}).get('industry', {}).get('total')
    i5 = (ret.get(5) or ret.get('5') or {}).get('industry', {}).get('cagr')
    head = ['Company', 'Market value (₹ Cr)', 'P/E', 'ROCE %', 'Quarter sales (₹ Cr)', 'Sales growth % (YoY)', 'Profit growth % (YoY)']
    me = dict(r.get('self_row') or {})
    for key, q in (('sales_q_growth', 'sales'), ('profit_q_growth', 'profit')):
        if not _f(me.get(key)):
            me[key] = (r.get('quarter') or {}).get(q)
    rows = [[f"{name} (this company)", num(r['top'].get('Market Cap'), 0), num(v.get('pe')), num(r['top'].get('ROCE')), num(me.get('sales_q'), 0),
             num(me.get('sales_q_growth'), 0), num(me.get('profit_q_growth'), 0)]]
    rows += [[p.get('name') or p.get('symbol'), num(p.get('mcap'), 0), num(p.get('pe')), num(p.get('roce')), num(p.get('sales_q'), 0),
              num(p.get('sales_q_growth'), 0), num(p.get('profit_q_growth'), 0)] for p in peers]
    ind = [{'h': 'Sector Overview'},
           {'p': f"Peer group: {r.get('peer_group') or r.get('industry') or '—'}. Across {len(peers)} listed peers the median latest-quarter sales growth is "
                 f"{pct(sg, 0)} and profit growth {pct(pg, 0)}. The peers returned {pct(i1)} over a year" +
                 (f" and {pct(i5)} a year over five years." if _f(i5) else '.') + ' Technology and regulatory changes: ' + NEWS},
           {'h': 'Market Share and Competitiveness'},
           {'table': dict(head=head, rows=rows)},
           {'p': (f"{name} has {r['peer_share']}% of the listed peer group's latest-quarter sales and ranks #{r['rank']} by market value. " if _f(r.get('peer_share')) else '') +
                 (f"Its ROCE of {num(r['top'].get('ROCE'), 0)}% compares with the peers' median {num(_med(peers, 'roce'), 0)}%: "
                  + ('a stronger competitive position.' if (r['top'].get('ROCE') or 0) > (_med(peers, 'roce') or 0) else 'a weaker one.') if _f(r['top'].get('ROCE')) and _f(_med(peers, 'roce')) else '')}]
    out.append(dict(title='Step 2: Industry Analysis', blocks=ind))

    hist = [[h['year'], num(h['sales'], 0), num(h['opm'], 0), num(h['profit'], 0), num(h['eps'], 2), num(h['roce'], 0), num(h['cfo'], 0), num(h['fcf'], 0), num(h['debt'], 0)]
            for h in m.get('history', [])[-8:]]
    fails = [x['signal'] for x in m.get('piotroski_detail', []) if not x['passed']]
    fin = [{'h': 'Financial Health'},
           {'table': dict(head=['Year', 'Sales ₹ Cr', 'OPM %', 'Net profit ₹ Cr', 'EPS ₹', 'ROCE %', 'Operating cash ₹ Cr', 'Free cash ₹ Cr', 'Borrowings ₹ Cr'], rows=hist)},
           {'ul': [f"Growth a year: sales {pct(m.get('sales_cagr5'))} over 5 years ({pct(m.get('sales_cagr3'))} over 3), profit {pct(m.get('profit_cagr5'))} ({pct(m.get('profit_cagr3'))}), EPS {pct(m.get('eps_cagr5'))}.",
                   f"Profitability: operating margin {num(m.get('opm'), 0)}% (5-year average {num(m.get('opm_avg5'))}%), ROE {num(m.get('roe'))}%, ROCE {num(m.get('roce'), 0)}% (5-year average {num(m.get('roce_avg5'))}%).",
                   f"Debt: borrowings ₹{num(m.get('debt'), 0)} Cr, {num(m.get('debt_equity'), 2)} times equity; interest covered {num(m.get('interest_cover'))} times.",
                   f"Cash: operating cash flow {num(m.get('cash_conversion'), 2)} times net profit over 5 years; free cash flow ₹{num(m.get('fcf_base'), 0)} Cr a year (3-year average).",
                   f"Piotroski score {m.get('piotroski') if m.get('piotroski') is not None else '—'} of 8" + (f" (not met: {', '.join(fails).lower()})." if fails else '.'),
                   f"Quality score {r['quality'] if r['quality'] is not None else '—'}/100."]},
           {'h': 'Product Portfolio'},
           {'p': (r.get('about') or 'No business description published.') + ' Innovation and sustainability: ' + NEWS},
           {'h': 'Management and Strategy'},
           {'ul': [f"Promoters hold {num(sh.get('promoters'))}% ({'+' if (sh.get('promoters_change4q') or 0) >= 0 else ''}{num(sh.get('promoters_change4q'))} points in a year)." if _f(sh.get('promoters')) else 'Promoter holding not published.',
                   f"Capital allocation: ROCE {num(m.get('roce_avg5'))}% over 5 years with {num(m.get('payout'), 0)}% of profit paid as dividend.",
                   'Strategy, leadership and recent decisions: ' + NEWS]}]
    out.append(dict(title='Step 3: Company Analysis', blocks=fin))

    bench = [['P/E', num(v.get('pe')), num(_med(peers, 'pe'))], ['ROCE %', num(r['top'].get('ROCE')), num(_med(peers, 'roce'))],
             ['Latest-quarter sales growth %', num(me.get('sales_q_growth'), 0), num(sg, 0)], ['Latest-quarter profit growth %', num(me.get('profit_q_growth'), 0), num(pg, 0)],
             ['Dividend yield %', num(r['top'].get('Dividend Yield'), 2), num(_med(peers, 'dividend_yield'), 2)], ['ROE %', num(r['top'].get('ROE')), '—']]
    c1 = (ret.get(1) or ret.get('1') or {}).get('company', {}).get('total')
    senti = [f"Foreign institutions {num(sh.get('fii'))}% ({'+' if (sh.get('fii_change4q') or 0) >= 0 else ''}{num(sh.get('fii_change4q'))} points in a year); domestic institutions {num(sh.get('dii'))}% ({'+' if (sh.get('dii_change4q') or 0) >= 0 else ''}{num(sh.get('dii_change4q'))}); public {num(sh.get('public'))}%." if _f(sh.get('fii')) else 'Shareholding not published.']
    if _f(sh.get('holders_change4q')):
        senti.append(f"Number of shareholders {pct(sh['holders_change4q'])} in a year: {'rising' if sh['holders_change4q'] > 0 else 'falling'} retail interest.")
    if _f(rk.get('close')) and _f(rk.get('high52')):
        senti.append(f"Price {rupees(rk['close'])}: {pct(100*(rk['close']/rk['high52']-1))} from the 52-week high {rupees(rk['high52'])}, {pct(100*(rk['close']/rk['low52']-1))} from the low {rupees(rk['low52'])}; "
                     f"{'above' if rk['close'] >= rk.get('dma200', 0) else 'below'} the 200-day average {rupees(rk.get('dma200'))}.")
    if _f(c1) and _f(n1):
        senti.append(f"Over a year the share returned {pct(c1)} against the NIFTY 50's {pct(n1)}: {'stronger' if c1 > n1 else 'weaker'} than the market.")
    senti.append('Analyst ratings and investor commentary: ' + NEWS)
    out.append(dict(title='Step 4: Comparative Analysis', blocks=[{'h': 'Benchmarking'}, {'table': dict(head=['Measure', name, 'Peers\' median'], rows=bench)},
                                                                  {'h': 'Market Sentiment'}, {'ul': senti}]))

    meth = [[x['name'], rupees(x['value']), x['how']] for x in v.get('methods', [])]
    up = v.get('upside')
    verdict = ('undervalued' if up >= 15 else 'overvalued' if up <= -15 else 'fairly valued') if _f(up) else 'not valued'
    capm = v.get('capm') or {}
    val = [{'h': 'Intrinsic Value Calculation'}, {'table': dict(head=['Method', 'Value a share', 'How'], rows=meth)},
           {'ul': [f"Assumptions: first-stage growth {num(v.get('growth'))}% (the 5-year sales and profit growth, held between 0 and 25%), terminal growth {num(v.get('terminal'))}%, "
                   f"cost of equity {num(v.get('cost_of_equity'))}% (risk-free {capm.get('rf')}% + beta {capm.get('beta')} × equity premium {capm.get('erp')}%), discount rate {num(v.get('discount'))}%.",
                   f"Reverse DCF: the price assumes free cash flow grows {num(v.get('implied_growth'))}% a year for 5 years, against {num(v.get('growth'))}% in the past." if _f(v.get('implied_growth')) else 'Reverse DCF: not available.',
                   f"PEG ratio {num(v.get('peg'), 2)} (below 1 is cheap for its growth, above 2 is expensive)." if _f(v.get('peg')) else 'PEG ratio: not available.']
            + [n for n in v.get('notes', [])]},
           {'h': 'Comparison With Market Price'},
           {'p': f"Fair value {rupees(v.get('intrinsic'))} (the median of the methods above) against the price {rupees(r['price'])}: {pct(up)}. The share looks {verdict}."
                 if _f(v.get('intrinsic')) else 'No fair value could be worked out from the published figures.'}]
    out.append(dict(title='Step 5: Valuation', blocks=val))
    out.append(dict(title='Step 6: Risk Assessment', blocks=[{'h': 'Risk Factors'}, {'ul': r['risks'] or ['No red flag in the published numbers.']},
                                                            {'p': 'Company-specific events (regulation, litigation, management changes): ' + NEWS},
                                                            {'h': 'Risk Mitigation Strategies'}, {'ul': r['strengths'] or ['No offsetting strength stands out in the numbers.']}]))
    concl = (f"{name}: quality {r['quality']}/100, fair value {rupees(v.get('intrinsic'))} against the price {rupees(r['price'])} ({pct(up)}). "
             f"Industry trend {WORD[r['industry_rating']]}; company {WORD[r['rating']]}. " +
             (f"Model estimate for the next year: {pct(r['expected_return'])}. " if _f(r.get('expected_return')) else '') +
             f"{len(r['risks'])} risk flag(s) and {len(r['strengths'])} strength(s) in the numbers.")
    out.append(dict(title='Conclusion', blocks=[{'p': concl}, {'p': f"Final recommendation for the upcoming year: {WORD[r['rating']].upper()}. {r['rating_why']}"}]))
    out.append(dict(title='Monitoring and Review', blocks=[{'ul': r['monitoring']}]))
    return out
