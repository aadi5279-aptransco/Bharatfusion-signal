"""Fundamental engine Phase 6: every figure of the report has its source, period, retrieval date and type
(insights/fundamentals/provenance.py), and every report is kept as a version that can be opened and compared."""
import json
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from insights.config import IST
from insights.fundamentals import analysis as A, layout, screener as S
from insights.fundamentals.provenance import Ledger
from insights.fundamentals.service import Fundamentals
from insights.tests.test_fundamentals import Broker, page

TYPES = {'actual', 'calculated', 'estimated', 'assumption', 'rule'}
# Words of the template that are not figures: periods and names ("5 years", "200-day average", "NIFTY 50", "of 8", "/100").
TEMPLATE_WORDS = {'1', '2', '3', '5', '8', '12', '50', '52', '100', '200'}
MARK = re.compile(r'⟨([^⟩]+)⟩')
DIGITS = re.compile(r'\d+(?:\.\d+)?')


def nse(url):
    """A stand-in for NSE's public lists of the made-up company ACME (no network in tests)."""
    if 'corporates-corporateActions' in url:
        rows = [dict(symbol='ACME', series='EQ', exDate='15-Oct-2026', subject='Interim Dividend - Rs 5 Per Share'),
                dict(symbol='ACME', series='EQ', exDate='10-Feb-2027', subject='Interim Dividend - Rs 6 Per Share'),
                dict(symbol='OTHER', series='EQ', exDate='11-Feb-2027', subject='Not this company')]
    elif 'corporate-board-meetings' in url:
        rows = [dict(bm_symbol='ACME', bm_date='12-Oct-2026', bm_purpose='Financial Results',
                     bm_desc='To consider and approve the results for the quarter ended September 2026 <b>and dividend</b>.')]
    else:                                                      # results dates: 9 to 13 days after each quarter ended
        rows = [dict(symbol='ACME', purpose='Financial Results', bm_desc='Results', date=d)
                for d in ('12-Oct-2026', '10-Jul-2026', '21-Apr-2026', '09-Jan-2026', '13-Oct-2025', '11-Jul-2025', '22-Apr-2025',
                          '10-Jan-2025', '11-Oct-2024')]
    return json.dumps(rows).encode()


def service(tmp, events=nse):
    root = Path(tmp)
    (root/'research'/'gap_study').mkdir(parents=True)
    (root/'research'/'gap_study'/'shares.json').write_text(
        json.dumps([dict(symbol=s, id=str(i+1)) for i, s in enumerate(['ACME', 'ALPHA', 'BETA', 'GAMMA'])]), 'utf-8')
    from insights.tests.test_fundamental_phase8 import economy, quote
    return Fundamentals(root, Broker(), fetch=lambda s: (S.parse(page(s), s), f'https://example.org/company/{s}/consolidated/'),
                        events_fetch=events, economy_source=economy, quote_source=quote)


class ProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fa = service(cls.tmp.name)
        cls.r = cls.fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def texts(self, sections):
        for s in sections:
            if s['title'] == 'Figures and Sources':
                continue
            for b in s['blocks']:
                if 'p' in b:
                    yield s['title'], b, [b['p']], [b.get('refs') or []]
                elif 'ul' in b:
                    yield s['title'], b, b['ul'], b.get('refs_each') or [[] for _ in b['ul']]

    def test_every_number_of_the_text_comes_from_the_ledger(self):
        """With markers in place of the figures, the report text has no digit left but the template's own words."""
        probe = layout.build(self.r, Ledger(self.r, probe=True))
        checked = 0
        for title, b, items, refs in self.texts(probe):
            if b.get('quote'):
                self.assertEqual(b['refs'], ['text:about'])                    # the company's own words, attributed
                continue
            if b.get('prebuilt'):
                continue
            for text, item_refs in zip(items, refs):
                left = {d for d in DIGITS.findall(MARK.sub('', text))}
                self.assertTrue(left <= TEMPLATE_WORDS, (title, sorted(left - TEMPLATE_WORDS), text))
                for key in MARK.findall(text):
                    self.assertIn(key, item_refs, (title, key, text))
                checked += 1
        self.assertGreater(checked, 25)

    def test_sentences_written_by_the_analysis_name_their_figures(self):
        for title, b, items, refs in self.texts(self.r['sections']):
            if not b.get('prebuilt'):
                continue
            for text, item_refs in zip(items, refs):
                left = {d for d in DIGITS.findall(text)} - TEMPLATE_WORDS
                if left:
                    self.assertTrue(item_refs, (title, text))

    def test_every_figure_has_source_period_date_and_type(self):
        figs = self.r['figures']
        self.assertGreater(len(figs), 40)
        keys = [f['key'] for f in figs]
        self.assertEqual(len(keys), len(set(keys)))
        for f in figs:
            self.assertIn(f['type'], TYPES, f)
            self.assertTrue(f['label'] and f['source'] and f['period'], f)
            if f['type'] == 'actual':
                self.assertTrue(f['retrieved'], f)
            if f['source'].startswith('Company page'):
                self.assertEqual(f['url'], 'https://example.org/company/ACME/consolidated/')
                self.assertEqual(f['retrieved'], '2026-12-16')
        by = {f['key']: f for f in figs}
        self.assertEqual(by['m:sales_cagr5']['period'], 'Mar 2021 to Mar 2026')
        self.assertEqual(by['m:sales_cagr5']['type'], 'calculated')
        self.assertEqual(by['m:roce']['type'], 'actual')
        self.assertEqual(by['v:intrinsic']['type'], 'estimated')
        self.assertEqual(by['a:rf']['type'], 'assumption')
        self.assertEqual(by['rule:buy_margin']['value'], 15)
        self.assertIn('Dhan', by['ret:1:company:total']['source'])
        self.assertIn('2026-12-15', by['ret:1:company:total']['period'])   # the last close of the candles
        self.assertEqual(by['sh:fii']['period'], self.r['shareholding']['quarter'])

    def test_blocks_point_at_listed_figures_and_tables_say_where_columns_come_from(self):
        listed = {f['key'] for f in self.r['figures']}
        for s in self.r['sections']:
            for b in s['blocks']:
                for k in b.get('refs') or []:
                    self.assertIn(k, listed, (s['title'], k))
                if 'table' in b and s['title'] != 'Figures and Sources':
                    numeric = {h for i, h in enumerate(b['table']['head'][1:], 1)
                               if any(DIGITS.search(str(row[i])) for row in b['table']['rows'] if i < len(row))}
                    covered = {c for src in b.get('sources') or [] for c in src['columns']}
                    self.assertTrue(numeric <= covered, (s['title'], numeric - covered))
        appendix = next(s for s in self.r['sections'] if s['title'] == 'Figures and Sources')
        rows = next(b for b in appendix['blocks'] if 'table' in b)['table']['rows']
        self.assertEqual(len(rows), len(self.r['figures']))

    def test_a_figure_that_cannot_be_worked_out_is_listed_as_missing(self):
        r = A.report(S.parse(page(), 'ACME'), dict(returns={}, risk=dict(close=900.)))
        r.update(source='https://example.org/company/ACME/consolidated/', built='2026-12-16T15:00:00')
        L = Ledger(r)
        sections = layout.build(r, L)
        text = json.dumps(sections, ensure_ascii=False)
        self.assertIn('Company: not enough history', text)
        appendix = sections[-1]
        missing = next(b['p'] for b in appendix['blocks'] if b.get('p', '').startswith('Not available'))
        self.assertIn('Share — 1-year total return', missing)


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fa = service(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_report_is_kept_and_can_be_compared(self):
        a = self.fa.analyse('ACME', datetime(2026, 12, 16, 15, 0, tzinfo=IST))
        b = self.fa.analyse('ACME', datetime(2026, 12, 17, 10, 30, tzinfo=IST), assumptions=dict(growth=20.))
        self.assertEqual((a['version'], b['version']), ('20261216-150000', '20261217-103000'))
        listed = self.fa.versions('acme')['versions']
        self.assertEqual([v['id'] for v in listed], [b['version'], a['version']])        # newest first, nothing overwritten
        self.assertEqual(self.fa.version('ACME', a['version'])['valuation']['growth'], a['valuation']['growth'])
        self.assertEqual(self.fa.report('ACME')['version'], b['version'])                 # the newest is still the default
        diff = self.fa.compare('ACME', a['version'], b['version'])
        changed = {f['key']: f for f in diff['figures']}
        self.assertEqual(changed['v:growth']['after'], 20.)
        self.assertEqual(changed['v:growth']['type'], 'assumption')                    # typed in by you
        self.assertEqual(next(f for f in a['figures'] if f['key'] == 'v:growth')['type'], 'estimated')
        self.assertIn('v:intrinsic', changed)
        self.assertTrue(any(h['key'] == 'intrinsic' for h in diff['headline']))
        self.assertNotIn('m:sales_cagr5', changed)                                       # the statements did not change
        for bad in ('../x', '2026', ''):
            with self.assertRaises(ValueError):
                self.fa.version('ACME', bad)
        with self.assertRaises(ValueError):
            self.fa.version('ACME', '20200101-000000')

    def test_routes(self):
        from insights.api import create_app
        svc = Mock()
        svc.fundamentals.versions.return_value = dict(symbol='ACME', versions=[])
        svc.fundamentals.compare.side_effect = ValueError('A version looks like 20261219-101500.')
        svc.fundamentals.version.side_effect = ValueError('No saved report')
        client = create_app(svc).test_client()
        self.assertEqual(client.get('/api/v1/fundamentals/ACME/versions').status_code, 200)
        self.assertEqual(client.get('/api/v1/fundamentals/ACME/compare?a=x&b=y').status_code, 400)
        self.assertEqual(client.get('/api/v1/fundamentals/ACME/versions/20200101-000000').status_code, 404)


if __name__ == '__main__':
    unittest.main()
