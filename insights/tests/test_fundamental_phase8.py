"""Fundamental engine Phase 8: Steps 1 and 2 from RBI, the Federal Reserve and NSE (insights/fundamentals/economy.py),
on saved copies of the pages' structure with made-up figures (no network in tests)."""
import json
import tempfile
import unittest
from datetime import date, datetime

from insights.config import IST
from insights.fundamentals import economy as E, writer as W

TODAY = date(2026, 12, 16)

RBI_HOME = b"""<html><body><table>
<tr><td>Policy Repo Rate</td><td>: 6.00%</td></tr><tr><td>Standing Deposit Facility Rate</td><td>: 5.75%</td></tr>
<tr><td>Marginal Standing Facility Rate</td><td>: 6.25%</td></tr><tr><td>Bank Rate</td><td>: 6.25%</td></tr>
<tr><td>Reserve&nbsp;Ratios</td></tr><tr><td>CRR</td><td>: 3.00%</td></tr><tr><td>SLR</td><td>: 18.00%</td></tr>
<tr><td>INR / 1 USD</td><td>: 92.3659</td></tr><tr><td>INR / 1 GBP</td><td>: 118.3457</td></tr>
<tr><td>Call Rates</td><td>: 4.80% - 6.30% *</td></tr><tr><td>* as on December 15, 2026</td></tr>
<tr><td>Government Securities Market</td></tr><tr><td>6.20% GS 2029</td><td>: 6.8542% #</td></tr>
<tr><td>6.94% GS 2036</td><td>: 7.2358% #</td></tr><tr><td>7.06% GS 2041</td><td>: 7.3983% #</td></tr>
<tr><td>91 day T-bills</td><td>: 6.1342%*</td></tr><tr><td># as on December 15, 2026</td></tr>
<script>var x = "Policy Repo Rate : 9.99%";</script></table></body></html>"""

RBI_FEED = b"""<rss><channel>
<item><title>Money Market Operations as on December 15, 2026</title><link>https://www.rbi.org.in/scripts/a.aspx?prid=1</link>
<pubDate>Tue, 15 Dec 2026 17:00:00</pubDate></item>
<item><title>Minutes of the Monetary Policy Committee Meeting, December 2 to 4, 2026</title>
<link>https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=64220</link><pubDate>Fri, 11 Dec 2026 17:00:00</pubDate></item>
<item><title>Monetary Policy Committee notice on a site elsewhere</title><link>https://example.org/fake</link><pubDate>x</pubDate></item>
</channel></rss>"""

MPC = b"""<html><body><p>Resolution 5. The Monetary Policy Committee (MPC) held its 64th meeting from December 2 to 4, 2026, under the chairmanship
of the Governor.</p><p>6. After a detailed assessment, the MPC voted to increase the policy repo rate under the liquidity adjustment facility
(LAF) by 50 bps to 6.00 per cent. The MPC also decided to retain the stance of calibrated tightening.</p>
<p>9. Taking all these factors into consideration, real GDP growth for 2026-27 is projected at 7.5 per cent, Q3 at 7.5 per cent.</p>
<p>10. Headline CPI inflation increased from 5.5 per cent in September to 6.1 per cent in October, exceeding the band.</p>
<p>11. CPI inflation for 2026-27 is projected to be 5.3 per cent with Q3 at 6.3 per cent.</p>
<p>20. The next meeting of the MPC is scheduled for February 3 to 5, 2027.</p></body></html>"""

FED_FEED = b"""<rss><channel><item><title>Federal Reserve issues FOMC statement</title>
<link><![CDATA[https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm]]></link><pubDate>Wed, 09 Dec 2026 19:00:00 GMT</pubDate></item>
</channel></rss>"""

FOMC = b"""<html><body><p>December 09, 2026</p><h3>Federal Reserve issues FOMC statement</h3><p>For release at 2:00 p.m. EST</p>
<p>The Committee decided to raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent, in support of
the Federal Reserve's dual mandate.</p></body></html>"""

INDICES = json.dumps(dict(timestamp='15-Dec-2026 15:40', data=[
    dict(key='INDICES ELIGIBLE IN DERIVATIVES', index='NIFTY 50', last=25728.55, pe='20.96', pb='3.16', dy='1.33', perChange365d=-0.34,
         date365dAgo='15-Dec-2025', previousDay='15-Dec-2026'),
    dict(key='SECTORAL INDICES', index='NIFTY IT', last=32692.7, pe='19.95', pb='5.71', dy='3.51', perChange365d=-15.38,
         date365dAgo='15-Dec-2025', previousDay='15-Dec-2026'),
    dict(key='SECTORAL INDICES', index='NIFTY PRIVATE BANK', last=29000.1, pe='18.11', pb='2.27', dy='0.57', perChange365d=11.54,
         date365dAgo='15-Dec-2025', previousDay='15-Dec-2026'),
    dict(key='BROAD MARKET INDICES', index='INDIA VIX', last=13.39, pe='0', pb='0', dy='0', perChange365d=37.9,
         date365dAgo='15-Dec-2025', previousDay='15-Dec-2026')])).encode()

MARKETS = {'oil': {'now': 88.23, 'chg3m': -12.1}, 'inr': {'now': 92.31, 'chg3m': -3.5}, 'metals': {'now': 5.47, 'chg3m': -18.2},
           'us': {'now': 7301.33, 'chg3m': -6.0}}
PAGES = {E.RBI_HOME: RBI_HOME, E.RBI_FEED: RBI_FEED, 'https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=64220': MPC,
         E.FED_FEED: FED_FEED, 'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm': FOMC}
IT = dict(macro='Information Technology', sector='Information Technology', industry='IT - Software', basic='Computers - Software & Consulting',
          pe=17.41, sector_pe=16.44)


def economy(day):
    """The stand-in economy every report test uses."""
    return E.gather(day, get=lambda url: PAGES[url], nse=lambda url: INDICES, markets=lambda: MARKETS)


def quote(symbol):
    return dict(IT)


class SourceTests(unittest.TestCase):
    def test_rbi_home_page(self):
        x = E.parse_rbi_home(RBI_HOME, TODAY)
        self.assertEqual(x['repo']['value'], 6.0)                                   # not the 9.99 inside a script
        self.assertEqual((x['sdf']['value'], x['msf']['value'], x['crr']['value'], x['slr']['value']), (5.75, 6.25, 3.0, 18.0))
        self.assertEqual(x['usdinr']['value'], 92.3659)
        self.assertEqual(x['gsec10']['value'], 7.24)                                # 2036 is the bond closest to ten years
        self.assertIn('GS 2036', x['gsec10']['note'])
        self.assertEqual(x['gsec10']['period'], 'as on 2026-12-15')
        self.assertEqual(x['tbill91']['value'], 6.13)
        self.assertEqual(x['call']['value'], '4.80–6.30')
        self.assertTrue(all(v['url'] == E.RBI_HOME and v['type'] == 'actual' for v in x.values()))

    def test_policy_statements(self):
        it = E.latest(E.feed_items(RBI_FEED), r'Monetary Policy Committee', E.HOSTS)
        self.assertIn('prid=64220', it['link'])                                     # never a link outside RBI's site
        x = E.parse_mpc(MPC, it['link'], '2026-12-11')
        self.assertEqual(x['mpc_decision']['value'], 'raised by 50 bps to 6.00%')
        self.assertEqual(x['mpc_decision']['period'], 'decided 2026-12-04')
        self.assertEqual(x['_move'], dict(move='raised', bps=50, decided='2026-12-04'))
        self.assertEqual(x['mpc_stance']['value'], 'calibrated tightening')
        self.assertEqual((x['gdp_proj']['value'], x['gdp_proj']['type']), (7.5, 'estimated'))
        self.assertEqual((x['cpi_proj']['value'], x['cpi_proj']['type']), (5.3, 'estimated'))
        self.assertEqual((x['cpi_last']['value'], x['cpi_last']['note']), (6.1, 'October, as cited by the MPC; 5.5% in September'))
        self.assertEqual(x['mpc_next']['value'], 'February 3 to 5, 2027')
        f = E.parse_fomc(FOMC, 'https://www.federalreserve.gov/x.htm', 'Wed, 09 Dec 2026')['fed']
        self.assertEqual((f['value'], f['period'], f['note']), ('4.00–4.25', 'decided 2026-12-09', 'raised by 1/4 point'))
        self.assertEqual(E.parse_fomc(b'<p>Nothing here.</p>', 'u', 'd'), {})

    def test_only_rbi_and_the_fed_are_read(self):
        with self.assertRaises(E.SourceError):
            E.download('https://example.org/')
        with self.assertRaises(E.SourceError):
            E.download('http://www.rbi.org.in/')

    def test_a_day_with_every_source(self):
        d = economy(TODAY)
        self.assertEqual((d['status'], d['notes'], d['core']), ('READ', [], 4))
        self.assertEqual(d['mpc_move']['bps'], 50)
        self.assertNotIn('_move', d['items'])
        self.assertEqual(d['items']['nifty']['note'], 'P/E 20.96, P/B 3.16, dividend yield 1.33%, -0.34% in a year')
        self.assertEqual(d['items']['mkt_oil']['note'], '-12.1% in about 3 months')
        self.assertTrue(all(v['retrieved'] == '2026-12-16' for v in d['items'].values()))

    def test_a_source_that_does_not_answer_is_said_and_an_earlier_figure_keeps_its_date(self):
        def broken(url):
            if 'federalreserve' in url:
                raise E.SourceError('www.federalreserve.gov could not be reached.')
            return PAGES[url]
        d = E.gather(date(2026, 12, 17), get=broken, nse=lambda url: INDICES, markets=lambda: MARKETS)
        self.assertNotIn('fed', d['items'])
        self.assertEqual(d['status'], 'PARTLY READ')
        self.assertIn('Federal Reserve: www.federalreserve.gov could not be reached.', d['notes'])
        kept = E.carry(d, economy(TODAY))
        self.assertEqual(kept['items']['fed']['retrieved'], '2026-12-16')
        self.assertIn('kept from 2026-12-16', kept['items']['fed']['note'])
        self.assertEqual(kept['items']['repo']['retrieved'], '2026-12-17')        # read today, so today's date

        def down(url):
            raise E.SourceError('down')
        empty = E.gather(TODAY, get=down, nse=down, markets=lambda: {})
        self.assertEqual((empty['status'], empty['items']), ('UNAVAILABLE', {}))


class IndustryTests(unittest.TestCase):
    def test_sector_index_table(self):
        self.assertEqual(E.sector_index(IT), ('NIFTY IT', 'sector'))
        self.assertEqual(E.sector_index(dict(sector='Financial Services', industry='Banks', basic='Private Sector Bank')), ('NIFTY PRIVATE BANK', 'sector'))
        self.assertEqual(E.sector_index(dict(sector='Financial Services', industry='Banks', basic='Something new')), ('NIFTY BANK', 'sector'))
        self.assertEqual(E.sector_index(dict(sector='Healthcare', basic='Pharmaceuticals'))[0], 'NIFTY PHARMA')
        self.assertEqual(E.sector_index(dict(sector='Capital Goods')), ('NIFTY INDIA MANUFACTURING', 'closest thematic'))
        self.assertEqual(E.sector_index(dict(sector='Textiles'))[0], 'NIFTY 500')
        self.assertEqual(E.sector_index({})[0], 'NIFTY 500')

    def test_drivers_read_against_the_economy(self):
        d = economy(TODAY)
        s = E.sector('TCS', IT, d)
        self.assertEqual((s['index'], s['index_data']['pe'], s['nifty']['pe']), ('NIFTY IT', 19.95, 20.96))
        by = {x['factor']: x for x in s['drivers']}
        self.assertEqual(by['us']['verdict'], 'hurts')                              # S&P 500 down 6% for a business that gains when it rises
        self.assertEqual(by['inr']['verdict'], 'hurts')                             # rupee stronger for an exporter
        self.assertIn('rupee stronger', by['inr']['reading'])
        bank = E.sector('HDFCBANK', dict(macro='Financial Services', sector='Financial Services', industry='Banks', basic='Private Sector Bank'), d)
        by = {x['factor']: x for x in bank['drivers']}
        self.assertEqual(by['rates']['reading'], 'RBI raised the repo by 50 bps to 6.00%')
        self.assertEqual(by['rates']['verdict'], 'matters both ways')
        self.assertEqual(by['credit']['verdict'], 'not measured by the app')
        cement = E.drivers(dict(basic='Cement & Cement Products'), d)
        self.assertEqual({x['factor']: x['verdict'] for x in cement['drivers']}['oil'], 'helps')   # oil down, a cost


class ReportTests(unittest.TestCase):
    def test_steps_1_and_2_carry_the_sourced_figures(self):
        from insights.tests.test_fundamental_provenance import service
        with tempfile.TemporaryDirectory() as tmp:
            fa = service(tmp)
            r = fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
            step1 = next(s for s in r['sections'] if s['title'].startswith('Step 1'))
            tables = [b for b in step1['blocks'] if 'table' in b]
            self.assertEqual(len(tables), 2)
            labels = [row[0] for t in tables for row in t['table']['rows']]
            self.assertIn('US federal funds target range', labels)
            self.assertIn('RBI policy repo rate', labels)
            self.assertIn('India GDP growth 2026-27', labels)
            self.assertTrue(all(len(t['row_refs']) == len(t['table']['rows']) for t in tables))
            text = json.dumps(step1, ensure_ascii=False)
            self.assertIn('RBI is tightening: the repo rate is 6.00% after a 50 bps rise on 4 Dec 2026', text)
            self.assertIn('the ten-year government bond yields 7.24% today', text)
            self.assertIn('The model is not changed without your approval.', text)
            by = {f['key']: f for f in r['figures']}
            self.assertEqual((by['eco:gdp_proj']['type'], by['eco:repo']['url']), ('estimated', E.RBI_HOME))
            step2 = json.dumps(next(s for s in r['sections'] if s['title'].startswith('Step 2')), ensure_ascii=False)
            self.assertIn('NSE classifies', step2)
            self.assertIn('Information Technology › IT - Software › Computers - Software & Consulting', step2)
            self.assertIn("its P/E is 17.4 against 16.4 for its sector: dearer than its sector.", step2)
            self.assertIn('The sector index NIFTY IT trades at a P/E of 19.95', step2)
            self.assertIn('What moves this industry', step2)
            self.assertEqual(by['sec:idx:pe']['source'], 'NSE, all indices')
            self.assertEqual((by['sec:drivers_measured']['value'], by['sec:drivers_help']['value'], by['sec:drivers_hurt']['value']), (2, 0, 2))
            self.assertIn('it gains from a weaker rupee', step2)
            facts = W.facts(r)
            self.assertEqual(facts['economy']['repo']['value'], 6.0)
            self.assertEqual(facts['industry_view']['index'], 'NIFTY IT')
            again = fa.analyse('ACME', datetime(2026, 12, 16, 16, 0, tzinfo=IST))    # read once a day
            self.assertEqual(again['economy']['retrieved'], '2026-12-16')

    def test_no_nse_answer_falls_back_without_inventing(self):
        from insights.tests.test_fundamental_provenance import service
        with tempfile.TemporaryDirectory() as tmp:
            fa = service(tmp)
            fa.quote_source = lambda s: (_ for _ in ()).throw(OSError('NSE down'))
            r = fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
            cls = r['sector_view']['classification']
            self.assertIn('not available', cls['source'])
            self.assertEqual(r['sector_view']['index'], 'NIFTY 500')
            step2 = json.dumps(next(s for s in r['sections'] if s['title'].startswith('Step 2')), ensure_ascii=False)
            self.assertNotIn('NSE classifies', step2)


if __name__ == '__main__':
    unittest.main()
