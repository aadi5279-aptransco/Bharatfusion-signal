"""The Fundamental Analysis tab on a made-up company page (same layout as the public page, invented numbers)."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from insights.config import IST
from insights.fundamentals import analysis as A, layout, prices as P, screener as S, writer as W
from insights.fundamentals import scorecard as SC
from insights.fundamentals.shortlist import Shortlists, candidates
from insights.fundamentals.service import Fundamentals, clean

YEARS = [f'Mar {y}' for y in range(2017, 2027)]


def tr(cells, head=False):
    tag = 'th' if head else 'td'
    return '<tr>'+''.join(f'<{tag}>{c}</{tag}>' for c in cells)+'</tr>'


def table(section, rows, cols=YEARS, extra=''):
    body = tr(['']+cols, True)+''.join(tr([name+' +']+[f'{v:,}' if isinstance(v, (int, float)) else v for v in vals]) for name, vals in rows)
    return f'<section id="{section}"><table>{body}</table>{extra}</section>'


def page(symbol='ACME', bank=False):
    g = np.array([1.12**k for k in range(10)])
    sales = (1000*g).round()
    profit = (150*g).round()
    pl = [('Revenue' if bank else 'Sales', list(sales)+[sales[-1]*1.05]), ('Operating Profit', list((sales*.2).round())+[0]),
          ('OPM %', ['20%']*11), ('Interest', [10]*11), ('Profit before tax', list((profit*1.33).round())+[0]),
          ('Tax %', ['25%']*11), ('Net Profit', list(profit)+[profit[-1]*1.05]), ('EPS in Rs', list((profit/10).round(2))+[round(profit[-1]*1.05/10, 2)]),
          ('Dividend Payout %', ['30%']*11)]
    if bank:
        pl.append(('Financing Profit', list((sales*.2).round())+[0]))
    ranges = ''.join(tr([t]) + ''.join(tr([k+':', v]) for k, v in (('10 Years', '12%'), ('5 Years', '12%'), ('3 Years', '12%'), ('1 Year', '10%')))
                     for t in ('Compounded Sales Growth', 'Stock Price CAGR'))
    pl_html = table('profit-loss', pl, YEARS+['TTM'], f'<table>{ranges}</table>')
    eq = (500*g).round()
    bs = table('balance-sheet', [('Equity Capital', [10]*10+[10]), ('Reserves', list(eq)+[eq[-1]]), ('Borrowings', [50]*11),
                                 ('Total Assets', list((eq*1.5).round())+[0]), ('Investments', [100]*11)], YEARS+['Sep 2026'])
    cf = table('cash-flow', [('Cash from Operating Activity', list((profit*1.1).round())), ('Free Cash Flow', list((profit*.9).round()))])
    ratios = table('ratios', [('Debtor Days', [40]*10), ('ROCE %', ['25%']*10)])
    q = ['Sep 2025', 'Dec 2025', 'Mar 2026', 'Jun 2026', 'Sep 2026']
    quarters = table('quarters', [('Sales', [300, 310, 320, 330, 340])], q)
    shp = ('<section id="shareholding"><table>'+tr(['']+q, True)+tr(['Promoters +']+['60.00%']*5)+tr(['FIIs +', '20.00%', '19.5%', '19%', '18.5%', '17.50%'])
           + tr(['DIIs +', '10%', '11%', '12%', '13%', '13.5%'])+tr(['No. of Shareholders', '1,00,000', '1,1,000', '1,20,000', '1,30,000', '1,50,000'])
           + tr(['']+['Mar 2025', 'Mar 2026'], True)+tr(['Promoters +', '61%', '60%'])+'</table></section>')
    head = tr(['Widgets', 'Rs. CMP Current Price', 'P/E Price to Earning', 'Rs.Cr. Mar Cap Market Capitalization', 'Div Yld Dividend yield',
               'Rs.Cr. NP Qtr Net Profit latest quarter', 'Qtr Profit Var YOY Quarterly profit growth', 'Rs.Cr. Sales Qtr Sales latest quarter',
               'Qtr Sales Var YOY Quarterly sales growth', 'ROCE Return on capital employed'], True)
    peers = ''.join(f'<tr><td><a href="/company/{s}/consolidated/">{n}</a> <a href="/company/source/quarter/1/">Source</a></td>'
                    f'<td>{p}</td><td>{pe}</td><td>{mc}</td><td>1%</td><td>50</td><td>{pg}%</td><td>{sq}</td><td>{sg}%</td><td>{rc}%</td></tr>'
                    for s, n, p, pe, mc, pg, sq, sg, rc in (('ALPHA', 'Alpha Ltd', 500, 20, '20,000', 12, 400, 11, 22), ('BETA', 'Beta Ltd', 300, 30, '8,000', 5, 200, 9, 18),
                                                            ('GAMMA', 'Gamma Ltd', 90, 25, '4,000', 15, 100, 14, 15)))
    return (f'<html><body><h1>Acme Industries Ltd</h1><h1>Acme Industries Ltd</h1><div class="sub show-more-box about"><p>Acme makes widgets for factories. It exports to 30 countries.</p></div>'
            f'<a href="/market/IN01/">Industrials</a><a href="/market/IN01/IN0101/">Widgets &amp; Tools</a>'
            f'<a href="https://www.nseindia.com/get-quotes/equity?symbol={symbol}">NSE</a>'
            '<ul id="top-ratios"><li><span>Market Cap</span> <span>₹ 9,000 Cr.</span></li><li><span>Current Price</span> <span>₹ 900</span></li>'
            '<li><span>High / Low</span> <span>₹ 1,000 / 700</span></li><li><span>Stock P/E</span> <span>21.5</span></li><li><span>Dividend Yield</span> <span>1.2 %</span></li>'
            '<li><span>ROCE</span> <span>25.0 %</span></li><li><span>ROE</span> <span>20.0 %</span></li></ul>'
            f'<section id="peers"><table><tbody>{head}{peers}</tbody></table></section>'
            + quarters+pl_html+bs+cf+ratios+shp+'</body></html>').encode('utf-8')


class ScreenerTests(unittest.TestCase):
    def test_the_page_is_read_into_statements(self):
        d = S.parse(page(), 'ACME')
        self.assertEqual(d['name'], 'Acme Industries Ltd')
        self.assertEqual((d['sector'], d['industry']), ('Industrials', 'Widgets & Tools'))
        self.assertEqual(d['top']['Market Cap'], 9000.)
        self.assertEqual(d['top']['High / Low low'], 700.)
        self.assertEqual(d['profit_loss']['columns'][-1], 'TTM')
        self.assertEqual(d['profit_loss']['rows']['Sales'][0], 1000.)
        self.assertEqual(d['balance_sheet']['columns'][-1], 'Sep 2026')
        self.assertEqual(d['growth']['Stock Price CAGR']['5 Years'], 12.)
        self.assertEqual(d['shareholding']['rows']['FIIs'][-1], 17.5)
        self.assertEqual(d['shareholding_yearly']['columns'], ['Mar 2025', 'Mar 2026'])
        self.assertEqual([(p['symbol'], p['name'], p['pe'], p['sales_q_growth']) for p in d['peers']][0], ('ALPHA', 'Alpha Ltd', 20., 11.))
        self.assertIn('widgets', d['about'])

    def test_a_page_for_another_share_is_refused(self):
        with self.assertRaises(ValueError):
            S.parse(page('OTHER'), 'ACME')

    def test_numbers_read_as_published(self):
        self.assertEqual(S.number('9,30,047'), 930047.)
        self.assertEqual(S.number('+8%'), 8.)
        self.assertIsNone(S.number('xx.xx'))


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.st = S.parse(page(), 'ACME')

    def test_growth_returns_and_debt(self):
        m = A.metrics(self.st)
        self.assertAlmostEqual(m['sales_cagr5'], 12., delta=.3)
        self.assertAlmostEqual(m['profit_cagr5'], 12., delta=.3)
        self.assertEqual(m['years'][-1], 'Mar 2026')               # TTM is not a year.
        self.assertAlmostEqual(m['debt_equity'], 50/(10+500*1.12**9), places=2)
        self.assertEqual(m['cash_conversion'], 1.1)
        self.assertFalse(m['financial'])
        self.assertIsNotNone(m['piotroski'])

    def test_the_dcf_and_its_reverse_agree(self):
        self.assertAlmostEqual(A.dcf_value(100, 0, 10, 0), 1000, places=6)   # A flat perpetuity at 10%.
        r = A.report(self.st, dict(returns={}, risk=dict(close=900., beta=1.)))
        v = r['valuation']
        self.assertEqual(v['methods'][0]['name'], 'Discounted free cash flow')
        base, shares = r['metrics']['fcf_base'], v['shares_cr']
        at = (A.dcf_value(base, v['implied_growth'], v['discount'], v['terminal'])-50+100)/shares
        self.assertAlmostEqual(at, 900, delta=5)
        self.assertEqual(v['intrinsic'], sorted(x['value'] for x in v['methods'])[len(v['methods'])//2])

    def test_ratings_follow_the_written_rules(self):
        self.assertEqual(A.company_rating(dict(upside=20), 70)[0], 'BUY')
        self.assertEqual(A.company_rating(dict(upside=20), 50)[0], 'HOLD')
        self.assertEqual(A.company_rating(dict(upside=-25), 90)[0], 'SELL')
        self.assertEqual(A.company_rating(dict(upside=-5), 30)[0], 'SELL')
        self.assertEqual(A.company_rating(dict(), 70)[0], 'HOLD')
        rets = {1: dict(industry=dict(total=25.), nifty=dict(total=10.))}
        self.assertEqual(A.industry_rating(rets, [dict(sales_q_growth=12, profit_q_growth=15)]*3)[0], 'BUY')
        rets = {1: dict(industry=dict(total=-10.), nifty=dict(total=10.))}
        self.assertEqual(A.industry_rating(rets, [dict(sales_q_growth=1, profit_q_growth=-5)]*3)[0], 'SELL')

    def test_a_bank_is_valued_on_book_value_not_cash_flow(self):
        st = S.parse(page(bank=True), 'ACME')
        r = A.report(st, dict(returns={}, risk=dict(close=900.)))
        self.assertTrue(r['metrics']['financial'])
        names = [x['name'] for x in r['valuation']['methods']]
        self.assertIn('Justified price-to-book', names)
        self.assertNotIn('Discounted free cash flow', names)

    def test_the_layout_follows_the_report_format(self):
        r = A.report(self.st, dict(returns={}, risk=dict(close=900.)))
        titles = [s['title'] for s in layout.build(r)]
        self.assertEqual(titles, ['Introduction', 'Step 1: Global and National Economic Analysis', 'Step 2: Industry Analysis', 'Step 3: Company Analysis',
                                  'Step 4: Comparative Analysis', 'Step 5: Valuation', 'Step 6: Risk Assessment', 'Step 7: Catalysts', 'Conclusion', 'Monitoring and Review', 'Figures and Sources'])
        text = json.dumps(layout.build(r), ensure_ascii=False)
        for words in ('1-Year Return:', 'Industry Trend:', 'Nifty Index:', 'Intrinsic Value Calculation', 'Risk Mitigation Strategies', 'Market Sentiment'):
            self.assertIn(words, text)
        self.assertIn('Foreign institutions cut their holding by 2.5 points in a year.', r['risks'])


def candles(start='2020-01-01', end='2026-12-15', rate=.10, split=None):
    days = pd.bdate_range(start, end, tz=IST)
    t = np.arange(len(days))/252
    c = 100*(1+rate)**t
    if split:
        c = np.where(days >= pd.Timestamp(split, tz=IST), c/2, c)
    return pd.DataFrame(dict(open=c, high=c, low=c, close=c, volume=1e5), index=days)


class PriceTests(unittest.TestCase):
    def test_a_split_is_adjusted_and_reported(self):
        s, found = P.adjust(candles(split='2023-06-01'))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1], .5)
        total, cagr = P.period_return(s, 5)
        self.assertAlmostEqual(cagr, 10., delta=.6)

    def test_too_short_a_history_gives_no_return(self):
        s, _ = P.adjust(candles(start='2025-01-01'))
        self.assertEqual(P.period_return(s, 5), (None, None))

    def test_the_industry_is_the_average_of_the_peers(self):
        a, _ = P.adjust(candles(rate=.10))
        b, _ = P.adjust(candles(rate=.30))
        t = P.table(a, [a, b], a)
        self.assertAlmostEqual(t[1]['industry']['total'], (t[1]['company']['total']+30)/2, delta=.8)
        self.assertEqual(t[1]['industry']['peers'], 2)


class Stream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class Client:
    """Pauses once, then finishes with a cited answer."""
    def __init__(self, stop='end_turn'):
        self.calls, self.stop = [], stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kw):
        self.calls.append(kw)
        usage = SimpleNamespace(input_tokens=10000, output_tokens=2000, server_tool_use=SimpleNamespace(web_search_requests=3))
        if len(self.calls) == 1:
            return Stream(SimpleNamespace(stop_reason='pause_turn', content=[SimpleNamespace(type='server_tool_use')], usage=usage, container=None))
        cite = SimpleNamespace(url='https://example.org/rbi', title='Policy rate')
        text = SimpleNamespace(type='text', text='# Fundamental Analysis of Acme\nIndia grew [1].', citations=[cite])
        return Stream(SimpleNamespace(stop_reason=self.stop, content=[text], usage=usage, container=None, model=W.MODEL))


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.r = A.report(S.parse(page(), 'ACME'), dict(returns={}, risk=dict(close=900.)))

    def test_a_paused_search_is_resumed_and_the_cost_counted(self):
        c = Client()
        got = W.write(self.r, c)
        self.assertEqual(len(c.calls), 2)
        self.assertEqual(c.calls[0]['model'], 'claude-opus-5-5')
        self.assertEqual(c.calls[1]['messages'][-1]['role'], 'assistant')
        self.assertIn('India grew', got['text'])
        self.assertEqual(got['sources'], [dict(url='https://example.org/rbi', title='Policy rate')])
        self.assertAlmostEqual(got['cost_usd'], 2*(10000*4e-6+2000*20e-6+3*.01), places=3)
        self.assertIn('"rating": "', W.prompt(self.r))

    def test_a_refusal_is_reported_not_shown(self):
        with self.assertRaises(RuntimeError):
            W.write(self.r, Client(stop='refusal'))


class Broker:
    def daily(self, item, now, days=0):
        return candles(rate=.05 if item['symbol'] == 'NIFTY 50' else .12)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root/'research'/'gap_study').mkdir(parents=True)
        (root/'research'/'gap_study'/'shares.json').write_text(json.dumps([dict(symbol=s, id=str(i+1)) for i, s in enumerate(['ACME', 'ALPHA', 'BETA', 'GAMMA'])]), 'utf-8')
        self.asked = []

        def fetch(symbol):
            self.asked.append(symbol)
            return S.parse(page(symbol), symbol), f'https://example.org/{symbol}'
        from insights.tests.test_fundamental_phase8 import economy, quote
        self.fa = Fundamentals(root, Broker(), fetch=fetch, events_fetch=lambda url: b'[]',      # no network in tests
                               economy_source=economy, quote_source=quote)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_report_is_made_saved_and_listed(self):
        now = datetime(2026, 12, 16, 15, 0, tzinfo=IST)
        r = self.fa.analyse('acme', now)
        self.assertEqual(r['symbol'], 'ACME')
        self.assertAlmostEqual(r['returns'][5]['company']['cagr'], 12., delta=.6)
        self.assertAlmostEqual(r['returns'][5]['nifty']['cagr'], 5., delta=.6)
        self.assertEqual(r['returns'][1]['industry']['peers'], 3)
        self.assertIn(r['rating'], ('BUY', 'HOLD', 'SELL'))
        self.fa.analyse('ACME', now)
        self.assertEqual(self.asked, ['ACME'])                       # The page is read once a day.
        self.assertEqual(len(self.fa.saved()['rows']), 1)
        self.assertEqual(self.fa.report('ACME')['name'], 'Acme Industries Ltd')

    def test_symbols_are_checked(self):
        self.assertEqual(clean(' tcs '), 'TCS')
        for bad in ('', '../x', 'A'*30, 'TCS;rm'):
            with self.assertRaises(ValueError):
                clean(bad)

    def test_the_ai_write_up_runs_in_the_background_and_is_kept(self):
        self.fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
        self.fa.start_ai('ACME', Client())
        for _ in range(100):
            if (self.fa.report('ACME').get('ai_state') or {}).get('state') != 'RUNNING':
                break
            time.sleep(.02)
        r = self.fa.report('ACME')
        self.assertEqual(r['ai_state']['state'], 'DONE')
        self.assertIn('India grew', r['ai']['text'])
        self.fa._ai_file('ACME').write_text('', 'utf-8')              # read while the next one is being written
        self.assertNotIn('ai', self.fa.report('ACME'))


class ScorecardTests(unittest.TestCase):
    def setUp(self):
        returns = {1: dict(company=dict(total=30.), nifty=dict(total=5.), industry=dict(total=10.))}
        self.r = A.report(S.parse(page(), 'ACME'), dict(returns=returns, risk=dict(close=900., dma200=800., high52=920., low52=600.)))

    def test_points_run_both_ways_and_clip(self):
        self.assertEqual(SC.points(15, 0, 20), 75)
        self.assertEqual(SC.points(.1, 1.5, .1), 100)
        self.assertEqual(SC.points(99, 0, 20), 100)
        self.assertIsNone(SC.points(None, 0, 1))

    def test_the_card_has_five_pillars_three_styles_and_seven_investors(self):
        sc = SC.scorecard(self.r)
        self.assertEqual(set(sc['pillars']), {'quality', 'growth', 'valuation', 'technicals', 'ownership'})
        self.assertEqual(set(sc['overall']), {'positional', 'multibagger', 'balanced'})
        self.assertEqual(len(sc['personas']), 7)
        self.assertEqual(self.r['quarter']['sales'], round(100*(340/300-1), 1))
        tech = sc['pillars']['technicals']
        self.assertGreater(tech['score'], 70)                            # Above the 200-day, near the high, beat NIFTY by 25.
        for p in sc['personas']:
            self.assertIn(p['verdict'], ('Fits', 'Partly fits', 'Does not fit', 'Not enough data'))
            self.assertEqual(p['passed'], sum(1 for c in p['checks'] if c['passed']))
        w = SC.STYLES
        self.assertTrue(all(abs(sum(x.values())-1) < 1e-9 for x in w.values()))

    def test_partly_fits_needs_at_least_half_the_checks(self):
        f = dict(SC.facts(self.r), roce5=25., profit5=5., sales10=5., peg=3.)        # QGLP: only Q of 4 passes.
        qglp = next(p for p in SC.personas(f) if p['name'] == 'Raamdeo Agrawal')
        self.assertEqual((qglp['passed'], qglp['verdict']), (1, 'Does not fit'))
        f.update(profit5=20.)
        qglp = next(p for p in SC.personas(f) if p['name'] == 'Raamdeo Agrawal')
        self.assertEqual((qglp['passed'], qglp['verdict']), (2, 'Partly fits'))

    def test_a_missing_pillar_is_left_out_not_counted_as_zero(self):
        f = SC.facts(self.r)
        p = SC.pillars(f)
        p['ownership'] = (None, [])
        self.assertIsNotNone(SC.overall(p, 'multibagger'))
        for k in ('quality', 'growth', 'valuation'):
            p[k] = (None, [])
        self.assertIsNone(SC.overall(p, 'multibagger'))                  # Less than 60% of the weight measured.

    def test_banks_skip_the_debt_and_cash_flow_checks(self):
        r = A.report(S.parse(page(bank=True), 'ACME'), dict(returns={}, risk=dict(close=900.)))
        buffett = next(p for p in SC.scorecard(r)['personas'] if p['name'] == 'Warren Buffett')
        self.assertIsNone(next(c for c in buffett['checks'] if c['check'].startswith('Little debt'))['passed'])


class FakeFA:
    def __init__(self, root, refuse=()):
        self.root, self.refuse, self.asked = Path(root), set(refuse), []

    def _path(self, *parts):
        p = self.root.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def analyse(self, symbol, now, save=True, max_age=0):
        self.asked.append((symbol, save, max_age))
        if symbol in self.refuse:
            raise PermissionError('slow down')
        r = A.report(S.parse(page(), 'ACME'), dict(returns={}, risk=dict(close=900.)), now=now)
        r.update(symbol=symbol, scorecard=SC.scorecard(r))
        return r


class ShortlistTests(unittest.TestCase):
    DAILY = dict(status='OK', asof='2026-12-15', lists=dict(
        leaders=[dict(symbol='LOW', rs=80, value_cr=50), dict(symbol='TOP', rs=99, value_cr=20), dict(symbol='THIN', rs=98, value_cr=1)],
        multiyear=[dict(symbol='MID', rs=90, value_cr=30), dict(symbol='TOP', rs=99, value_cr=20)]))

    def test_candidates_keep_the_tested_order_and_skip_thin_shares(self):
        got, rows = candidates(self.DAILY, 'positional')
        self.assertEqual(got, ['TOP', 'MID', 'LOW'])
        self.assertEqual(rows['TOP']['lists'], ['leaders', 'multiyear'])
        got, _ = candidates(self.DAILY, 'multibagger', {'QQ': dict(status='QUALIFIED', rank=1), 'NO': dict(status='REJECTED', rank=2)})
        self.assertEqual(got[:2], ['QQ', 'TOP'])
        self.assertIn('THIN', got)                                       # A lower bar for value traded in Multibagger.

    def test_pages_are_read_slowly_once_a_week_and_a_refusal_pauses_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            fa, waits = FakeFA(tmp, refuse={'LOW'}), []
            sl = Shortlists(fa, lambda: self.DAILY, sleep=waits.append)
            now = datetime.now(IST)
            first = sl.snapshot('positional', now)
            self.assertEqual(first['waiting'], 3)
            sl._worker.join(5)
            self.assertEqual([a[0] for a in fa.asked], ['TOP', 'MID', 'LOW'])
            self.assertTrue(all(not save and age == 7 for _, save, age in fa.asked))
            self.assertEqual(waits, [20.0, 20.0])
            self.assertIsNotNone(sl.paused_until)
            got = sl.snapshot('positional', now)
            self.assertEqual([r['symbol'] for r in got['rows']], ['TOP', 'MID', 'LOW'])
            self.assertIn('overall', got['rows'][0])
            self.assertEqual(got['waiting'], 1)
            self.assertFalse(sl._worker.is_alive())                        # No new reader while paused.
            self.assertEqual(len(fa.asked), 3)                           # Paused: LOW is not asked again.
            book = json.loads((Path(tmp)/'scorecard_journal.json').read_text('utf-8'))
            self.assertEqual(sorted(x['symbol'] for x in book), ['MID', 'TOP'])
            sl.snapshot('positional', now)
            self.assertEqual(len(json.loads((Path(tmp)/'scorecard_journal.json').read_text('utf-8'))), 2)


if __name__ == '__main__':
    unittest.main()
