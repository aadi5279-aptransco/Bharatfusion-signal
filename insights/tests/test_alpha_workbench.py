import json
import sqlite3
import tempfile
import threading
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

    def test_busy_lock_failure_release_and_no_broker_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=DatasetStore(Path(tmp)/'d.sqlite');ws=WorkbenchStore(Path(tmp)/'w.sqlite');p=payload();key=st.save(p)['dataset_id']
            service=Mock();service._job_lock=threading.Lock();service._job_lock.acquire()
            self.assertEqual(prepare_saved(service,key,CUTOFF,st,ws)['status'],'BUSY')
            service._job_lock.release()
            with self.assertRaises(ValueError):prepare_saved(service,key,'invalid',st,ws)
            self.assertFalse(service._job_lock.locked())
            result=prepare_saved(service,key,CUTOFF,st,ws)
            self.assertEqual(len(result['code_hash']),64)
            service.broker.history.assert_not_called()
            self.assertFalse(service._job_lock.locked())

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
        with patch('insights.alpha.workbench.prepare_saved',return_value={'status':'BUSY'}):
            self.assertEqual(client.post(prefix+'prepare',json=body).json['status'],'BUSY')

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
