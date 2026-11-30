import sqlite3
import tempfile
import threading
import time
import unittest
from copy import deepcopy
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import Mock,patch
import pandas as pd
from patterns import Pattern
from insights.config import IST
from insights.alpha.datasets import prepare,DatasetStore
from insights.alpha.workbench import prepare_research,prepare_saved,WorkbenchStore,digest
from insights.alpha.report_jobs import ReportJobs, ReportQueueFull

DAY=datetime(2026,11,18,9,15,tzinfo=IST)
NOW=datetime(2026,11,19,20,tzinfo=IST)
CUTOFF='2026-11-19T00:00:00+05:30'
ITEM={'id':'2885','segment':'NSE_EQ','instrument':'EQUITY','symbol':'TEST'}

def payload():
    times=[DAY+timedelta(minutes=5*i) for i in range(45)]
    times += [DAY+timedelta(days=1,minutes=5*i) for i in range(10)]
    frame=pd.DataFrame(dict(open=100.,high=102.,low=99.,close=101.,volume=100000.),index=pd.DatetimeIndex(times))
    return prepare(frame,ITEM,NOW,2)

def detection(bars,tf,asof,*args):
    # Same morphology seen repeatedly must retain its first availability time.
    return (Pattern('Doji','NEUTRAL',40,0,bars[-1].time,False,('Unverified',),None,None,None,
                    'Geometry only',bars[0].time,bars[2].time,(),(),tf,asof),)

class WorkbenchTests(unittest.TestCase):
    def test_real_engine_runs_without_training(self):
        p=payload();r=prepare_research(p,digest(p),CUTOFF)
        self.assertEqual(r['research_bars'],45)
        self.assertFalse(r['training_allowed']);self.assertFalse(r['promotion_allowed'])
        self.assertFalse(r['holdout_evaluated'])

    @patch('insights.alpha.workbench.scan',side_effect=detection)
    def test_no_future_prices_or_labels_enter_replay(self,scanner):
        p=payload();before=deepcopy(p)
        a=prepare_research(p,digest(p),CUTOFF)
        for row in p['rows'][45:]:row.update(open=-999,high=-999,low=-999,close=-999,volume=-1)
        b=prepare_research(p,digest(p),CUTOFF)
        self.assertEqual(a['pattern_counts'],b['pattern_counts'])
        self.assertEqual(len(a['detections']),1)
        for call in scanner.call_args_list:
            self.assertLess(call.args[0][-1].closed_at,datetime.fromisoformat(CUTOFF))
            self.assertTrue(all(not x.eligible for x in call.args[0]))
        self.assertEqual(before['rows'][:45],p['rows'][:45])
        self.assertEqual(a['detections'][0]['available_at'],(DAY+timedelta(minutes=150)).isoformat())

    def test_integrity_and_holdout_constraints(self):
        p=payload()
        with self.assertRaises(ValueError):prepare_research(p,'a'*64,CUTOFF)
        for cutoff in ['2026-11-18T00:00:00+05:30','2026-11-20T00:00:00+05:30','2026-11-19T10:00:00+05:30','2026-11-19T00:00:00']:
            with self.assertRaises(ValueError):prepare_research(p,digest(p),cutoff)

    def test_unsupported_segment_rejected(self):
        p=payload();p['manifest']['instrument']['segment']='NSE_FNO'
        with self.assertRaises(ValueError):prepare_research(p,digest(p),CUTOFF)

    def test_cas_tail_never_replayed(self):
        p=payload()
        for i in range(45,75):
            t=DAY+timedelta(minutes=5*i)
            p['rows'].insert(i,dict(p['rows'][0],time=t.isoformat(),closed_at=(t+timedelta(minutes=5)).isoformat()))
        with patch('insights.alpha.workbench.scan',return_value=()) as scanner:
            r=prepare_research(p,digest(p),CUTOFF)
        self.assertEqual(r['research_bars'],72)
        self.assertEqual(r['excluded_session_rows'],3)
        self.assertEqual(scanner.call_args.args[0][-1].time.hour,15)
        self.assertEqual(scanner.call_args.args[0][-1].time.minute,10)

    @patch('insights.alpha.workbench.scan',side_effect=detection)
    def test_store_review_history_idempotency_and_windows_cleanup(self,_):
        with tempfile.TemporaryDirectory() as tmp:
            st=WorkbenchStore(Path(tmp)/'w.sqlite');p=payload()
            saved=st.save(prepare_research(p,digest(p),CUTOFF));key=saved['report_id']
            self.assertEqual(st.save(prepare_research(p,digest(p),CUTOFF))['report_id'],key)
            rid=saved['detections'][0]['review_id']
            for _ in range(2):st.review(key,rid,'CONFIRM','Matches geometry',NOW.isoformat())
            st.review(key,rid,'REJECT','Corrected after inspection',NOW.isoformat())
            self.assertEqual([r['verdict'] for r in st.view(key)['reviews']],['CONFIRM','REJECT'])
            self.assertFalse(st.view(key)['training_allowed'])
            self.assertEqual(len(st.inventory()),1)
            with sqlite3.connect(st.path) as db:
                with self.assertRaises(sqlite3.IntegrityError):db.execute('DELETE FROM reviews')
            db.close()

    @patch('insights.alpha.workbench.scan',side_effect=detection)
    def test_invalid_review_and_corrupt_report(self,_):
        with tempfile.TemporaryDirectory() as tmp:
            st=WorkbenchStore(Path(tmp)/'w.sqlite');p=payload();s=st.save(prepare_research(p,digest(p),CUTOFF))
            for rid,verdict,note in [('fake','CONFIRM','why'),(s['detections'][0]['review_id'],'APPROVE_TRAINING','why'),(s['detections'][0]['review_id'],'CONFIRM','')]:
                with self.assertRaises(ValueError):st.review(s['report_id'],rid,verdict,note,NOW.isoformat())
            with self.assertRaises(ValueError):st.read('../outside')

    def test_saved_report_runs_while_market_lock_is_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=DatasetStore(Path(tmp)/'d.sqlite');ws=WorkbenchStore(Path(tmp)/'w.sqlite');p=payload();key=st.save(p)['dataset_id']
            service=Mock();service._job_lock=threading.Lock();service._job_lock.acquire()
            with self.assertRaises(ValueError):prepare_saved(service,key,'invalid',st,ws)
            result=prepare_saved(service,key,CUTOFF,st,ws)
            self.assertEqual(len(result['code_hash']),64)
            self.assertEqual(result['status'],'PREPARED_RESEARCH_ONLY')
            service.broker.history.assert_not_called()
            self.assertTrue(service._job_lock.locked())
            service._job_lock.release()

    def test_api_guards_and_sanitized_errors(self):
        from insights.api import create_app
        client=create_app(Mock()).test_client();prefix='/api/v1/market-insights/research/'
        for suffix in ('prepare','review'):
            self.assertEqual(client.post(prefix+suffix,json={},headers={'Origin':'https://evil.test'}).status_code,403)
            self.assertEqual(client.post(prefix+suffix,json={}).status_code,400)
        body={'dataset_id':'a'*64,'holdout_start':CUTOFF}
        with patch('insights.alpha.workbench.prepare_saved',side_effect=RuntimeError('SECRET')):
            r=client.post(prefix+'prepare',json=body)
            self.assertEqual(r.status_code,503);self.assertNotIn('SECRET',r.text)
        with patch('insights.alpha.workbench.prepare_saved') as prepare_mock:
            response = client.get(prefix+'prepare')
            self.assertEqual(response.status_code,405)
            self.assertIn('POST',response.headers['Allow'])
            self.assertIn('Model Health',response.json['error'])
            prepare_mock.assert_not_called()
        self.assertEqual(client.get(prefix+'jobs/missing').status_code,404)
        self.assertEqual(client.get(prefix+'jobs/missing',headers={'Origin':'https://elsewhere.invalid'}).status_code,403)

    def test_holdout_reservation_is_immutable(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=WorkbenchStore(Path(tmp)/'w.sqlite')
            st.reserve('a'*64,CUTOFF);st.reserve('a'*64,CUTOFF)
            with self.assertRaises(ValueError):st.reserve('a'*64,'2026-11-20T00:00:00+05:30')
            with sqlite3.connect(st.path) as db:
                with self.assertRaises(sqlite3.IntegrityError):db.execute('DELETE FROM reservations')
            db.close()

    def test_reservation_rejection_happens_before_pattern_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=DatasetStore(Path(tmp)/'d.sqlite');ws=WorkbenchStore(Path(tmp)/'w.sqlite')
            p=payload();key=st.save(p)['dataset_id'];service=Mock();service._job_lock=threading.Lock()
            ws.reserve(key,'2026-11-18T00:00:00+05:30')
            with patch('insights.alpha.workbench.scan') as scanner:
                with self.assertRaises(ValueError):prepare_saved(service,key,CUTOFF,st,ws)
                scanner.assert_not_called()
            self.assertFalse(service._job_lock.locked())

    def test_invalid_small_window_leaves_holdout_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = payload()
            p['rows'] = p['rows'][:10] + p['rows'][45:]
            data = DatasetStore(Path(tmp)/'datasets.sqlite')
            reports = WorkbenchStore(Path(tmp)/'reports.sqlite')
            key = data.save(p)['dataset_id']
            with self.assertRaisesRegex(ValueError, 'at least 30'):
                prepare_saved(None, key, CUTOFF, data, reports)
            self.assertFalse(reports.path.exists())

    def test_job_progress_then_saved_result_with_market_scan_active(self):
        from insights.api import create_app
        url = '/api/v1/market-insights/research/'
        entered, release = threading.Event(), threading.Event()
        def scan_with_barrier(*args):
            entered.set()
            if not release.wait(8):
                raise RuntimeError('test barrier timed out')
            return detection(*args)

        with tempfile.TemporaryDirectory() as tmp, \
                patch('insights.alpha.datasets.ROOT',Path(tmp)), \
                patch('insights.alpha.workbench.ROOT',Path(tmp)), \
                patch('insights.alpha.workbench.scan',side_effect=scan_with_barrier):
            key = DatasetStore().save(payload())['dataset_id']
            service = Mock()
            service._job_lock = threading.Lock()
            service._job_lock.acquire()
            client = create_app(service).test_client()
            body = dict(dataset_id=key, holdout_start=CUTOFF)
            headers = {'Prefer':'respond-async'}
            try:
                started = client.post(url+'prepare',json=body,headers=headers)
                self.assertEqual(started.status_code,202)
                status_url = started.headers['Location']
                self.assertTrue(entered.wait(5))
                active = client.get(status_url).json
                self.assertEqual((active['status'],active['completed_bars'],active['total_bars']),
                                 ('RUNNING',29,45))
                again = client.post(url+'prepare',json=body,headers=headers)
                self.assertEqual(again.json['job_id'],active['job_id'])
            finally:
                release.set()
            deadline = time.monotonic()+8
            while time.monotonic() < deadline:
                state = client.get(status_url).json
                if state['status'] in ('READY','FAILED'):
                    break
                time.sleep(.01)
            self.assertEqual(state['status'],'READY',state)
            self.assertEqual(state['completed_bars'],45)
            result = client.get(url+'report/'+state['report_id']).json
            self.assertEqual(result['research_bars'],45)
            self.assertEqual(len(result['detections']),1)
            self.assertFalse(result['training_allowed'])
            # Older callers still receive the finished report directly on POST.
            self.assertEqual(client.post(url+'prepare',json=body).json['report_id'],result['report_id'])
            restarted = create_app(service).test_client()
            self.assertEqual(restarted.get(status_url).status_code,404)
            self.assertEqual(restarted.get(url+'report/'+state['report_id']).status_code,200)
            self.assertTrue(service._job_lock.locked())
            service._job_lock.release()
            self.assertFalse(service.broker.mock_calls)

    def test_bounded_fifo_duplicate_and_failure_recovery(self):
        entered, release = threading.Event(), threading.Event()
        attempts = []
        def work(key, cutoff, progress):
            attempts.append(key)
            if len(attempts) == 1:
                entered.set()
                if not release.wait(8):
                    raise RuntimeError('test barrier timed out')
                raise RuntimeError('PRIVATE_SOURCE_DETAIL')
            return {'report_id':key}

        jobs = ReportJobs(work)
        keys = [c*64 for c in 'abcd']
        first = jobs.submit(keys[0],CUTOFF)
        try:
            self.assertTrue(entered.wait(5))
            second = jobs.submit(keys[1],CUTOFF)
            third = jobs.submit(keys[2],CUTOFF)
            self.assertIs(jobs.submit(keys[1],CUTOFF),second)
            self.assertEqual(jobs.status(third.job_id)['status'],'QUEUED')
            with self.assertRaises(ReportQueueFull):
                jobs.submit(keys[3],CUTOFF)
        finally:
            release.set()
        self.assertTrue(third.done.wait(5))
        self.assertEqual(jobs.status(first.job_id)['status'],'FAILED')
        self.assertNotIn('PRIVATE_SOURCE_DETAIL',jobs.status(first.job_id)['error'])
        self.assertEqual(jobs.status(second.job_id)['status'],'READY')
        self.assertEqual(attempts,keys[:3])
        retry = jobs.submit(keys[0],CUTOFF)
        self.assertNotEqual(retry.job_id,first.job_id)
        self.assertTrue(retry.done.wait(5))
        self.assertEqual(jobs.status(retry.job_id)['status'],'READY')
