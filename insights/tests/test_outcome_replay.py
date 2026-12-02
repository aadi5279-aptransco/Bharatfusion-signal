import csv
import gzip
import io
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from insights.alpha.datasets import DatasetStore
from insights.alpha.nse_evidence import MissingArchive, SourceError, archive_url, master_url
from insights.alpha.outcome_replay import candidates, replay_bars, simulate
from insights.alpha.readiness import timestamp
from insights.alpha.replay_eligibility import (REQUIRED_FLAGS, eligibility, master_rules, previous_notice,
                                             surveillance_result, surveillance_url)
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.session_replay import run_day
from insights.alpha.workbench import WorkbenchStore

DAY = '2026-11-18'
PRIOR = date(2026,11,17)
IDENTITY = dict(id='100', ticker='EXAMPLE', isin='INE111A01012', segment='NSE_EQ', instrument='EQUITY', symbol='EXAMPLE')
RULES = dict(tick=.1, lot=1, lower=50, upper=200)


def csv_data(*rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def master(**changes):
    row = dict(FinInstrmId='100', TckrSymb='EXAMPLE', SctySrs='EQ', ISIN=IDENTITY['isin'], DelFlg='N',
               BidIntrvl='10', NewBrdLotQty='1', PricRg='50.00-200.00', PrtdToTrad='0',
               ElgbltyNrmlMkt='1', SctyStsNrmlMkt='6')
    row.update(changes)
    return gzip.compress(csv_data(row),mtime=0)


def notice(**changes):
    row = {k:'100' for k in sorted(REQUIRED_FLAGS)}
    row.update({'Symbol':'EXAMPLE','Series':'EQ','Status':'A','ScripCode':'NA','Nse Exclusive':'N','Filler17':''})
    row.update(changes)
    return row


def public_source(url):
    return {surveillance_url(PRIOR):csv_data(notice()), master_url(PRIOR):master()}[url]


def session_rows():
    prices = [(130-i,131-i,129-i,130-i) for i in range(35)]
    prices += [(96,96.1,93.9,94),(93.8,97.2,93.7,97),(97.1,99.1,97,99),(100,108,90,100)]
    prices += [(100,101,99,100)]*(72-len(prices))
    first = timestamp(DAY+'T09:15:00+05:30')
    result = []
    for i, (op,hi,lo,cl) in enumerate(prices):
        start = first+timedelta(minutes=5*i)
        result.append(dict(time=start.isoformat(),closed_at=(start+timedelta(minutes=5)).isoformat(),
                           open=op,high=hi,low=lo,close=cl,volume=300000 if i==37 else 100000))
    return result


def install_fixture(root):
    data, reports = DatasetStore(root/'snap.sqlite'), WorkbenchStore(root/'reports.sqlite')
    sessions, output = EvidenceStore(root/'sessions.sqlite'), EvidenceStore(root/'outcomes.sqlite')
    rows = session_rows()
    # The reserved row has no price fields. Accessing it to compute a label would fail.
    payload = dict(manifest=dict(instrument=IDENTITY,timeframe='5m',as_of='2026-11-23T17:00:00+05:30',requested_days=7), rows=rows+[{'time':'2026-11-23T09:15:00+05:30'}])
    did = data.save(payload)['dataset_id']
    report = reports.save(dict(instrument=IDENTITY, dataset_id=did, holdout_start='2026-11-23T00:00:00+05:30',
        status='PREPARED_RESEARCH_ONLY', research_bars=72, excluded_session_rows=0, blockers=[], detections=[],
        audit={'sessions':[dict(date=DAY,present=72,classification='OBSERVED_GRID_COMPLETE'),
                           dict(date='2026-11-23',present=1,classification='OBSERVED_SESSION_GAPS')]}))
    rid = report['report_id']
    cash = dict(IDENTITY,status='BOUNDS_AGREE',series='EQ',identity_match='EQ and ISIN',daily_high=131,
                daily_low=90,daily_volume=10000000)
    sessions.save(dict(session_date=DAY,report_id=rid,dataset_id=did, cash=cash,
        checked_at=DAY+'T17:00:00+05:30',stock_futures={'status':'NO_TRADED_FUTURE_FOUND'},
        bars=dict(count=72,low=90,high=131,volume=sum(r['volume'] for r in rows)),
        corporate_actions={'status':'NO_RECORD_RETURNED'}, cas_master={'status':'CAS_ELIGIBLE','grid':dict(regular_close_ist='15:15',
            expected=72,present=72,missing=[],outside_grid=[])}))
    return rid, dict(reports=reports,datasets=data,sessions=sessions,output=output,fetch=public_source)


class DatedEligibilityTests(unittest.TestCase):
    def test_prior_files_units_band_and_listing(self):
        fetch = Mock(side_effect=public_source)
        result = eligibility(date.fromisoformat(DAY),IDENTITY,'100',fetch)
        self.assertEqual(result['issues'],[])
        self.assertEqual({k:result['master'][k] for k in RULES},RULES)
        self.assertEqual([c.args[0] for c in fetch.call_args_list],[surveillance_url(PRIOR),master_url(PRIOR)])
        for edit in [dict(DelFlg='Y'),dict(SctyStsNrmlMkt='3'),dict(ElgbltyNrmlMkt='0'),
                     dict(PrtdToTrad='2'),dict(BidIntrvl='0'),dict(NewBrdLotQty=''),dict(PricRg='150-100'),
                     dict(PricRg='30.01-120.01'),dict(ISIN='other')]:
            with self.subTest(edit=edit),self.assertRaises(SourceError):
                master_rules(master(**edit),IDENTITY,'100')

    def test_caution_suspension_and_ambiguous_identifiers(self):
        for edit in [dict(GSM='0'),dict(ESM=''),dict(Status='S'),dict(Filler17='7'),dict(Default='2')]:
            self.assertEqual(surveillance_result(csv_data(notice(**edit)),'EXAMPLE')['status'],'RESTRICTED_OR_UNKNOWN')
        for raw in [csv_data(notice(),notice()),csv_data(notice(Series='BE')),b'Symbol,Status\nEXAMPLE,A\n']:
            with self.assertRaises(SourceError):surveillance_result(raw,'EXAMPLE')

    def test_weekend_holiday_and_unavailable_preceding_files(self):
        miss=MissingArchive('NSE returned HTTP 404')
        monday=date(2026,11,23)
        fetch=Mock(side_effect=[miss,miss,miss,miss,b'Friday'])
        self.assertEqual(previous_notice(monday,fetch)[0],date(2026,11,20))
        self.assertEqual(fetch.call_args_list[1].args[0],archive_url('CM',date(2026,11,22)))
        with self.assertRaisesRegex(SourceError,'special-session'):
            previous_notice(monday,Mock(side_effect=[miss,b'published Sunday bhavcopy']))
        with self.assertRaisesRegex(SourceError,'preceding regular'):
            previous_notice(date.fromisoformat(DAY),Mock(side_effect=miss))
        with self.assertRaisesRegex(SourceError,'unreachable'):
            previous_notice(monday,Mock(side_effect=SourceError('unreachable')))


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.bars = replay_bars(session_rows(),DAY,RULES,'15:15')

    def test_real_pattern_prefix_next_open_stop_first_and_costs(self):
        found = list(candidates(self.bars,.1))
        self.assertIn('Bullish Engulfing',dict(found)[37]['patterns'])
        self.assertEqual(list(candidates(self.bars[:38],.1)),[(i,x) for i,x in found if i<38])
        future = tuple(replace(b,volume=350000,high=b.high+1) for b in self.bars[38:])
        self.assertEqual([(i,x) for i,x in candidates(self.bars[:38]+future,.1) if i<38], list(candidates(self.bars[:38],.1)))
        trade = next(r for r in simulate(self.bars,RULES)['outcomes'] if 'Bullish Engulfing' in r['patterns'])
        self.assertEqual(trade['start'],self.bars[38].time.isoformat())
        self.assertEqual(trade['outcome'],'STOP')
        self.assertGreater(trade['entry'],self.bars[38].open)
        self.assertLess(trade['net_inr'], trade['gross_inr'])
        self.assertAlmostEqual(trade['net_inr'],trade['gross_inr']-trade['fees_inr'])
        for key in ('entry','exit','stop','target'):
            self.assertAlmostEqual(trade[key]*10, round(trade[key]*10))

    def test_conflicts_liquidity_and_cutoff(self):
        def forced(prefix, timeframe, clock, cfg, ctx):
            i=len(prefix)-1
            sides={35:['BUY','SELL'],37:['BUY'],38:['BUY'],68:['SELL'],69:['BUY']}.get(i,[])
            return [SimpleNamespace(confirmed=True,direction=s,available_at=clock,pattern=s,score=80.) for s in sides]
        bars=list(self.bars)
        bars[38]=replace(bars[38],circuit_locked=True)
        with patch('insights.alpha.outcome_replay.scan',side_effect=forced):
            rows=simulate(tuple(bars),RULES)['outcomes']
        self.assertEqual([r['status'] for r in rows[:3]],['OPPOSITE_SIGNALS','QUARANTINED_LIQUIDITY','POSITION_OVERLAP'])
        self.assertEqual(rows[3]['outcome'],'TIME')
        self.assertEqual(rows[3]['end'][11:16],'15:05')
        self.assertEqual(rows[4]['status'],'AFTER_ENTRY_WINDOW')

    def test_grid_circuit_and_untraded_fill(self):
        rows=session_rows()
        for invalid in [rows[:-1], rows[:4]+[rows[3]]+rows[5:], [dict(rows[0],volume=0)]+rows[1:],
                        [dict(rows[0],high=131.02)]+rows[1:]]:
            with self.assertRaises(ValueError):replay_bars(invalid,DAY,RULES,'15:15')
        bars = replay_bars(rows,DAY,dict(RULES,upper=131),'15:15')
        self.assertTrue(bars[0].circuit_locked)
        flat = list(self.bars)
        flat[38] = replace(flat[38],open=100,high=100,low=100,close=100)
        self.assertIn('UNSUPPORTED_FILL',simulate(tuple(flat),RULES)['counts'])

    def test_empty_session_and_off_lot(self):
        bars=tuple(replace(b,open=100,high=100,low=100,close=100) for b in self.bars)
        result=simulate(bars,RULES)
        self.assertEqual((result['confirmed_closes'],result['resolved'],result['net_inr']),(0,0,None))
        with self.assertRaisesRegex(ValueError,'board lot'):simulate(bars,dict(RULES,lot=3))

    def test_stored_result_is_repeatable_and_holdout_never_replayed(self):
        with TemporaryDirectory() as tmp:
            rid,kw=install_fixture(Path(tmp))
            a=run_day(rid,DAY,**kw); b=run_day(rid,DAY,**kw)
            self.assertEqual(a,b)
            self.assertEqual(a['status'],'REPLAY_COMPLETE')
            self.assertEqual(kw['output'].latest(rid),[a])
            from insights.alpha.report_check import inspect_export
            checked=inspect_export({'export_type':'HISTORICAL_REPLAYS','sessions':[a]})
            self.assertEqual((checked['result'],checked['sessions'][0]['net_inr']),('CONSISTENT_RECEIPTS',a['net_inr']))
            self.assertFalse(a['holdout_evaluated'] or a['training_allowed'])
            with closing(sqlite3.connect(kw['output'].path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM checks').fetchone()[0],1)
                with self.assertRaises(sqlite3.IntegrityError):db.execute('DELETE FROM checks')
            kw['fetch']=Mock()
            with self.assertRaisesRegex(ValueError,'holdout'):run_day(rid,'2026-11-23',**kw)
            kw['fetch'].assert_not_called()

    def test_unavailable_evidence_and_off_grid_produce_no_labels(self):
        with TemporaryDirectory() as tmp:
            rid,kw=install_fixture(Path(tmp))
            kw['fetch']=Mock(side_effect=SourceError('NSE unavailable'))
            blocked=run_day(rid,DAY,**kw)
            self.assertEqual((blocked['status'],blocked['issues']),('REPLAY_BLOCKED',['NSE unavailable']))
            self.assertNotIn('net_inr',blocked)
            row=kw['sessions'].latest(rid)[0];row.pop('receipt_id')
            row['cas_master']['grid']['present']=71
            kw['sessions'].save(row)
            kw['fetch'].reset_mock()
            self.assertEqual(run_day(rid,DAY,**kw)['status'],'REPLAY_BLOCKED')
            kw['fetch'].assert_not_called()

    def test_failed_retry_then_success_reopens_the_original_success(self):
        with TemporaryDirectory() as tmp:
            rid,kw=install_fixture(Path(tmp))
            original=run_day(rid,DAY,**kw)
            kw['fetch']=Mock(side_effect=SourceError('Temporary failure'))
            blocked=run_day(rid,DAY,**kw)
            self.assertEqual(kw['output'].latest(rid),[blocked])
            kw['fetch']=public_source
            restored=run_day(rid,DAY,**kw)
            self.assertEqual(original,restored)
            self.assertEqual(kw['output'].latest(rid),[restored])
            with closing(sqlite3.connect(kw['output'].path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM checks').fetchone()[0],2)

    def test_legacy_receipts_read_and_migrate_without_changes(self):
        with TemporaryDirectory() as tmp:
            rid,kw=install_fixture(Path(tmp))
            path=kw['sessions'].path
            original=kw['sessions'].latest(rid)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('DROP TABLE current_check')
            self.assertEqual(kw['sessions'].latest(rid),original)
            copy=dict(original[0],session_date='2026-11-19')
            copy.pop('receipt_id')
            second=kw['sessions'].save(copy)
            self.assertEqual(kw['sessions'].latest(rid),original+[second])

    def test_api_local_read_only_and_date_validation(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client()
        url='/api/v1/market-insights/research/report/'+'5'*64+'/outcomes'
        with patch('insights.alpha.session_replay.saved',return_value={'sessions':[]}) as saved, patch('insights.alpha.session_replay.run_day') as run:
            self.assertEqual(client.get(url).get_json(),{'sessions':[]})
            saved.assert_called_once()
            run.assert_not_called()
            self.assertEqual(client.post(url,json={'date':DAY,'training':True}).status_code,400)
            self.assertEqual(client.post(url,json={'date':DAY},headers={'Origin':'https://example.com'}).status_code,403)
            run.return_value={'status':'REPLAY_COMPLETE'}
            self.assertEqual(client.post(url,json={'date':DAY}).get_json(),run.return_value)
