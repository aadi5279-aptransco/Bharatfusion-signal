"""The hold check (who holds a share, and why) and the user's rules for swing trading and investing. All companies, funds and prices here are made up."""
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from insights.config import IST
from insights.fundamentals import filings as FI, fund_book as FB, owners as O, rules as R, xlsx as X
from insights.my_rules import MyRules
from insights.smart_money import base_entry as B

TODAY = date(2027, 1, 2)
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def workbook(sheets):
    """A real .xlsx from {sheet name: rows}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        names, text = list(sheets), []
        z.writestr('xl/workbook.xml', f'<workbook {NS}><sheets>'+''.join(f'<sheet name="{n}" sheetId="{i+1}" r:id="r{i+1}"/>' for i, n in enumerate(names))+'</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(f'<Relationship Id="r{i+1}" Target="worksheets/s{i+1}.xml"/>' for i in range(len(names)))+'</Relationships>')
        for i, n in enumerate(names):
            body = ''
            for y, row in enumerate(sheets[n], 1):
                body += f'<row r="{y}">'
                for k, v in enumerate(row):
                    at = f'{chr(65+k)}{y}'
                    if isinstance(v, str):
                        if v not in text:
                            text.append(v)
                        body += f'<c r="{at}" t="s"><v>{text.index(v)}</v></c>'
                    elif v is not None:
                        body += f'<c r="{at}"><v>{v}</v></c>'
                body += '</row>'
            z.writestr(f'xl/worksheets/s{i+1}.xml', f'<worksheet {NS}><sheetData>{body}</sheetData></worksheet>')
        z.writestr('xl/sharedStrings.xml', f'<sst {NS}>'+''.join(f'<si><t>{t.replace("&", "&amp;")}</t></si>' for t in text)+'</sst>')
    return buf.getvalue()


def sheet(name, rows):
    return [[name], ['Monthly Portfolio Statement as on November 30, 2026'], ['Name', 'ISIN', 'Industry', 'Quantity', 'Value (Rs. in Lakhs)', '% to NAV']]+[[n, i, 'Industry', q, v, 1.] for n, i, q, v in rows]


ALFA, BETA, BOND = 'INE001A01029', 'INE002B01011', 'INE003C07018'


def filing(mf=6_000, holders=5_000, promoters=500_000, pledged=0, new=True):
    """A shareholding filing in the newest or the older form."""
    tail = '_ContextI' if new else 'I'
    fact = lambda name, where, v: f'<in-bse-shp:{name} contextRef="{where}" unitRef="x">{v}</in-bse-shp:{name}>'
    out = fact('ISIN', 'MainI', ALFA)+fact('NumberOfShares', 'ShareholdingPattern'+tail, 1_000_000)+fact('NumberOfShareholders', 'ShareholdingPattern'+tail, holders)
    out += fact('NumberOfShares', 'ShareholdingOfPromoterAndPromoterGroup'+tail, promoters)+fact('NumberOfSharesEncumberedUnderPledged' if new else 'PledgedOrEncumberedNumberOfShares', 'ShareholdingOfPromoterAndPromoterGroup'+tail, pledged)
    out += fact('NumberOfShares', ('MutualFundsOrUTI' if new else 'MutualFundsOrUti')+tail, mf)+fact('NumberOfShareholders', ('MutualFundsOrUTI' if new else 'MutualFundsOrUti')+tail, 7)
    if new:
        out += fact('NameOfTheShareholder', 'D_MutualFundsOrUTI_Context15', 'Made Up Fund')+fact('NumberOfShares', 'MutualFundsOrUTI_Context15', 12_000)
    return ('<xbrli:xbrl>'+out+'</xbrli:xbrl>').encode()


class Workbooks(unittest.TestCase):
    def test_text_numbers_and_empty_cells_come_back(self):
        got = dict(X.sheets(workbook({'One': [['a & b', None, 3.5]], 'Two': [[1]]})))
        self.assertEqual((got['One'], got['Two']), ([['a & b', None, 3.5]], [[1.0]]))
        self.assertEqual([n for n, _ in X.sheets(workbook({'One': [['x']], 'Two': [['y']]}), skip=lambda n: n == 'One')], ['Two'])

    def test_a_broken_file_or_one_with_entities_is_refused(self):
        with self.assertRaises(X.Unreadable):
            list(X.sheets(b'\xd0\xcf\x11\xe0 an old binary workbook'))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('xl/workbook.xml', '<!DOCTYPE x [<!ENTITY a "b">]><workbook/>')
            z.writestr('xl/_rels/workbook.xml.rels', '<Relationships/>')
        with self.assertRaises(X.Unreadable):
            list(X.sheets(buf.getvalue()))


class FilingsTest(unittest.TestCase):
    def test_both_forms_give_the_same_percentages(self):
        new, old = FI.parse(filing(pledged=50_000)), FI.parse(filing(pledged=50_000, new=False))
        self.assertEqual((new['pct']['mf'], new['pct']['promoters'], new['pledged'], new['holders']['mf']), (.6, 50., 10., 7))
        self.assertEqual((old['pct'], old['pledged']), ({k: v for k, v in new['pct'].items()}, 10.))
        self.assertEqual(new['funds'], [dict(name='Made Up Fund', pct=1.2)])
        with self.assertRaises(FI.SourceError):
            FI.parse(b'<xbrl/>')

    def test_only_quarter_ends_from_the_exchange_and_the_newest_version(self):
        row = lambda d, p, n: dict(date=d, broadcastDate=p+' 10:00:00', isin=ALFA, xbrl=f'https://nsearchives.nseindia.in/corporate/xbrl/{n}.xml')
        rows = [row('30-SEP-2026', '16-OCT-2026', 'A'), row('30-SEP-2026', '20-OCT-2026', 'B'), row('24-JUN-2026', '27-JUN-2026', 'C'), row('30-JUN-2026', '15-JUL-2026', 'D')]
        rows.append(dict(row('31-MAR-2026', '15-APR-2026', 'E'), xbrl='https://example.com/x.xml'))
        got = FI.listing(json.dumps(rows))
        self.assertEqual([(x['quarter'], x['url'][-5:]) for x in got], [('2026-09-30', 'B.xml'), ('2026-06-30', 'D.xml')])
        self.assertEqual(FI.parse(filing())['issuer'], 'INE001A')                                      # from the filing itself: the list is wrong for one share in three
        self.assertIsNone(FI.parse(filing().replace(ALFA.encode(), b'IN9028A01013'))['issuer'])

    def test_a_filing_is_read_once_and_survives_an_outage(self):
        asked = []

        def fetch(url):
            asked.append(url)
            if 'api' in url:
                return json.dumps([dict(date='30-SEP-2026', broadcastDate='16-OCT-2026', isin=ALFA, xbrl='https://nsearchives.nseindia.in/corporate/xbrl/A.xml')]).encode()
            return filing()
        with tempfile.TemporaryDirectory() as d:
            f = FI.Filings(Path(d), fetch)
            self.assertEqual(f.get('ALFA', TODAY)[0]['quarter'], '2026-09-30')
            self.assertEqual(len(f.get('ALFA', TODAY)), 1)
            self.assertEqual(len(asked), 2)                                        # the list and the filing, once
            f.fetch = mock.Mock(side_effect=FI.SourceError('down'))
            self.assertEqual(f.get('ALFA', date(2027, 1, 5))[0]['pct']['mf'], .6)


class Names(unittest.TestCase):
    def test_one_key_for_one_scheme_and_one_index(self):
        self.assertEqual({FB.scheme_key(x) for x in ('Alfa Nifty 50 Index Fund', 'Alfa Nifty 50 Index Fund - Direct Plan - Growth', 'ALFA NIFTY 50 INDEX FUND (Formerly known as Beta Fund)')}, {'alfanifty50indexfund'})
        self.assertEqual({FB.index_key(x) for x in ('Nifty 50 TRI', 'NIFTY 50 Total Return Index', 'Nifty 50 Index - TRI', 'Nifty 50')}, {'nifty50'})
        self.assertEqual(FB.index_key('S&P BSE Sensex TR'), FB.index_key('BSE Sensex Total Return Index (TRI)'))
        self.assertTrue(FB.shares_index('niftysmallcap250') and FB.shares_index('bsesensex'))
        for other in ('crisilibxgiltapril2028', 'nifty1drate', 'domesticpriceofgold', '500', 'niftysdlsep2027', 'nasdaq100'):
            self.assertFalse(FB.shares_index(other), other)
        self.assertEqual([FB.momentum_index(x) for x in ('niftyalpha50', 'nifty200momentum30', 'nifty50')], [True, True, False])

    def test_the_file_of_the_month_and_no_other(self):
        end, yes = date(2026, 11, 30), ('NIMF-MONTHLY-PORTFOLIO-30-Nov-26.xls', 'Monthly Portfolio as on 30th November 2026.xlsx', 'dsp-monthend-portfolio-as-on-30-november-2026.zip', 'Scheme Portfolio Details November 20261.xlsx',
                                        'Monthly%20Portfolio-%20Nov%2030%202026.xlsx')
        no = ('NIMF-FORTNIGHTLY-PORTFOLIO-30-Nov-26.xls', 'NIMF-MONTHLY-PORTFOLIO-Nov-25.xls', 'Monthly Portfolio as on 31st October 2026.xlsx', 'Copy of Portfolio_Overlap_30_Nov_2026_AOD_All.xlsx', 'half-yearly-portfolio-nov-2026.xlsx')
        for n in yes:
            self.assertTrue(FB.of_month('https://x.in/a/'+n, end), n)
        for n in no:
            self.assertFalse(FB.of_month('https://x.in/a/'+n, end), n)

    def test_only_the_fund_houses_are_asked(self):
        for url in ('https://example.com/a.xlsx', 'http://www.amfiindia.com/a', 'https://amfiindia.com.evil.in/a'):
            with self.assertRaises(FB.Unavailable):
                FB.fetch(url)


END = date(2026, 11, 30)


def web(alfa_shares=100_000., quarter_done=True):
    """The fund pages of a small world: an index fund (ALFA 10%), a strength index fund (ALFA 40%), one active fund and an arbitrage fund."""
    follow = [dict(Scheme_Name='Groww Nifty 50 Index Fund', Benchmark='Nifty 50 TRI'), dict(Scheme_Name='Groww Nifty Alpha 50 ETF', Benchmark='Nifty Alpha 50 Total Return Index'),
              dict(Scheme_Name='Other House Nifty 50 ETF', Benchmark='NIFTY 50 - TRI'), dict(Scheme_Name='Groww Nifty 1D Rate Liquid ETF', Benchmark='Nifty 1D Rate Index')]
    follow += [dict(Scheme_Name=f'Filler Gold {i} ETF', Benchmark='Price of Gold') for i in range(300)]
    size = lambda v: dict(AverageAumForTheMonth=dict(ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas=v))
    houses = [dict(schemes=[dict(size(6e4), SchemeNAVName='Groww Nifty 50 Index Fund - Direct Plan - Growth'), dict(size(4e4), SchemeNAVName='Groww Nifty 50 Index Fund - Regular Plan - Growth'),
                            dict(size(1e4), SchemeNAVName='Groww Nifty Alpha 50 ETF'), dict(size(9e5), SchemeNAVName='Other House Nifty 50 ETF')])]+[dict(schemes=[]) for _ in range(80)]
    book = workbook({'I1': sheet('Groww Nifty 50 Index Fund', [('Alfa', ALFA, 1_000., 100.), ('Beta', BETA, 900., 900.)]),
                     'I2': sheet('Groww Nifty Alpha 50 ETF', [('Alfa', ALFA, 400., 40.), ('Beta', BETA, 60., 60.)]),
                     'A1': sheet('Groww Small Cap Fund (An open ended equity scheme)', [('Alfa', ALFA, alfa_shares, 30.), ('Beta', BETA, 970., 970.)]),
                     'H1': sheet('Groww Arbitrage Fund', [('Alfa', ALFA, 500., 50.)]),
                     'D1': sheet('Groww Liquid Fund', [('Bond', BOND, 10., 1000.)])})

    def get(url):
        if 'tracking-error' in url:
            return json.dumps(dict(data=follow if '30-nov' in url or '31-oct' in url or '30-sep' in url else [])).encode()
        if 'periodId' in url:
            return json.dumps(dict(data=houses if 'periodId=2' in url or quarter_done else houses[:3])).encode()
        if 'fyId' in url:
            return json.dumps(dict(data=dict(periods=[dict(id=1, period='October - December 2026'), dict(id=2, period='July - September 2026')]))).encode()
        if 'average-aum' in url:
            return json.dumps(dict(data=[dict(id=1, financial_year='April 2026 - March 2027')])).encode()
        if url.endswith('.xlsx'):
            return book
        if 'growwmf' in url:
            return ''.join(f'"https:\\/\\/a.growwmf.in\\/Monthly Portfolio- {m} 2026.xlsx"' for m in ('Nov 30', 'Oct 31', 'Sep 30')).encode()
        raise FB.Unavailable('no answer')
    return get


class FundBook(unittest.TestCase):
    def test_index_money_and_the_choice_of_managers_are_kept_apart(self):
        b = FB.build(END, web())
        self.assertEqual((b['read'], b['sizes_of'], len(b['missing'])), (['Groww'], 'October - December 2026', 5))
        rows, crore = FB.index_part(b, ALFA[:7])
        # Nifty 50: 10% of (1,000 + 9,000) crore in three funds of two houses; Alpha 50: 40% of 100 crore
        self.assertEqual([(r['name'], r['weight'], r['crore'], r['momentum']) for r in rows], [('NIFTY 50', 10., 1000., False), ('NIFTY Alpha 50', 40., 40., True)])
        self.assertEqual((crore, rows[0]['funds']), (1040., 2))
        mine, left, read = FB.chosen(b, ALFA[:7])
        self.assertEqual(([(x['name'], x['pct']) for x in mine], left, read), ([('Groww Small Cap Fund', 3.)], [], 1))       # no arbitrage, no liquid fund
        self.assertEqual(b['price'][ALFA[:7]], 10_000.)

    def test_an_unfinished_quarter_is_not_used(self):
        self.assertEqual(FB.sizes(END, web(quarter_done=False))[1], 'July - September 2026')

    def test_what_changed_since_the_month_before(self):
        now, was = FB.build(END, web(200_000.)), FB.build(END, web(100_000.))
        self.assertEqual(FB.chosen(now, ALFA[:7], was)[0][0]['move'], 'MORE')
        for s in was['active']:
            s['holds'].pop(ALFA[:7])
        self.assertEqual(FB.chosen(now, ALFA[:7], was)[0][0]['move'], 'NEW')
        self.assertEqual([x['name'] for x in FB.chosen(was, ALFA[:7], now)[1]], ['Groww Small Cap Fund'])

    def test_a_month_is_made_once_and_again_only_while_a_house_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            b = FB.Books(Path(d), web())
            self.assertEqual((b.newest(date(2027, 1, 2)), b.newest(date(2027, 1, 11)), b.newest(date(2027, 3, 1))), (date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 31)))
            first = b.make(END, TODAY)
            with mock.patch.object(FB, 'build', side_effect=FB.Unavailable('down')) as again:
                self.assertIs(b.make(END, TODAY), first)
                again.assert_not_called()
                self.assertIs(b.make(END, date(2027, 1, 5)), first)                # asked, no answer: the old one stays
                again.assert_called_once()
                b.make(END, date(2027, 3, 1))
                again.assert_called_once()                                         # too old to change
            self.assertEqual(FB.Books(Path(d)).have(END)['read'], ['Groww'])


def report(pe=20., growth=18., debt=.1, roce=25., up=5., price=10_000.):
    return dict(symbol='ALFA', price=price, risk_stats=dict(dma200=9_000.), quarter=dict(profit=12.), valuation=dict(pe=pe, peg=pe/growth if growth > 0 else None, upside=up, peer_pe=None),
                metrics=dict(financial=False, roce_avg5=roce, cash_conversion=1., debt_equity=debt, interest_cover=9., sales_cagr3=growth, profit_cagr3=growth, profit_ttm=50., history=[dict(profit=x) for x in (30., 40., 50.)]))


def filed(quarter='2026-09-30', **k):
    return dict(FI.parse(filing(**k)), quarter=quarter, published='2026-10-16', issuer=ALFA[:7], url='x')


class HoldCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = FB.build(END, web())
        cls.small = json.loads(json.dumps(cls.book))
        for i in cls.small['indices'].values():
            i['crore'] /= 1000                                                     # index funds hold about 1 crore of a company worth 1,000 crore: 0.1%

    def test_index_funds_only_is_named_and_is_no_reason(self):
        r = O.check(report(), [filed(mf=1_100)], quarter=self.small, latest=self.small)                # 0.11% of the company
        self.assertEqual((r['group'], r['index'], r['decision']), ('INDEX', .104, 'HOLD'))             # the business decides, not the funds
        self.assertIn('no reason to hold', ' '.join(r['story']))
        self.assertIn('held 0.11% on 30 September 2026; about 95% of that is index funds', ' '.join(r['story']))
        self.assertIn('the funds must sell', ' '.join(O.check(report(), [filed(mf=1_100)], quarter=self.book, latest=self.book, traded=10.)['story']))

    def test_managers_choice_is_counted_apart_and_never_helps(self):
        good = O.check(report(), [filed(mf=60_000)], quarter=self.small, latest=self.small)
        self.assertEqual((good['group'], good['active']), ('CHOSEN', 5.896))
        weak = O.check(report(pe=90., growth=2., roce=5., up=-60.), [filed(mf=60_000)], quarter=self.small, latest=self.small)
        self.assertEqual(weak['decision'], 'NOT SUPPORTED')
        self.assertEqual(O.parts(filed(mf=100), self.small)['group'], 'NONE')
        self.assertIsNone(O.parts(filed(mf=60_000), None)['group'])                                    # not read yet is said, not guessed
        lost = O.check(report(), [dict(filed(mf=60_000), issuer=None)], quarter=self.small, latest=self.small)
        self.assertEqual((lost['group'], 'month' in lost), (None, False))                              # a company that cannot be found is not one that nobody holds
        self.assertNotIn('none holds', ' '.join(lost['story']))

    def test_a_crowd_and_a_falling_price_make_it_careful(self):
        crowd = [filed(mf=60_000, holders=9_000), filed('2025-09-30', mf=60_000, holders=3_000)]
        one = O.check(report(), crowd, quarter=self.small)
        self.assertEqual((one['decision'], one['warnings']), ('CHECK FIRST', 1))
        self.assertIn('up 200% in a year', ' '.join(s['text'] for s in one['signs']))
        both = O.check(report(pe=90., up=-60., price=8_000.), crowd, quarter=self.small)
        self.assertEqual((both['decision'], both['warnings']), ('NOT SUPPORTED', 2))                   # two questions pass, both warnings are on
        self.assertIn('A close back above the 200-day average', both['change'])

    def test_signs_that_failed_the_test_are_shown_not_counted(self):
        r = O.check(report(), [filed(promoters=400_000, pledged=200_000), filed('2025-09-30')], quarter=self.small)
        on = {s['key']: s for s in r['signs'] if s['on']}
        self.assertEqual(set(on), {'PLEDGE', 'SOLD'})
        self.assertEqual((r['warnings'], r['decision'], {s['counted'] for s in on.values()}), (0, 'HOLD', {False}))

    def test_a_loss_or_missing_figures(self):
        r = report()
        r['metrics']['profit_ttm'] = -5.
        self.assertEqual(O.check(r, [filed()])['decision'], 'NOT SUPPORTED')
        self.assertEqual(O.check(dict(symbol='ALFA', price=None), [filed()])['decision'], 'UNKNOWN')
        plain = O.check(dict(report(), risk_stats={}), [filed()], dma200=12_000.)
        self.assertTrue(next(s for s in plain['signs'] if s['key'] == 'TREND')['on'])                  # the evening table's average when the report has no prices

    def test_the_results_of_the_study_are_the_ones_shown(self):
        from insights.fundamentals import owners_study as S
        for figure in ('-3.0%', '-11.3%', '+3.7%', '+6.3%', '+5.8%', '33%', '40%', '+2.8%', '+12.4%'):
            self.assertIn(figure, S.__doc__)
            self.assertIn(figure, json.dumps(O.RESULT))
        self.assertEqual(O.COUNTED, ('CROWD', 'TREND'))


class Service(unittest.TestCase):
    def test_the_check_says_what_is_missing_and_fills_in(self):
        from insights.fundamentals.service import Fundamentals
        listing = json.dumps([dict(date=d, broadcastDate='16-OCT-2026', isin=ALFA, xbrl=f'https://nsearchives.nseindia.in/corporate/xbrl/{n}.xml') for d, n in (('30-SEP-2026', 'A'), ('30-SEP-2025', 'B'))]).encode()
        with tempfile.TemporaryDirectory() as d:
            f = Fundamentals(d, None, filings_fetch=lambda u: listing if 'api' in u else filing(), funds_fetch=web())
            now = datetime(2027, 1, 2, 11, tzinfo=IST)
            with self.assertRaises(ValueError):
                f.hold_check('ALFA', now)
            f._path('reports', 'ALFA.json').write_text(json.dumps(dict(report(), asof='2027-01-02')), 'utf-8')
            self.assertEqual(f.hold_check('ALFA', now)['status'], 'READING')
            f._funds_worker.join(30)
            r = f.hold_check('ALFA', now)
            self.assertEqual((r['month']['asof'], r['month']['chosen_n'], r['group']), ('2026-11-30', 1, 'INDEX'))
            self.assertEqual(len(json.loads((Path(d)/'fundamentals'/'hold_journal.json').read_text())), int(r['status'] == 'OK'))
            f.filings.fetch = mock.Mock(side_effect=FI.SourceError('down'))
            self.assertEqual(f.hold_check('ALFA', now.replace(day=5))['quarter'], '2026-09-30')
            f._path('reports', 'BETA.json').write_text(json.dumps(dict(report(), symbol='BETA')), 'utf-8')
            self.assertEqual(f.hold_check('BETA', now)['status'], 'UNAVAILABLE')


def statements(profit=None, equity=100., cash=1., debt=20., quarters=True):
    """Twelve years of a made-up company, profit growing 15% a year; equity grows with the profit kept."""
    years = [f'Mar {y}' for y in range(2015, 2027)]
    profit = profit or [20*1.15**i for i in range(12)]
    eq = [equity+sum(profit[:i+1])*.5 for i in range(12)]
    st = dict(profit_loss=dict(columns=years, rows={'Sales': [10*p for p in profit], 'Operating Profit': [2*p for p in profit], 'Net Profit': profit, 'EPS in Rs': [p/10 for p in profit]}),
              balance_sheet=dict(columns=years, rows={'Equity Capital': [10.]*12, 'Reserves': [e-10 for e in eq], 'Borrowings': [debt]*12, 'Total Assets': [3*e for e in eq]}),
              cash_flow=dict(columns=years, rows={'Cash from Operating Activity': [cash*p for p in profit]}), ratios=dict(columns=years, rows={'ROCE %': [25.]*12}), quarters=dict(columns=[], rows={}), shareholding={}, top={})
    if quarters:
        cols = ['Sep 2025', 'Dec 2025', 'Mar 2026', 'Jun 2026', 'Sep 2026']
        st['quarters'] = dict(columns=cols, rows={'Sales': [200., 210., 220., 230., 240.], 'Net Profit': [20., 21., 22., 23., 24.], 'EPS in Rs': [2., 2.1, 2.2, 2.3, 2.4]})
    return st


class InvestingRules(unittest.TestCase):
    def ask(self, st, sector='IT - Software', industry='Software Products', popular=(False, ''), pe=20.):
        got = R.checks(R.measure(st), sector, industry, popular, pe)
        return {r['key']: r['ok'] for r in got}, R.judge(got)

    def test_a_company_that_meets_all_seven(self):
        each, j = self.ask(statements())
        self.assertEqual((set(each.values()), len(each), j['all'], j['near']), ({True}, 7, True, False))
        self.assertEqual(R.measure(statements())['eps'], 9.0)                                          # the last four quarters

    def test_each_rule_can_fail(self):
        self.assertFalse(self.ask(statements(), sector='Ferrous Metals', industry='Iron & Steel')[0]['cyclical'])
        self.assertFalse(self.ask(statements(), industry='Sugar', sector='Agricultural Food & other Products')[0]['cyclical'])
        self.assertFalse(self.ask(statements(), popular=(True, 'in the NIFTY 100'))[0]['popular'])
        self.assertFalse(self.ask(statements(debt=900.))[0]['debt'])
        self.assertFalse(self.ask(statements(cash=.5))[0]['cash'])
        self.assertFalse(self.ask(statements(equity=2000.))[0]['roe'])
        self.assertFalse(self.ask(statements(profit=[20.]*12))[0]['growing'])
        self.assertEqual([self.ask(statements(), pe=p)[0]['pe'] for p in (29.9, 30., -4., None)], [True, False, False, None])

    def test_only_a_narrow_miss_is_shown(self):
        self.assertEqual([self.ask(statements(), pe=p)[1]['near'] for p in (35., 41., None)], [True, False, False])
        self.assertFalse(self.ask(statements(), popular=(True, ''))[1]['near'])                        # yes or no: nothing narrow about it
        self.assertFalse(self.ask(statements(cash=.7), pe=35.)[1]['near'])                             # two narrow misses are two

    def test_lenders_are_not_asked_about_debt_and_cash_and_short_histories_say_nothing(self):
        bank = statements()
        bank['balance_sheet']['rows']['Deposits'] = [1000.]*12
        self.assertEqual(set(self.ask(bank)[0]), {'growing', 'cyclical', 'popular', 'roe', 'pe'})
        young = statements()
        for k in ('profit_loss', 'balance_sheet', 'cash_flow', 'ratios'):
            young[k] = dict(columns=young[k]['columns'][-5:], rows={n: v[-5:] for n, v in young[k]['rows'].items()})
        each, j = self.ask(young)
        self.assertEqual((each['roe'], each['cash'], j['all'], j['near']), (None, None, False, False))

    def test_the_past_is_asked_with_what_was_public(self):
        m = R.measure(statements(), date(2026, 5, 1))
        self.assertEqual((m['year'], m['eps']), ('Mar 2025', round(20*1.15**10/10, 2)))               # the year to March 2026 is not out yet; fewer than four quarters known


def one(closes, highs=None, lows=None, opens=None):
    c = np.array(closes, float)
    return dict(c=c, h=np.array(highs, float) if highs else c+1, l=np.array(lows, float) if lows else c-1, o=np.array(opens, float) if opens else np.r_[c[0], c[:-1]])


class SwingRules(unittest.TestCase):
    def follow(self, x, hi=100., lo=95., **more):
        return B.follow(x['o'], x['h'], x['l'], x['c'], 0, hi, lo, dict(B.PLAN, **more))

    def test_the_stop_is_the_base_low_and_never_more_than_8_per_cent(self):
        self.assertEqual((B.first_stop(100., 95., 'cap'), B.first_stop(100., 80., 'cap'), B.first_stop(100., 80., 'skip'), B.first_stop(100., 101., 'cap')), (95., 92., None, None))

    def test_bought_above_the_high_only(self):
        self.assertEqual(self.follow(one([98, 99, 98, 99]))['state'], 'WAITING')
        self.assertEqual(self.follow(one([98, 94]))['state'], 'CANCELLED')
        self.assertEqual(self.follow(one([98, 105], opens=[98, 104]))['state'], 'GAPPED')
        self.assertEqual(self.follow(one([98]*12))['state'], 'EXPIRED')
        got = self.follow(one([98, 101, 102], highs=[99, 102, 103]))
        self.assertEqual((got['state'], got['entry'], got['first']), ('IN TRADE', 100., 95.))

    def test_the_stop_follows_in_steps_and_never_falls(self):
        # entry 100, risk 5: +1 (105) moves it to 100, +2 (110) to 105, +3 (115) to 110; a fall does not move it back
        x = one([98, 101, 105.5, 110.5, 108, 107], highs=[99, 102, 106, 111, 109, 108], lows=[97, 100, 103, 108, 106, 106])
        self.assertEqual([self.follow({k: v[:n] for k, v in x.items()})['stop'] for n in (2, 3, 4, 5, 6)], [95., 100., 105., 105., 105.])
        out = self.follow(one([98, 101, 105.5, 110.5, 104], highs=[99, 102, 106, 111, 109], lows=[97, 100, 103, 108, 103], opens=[98, 99, 104, 108, 108]))
        self.assertEqual((out['state'], out['exit'], round(B.net(out), 6)), ('STOP', 105., 4.5))
        gap = self.follow(one([98, 101, 90], highs=[99, 102, 91], lows=[97, 100, 89], opens=[98, 99, 90]))
        self.assertEqual((gap['state'], gap['exit']), ('STOP', 90.))                                  # opened under the stop: sold there, not at the stop

    def test_a_base_needs_strength_and_rest(self):
        n = 120
        days = pd.date_range('2026-06-01', periods=n, freq='B')
        c = pd.DataFrame({'ALFA': np.r_[np.linspace(50, 100, 55), np.full(15, 95.), 99., np.full(49, 95.)]}, index=days)
        t = dict(x=dict(c=c, h=c+1, l=c-1, o=c, sma50=c-5, liquid=c > 0, market=c['ALFA'], breadth=pd.Series(.6, index=days)), stage=c*0+2, rs=c*0+90)
        on, hi, lo = B.bases(t, 60, .25, 80)
        self.assertTrue(on['ALFA'].iloc[-1])
        self.assertEqual((hi['ALFA'].iloc[-1], lo['ALFA'].iloc[-1]), (100., 94.))
        self.assertFalse(B.bases(dict(t, rs=c*0+79), 60, .25, 80)[0]['ALFA'].any())
        self.assertFalse(B.bases(dict(t, stage=c*0+4), 60, .25, 80)[0]['ALFA'].any())
        self.assertEqual(int(B.firsts(on.to_numpy()).sum()), 1)

    def test_the_results_shown_are_the_ones_of_the_study(self):
        from insights.my_rules import SWING
        self.assertEqual((B.PLAN['days'], B.PLAN['width'], B.PLAN['rs'], B.PLAN['trail'], B.CAP), (60, .25, 80, 'step', .08))
        self.assertIn('-2.13% (307, 0.57)', json.dumps(SWING))


class Lists(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name)
        m = R.measure(statements())
        row = lambda s, **k: dict(dict(symbol=s, close=100., change=1., rs=90., stage=2., checks=7., sma200=80., value_cr=20., atr=2., lists=[]), **k)
        busy = [row(f'BUSY{i}', value_cr=500.+i) for i in range(100)]
        self.table = dict(asof='2027-01-01', rows=busy+[row('ALFA'), row('BETA', stage=4., close=70.), row('SWING'), row('STEEL'), row('LARGE')])
        co = lambda s, **k: dict(dict(symbol=s, name=s, sector='IT - Software', industry='Software Products', invest=m, pe=20., page_price=100., mcap=900., figures=dict(sales3=15., q_sales=14.), read='2027-01-01'), **k)
        self.rows = {s: co(s) for s in ('ALFA', 'BETA', 'SWING', 'LARGE', 'BUSY1')}
        self.rows['BETA']['page_price'] = 70.
        self.rows['STEEL'] = co('STEEL', sector='Ferrous Metals', industry='Iron & Steel')
        book = SimpleNamespace(rows=lambda: self.rows, ask=lambda s: 0, reading=lambda: False, note=None)
        base = dict(id='7', listed='2026-12-20', high=105., low=90., depth=14., entry=105., stop=96.6, now_stop=96.6, risk_pct=8., close=100., rs=90, left=6, target1=113.4, target2=121.8, target3=130.2)
        (home/B.FILE).write_text(json.dumps(dict(asof='2027-01-01', built='x', plan=B.PLAN, rows=[dict(base, symbol='SWING', state='WAITING'), dict(base, symbol='NEWONE', state='WAITING')])))
        self.broker = mock.Mock()
        self.r = MyRules(home, book, lambda: self.table, lambda: {'LARGE'}, self.broker, clock=lambda: datetime(2027, 1, 4, 11, tzinfo=IST))

    def test_a_share_stands_on_one_tab(self):
        got = {t: [x['symbol'] for x in self.r.tab(t)['rows']] for t in ('swing', 'positional', 'multibagger')}
        self.assertEqual(got, dict(swing=['SWING'], positional=['ALFA'], multibagger=['BETA']))         # steel is cyclical, LARGE and BUSY1 are popular
        self.assertEqual({(o['symbol'], o['tab']) for o in self.r.tab('multibagger')['other']}, {('SWING', 'swing'), ('ALFA', 'positional')})
        x = self.r.tab('positional')['rows'][0]
        self.assertTrue(x['stop'] < x['entry'] < x['target1'] < x['target3'])
        self.assertEqual((x['met'], x['missed'], x['since']['day']), (7, [], '2027-01-01'))

    def test_growing_sales_decide_and_unknown_is_said(self):
        self.assertEqual((self.r.swing()['unread'], self.r.swing()['slow']), (1, 0))
        self.rows['SWING']['figures'] = dict(sales3=15., q_sales=-2.)
        d = self.r.swing()
        self.assertEqual((d['rows'], d['slow']), ([], 1))

    def test_the_day_moves_a_base_by_the_same_rule(self):
        base = json.loads((self.r.home/B.FILE).read_text())['rows'][0]
        bought = self.r.today(base, dict(last_price=107., day_high=108., day_open=104.))
        self.assertEqual((bought['state'], bought['entry'], bought['now_stop']), ('IN TRADE', 105., 96.6))
        self.assertEqual(self.r.today(base, dict(last_price=110., day_high=112., day_open=109.))['state'], 'GAPPED')
        self.assertEqual(self.r.today(base, dict(last_price=89., day_high=99., day_open=98.))['state'], 'CANCELLED')
        out = self.r.today(dict(base, state='IN TRADE', now_stop=105.), dict(last_price=104., day_high=106., day_open=106.))
        self.assertEqual((out['state'], out['net']), ('STOP', -1.5))
        self.r.live = lambda now: True
        self.broker.market_quotes.return_value = {'7': dict(last_price=107., day_high=108., day_open=104.)}
        self.assertEqual(self.r.swing()['rows'][0]['state'], 'IN TRADE')

    def test_the_next_step_of_the_trail_in_words(self):
        t = dict(state='IN TRADE', entry=100., stop=95., now_stop=95.)
        self.assertIn('₹105.00, move the SL to your entry', self.r.step(t))
        self.assertIn('₹110.00, move the SL to ₹105.00', self.r.step(dict(t, now_stop=100.)))
        self.assertIn('₹115.00, move the SL to ₹110.00', self.r.step(dict(t, now_stop=105.)))

    def test_without_an_evening_table_the_lists_wait(self):
        self.table = dict(rows=[])
        self.assertEqual(self.r.tab('positional')['status'], 'WAITING')
        (self.r.home/B.FILE).unlink()
        self.assertEqual(self.r.tab('swing')['status'], 'WAITING')
        with self.assertRaises(ValueError):
            self.r.tab('btst')


if __name__ == '__main__':
    unittest.main()
