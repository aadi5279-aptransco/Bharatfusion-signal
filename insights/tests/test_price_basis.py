import json
import tempfile
import unittest
from datetime import date
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from insights.alpha.cash_costs import estimate
from urllib.request import Request
from insights.alpha.nse_evidence import PublicRedirect, SourceError, actions_result, actions_url
from insights.alpha.price_basis import build_review, compare_session, saved_review, share_factor
from insights.alpha.session_evidence import EvidenceStore


RID, DID = 'b' * 64, 'a' * 64
DAYS = ['2026-11-18', '2026-11-19', '2026-11-20']
ISIN = 'INE000A01012'


def receipt(day):
    return dict(report_id=RID, dataset_id=DID, session_date=day, receipt_id=day,
                cash=dict(status='BOUNDS_AGREE', ticker='EXAMPLE', isin=ISIN, series='EQ', identity_match='EQ and ISIN',
                          daily_low=100, daily_high=120, daily_volume=9000),
                bars=dict(count=72, low=100, high=120, volume=6000),
                cas_master=dict(grid=dict(expected=72, present=72, regular_close_ist='15:15',
                                          missing=[], outside_grid=[])),
                corporate_actions=dict(status='NO_RECORD_RETURNED', events=[]))


def filing(purpose='Bonus 1:1', day='20-Nov-2026'):
    return dict(symbol='EXAMPLE', series='EQ', isin=ISIN, exDate=day, subject=purpose)


class PriceReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = EvidenceStore(Path(tmp.name)/'prices.sqlite')
        self.rows = [receipt(day) for day in DAYS]
        self.sessions = Mock()
        self.sessions.latest.return_value = self.rows
        self.report = dict(instrument={'segment':'NSE_EQ','instrument':'EQUITY'}, dataset_id=DID,
            holdout_start='2026-11-23T00:00:00+05:30', audit={'sessions':[
                {'date':day,'present':72,'classification':'OBSERVED_GRID_COMPLETE'} for day in DAYS+['2026-11-23']]})
        self.reports = Mock()
        self.reports.read.return_value = self.report
        self.fetch = Mock(return_value=b'[]')

    def run_review(self):
        return build_review(RID, reports=self.reports, sessions=self.sessions, output=self.store, fetch=self.fetch)

    def set_event(self, purpose='Bonus 1:1', count=1):
        self.fetch.return_value = json.dumps([filing(purpose)] * count).encode()
        self.rows[-1]['corporate_actions'] = dict(status='EX_DATE_REVIEW',
            events=[{'ex_date':DAYS[-1], 'purpose':purpose}] * count)

    def test_range_and_holdout_boundaries(self):
        self.rows.append(receipt('2026-11-23'))
        result = self.run_review()
        self.assertEqual(result['status'], 'EXCHANGE_RANGES_MATCH')
        query = parse_qs(urlsplit(self.fetch.call_args.args[0]).query)
        self.assertEqual((query['from_date'], query['to_date']), (['18-11-2026'], ['20-11-2026']))
        self.assertEqual([r['date'] for r in result['sessions']], DAYS)
        self.assertNotIn('2026-11-23', result['input_receipts'])
        self.assertFalse(result['training_allowed'] or result['holdout_evaluated'])

    def test_missing_identity_never_fetches(self):
        self.rows[1]['cash'] = {'status':'UNAVAILABLE'}
        result = self.run_review()
        self.assertEqual(result['status'], 'SESSION_CHECKS_NEEDED')
        self.assertIn(DAYS[1], result['issues'][0])
        self.fetch.assert_not_called()
        self.assertFalse(self.store.path.exists())

    def test_isin_change_and_snapshot_mismatch(self):
        self.rows[0]['cash']['isin'] = 'INE999A01012'
        self.assertEqual(self.run_review()['status'], 'REVIEW_REQUIRED')
        self.rows[0]['dataset_id'] = 'c'*64
        self.assertEqual(self.run_review()['status'], 'SESSION_CHECKS_NEEDED')
        self.fetch.assert_not_called()

    def test_raw_adjusted_and_mixed_price_bases(self):
        self.set_event()
        raw = self.run_review()
        self.assertEqual(raw['status'], 'RAW_RANGES_ACROSS_ACTION')
        self.assertEqual([r['share_factor'] for r in raw['sessions']], ['2','2','1'])
        self.rows[0]['bars'].update(low=50, high=60)
        self.assertEqual(self.run_review()['status'], 'REVIEW_REQUIRED')
        self.rows[1]['bars'].update(low=50, high=60)
        self.assertEqual(self.run_review()['status'], 'SPLIT_BONUS_ADJUSTED_RANGES_MATCH')
        self.assertEqual(self.rows[-1]['bars']['high'], 120)

    def test_factor_vocabulary_requires_whole_unambiguous_terms(self):
        for subject, expected in [('Bonus 2:3',Fraction(5,3)),('Bonus 1:0',None),
                ('Face Value Split (Sub-Division) - From Rs10/- Per Share To Rs 5/- Per Share',Fraction(2)),
                ('Dividend Rs 5/-',None), ('Rights 1:2',None), ('Bonus 1:1 and Dividend Rs 2',None),
                ('Stock Split from Rs 5 to Rs 10',None)]:
            self.assertEqual(share_factor(subject),expected,subject)

    def test_duplicate_unknown_and_conflicting_filings_are_review(self):
        for purpose, count in [('Bonus 1:1',2), ('Interim dividend Rs 4',1)]:
            self.set_event(purpose, count)
            self.assertEqual(self.run_review()['status'], 'REVIEW_REQUIRED')
        self.set_event()
        self.fetch.return_value = b'[]'
        self.assertEqual(self.run_review()['sessions'], [])
        self.fetch.side_effect = SourceError('Unavailable')
        self.assertEqual(self.run_review()['action_window']['status'], 'UNAVAILABLE')

    def test_intervening_date_without_bars_and_first_day_action(self):
        self.rows.pop(1)
        self.report['audit']['sessions'][1].update(present=0, classification='NO_ROWS_CALENDAR_UNVERIFIED')
        self.fetch.return_value = json.dumps([filing(day='19-Nov-2026')]).encode()
        result = self.run_review()
        self.assertEqual([r['share_factor'] for r in result['sessions']], ['2','1'])
        self.assertEqual(result['status'],'REVIEW_REQUIRED')
        self.assertTrue(any('Calendar' in s for s in result['issues']))
        self.assertRaises(SourceError,actions_result,json.dumps([filing(day='23-Nov-2026')]).encode(),
                          date(2026,11,18),'EXAMPLE',ISIN,end=date(2026,11,20))

    def test_scope_volume_and_exchange_boundaries(self):
        for low, high, status in [(101,118,'WITHIN_RANGE_ONLY'),(95,110,'PRICE_RANGE_CONFLICT')]:
            self.rows[0]['bars'].update(low=low,high=high)
            self.assertEqual(self.run_review()['sessions'][0]['status'],status)
        self.rows[0]['bars'].update(low=100,high=120,volume=9001)
        self.assertEqual(self.run_review()['status'],'REVIEW_REQUIRED')
        self.rows[0]['cas_master']['grid']['expected']=60
        self.assertEqual(compare_session(self.rows[0],Fraction(1))['status'],'COVERAGE_REVIEW')

    def test_saved_result_remains_readable_offline_and_identifies_rechecks(self):
        proof = self.run_review()
        with patch('insights.alpha.price_basis.WorkbenchStore',return_value=self.reports), \
             patch('insights.alpha.price_basis.EvidenceStore',return_value=self.sessions), \
             patch('insights.alpha.price_basis.review_store',return_value=self.store):
            self.assertEqual(saved_review(RID), dict(review=proof,session_checks_changed=False))
            self.rows[0]['receipt_id'] = 'new'
            self.assertTrue(saved_review(RID)['session_checks_changed'])
        self.assertEqual(self.fetch.call_count,1)

    def costs(self, **changes):
        args = dict(day=DAYS[0],buy='1360',sell='1360',quantity=100)
        return estimate(RID, **(args | changes), reports=self.reports, sessions=self.sessions)

    def test_costs_by_leg_and_net(self):
        result = self.costs()
        self.assertEqual((result['buy']['stamp'],result['sell']['stamp']), (4,0))
        self.assertEqual((result['buy']['stt'],result['sell']['stt']), (0,34))
        self.assertEqual((result['buy']['brokerage'],result['sell']['exchange']), (20,4.18))
        self.assertEqual((result['buy']['total'],result['sell']['total'],result['after_charges']), (32.70,62.70,-95.40))
        self.assertEqual(self.costs(buy='10', sell='11', quantity=100)['gross'],100)
        self.assertFalse(result['account_charges_verified'] or result['slippage_included'])

    def test_cost_inputs_identity_and_tariff_coverage(self):
        for bad in [{'buy':'NaN'},{'sell':0},{'buy':'0.001'},{'quantity':True},{'quantity':1.5},
                    {'day':'2026-11-23'},{'buy':'1e99999999'}]:
            with self.assertRaises(ValueError):
                self.costs(**bad)
        self.report['audit']['sessions'][0]['date']='2026-03-31'
        with self.assertRaisesRegex(ValueError,'tariff'):
            self.costs(day='2026-03-31')
        self.rows[1]['cash']['isin']='INF123456789'
        with self.assertRaisesRegex(ValueError,'ordinary'):
            self.costs(day=DAYS[1])

    def test_same_day_no_retroactive_factor_and_multiple_events(self):
        first = filing('Bonus 1:1','18-Nov-2026')
        middle = filing('Bonus 2:1','19-Nov-2026')
        self.set_event()
        self.fetch.return_value = json.dumps([first, middle, filing()]).encode()
        for i, purpose in [(0,'Bonus 1:1'),(1,'Bonus 2:1')]:
            self.rows[i]['corporate_actions'] = dict(status='EX_DATE_REVIEW',events=[{'ex_date':DAYS[i],'purpose':purpose}])
        result = self.run_review()
        self.assertEqual([r['share_factor'] for r in result['sessions']], ['6','2','1'])
        self.assertEqual(result['status'],'RAW_RANGES_ACROSS_ACTION')

    def test_range_redirect_cannot_drop_the_filter(self):
        url = actions_url(date(2026,11,18), 'EXAMPLE', end=date(2026,11,20))
        with self.assertRaisesRegex(SourceError, 'scope'):
            PublicRedirect().redirect_request(Request(url), None, 302, 'redirect', {}, url.split('?')[0])

    def test_private_export_comparison_distinguishes_review_updates(self):
        from insights.alpha.report_check import compare_exports
        summaries = {'report_id':RID,'issues':{}}
        old = {'reviews':[]}
        reviewed = {'reviews':[{'review_id':'example','verdict':'UNSURE'}]}
        with patch('insights.alpha.report_check.inspect_report',return_value=summaries):
            self.assertEqual(compare_exports(old, old)['comparison'],'SAME_RESEARCH_AND_REVIEWS')
            self.assertEqual(compare_exports(old, reviewed)['added_review_events'],1)
            self.assertEqual(compare_exports(reviewed, old)['comparison'],'REVIEW_HISTORY_DIFFERS')
        with patch('insights.alpha.report_check.inspect_report',side_effect=[summaries, {'report_id':DID,'issues':{}}]):
            self.assertEqual(compare_exports(old, old)['comparison'],'DIFFERENT_RESEARCH_REPORT')

    def test_receipt_export_integrity_and_comparison(self):
        from insights.alpha.report_check import compare_exports, inspect_export
        from insights.alpha.workbench import digest
        items = []
        for row in self.rows:
            entry = dict(row,version='nse-session-evidence-v2',holdout_evaluated=False,training_allowed=False)
            entry.pop('receipt_id')
            entry['receipt_id'] = digest(entry)
            items.append(entry)
        one, three = {'sessions':items[:1]}, {'sessions':items}
        summary = inspect_export(one)
        self.assertEqual((summary['result'],summary['sessions'][0]['missing']),('CONSISTENT_RECEIPTS',0))
        self.assertEqual(compare_exports(one,three)['added_dates'],DAYS[1:])
        self.assertEqual(compare_exports(three,three)['comparison'],'SAME_RECEIPTS')
        proof = self.run_review()
        self.assertEqual(inspect_export({'review':proof})['result'],'CONSISTENT_RECEIPTS')
        self.assertEqual(compare_exports(one,{'review':proof})['comparison'],'DIFFERENT_EXPORT_TYPES_FOR_SAME_REPORT')
        self.assertEqual(compare_exports(one,{'sessions':[]})['comparison'],'NO_SAVED_RECEIPTS')
        with patch('insights.alpha.report_check.inspect_report',return_value={'report_id':RID,'issues':{}}):
            self.assertEqual(compare_exports({'reviews':[]},one)['comparison'],'DIFFERENT_EXPORT_TYPES_FOR_SAME_REPORT')
        tampered=dict(items[0],training_allowed=True)
        self.assertEqual(inspect_export({'sessions':[tampered]})['result'],'REVIEW')

    def test_local_api_post_and_get_contracts(self):
        from insights.api import create_app
        client = create_app(Mock()).test_client()
        prefix='/api/v1/market-insights/research/report/'+RID
        with patch('insights.alpha.price_basis.WorkbenchStore',return_value=self.reports), \
             patch('insights.alpha.price_basis.EvidenceStore',return_value=self.sessions), \
             patch('insights.alpha.price_basis.review_store',return_value=self.store), \
             patch('insights.alpha.price_basis.download',self.fetch), \
             patch('insights.alpha.cash_costs.WorkbenchStore',return_value=self.reports), \
             patch('insights.alpha.cash_costs.EvidenceStore',return_value=self.sessions):
            self.assertIsNone(client.get(prefix+'/price-basis').json['review'])
            self.assertEqual(client.post(prefix+'/price-basis',json={'url':'x'}).status_code,400)
            self.assertEqual(client.post(prefix+'/price-basis',json={},headers={'Origin':'https://other.test'}).status_code,403)
            self.fetch.assert_not_called()
            self.assertEqual(client.post(prefix+'/price-basis',json={}).json['status'],'EXCHANGE_RANGES_MATCH')
            self.assertEqual(client.get(prefix+'/price-basis').json['review']['ticker'],'EXAMPLE')
            body={'day':DAYS[0],'buy':100,'sell':110,'quantity':2}
            self.assertEqual(client.post(prefix+'/cost-preview',json=body).json['gross'],20)
            self.assertEqual(client.post(prefix+'/cost-preview',json=body|{'url':'x'}).status_code,400)
            self.assertEqual(client.post(prefix+'/cost-preview',json=body,headers={'Origin':'https://other.test'}).status_code,403)
            self.assertEqual(self.fetch.call_count,1)


class SourceUpdateTests(unittest.TestCase):
    def test_only_different_sources_are_backed_up_and_reinstall_is_idempotent(self):
        from tools.install_fii_holdings_update import install
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src, target = root/'incoming', root/'application'
            names = ['insights/fii_holdings.py','insights/fii_stock_deals.py','insights/service.py',
                     'insights/api.py','insights/strategies/btst_closing.py','web/src/main.js',
                     'web/src/styles.css','tools/install_fii_holdings_update.py','run_insights.py',
                     'web/package.json','web/package-lock.json']
            for name in names:
                for directory in (src,target):
                    item=directory/name
                    item.parent.mkdir(parents=True,exist_ok=True)
                    item.write_text('same')
            (src/'insights/api.py').write_text('new')
            (target/'research').mkdir()
            (target/'research/old.sqlite').write_bytes(b'existing research')
            backup=install(src,target)
            self.assertEqual([p.relative_to(backup).as_posix() for p in backup.rglob('*') if p.is_file()],['insights/api.py'])
            self.assertEqual((backup/'insights/api.py').read_text(),'same')
            self.assertEqual((target/'insights/api.py').read_text(),'new')
            self.assertIsNone(install(src,target))
            self.assertEqual(len(list((target/'update_backups').iterdir())),1)
            self.assertEqual((target/'research/old.sqlite').read_bytes(),b'existing research')
