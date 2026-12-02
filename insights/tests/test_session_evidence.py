import csv
import gzip
import io
import json
from copy import deepcopy
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from insights.alpha.datasets import DatasetStore
from insights.alpha.nse_evidence import actions_result, archive_url, cash_result, futures_result, master_result, SourceError
from insights.alpha.report_check import inspect_report
from insights.alpha.session_evidence import EvidenceStore, session_grid, verify_day
from insights.alpha.workbench import prepare_research, WorkbenchStore
from insights.config import IST
from insights.tests.test_alpha_workbench import CUTOFF, detection, payload

DAY = date(2026,11,18)
ISIN = 'INE002A01018'
SECURITY = dict(symbol='RELIANCE INDUSTRIES LTD', id='2885', segment='NSE_EQ', instrument='EQUITY')
FIELDS = 'TradDt Src Sgmt FinInstrmTp FinInstrmId TckrSymb SctySrs ISIN FinInstrmNm HghPric LwPric TtlTradgVol XpryDt FininstrmActlXpryDt'.split()


def market_file(segment, rows, day=DAY, member=None):
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    out = io.BytesIO()
    with ZipFile(out, 'w') as z:
        z.writestr(member or archive_url(segment, day).rsplit('/',1)[1][:-4], text.getvalue())
    return out.getvalue()


def cash(**changes):
    row = dict(TradDt=DAY.isoformat(), Src='NSE', Sgmt='CM', FinInstrmTp='STK',
               FinInstrmId='2885', TckrSymb='RELIANCE', SctySrs='EQ', ISIN=ISIN,
               FinInstrmNm='Reliance Industries Limited', HghPric='105', LwPric='98', TtlTradgVol='6000000')
    row.update(changes)
    return row


def future(**changes):
    row = dict(TradDt=DAY.isoformat(), Src='NSE', Sgmt='FO', FinInstrmTp='STF',
               FinInstrmId='98765', TckrSymb='RELIANCE', TtlTradgVol='10',
               XpryDt='2026-11-24', FininstrmActlXpryDt='2026-11-23')
    row.update(changes)
    return row


def master_file(flag='1', **changes):
    row = dict(FinInstrmId='2885', TckrSymb='RELIANCE', SctySrs='EQ', ISIN=ISIN, ElgbltyClsgAuctnSsn=flag, DelFlg='N')
    row.update(changes)
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=row)
    writer.writeheader()
    writer.writerow(dict(row, FinInstrmId='11139', SctySrs='AF', ElgbltyClsgAuctnSsn='0'))
    writer.writerow(row)
    return gzip.compress(text.getvalue().encode())


class SessionEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.data = DatasetStore(root/'data.sqlite')
        self.reports = WorkbenchStore(root/'reports.sqlite')
        self.evidence = EvidenceStore(root/'evidence.sqlite')
        data = payload()
        data['manifest']['instrument'] = dict(SECURITY)
        self.dataset_id = self.data.save(data)['dataset_id']
        self.report_id = self.reports.save(prepare_research(data, self.dataset_id, CUTOFF))['report_id']
        self.fetch = Mock(side_effect=[market_file('CM',[cash()]), master_file(), market_file('FO',[future()]), b'[]'])

    def verify(self, day=DAY.isoformat()):
        return verify_day(self.report_id, day, reports=self.reports, datasets=self.data,
                          evidence=self.evidence, fetch=self.fetch)

    def test_full_non_cas_session_includes_the_last_three_bars(self):
        data=self.data.read(self.dataset_id)
        start=datetime.combine(DAY,datetime.min.time(),tzinfo=IST).replace(hour=9,minute=15)
        step=timedelta(minutes=5)
        data['rows']=[dict(time=(start+i*step).isoformat(),closed_at=(start+(i+1)*step).isoformat(),
                           open=100,high=105 if i<72 else 108,low=98,close=100,volume=1000)
                      for i in range(75)]
        self.dataset_id=self.data.save(data)['dataset_id']
        report=dict(self.reports.read(self.report_id),dataset_id=self.dataset_id)
        self.report_id=self.reports.save(report)['report_id']
        self.fetch.side_effect=[market_file('CM',[cash(HghPric='106')]),master_file('0'),
                                market_file('FO',[future()]),b'[]']
        verified=self.verify()
        self.assertEqual(verified['cas_master']['grid']['regular_close_ist'],'15:30')
        self.assertEqual(verified['bars']['high'],108)
        self.assertEqual(verified['bars']['count'],75)
        self.assertEqual(verified['cash']['status'],'BOUNDS_CONFLICT')

    def test_legacy_identity_and_containment(self):
        result = self.verify()
        self.assertEqual(result['cash']['status'], 'BOUNDS_AGREE')
        self.assertIn('company name', result['cash']['identity_match'])
        self.assertEqual(result['cash']['isin'], ISIN)
        self.assertEqual(result['bars']['count'],45)
        self.assertEqual(result['cas_master']['status'],'CAS_ELIGIBLE')
        self.assertEqual(result['cas_master']['grid']['expected'],72)
        self.assertEqual(result['cas_master']['grid']['present'],45)
        self.assertEqual(result['stock_futures']['expiries'],['2026-11-23'])
        self.assertEqual(result['corporate_actions']['status'],'NO_RECORD_RETURNED')
        self.assertEqual(len(result['cash']['sha256']),64)
        self.assertFalse(result['training_allowed'] or result['intraday_feature_allowed'] or result['holdout_evaluated'])
        self.assertEqual(self.evidence.latest(self.report_id), [result])

    def test_holdout_and_unobserved_dates_never_request_sources(self):
        for value in ('2026-11-19','2026-11-23','2026-11-17','20261118','invalid',None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.verify(value)
        self.fetch.assert_not_called()

    def test_id_reuse_and_ambiguous_cash_rows_stop_downstream_requests(self):
        self.fetch.side_effect = [market_file('CM',[cash(FinInstrmNm='Other Limited')]),
                                  market_file('CM',[cash(),cash()])]
        for _ in range(2):
            proof = self.verify()
            self.assertEqual(proof['cash']['status'], 'IDENTITY_UNVERIFIED')
            self.assertEqual(proof['corporate_actions']['status'],'WAITING_FOR_CASH_IDENTITY')
        self.assertEqual(self.fetch.call_count,2)

    def test_stronger_identifiers_and_range_conflicts(self):
        data = market_file('CM',[cash()])
        bounds = {'high':106,'low':97,'volume':6200000}
        for extra in ({'isin':'INE111A01011'},{'ticker':'RELIANT'}):
            self.assertEqual(cash_result(data,DAY,dict(SECURITY,**extra),bounds)['status'],'IDENTITY_CONFLICT')
        result = cash_result(data,DAY,dict(SECURITY,isin=ISIN),bounds)
        self.assertEqual(result['status'],'BOUNDS_CONFLICT')
        self.assertEqual(len(result['issues']),2)
        self.assertIn('saved ISIN',result['identity_match'])

    def test_invalid_archives_daily_scope_and_independent_source_failures(self):
        for raw in (b'<html></html>', market_file('CM',[cash(TradDt='2026-11-19')]),
                    market_file('CM',[cash()],member='wrong.csv'),market_file('CM',[cash(HghPric='nan')])):
            self.fetch.side_effect = [raw]
            self.assertEqual(self.verify()['cash']['status'],'UNAVAILABLE')
        self.fetch.side_effect = [market_file('CM',[cash()]),master_file(),SourceError('NSE could not be reached.'),b'[]']
        result=self.verify()
        self.assertEqual(result['stock_futures']['status'],'UNAVAILABLE')
        self.assertEqual(result['corporate_actions']['status'],'NO_RECORD_RETURNED')

    def test_derivatives_absence_and_expired_contracts_are_inconclusive(self):
        raw=market_file('FO',[future(FinInstrmTp='STO'),future(TtlTradgVol='0'),
                              future(FininstrmActlXpryDt='2026-11-17'),future(TckrSymb='OTHER')])
        self.assertEqual(futures_result(raw,DAY,'RELIANCE')['status'],'NO_TRADED_FUTURE_FOUND')

    def test_actions_require_matching_ex_date_and_identity(self):
        event=dict(symbol='RELIANCE',isin=ISIN,series='EQ',exDate='18-Nov-2026',subject='Bonus 1:1')
        def parse(rows):
            return actions_result(json.dumps(rows).encode(),DAY,'RELIANCE',ISIN)
        self.assertEqual(parse([event])['status'],'EX_DATE_REVIEW')
        for bad in ({'error':'throttled'},[dict(event,exDate='19-Nov-2026')],[dict(event,isin='other')],[{}]):
            with self.assertRaises(SourceError):
                parse(bad)

    def test_each_new_receipt_is_persisted_and_previous_values_are_immutable(self):
        first = self.verify()
        self.fetch.side_effect = [SourceError('Unavailable')]
        latest = self.verify()
        self.assertNotEqual(first['receipt_id'],latest['receipt_id'])
        self.assertEqual(self.evidence.latest(self.report_id),[latest])
        with closing(sqlite3.connect(self.evidence.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM checks').fetchone()[0],2)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('DELETE FROM checks')

    def test_api_reopens_without_network_and_enforces_scope(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client()
        path='/api/v1/market-insights/research/report/'+self.report_id+'/evidence'
        with patch('insights.alpha.session_evidence.WorkbenchStore',return_value=self.reports), \
             patch('insights.alpha.workbench.WorkbenchStore',return_value=self.reports), \
             patch('insights.alpha.session_evidence.DatasetStore',return_value=self.data), \
             patch('insights.alpha.session_evidence.EvidenceStore',return_value=self.evidence), \
             patch('insights.alpha.session_evidence.download',self.fetch):
            self.assertEqual(client.get(path).json['sessions'],[])
            self.assertEqual(client.post(path,json={'date':'2026-11-19'}).status_code,400)
            self.assertEqual(client.post(path,json={'date':DAY.isoformat(),'url':'x'}).status_code,400)
            self.assertEqual(client.post(path,headers={'Origin':'https://foreign.test'},json={'date':DAY.isoformat()}).status_code,403)
            self.fetch.assert_not_called()
            response=client.post(path,json={'date':DAY.isoformat()})
            self.assertEqual(response.status_code,200)
            self.assertEqual(client.get(path).json['sessions'],[response.json])
            self.assertEqual(self.fetch.call_count,4)

    def test_export_hash_counts_reviews_and_lookahead(self):
        data=self.data.read(self.dataset_id)
        with patch('insights.alpha.workbench.scan',side_effect=detection):
            saved=self.reports.save(prepare_research(data,self.dataset_id,CUTOFF))
        rid=saved['detections'][0]['review_id']
        self.reports.review(saved['report_id'],rid,'UNSURE','Testing a review.','2026-11-22T16:00:00+05:30')
        exported=self.reports.view(saved['report_id'])
        result=inspect_report(exported)
        self.assertEqual(result['result'],'CONSISTENT_EXPORT')
        self.assertEqual(result['reviewed_detections'],1)
        self.assertEqual(result['detections'],1)
        changed=deepcopy(exported)
        changed['detections'][0]['chart_bars'][-1]['time']=CUTOFF
        changed['pattern_counts']={}
        checked=inspect_report(changed)
        self.assertEqual(len(checked['issues']),3)

    def test_master_requires_exact_cash_identity_and_documented_flag(self):
        matched = dict(ticker='RELIANCE',isin=ISIN)
        self.assertEqual(master_result(master_file('0'),matched,'2885')['status'],'CAS_INELIGIBLE')
        self.assertEqual(master_result(master_file(ISIN='INE111A01011'),matched,'2885')['status'],'IDENTITY_CONFLICT')
        for raw in [master_file('2'),master_file(DelFlg='Y'),b'bad gzip']:
            with self.assertRaises(SourceError):
                master_result(raw,matched,'2885')
        self.fetch.side_effect=[market_file('CM',[cash()]),SourceError('Master unavailable'),
                                market_file('FO',[future()]),b'[]']
        checked=self.verify()
        self.assertEqual(checked['stock_futures']['status'],'TRADED_STOCK_FUTURE')
        self.assertNotIn('grid',checked['cas_master'])
        self.assertEqual(checked['cas_master']['status'],'UNAVAILABLE')

    def test_conflicting_chart_copies_are_excluded_from_volume(self):
        data = self.data.read(self.dataset_id)
        with patch('insights.alpha.workbench.scan', side_effect=detection):
            report = prepare_research(data, self.dataset_id, CUTOFF)
        first = report['detections'][0]
        second = deepcopy(first)
        second['review_id'] = 'c' * 64
        second['chart_bars'][0]['volume'] += 1
        report['detections'].append(second)
        report['pattern_counts'][first['pattern']] += 1
        saved = self.reports.save(report)
        summary = inspect_report(self.reports.view(saved['report_id']))
        self.assertEqual(summary['issues'], {'Overlapping chart excerpts disagree on OHLCV': 1})
        self.assertEqual(summary['distinct_detection_closes'], 1)
        session, = summary['chart_evidence_sessions']
        self.assertEqual(session['candles'], 29)
        self.assertEqual(session['volume'], sum(b['volume'] for b in first['chart_bars'][1:]))

    def test_regular_grids_clip_to_window_and_report_auction_tail_separately(self):
        manifest=dict(as_of='2026-11-19T10:05:00+05:30',requested_days=1)
        start=datetime(2026,11,18,10,5,tzinfo=IST)
        times={start+timedelta(minutes=5*i) for i in range(65)}
        cutoff=datetime(2026,11,19,tzinfo=IST)
        early=session_grid(DAY,915,times,manifest,cutoff)
        self.assertEqual((early['expected'],early['present'],early['missing']),(62,62,[]))
        self.assertEqual(early['outside_grid'],['15:15','15:20','15:25'])
        later=session_grid(DAY,930,times-{start},manifest,cutoff)
        self.assertEqual((later['expected'],later['present'],later['missing']),(65,64,['10:05']))
        self.assertEqual(later['outside_grid'],[])
