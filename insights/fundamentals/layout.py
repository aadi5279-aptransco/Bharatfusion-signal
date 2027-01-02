"""The report in the user's format: title, Introduction, Steps 1-6, Conclusion, Monitoring and Review, Figures and Sources.

Each section is a list of blocks: {'h': subheading}, {'p': text}, {'ul': [items]} or {'table': {'head': [...], 'rows': [[...]]}}.
Every number in the text comes through the figure ledger (insights/fundamentals/provenance.py): each text block carries
'refs', the figures it uses, and lists carry 'refs_each', one list per item. Tables carry 'sources': where each column
comes from. The last section lists every figure with its source, period, retrieval date and type.
Sections that need current news (economy, regulation, management, analyst ratings) say what the numbers show and leave
the rest to the AI write-up, which is clearly marked; nothing is invented here.
"""
from __future__ import annotations

from datetime import datetime

from insights.fundamentals.analysis import _f, num, pct, rupees
from insights.fundamentals.provenance import APP_RULES, CALC, DHAN, MODEL, Ledger

NEWS = 'Current economic data, policy and news are not held by the app: use "Write the AI analyst report" for this part (it searches the web and cites its sources).'
WORD = {'BUY': 'Buy', 'SELL': 'Sell', 'HOLD': 'Hold'}
LEVEL_BAND = .05      # P/E within 5% of the comparison reads as "about level"
FACTOR_UP = {'oil': 'higher crude prices', 'metals': 'higher metal prices', 'us': 'a stronger US economy and tech spending',
             'credit': 'faster loan growth', 'capex': 'more government and project spending', 'rural': 'stronger rural demand',
             'consumer': 'stronger city spending', 'reg': 'tighter rules and approvals', 'china': 'more cheap Chinese imports',
             'inr': 'a weaker rupee', 'rates': 'lower interest rates'}
TYPE_WORD = {'actual': 'actual', 'estimated': 'estimated', 'calculated': 'calculated', 'assumption': 'assumption', 'rule': 'rule'}


def _day(iso):
    """2027-01-17 -> 17 Jan 2027 (a filed or estimated date, shown as a reader would write it)."""
    try:
        return datetime.strptime(iso, '%Y-%m-%d').strftime('%d %b %Y').lstrip('0')
    except (TypeError, ValueError):
        return str(iso)


def build(r, ledger=None):
    L = ledger or Ledger(r)
    m, v, sh, rk, peers = r['metrics'], r['valuation'], r['shareholding'], r.get('risk_stats') or {}, r.get('peers') or []
    name = r.get('name') or r['symbol']
    page = L.page

    def P(text):
        return {'p': text, 'refs': L.take()}

    def UL(items):
        """items: (text, refs) pairs built one at a time, or plain text (then the refs noted so far go with it)."""
        out, refs = [], []
        for it in items:
            if isinstance(it, tuple):
                out.append(it[0])
                refs.append(it[1])
            else:
                out.append(it)
                refs.append(L.take())
        return {'ul': out, 'refs_each': refs, 'refs': sorted({k for x in refs for k in x}, key=lambda k: L.number(k) if k in L.order else 0)}

    def item(text):
        return (text, L.take())

    def ret(y, who):
        if not _f(L.get(f'ret:{y}:{who}:total')['value']):
            L.cur.append(f'ret:{y}:{who}:total')
            return 'not enough history'
        return f"{L.n(f'ret:{y}:{who}:total', 'pct')} (CAGR: {L.n(f'ret:{y}:{who}:cagr', 'pct')})"

    def signed(key):
        x = L.value(key)
        return ('+' if (x or 0) >= 0 else '') + L.n(key)

    out = []
    first = '. '.join((r.get('about') or '').split('. ')[:3]).strip()
    size = f"₹{L.n('top:Market Cap', 'num', 0)} crore" if _f(r['top'].get('Market Cap')) else 'unknown'
    share = L.value('r:peer_share')
    intro = ([{'p': first+('.' if not first.endswith('.') else ''), 'quote': True, 'refs': L.refer('text:about')}] if first else []) + [
             P(f"{name} is in {r.get('sector') or 'its sector'} ({r.get('industry') or r.get('peer_group') or 'industry not published'}). "
               f"By market value ({size}) it ranks #{L.n('r:rank', 'int')} of {L.n('r:peer_count', 'int')} listed peers"
               + (f", with {L.n('r:peer_share')}% of the peer group's latest-quarter sales." if _f(share) else '.'))]
    for y in (1, 2, 5):
        ind = ((r.get('returns') or {}).get(y) or (r.get('returns') or {}).get(str(y)) or {}).get('industry') or {}
        intro.append({'h': f'{y}-Year Return:'})
        intro.append(UL([item(f"Company: {ret(y, 'company')}"),
                         item(f"Industry: {ret(y, 'industry')}" + (f" — average of the listed peers" if ind.get('peers') else '')),
                         item(f"Nifty Index: {ret(y, 'nifty')}")]))
    L.refer('ret:1:industry:total', 'ret:1:nifty:total', 'peers:med:profit_q_growth', 'peers:med:sales_q_growth')
    ind_refs = ['ret:1:industry:total', 'ret:1:nifty:total', 'peers:med:profit_q_growth', 'peers:med:sales_q_growth']
    rate_refs = L.refer('v:upside', 'r:quality', 'rule:buy_margin', 'rule:buy_quality', 'rule:sell_margin', 'rule:sell_quality')
    exp_text = (f" Model estimate of the next year's return: {L.n('r:expected_return', 'pct')} (growth + dividend + a third of the gap to fair value)."
                if _f(r.get('expected_return')) else '')
    exp_refs = L.take()
    intro.append({'ul': [f"Industry Trend: {WORD[r['industry_rating']]} — " + ('; '.join(r['industry_why']) or 'not enough peer data') + '.',
                         f"Company: {WORD[r['rating']]} — {r['rating_why']}" + exp_text],
                  'refs_each': [ind_refs, rate_refs + exp_refs], 'refs': ind_refs + rate_refs + exp_refs, 'prebuilt': True})
    out.append(dict(title='Introduction', blocks=intro))

    fii = _f(sh.get('fii'))
    dii = _f(sh.get('dii'))
    n1 = L.get('ret:1:nifty:total')['value']
    econ = r.get('economy') or {}
    ei = econ.get('items') or {}

    def eco_key(k):
        rec, key = ei[k], 'eco:' + k
        if key not in L.records:
            L.put(key, label=rec['label'], value=rec['value'], unit=rec.get('unit') or '', period=rec['period'], type=rec['type'],
                  source=rec['source'], url=rec.get('url'), retrieved=rec.get('retrieved') or econ.get('retrieved'), basis=rec.get('note') or '')
        return key

    def eco_table(keys):
        keys = [k for k in keys if k in ei]
        if not keys:
            return []
        rows, row_refs = [], []
        for k in keys:
            rec, key = ei[k], eco_key(k)
            v = L.n(key, 'num', 2) if isinstance(rec['value'], (int, float)) else L.n(key, 'raw')
            unit = rec.get('unit') or ''
            rows.append([rec['label'], ('₹' + v) if unit == '₹' else (v + '%') if unit == '%' else v, rec.get('note') or '',
                         rec['period'], rec['source'], TYPE_WORD.get(rec['type'], rec['type'])])
            row_refs.append(L.take())
        return [{'table': dict(head=['Indicator', 'Value', 'Change or note', 'Period', 'Source', 'Type'], rows=rows),
                 'sources': [dict(columns=['Value', 'Change or note', 'Period', 'Source'], period='per row', type='per row',
                                  source='each row names its own source; every figure is listed under Figures and Sources',
                                  retrieved=econ.get('retrieved'))],
                 'refs': [x for refs in row_refs for x in refs], 'row_refs': row_refs}]

    eco = [{'h': 'Global Economic Indicators'}]
    eco += eco_table(['fed', 'mkt_us', 'mkt_oil', 'mkt_metals', 'mkt_inr'])
    eco.append(P((f"Foreign institutions hold {L.n('sh:fii')}% of {name} ({signed('sh:fii_change4q')} points in a year): "
                  "their flows follow global interest rates and the dollar, so a global risk-off phase would show here first. " if fii else '') +
                 'Global growth, trade and geopolitics: ' + NEWS))
    eco.append({'h': 'Indian Economic Indicators'})
    eco += eco_table(['repo', 'mpc_decision', 'mpc_stance', 'sdf', 'msf', 'crr', 'slr', 'gdp_proj', 'cpi_proj', 'cpi_last', 'gsec10', 'tbill91',
                      'call', 'usdinr', 'nifty', 'vix', 'mpc_next'])
    move = econ.get('mpc_move')
    if move and 'repo' in ei:
        word = {'raised': 'tightening', 'cut': 'easing', 'unchanged': 'holding'}[move['move']]
        effect = {'raised': 'dearer loans weigh on demand and on share valuations',
                  'cut': 'cheaper loans support demand and share valuations',
                  'unchanged': 'borrowing costs stay where they are'}[move['move']]
        eco.append({'p': f"RBI is {word}: the repo rate is {num(ei['repo']['value'], 2)}%"
                         + (f" after a {abs(move['bps'])} bps {move['move'].replace('raised', 'rise').replace('cut', 'cut')} on {_day(move.get('decided'))}" if move['bps'] else '')
                         + f"; {effect}.", 'refs': [eco_key('repo')] + ([eco_key('mpc_decision')] if 'mpc_decision' in ei else []), 'prebuilt': True})
    if 'gsec10' in ei:
        g, rf = ei['gsec10']['value'], L.get('a:rf')['value']
        eco.append(P(f"The valuation uses a risk-free rate of {L.n('a:rf')}% (the app's assumption, unchanged); the ten-year government bond yields "
                     f"{L.n(eco_key('gsec10'), 'num', 2)}% today. "
                     + ('A higher market yield means a higher discount rate and lower fair values. ' if _f(g) and _f(rf) and g > rf else
                        'A lower market yield would mean a lower discount rate and higher fair values. ' if _f(g) and _f(rf) and g < rf else '')
                     + 'The model is not changed without your approval.'))
    eco.append(P((f"The NIFTY 50 returned {L.n('ret:1:nifty:total', 'pct')} over the last year. " if _f(n1) else '') +
                 (f"Domestic institutions hold {L.n('sh:dii')}% ({signed('sh:dii_change4q')} points in a year), a read on Indian savings flowing into the sector. " if dii else '') +
                 'Fiscal policy and other national news: ' + NEWS))
    if econ.get('notes'):
        eco.append({'p': 'Not read today: ' + ' '.join(econ['notes']), 'refs': [], 'prebuilt': True})
    if not econ:
        eco.append(P('The economy figures were not gathered for this report.'))
    out.append(dict(title='Step 1: Global and National Economic Analysis', blocks=eco))

    sg, pg = L.get('peers:med:sales_q_growth')['value'], L.get('peers:med:profit_q_growth')['value']
    i5 = L.get('ret:5:industry:cagr')['value']
    head = ['Company', 'Market value (₹ Cr)', 'P/E', 'ROCE %', 'Quarter sales (₹ Cr)', 'Sales growth % (YoY)', 'Profit growth % (YoY)']
    me = dict(r.get('self_row') or {})
    for key, q in (('sales_q_growth', 'sales'), ('profit_q_growth', 'profit')):
        if not _f(me.get(key)):
            me[key] = (r.get('quarter') or {}).get(q)
    rows = [[f"{name} (this company)", num(r['top'].get('Market Cap'), 0), num(v.get('pe')), num(r['top'].get('ROCE')), num(me.get('sales_q'), 0),
             num(me.get('sales_q_growth'), 0), num(me.get('profit_q_growth'), 0)]]
    rows += [[p.get('name') or p.get('symbol'), num(p.get('mcap'), 0), num(p.get('pe')), num(p.get('roce')), num(p.get('sales_q'), 0),
              num(p.get('sales_q_growth'), 0), num(p.get('profit_q_growth'), 0)] for p in peers]
    peer_src = dict(columns=head[1:], source=f"Company page, peers table ({page['url']})", period='latest quarter as published',
                    type='actual', retrieved=page['retrieved'])
    roce, roce_med = L.get('top:ROCE')['value'], L.get('peers:med:roce')['value']
    sv = r.get('sector_view') or {}
    cls = sv.get('classification') or {}
    ind = [{'h': 'Sector Overview'}]
    chain = ' › '.join(dict.fromkeys(x for x in (cls.get('macro'), cls.get('sector'), cls.get('industry'), cls.get('basic')) if x))
    if chain:
        L.put('sec:class', label='NSE classification', value=chain, period='as listed by NSE', type='actual', source=cls.get('source') or 'NSE',
              url=cls.get('url'), retrieved=cls.get('retrieved'))
        line = f"NSE classifies {name} as {L.n('sec:class', 'raw')}."
        if _f(cls.get('pe')) and _f(cls.get('sector_pe')):
            for k, lab in (('pe', f'P/E of {name} as published by NSE'), ('sector_pe', 'Sector P/E as published by NSE')):
                L.put('sec:' + k, label=lab, value=cls[k], unit='times', period='latest, as published by NSE', type='actual',
                      source=cls.get('source') or 'NSE', url=cls.get('url'), retrieved=cls.get('retrieved'))
            gap = cls['pe'] / cls['sector_pe'] - 1
            line += (f" On NSE's own figures its P/E is {L.n('sec:pe')} against {L.n('sec:sector_pe')} for its sector: "
                     + ('about level with its sector.' if abs(gap) <= LEVEL_BAND else 'dearer than its sector.' if gap > 0 else 'cheaper than its sector.'))
        ind.append(P(line))
    idx, nf = sv.get('index_data'), sv.get('nifty')
    if idx and nf:
        when = f"close of {sv['index_time'] or idx.get('day')}"
        rows_i, refs_i = [], []
        for tag, label, d in (('idx', sv['index'], idx), ('nifty', 'NIFTY 50', nf)):
            for k, lab, unit in (('last', 'level', ''), ('pe', 'P/E', 'times'), ('pb', 'P/B', 'times'), ('dy', 'dividend yield', '%'), ('chg1y', 'change in a year', '%')):
                L.put(f'sec:{tag}:{k}', label=f'{label} {lab}', value=d.get(k), unit=unit, period=when if k != 'chg1y' else f"{d.get('year_ago')} to {d.get('day')}",
                      type='actual', source='NSE, all indices', url='https://www.nseindia.com/market-data/live-market-indices', retrieved=econ.get('retrieved'))
            rows_i.append([label, L.n(f'sec:{tag}:last', 'num', 2), L.n(f'sec:{tag}:pe', 'num', 2), L.n(f'sec:{tag}:pb', 'num', 2),
                           L.n(f'sec:{tag}:dy', 'num', 2), L.n(f'sec:{tag}:chg1y', 'pct', 2)])
            refs_i.append(L.take())
        ind.append({'table': dict(head=['Index', 'Level', 'P/E', 'P/B', 'Dividend yield %', 'Change in a year'], rows=rows_i),
                    'sources': [dict(columns=['Level', 'P/E', 'P/B', 'Dividend yield %', 'Change in a year'], source='NSE, all indices',
                                     period=when, type='actual', retrieved=econ.get('retrieved'))],
                    'refs': [x for xs in refs_i for x in xs], 'row_refs': refs_i})
        kind = sv.get('index_kind') or 'sector'
        ind.append(P(f"{'The sector index' if kind == 'sector' else 'The closest NSE index' if kind.startswith('closest') else 'With no NSE index for this sector, the broad'} "
                     f"{sv['index']} trades at a P/E of {L.n('sec:idx:pe', 'num', 2)} against the NIFTY 50's {L.n('sec:nifty:pe', 'num', 2)} and moved "
                     f"{L.n('sec:idx:chg1y', 'pct', 2)} in a year against {L.n('sec:nifty:chg1y', 'pct', 2)}: "
                     + ('it is priced about in line with the market' if idx.get('pe') and nf.get('pe') and abs(idx['pe'] / nf['pe'] - 1) <= LEVEL_BAND else
                        'the market pays more than average for this sector' if (idx.get('pe') or 0) > (nf.get('pe') or 0) else
                        'the market pays less than average for this sector')
                     + (' and it has ' + ('led' if (idx.get('chg1y') or 0) > (nf.get('chg1y') or 0) else 'lagged') + ' the market over the year.')))
    if sv.get('drivers') is not None and (sv.get('what') or sv.get('drivers')):
        ind.append({'h': 'What moves this industry'})
        ind.append({'p': sv.get('what') or '', 'refs': [], 'prebuilt': True})
        lines, refs_d, helps, hurts = [], [], 0, 0
        for d in sv['drivers']:
            up = FACTOR_UP.get(d['factor'], 'a rise in it')
            eff = f'it gains from {up}' if d['effect'] > 0 else f'it loses from {up}' if d['effect'] < 0 else f'{up} can help or hurt it'
            now_txt = f" Now: {d['reading']} — {d['verdict']}." if d.get('reading') else ' Now: not measured by the app.'
            lines.append(f"{d['name']} ({d['why']}): {eff}.{now_txt}")
            refs_d.append([eco_key(d['key'])] if d.get('key') and d['key'] in ei else [])
            helps += d['verdict'] == 'helps'
            hurts += d['verdict'] == 'hurts'
        ind.append({'ul': lines, 'refs_each': refs_d, 'refs': [x for xs in refs_d for x in xs], 'prebuilt': True})
        measured = sum(1 for d in sv['drivers'] if d.get('reading'))
        if measured:
            rule = APP_RULES.replace('16 Dec', '19 Dec') + ': a move of more than 2% in about 3 months, or the last RBI decision'
            for k, lab, count in (('measured', 'Industry drivers the app measures today', measured), ('help', 'Drivers helping now', helps),
                                  ('hurt', 'Drivers hurting now', hurts)):
                L.put('sec:drivers_' + k, label=lab, value=count, unit='drivers', period='last 3 months', type='calculated', source=rule,
                      retrieved=econ.get('retrieved'))
            ind.append(P(f"The app measures {L.n('sec:drivers_measured', 'int')} of these drivers today: {L.n('sec:drivers_help', 'int')} helping and "
                         f"{L.n('sec:drivers_hurt', 'int')} hurting. It is a reading of the last three months, not a forecast. "
                         "Industry notes: BharatSignal's plain-language industry list."))
    ind += [P(f"Peer group: {r.get('peer_group') or r.get('industry') or '—'}. Across {L.n('r:peer_count', 'int')} companies compared the median latest-quarter sales growth is "
             f"{L.n('peers:med:sales_q_growth', 'pct', 0)} and profit growth {L.n('peers:med:profit_q_growth', 'pct', 0)}. The peers returned "
             f"{L.n('ret:1:industry:total', 'pct')} over a year" +
             (f" and {L.n('ret:5:industry:cagr', 'pct')} a year over five years." if _f(i5) else '.') + ' Technology and regulatory changes: ' + NEWS)]
    ind += [{'h': 'Market Share and Competitiveness'},
           {'table': dict(head=head, rows=rows), 'sources': [peer_src], 'refs': []},
           P((f"{name} has {L.n('r:peer_share')}% of the listed peer group's latest-quarter sales and ranks #{L.n('r:rank', 'int')} by market value. " if _f(share) else '') +
             (f"Its ROCE of {L.n('top:ROCE', 'num', 0)}% compares with the peers' median {L.n('peers:med:roce', 'num', 0)}%: "
              + ('a stronger competitive position.' if (roce or 0) > (roce_med or 0) else 'a weaker one.') if _f(roce) and _f(roce_med) else ''))]
    out.append(dict(title='Step 2: Industry Analysis', blocks=ind))

    hist = [[h['year'], num(h['sales'], 0), num(h['opm'], 0), num(h['profit'], 0), num(h['eps'], 2), num(h['roce'], 0), num(h['cfo'], 0), num(h['fcf'], 0), num(h['debt'], 0)]
            for h in m.get('history', [])[-8:]]
    hist_src = [dict(columns=['Sales ₹ Cr', 'OPM %', 'Net profit ₹ Cr', 'EPS ₹'], source=f"Company page, profit and loss statement ({page['url']})",
                     period='each financial year shown', type='actual', retrieved=page['retrieved']),
                dict(columns=['ROCE %'], source='Company page, ratios table', period='each financial year shown', type='actual', retrieved=page['retrieved']),
                dict(columns=['Operating cash ₹ Cr', 'Free cash ₹ Cr'], source='Company page, cash flow statement', period='each financial year shown',
                     type='actual', retrieved=page['retrieved']),
                dict(columns=['Borrowings ₹ Cr'], source='Company page, balance sheet', period='each financial year shown', type='actual',
                     retrieved=page['retrieved'])]
    fails = [x['signal'] for x in m.get('piotroski_detail', []) if not x['passed']]
    prom = _f(sh.get('promoters'))
    fin = [{'h': 'Financial Health'},
           {'table': dict(head=['Year', 'Sales ₹ Cr', 'OPM %', 'Net profit ₹ Cr', 'EPS ₹', 'ROCE %', 'Operating cash ₹ Cr', 'Free cash ₹ Cr', 'Borrowings ₹ Cr'], rows=hist),
            'sources': hist_src, 'refs': []},
           UL([item(f"Growth a year: sales {L.n('m:sales_cagr5', 'pct')} over 5 years ({L.n('m:sales_cagr3', 'pct')} over 3), profit {L.n('m:profit_cagr5', 'pct')} "
                    f"({L.n('m:profit_cagr3', 'pct')}), EPS {L.n('m:eps_cagr5', 'pct')}."),
               item(f"Profitability: operating margin {L.n('m:opm', 'num', 0)}% (5-year average {L.n('m:opm_avg5')}%), ROE {L.n('m:roe')}%, "
                    f"ROCE {L.n('m:roce', 'num', 0)}% (5-year average {L.n('m:roce_avg5')}%)."),
               item(f"Debt: borrowings ₹{L.n('m:debt', 'num', 0)} Cr, {L.n('m:debt_equity', 'num', 2)} times equity; interest covered {L.n('m:interest_cover')} times."),
               item(f"Cash: operating cash flow {L.n('m:cash_conversion', 'num', 2)} times net profit over 5 years; free cash flow ₹{L.n('m:fcf_base', 'num', 0)} Cr a year (3-year average)."),
               item(f"Piotroski score {L.n('m:piotroski', 'int')} of 8" + (f" (not met: {', '.join(fails).lower()})." if fails else '.')),
               item(f"Quality score {L.n('r:quality', 'int')}/100.")]),
           {'h': 'Product Portfolio'},
           {'p': r.get('about'), 'quote': True, 'refs': L.refer('text:about')} if r.get('about') else P('No business description published.'),
           P('Innovation and sustainability: ' + NEWS),
           {'h': 'Management and Strategy'},
           UL([item(f"Promoters hold {L.n('sh:promoters')}% ({signed('sh:promoters_change4q')} points in a year)." if prom else 'Promoter holding not published.'),
               item(f"Capital allocation: ROCE {L.n('m:roce_avg5')}% over 5 years with {L.n('m:payout', 'num', 0)}% of profit paid as dividend."),
               item('Strategy, leadership and recent decisions: ' + NEWS)])]
    out.append(dict(title='Step 3: Company Analysis', blocks=fin))

    bench = [['P/E', num(v.get('pe')), num(L.get('peers:med:pe')['value'])], ['ROCE %', num(r['top'].get('ROCE')), num(roce_med)],
             ['Latest-quarter sales growth %', num(me.get('sales_q_growth'), 0), num(sg, 0)], ['Latest-quarter profit growth %', num(me.get('profit_q_growth'), 0), num(pg, 0)],
             ['Dividend yield %', num(r['top'].get('Dividend Yield'), 2), num(L.get('peers:med:dividend_yield')['value'], 2)], ['ROE %', num(r['top'].get('ROE')), '—']]
    bench_src = [dict(columns=[name], source=f"P/E calculated from the price and EPS of the last 12 months; the rest from the company page ({page['url']})",
                      period='latest published', type='actual and calculated', retrieved=page['retrieved']),
                 dict(columns=["Peers' median"], source=f'{CALC}: median of the listed peers in the peers table', period='latest quarter as published',
                      type='calculated', retrieved=page['retrieved'])]
    c1 = L.get('ret:1:company:total')['value']
    senti = []
    senti.append(item(f"Foreign institutions {L.n('sh:fii')}% ({signed('sh:fii_change4q')} points in a year); domestic institutions {L.n('sh:dii')}% "
                      f"({signed('sh:dii_change4q')}); public {L.n('sh:public')}%." if fii else 'Shareholding not published.'))
    if _f(sh.get('holders_change4q')):
        senti.append(item(f"Number of shareholders {L.n('sh:holders_change4q', 'pct')} in a year: {'rising' if sh['holders_change4q'] > 0 else 'falling'} retail interest."))
    if _f(rk.get('close')) and _f(rk.get('high52')):
        senti.append(item(f"Price {L.n('rk:close', 'rupees')}: {L.n('rk:from_high52', 'pct')} from the 52-week high {L.n('rk:high52', 'rupees')}, "
                          f"{L.n('rk:from_low52', 'pct')} from the low {L.n('rk:low52', 'rupees')}; "
                          f"{'above' if rk['close'] >= rk.get('dma200', 0) else 'below'} the 200-day average {L.n('rk:dma200', 'rupees')}."))
    if _f(c1) and _f(n1):
        senti.append(item(f"Over a year the share returned {L.n('ret:1:company:total', 'pct')} against the NIFTY 50's {L.n('ret:1:nifty:total', 'pct')}: "
                          f"{'stronger' if c1 > n1 else 'weaker'} than the market."))
    senti.append(item('Analyst ratings and investor commentary: ' + NEWS))
    out.append(dict(title='Step 4: Comparative Analysis', blocks=[{'h': 'Benchmarking'},
                                                                  {'table': dict(head=['Measure', name, 'Peers\' median'], rows=bench), 'sources': bench_src, 'refs': []},
                                                                  {'h': 'Market Sentiment'}, UL(senti)]))

    meth = [[x['name'], rupees(x['value']), x['how']] for x in v.get('methods', [])]
    meth_src = [dict(columns=['Value a share'], source=MODEL, period=f"as of {L.built}", type='estimated', retrieved=L.built),
                dict(columns=['How'], source='The inputs named in each line: statements of the company page, Dhan prices and the assumptions below',
                     period='as named', type='calculated', retrieved=page['retrieved'])]
    L.refer('m:fcf_base', 'v:growth', 'v:terminal', 'v:discount', 'v:cost_of_equity', 'a:rf', 'a:erp', 'v:shares_cr', 'm:eps_ttm', 'v:peer_pe')
    up = v.get('upside')
    verdict = ('undervalued' if up >= 15 else 'overvalued' if up <= -15 else 'fairly valued') if _f(up) else 'not valued'
    capm = v.get('capm') or {}
    assumptions = [item(f"Assumptions: first-stage growth {L.n('v:growth')}% (the 5-year sales and profit growth, held between "
                        f"{L.n('rule:growth_cap_low', 'int')} and {L.n('rule:growth_cap_high', 'int')}%), terminal growth {L.n('v:terminal')}%, "
                        f"cost of equity {L.n('v:cost_of_equity')}% (risk-free {L.n('a:rf')}% + beta {L.n('v:beta_used', 'num', 2)} × equity premium {L.n('a:erp')}%), "
                        f"discount rate {L.n('v:discount')}%." if capm else 'Assumptions: no valuation was made.'),
                   item(f"Reverse DCF: the price assumes free cash flow grows {L.n('v:implied_growth')}% a year for 5 years, against {L.n('v:growth')}% in the past."
                        if _f(v.get('implied_growth')) else 'Reverse DCF: not available.'),
                   item(f"PEG ratio {L.n('v:peg', 'num', 2)} (below 1 is cheap for its growth, above 2 is expensive)." if _f(v.get('peg')) else 'PEG ratio: not available.')]
    assumptions += [item(n) for n in v.get('notes', [])]
    val = [{'h': 'Intrinsic Value Calculation'}, {'table': dict(head=['Method', 'Value a share', 'How'], rows=meth), 'sources': meth_src,
                                                  'refs': ['m:fcf_base', 'v:growth', 'v:terminal', 'v:discount', 'v:cost_of_equity', 'a:rf', 'a:erp',
                                                           'v:shares_cr', 'm:eps_ttm', 'v:peer_pe']},
           UL(assumptions),
           {'h': 'Comparison With Market Price'},
           P(f"Fair value {L.n('v:intrinsic', 'rupees')} (the median of the methods above) against the price {L.n('rk:close', 'rupees') if _f(rk.get('close')) else L.n('top:Current Price', 'rupees')}: "
             f"{L.n('v:upside', 'pct')}. The share looks {verdict}." if _f(v.get('intrinsic')) else 'No fair value could be worked out from the published figures.')]
    sc = r.get('scenarios')
    if sc:
        rows_sc, refs_sc = [], []
        for case, word in (('bear', 'Bear'), ('base', 'Base'), ('bull', 'Bull')):
            c = sc['cases'][case]
            rows_sc.append([word, f"{L.n(f'sc:weight:{case}', 'int')}%", f"{L.n(f'sc:{case}:growth')}%", f"{L.n(f'sc:{case}:discount')}%",
                            L.n(f'sc:{case}:intrinsic', 'rupees'), L.n(f'sc:{case}:upside', 'pct')])
        refs_sc = L.take()
        L.refer('rule:scenario_step', 'rule:bull_rate', 'rule:bear_rate', 'rule:peer_pe_bull', 'rule:peer_pe_bear')
        val += [{'h': 'Scenarios: Bear, Base and Bull'},
                {'table': dict(head=['Case', 'Weight', 'First-stage growth', 'Discount rate', 'Fair value a share', 'Against the price'], rows=rows_sc),
                 'sources': [dict(columns=['First-stage growth', 'Discount rate', 'Fair value a share', 'Against the price'], source=MODEL,
                                  period=f'as of {L.built}', type='estimated', retrieved=L.built),
                             dict(columns=['Weight'], source='Assumption set by the app (not a measured probability)', period='fixed until changed',
                                  type='assumption', retrieved=None)],
                 'refs': refs_sc},
                P(f"Bull and bear move the first-stage growth by {L.n('sc:step')} points (a third of the base growth, at least "
                  f"{L.n('rule:scenario_step', 'int')}), the discount rate by −{L.n('rule:bull_rate')} and +{L.n('rule:bear_rate', 'int')} points, and use the "
                  f"peers' P/E at the {L.n('rule:peer_pe_bull', 'int')}th and {L.n('rule:peer_pe_bear', 'int')}th percentile instead of the median"
                  + (f", and the return on equity by ±{L.n('rule:roe_step', 'int')} points" if m.get('financial') else '')
                  + f"; growth stays within {L.n('rule:growth_cap_low', 'int')} to {L.n('rule:growth_cap_high', 'int')}% unless you typed it. "
                  f"Weighted {L.n('sc:weight:bear', 'int')}/{L.n('sc:weight:base', 'int')}/{L.n('sc:weight:bull', 'int')}, the fair value is "
                  f"{L.n('sc:weighted', 'rupees')} ({L.n('sc:weighted_upside', 'pct')} from the price). The weights are the app's assumption, not a measured probability.")]
    out.append(dict(title='Step 5: Valuation', blocks=val))

    risk_list = {'ul': r['risks'] or ['No red flag in the published numbers.'],
                 'refs_each': [L.refer(*x) for x in r.get('risk_refs') or []] or [[]], 'prebuilt': True}
    strong_list = {'ul': r['strengths'] or ['No offsetting strength stands out in the numbers.'],
                   'refs_each': [L.refer(*x) for x in r.get('strength_refs') or []] or [[]], 'prebuilt': True}
    for b in (risk_list, strong_list):
        b['refs'] = sorted({k for x in b['refs_each'] for k in x}, key=L.number)
    out.append(dict(title='Step 6: Risk Assessment', blocks=[{'h': 'Risk Factors'}, risk_list,
                                                            P('Company-specific events (regulation, litigation, management changes): ' + NEWS),
                                                            {'h': 'Risk Mitigation Strategies'}, strong_list]))
    cat = r.get('catalysts') or {}
    cat_blocks = []
    if not cat:
        cat_blocks.append(P('The exchange\'s filings were not gathered for this report.'))
    else:
        def ev_item(e, key, typ):
            L.put(key, label=f"{e['kind']}: {(e.get('purpose') or e['text'])[:70]}", value=e['date'], period=e['date'], type=typ,
                  source=f"NSE public list: {e['list']}", url=cat['urls'].get({'corporate actions': 'actions', 'board meetings': 'meetings',
                                                                              'event calendar': 'calendar'}[e['list']]),
                  retrieved=cat['retrieved'], basis='As filed with the exchange, quoted')
            return f"{_day(e['date'])} · {e['kind']}: {e['text']}", [key]
        if cat.get('status') == 'UNAVAILABLE':
            cat_blocks.append(P('The exchange\'s lists could not be read just now, so no event is shown in their place. ' + ' '.join(cat.get('notes') or [])))
        else:
            ann = [ev_item(e, f'cat:a{i}', 'actual') for i, e in enumerate(cat.get('announced') or [])]
            cat_blocks.append({'h': 'Announced by the company (NSE filings)'})
            cat_blocks.append({'ul': [t for t, _ in ann] or ['Nothing announced for the coming months in the exchange\'s lists.'],
                               'refs_each': [k for _, k in ann] or [[]], 'refs': [k for _, ks in ann for k in ks], 'prebuilt': True})
            exp = cat.get('expected')
            cat_blocks.append({'h': 'Expected next results (estimated, not announced)'})
            if exp:
                L.put('cat:expected', label='Expected window for the next quarterly results', value=f"{exp['start']} to {exp['end']}",
                      period=f"quarter ending {exp['quarter_end']}", type='estimated', retrieved=cat['retrieved'], url=cat['urls'].get('calendar'),
                      source='Estimated by BharatSignal from the company\'s past results dates (NSE event calendar)', basis=exp['basis'])
                cat_blocks.append({'p': f"Between {_day(exp['start'])} and {_day(exp['end'])} for the quarter ending {_day(exp['quarter_end'])}: {exp['basis']}. "
                                        'It becomes an announced date only when the company files the board meeting.',
                                   'refs': ['cat:expected'], 'prebuilt': True})
            else:
                L.put('cat:past_results', label='Past results dates in the exchange\'s calendar', value=cat.get('past_results'), unit='dates',
                      period='since listing', type='actual', retrieved=cat['retrieved'], url=cat['urls'].get('calendar'),
                      source='NSE public list: event calendar (and board meetings)', basis='Counted by the app')
                cat_blocks.append({'p': f"Not estimated: {cat.get('expected_note')}.", 'refs': ['cat:past_results'], 'prebuilt': True})
            rec = [ev_item(e, f'cat:r{i}', 'actual') for i, e in enumerate(cat.get('recent') or [])]
            if rec:
                cat_blocks.append({'h': 'Recent filings (last 120 days)'})
                cat_blocks.append({'ul': [t for t, _ in rec], 'refs_each': [k for _, k in rec], 'refs': [k for _, ks in rec for k in ks], 'prebuilt': True})
            if cat.get('notes'):
                cat_blocks.append({'p': 'Not read: ' + ' '.join(cat['notes']), 'refs': [], 'prebuilt': True})
        cat_blocks.append(P('Policy, sector and company news that could move the share: ' + NEWS))
    out.append(dict(title='Step 7: Catalysts', blocks=cat_blocks))

    concl = (f"{name}: quality {L.n('r:quality', 'int')}/100, fair value {L.n('v:intrinsic', 'rupees')} against the price "
             f"{L.n('rk:close', 'rupees') if _f(rk.get('close')) else L.n('top:Current Price', 'rupees')} ({L.n('v:upside', 'pct')}). "
             f"Industry trend {WORD[r['industry_rating']]}; company {WORD[r['rating']]}. " +
             (f"Model estimate for the next year: {L.n('r:expected_return', 'pct')}. " if _f(r.get('expected_return')) else '') +
             f"{L.n('r:risk_count', 'int')} risk flag(s) and {L.n('r:strength_count', 'int')} strength(s) in the numbers.")
    rate_block = {'p': f"Final recommendation for the upcoming year: {WORD[r['rating']].upper()}. {r['rating_why']}", 'refs': rate_refs, 'prebuilt': True}
    conc_blocks = [P(concl), rate_block]
    cv = r.get('conviction')
    if cv:
        conc_blocks.append(P(f"Conviction: {L.n('cv:level', 'raw')} ({L.n('cv:score', 'int')}/100; HIGH from {L.n('rule:conviction_high', 'int')} with the "
                             f"valuation methods within {L.n('rule:conviction_spread')} times of each other, MEDIUM from {L.n('rule:conviction_medium', 'int')})"
                             + ('; held at MEDIUM because the methods are further apart' if cv.get('capped') else '')
                             + '. A rule score of how firmly the evidence supports the rating, not a probability and not back-tested.'))
        conc_blocks.append({'ul': [f"{x['name']}: {x['points']} of {x['of']} — {x['why']}" for x in cv['parts']],
                            'refs_each': [['cv:score'] for _ in cv['parts']], 'refs': ['cv:score'], 'prebuilt': True})
    if sc and _f(sc.get('weighted')):
        conc_blocks.append(P(f"Values: bear {L.n('sc:bear:intrinsic', 'rupees')}, base {L.n('sc:base:intrinsic', 'rupees')}, bull "
                             f"{L.n('sc:bull:intrinsic', 'rupees')}; probability-weighted {L.n('sc:weighted', 'rupees')} against the price "
                             f"{L.n('rk:close', 'rupees') if _f(rk.get('close')) else L.n('top:Current Price', 'rupees')}."))
    out.append(dict(title='Conclusion', blocks=conc_blocks))
    mon = {'ul': list(r['monitoring']), 'refs_each': [L.refer(*x) for x in r.get('monitoring_refs') or [[] for _ in r['monitoring']]], 'prebuilt': True}
    ra = (cat or {}).get('results_announced')
    if ra:
        k = next((k for k in L.order if k.startswith('cat:a') and L.records[k]['value'] == ra['date']), None)
        mon['ul'].insert(1, f"Results: the board meets on {_day(ra['date'])} (announced on the exchange); re-run this report after it.")
        mon['refs_each'].insert(1, [k] if k else [])
    elif (cat or {}).get('expected'):
        e = cat['expected']
        mon['ul'].insert(1, f"Results: expected between {_day(e['start'])} and {_day(e['end'])} (estimated from past results dates, not announced); "
                            're-run this report after them.')
        mon['refs_each'].insert(1, ['cat:expected'])
    mon['refs'] = sorted({k for x in mon['refs_each'] for k in x}, key=L.number)
    out.append(dict(title='Monitoring and Review', blocks=[mon]))
    out.append(L.appendix())
    return out
