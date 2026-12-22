"""Fundamental engine Phase 7: Step 7 catalysts from the exchange's filings (insights/fundamentals/catalysts.py),
bear/base/bull scenarios and the conviction level (insights/fundamentals/analysis.py), on made-up data."""
import json
import tempfile
import unittest
from datetime import date, datetime

from insights.alpha.nse_evidence import SourceError
from insights.config import IST
from insights.fundamentals import analysis as A, catalysts as CA, screener as S, writer as W
from insights.tests.test_fundamental_provenance import nse, service
from insights.tests.test_fundamentals import page

TODAY = date(2026, 12, 16)


class CatalystTests(unittest.TestCase):
    def test_announced_recent_and_expected(self):
        c = CA.gather('ACME', TODAY, 'Sep 2026', nse)
        self.assertEqual(c['status'], 'READ')
        self.assertEqual([(e['date'], e['text']) for e in c['announced']], [('2027-02-10', 'Interim Dividend - Rs 6 Per Share')])
        self.assertNotIn('Not this company', json.dumps(c))                       # other companies' rows are ignored
        recent = {e['date']: e for e in c['recent']}
        self.assertIn('2026-10-15', recent)
        self.assertNotIn('<b>', recent['2026-10-12']['text'])                     # the filing's markup is removed
        e = c['expected']
        self.assertEqual(e['quarter_end'], '2026-12-31')
        self.assertEqual((e['start'], e['end']), ('2027-01-09', '2027-01-10'))   # December quarters: 9 and 10 days after
        self.assertIn('same quarter', e['basis'])
        self.assertIsNone(c['results_announced'])

    def test_an_announced_results_meeting_replaces_the_estimate(self):
        def with_meeting(url):
            if 'corporate-board-meetings' in url:
                return json.dumps([dict(bm_symbol='ACME', bm_date='12-Jan-2027', bm_purpose='Financial Results',
                                        bm_desc='Board meeting to approve the results for the quarter ended December 2026')]).encode()
            return nse(url)
        c = CA.gather('ACME', TODAY, 'Sep 2026', with_meeting)
        self.assertEqual(c['results_announced']['date'], '2027-01-12')
        self.assertIsNone(c['expected'])
        self.assertEqual(c['expected_note'], 'a results meeting is announced')

    def test_nothing_is_shown_in_place_of_an_unreachable_exchange(self):
        def down(url):
            raise SourceError('NSE could not be reached.')
        c = CA.gather('ACME', TODAY, 'Sep 2026', down)
        self.assertEqual(c['status'], 'UNAVAILABLE')
        self.assertEqual((c['announced'], c['recent'], c['expected']), ([], [], None))
        self.assertEqual(len(c['notes']), 3)
        odd = CA.gather('ACME', TODAY, 'Sep 2026', lambda url: b'{"oops": 1}' if 'board' in url else nse(url))
        self.assertEqual(odd['status'], 'READ')                                    # an empty list is still an answer

    def test_one_line_per_meeting_day(self):
        meetings = [dict(date='2026-10-08', kind='Board meeting', text='Approval of the results', results=True, list='board meetings'),
                    dict(date='2026-10-08', kind='Board meeting', text='The company has informed the exchange about a board meeting', results=False,
                         list='board meetings'),
                    dict(date='2026-10-08', kind='Event calendar', text='Financial results and a much longer description than the others', results=True,
                         list='event calendar')]
        out = CA.merge([], meetings)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]['kind'], out[0]['results']), ('Board meeting', True))
        self.assertIn('informed', out[0]['text'])

    def test_quarter_arithmetic(self):
        self.assertEqual(CA.next_quarter_end('Sep 2026'), date(2026, 12, 31))
        self.assertEqual(CA.next_quarter_end('Dec 2026'), date(2027, 3, 31))
        self.assertIsNone(CA.next_quarter_end('TTM'))
        self.assertEqual(CA.quarter_end_before(date(2026, 10, 12)), date(2026, 9, 30))
        self.assertEqual(CA.quarter_end_before(date(2026, 1, 9)), date(2025, 12, 31))


class ScenarioAndConvictionTests(unittest.TestCase):
    def setUp(self):
        returns = {1: dict(company=dict(total=30.), nifty=dict(total=5.), industry=dict(total=10.)), 5: dict(company=dict(total=80.))}
        self.r = A.report(S.parse(page(), 'ACME'), dict(returns=returns, risk=dict(close=900., dma200=800., high52=920., low52=600., beta=1.1)))

    def test_bear_base_bull(self):
        sc = self.r['scenarios']
        c = sc['cases']
        self.assertEqual(c['base']['intrinsic'], self.r['valuation']['intrinsic'])  # the base is the report's own fair value
        self.assertLess(c['bear']['intrinsic'], c['base']['intrinsic'])
        self.assertLess(c['base']['intrinsic'], c['bull']['intrinsic'])
        self.assertEqual(c['bull']['growth'] - c['base']['growth'], sc['step'])
        self.assertEqual(round(c['bear']['discount'] - c['base']['discount'], 2), A.BEAR_RATE)
        self.assertEqual(sum(sc['weights'].values()), 100)
        self.assertTrue(all(0 <= x['growth'] <= 25 for x in c.values()))           # the base model's growth limits hold in every case
        typed = A.scenarios(self.r['metrics'], {}, [], 1., 900., dict(growth=28.), dict(self.r['valuation'], growth=28.))
        self.assertEqual(typed['cases']['bull']['growth'], 28.)                     # a growth the user typed is never cut
        w = sum(c[k]['intrinsic'] * sc['weights'][k] for k in c) / 100
        self.assertAlmostEqual(sc['weighted'], w, places=1)

    def test_a_bank_moves_its_return_on_equity(self):
        r = A.report(S.parse(page(bank=True), 'ACME'), dict(returns={}, risk=dict(close=900.)))
        cases = r['scenarios']['cases']
        self.assertLess(cases['bear']['intrinsic'], cases['bull']['intrinsic'])
        self.assertIn('Justified price-to-book', [m['name'] for m in cases['bull']['methods']])

    def test_conviction_adds_up_and_reads_its_level(self):
        cv = self.r['conviction']
        self.assertEqual(cv['score'], sum(p['points'] for p in cv['parts']))
        self.assertLessEqual(cv['score'], sum(p['of'] for p in cv['parts']))
        self.assertEqual(sum(p['of'] for p in cv['parts']), 100)
        self.assertEqual(cv['level'], 'HIGH' if cv['score'] >= 70 else 'MEDIUM' if cv['score'] >= 45 else 'LOW')

    def test_agreeing_evidence_gives_high_conviction(self):
        val = dict(methods=[dict(value=1200.), dict(value=1300.), dict(value=1250.)])
        sc = dict(cases=dict(bear=dict(upside=5.), bull=dict(upside=60.)), weighted_upside=30.)
        cv = A.conviction('BUY', val, sc, 80, 'BUY', dict(close=1000., dma200=900.), 20, 20)
        self.assertEqual((cv['score'], cv['level']), (100, 'HIGH'))
        apart = A.conviction('BUY', dict(methods=[dict(value=1000.), dict(value=2000.)]), sc, 80, 'BUY', dict(close=1000., dma200=900.), 20, 20)
        self.assertEqual((apart['score'], apart['level']), (80, 'MEDIUM'))           # methods 2x apart: never HIGH
        self.assertIn('within 1.6', apart['capped'])
        mixed = A.conviction('BUY', val, dict(cases=dict(bear=dict(upside=-30.)), weighted_upside=5.), 50, 'SELL',
                             dict(close=1000., dma200=1100.), 15, 20)
        self.assertEqual(mixed['level'], 'LOW')


class ReportTests(unittest.TestCase):
    def test_the_report_has_step_7_scenarios_and_conviction_with_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            fa = service(tmp)
            r = fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
            titles = [s['title'] for s in r['sections']]
            self.assertEqual(titles[titles.index('Step 6: Risk Assessment') + 1], 'Step 7: Catalysts')
            step7 = json.dumps(next(s for s in r['sections'] if s['title'] == 'Step 7: Catalysts'), ensure_ascii=False)
            self.assertIn('10 Feb 2027 · Corporate action: Interim Dividend - Rs 6 Per Share', step7)
            self.assertIn('Between 9 Jan 2027 and 10 Jan 2027', step7)
            by = {f['key']: f for f in r['figures']}
            self.assertEqual(by['cat:expected']['type'], 'estimated')
            self.assertIn('corporates-corporateActions', by['cat:a0']['url'])
            self.assertEqual(by['cat:a0']['type'], 'actual')
            self.assertEqual(by['sc:weight:base']['type'], 'assumption')
            self.assertEqual(by['cv:score']['value'], r['conviction']['score'])
            concl = json.dumps(next(s for s in r['sections'] if s['title'] == 'Conclusion'), ensure_ascii=False)
            self.assertIn('Conviction: ' + r['conviction']['level'], concl)
            mon = next(s for s in r['sections'] if s['title'] == 'Monitoring and Review')['blocks'][0]['ul']
            self.assertTrue(any('expected between 9 Jan 2027 and 10 Jan 2027' in x for x in mon))
            row = json.loads((fa.home / 'journal.json').read_text('utf-8'))[-1]
            self.assertEqual(row['conviction'], r['conviction']['level'])
            facts = W.facts(r)
            self.assertEqual(facts['conviction']['level'], r['conviction']['level'])
            self.assertEqual(facts['catalysts']['expected']['start'], '2027-01-09')
            self.assertIn('Step 7: Catalysts', W.FORMAT)
            again = fa.analyse('ACME', datetime(2026, 12, 16, 16, 0, tzinfo=IST))   # the filings are read once a day
            self.assertEqual(again['catalysts']['retrieved'], '2026-12-16')


if __name__ == '__main__':
    unittest.main()
