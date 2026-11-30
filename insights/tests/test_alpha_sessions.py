"""Regression cases for the falsely flagged RELIANCE session tail."""
import unittest
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta, date
from pathlib import Path
from insights.config import IST
from insights.alpha.sessions import cash_session_bounds
from insights.alpha.readiness import assess
from insights.alpha.datasets import DatasetStore
from insights.alpha.repair import repair
from insights.tests.test_alpha_repair import payload, svc, raw, ITEM

DAY = datetime(2026,11,23,9,15,tzinfo=IST)
NOW = datetime(2026,11,24,20,tzinfo=IST)

class SessionTests(unittest.TestCase):
    def test_effective_date_boundaries(self):
        for day, bounds in [(date(2026,7,31),(930,930)),
                            (date(2026,8,3),(915,930)),
                            (date(2026,12,6),(915,930)),
                            (date(2026,12,7),(930,930))]:
            self.assertEqual(cash_session_bounds(ITEM,day)[:2],bounds)

    def test_unknown_cas_72_is_review_not_three_missing(self):
        p=payload(day=DAY,now=NOW);before=deepcopy(p)
        r=assess(p);s=r['sessions'][0]
        self.assertEqual((s['expected_regular_bars'],s['expected_regular_bars_max']),(72,75))
        self.assertEqual(r['missing_in_observed_sessions'],0)
        self.assertEqual(r['status'],'SESSION_REVIEW')
        self.assertEqual(s['classification'],'SESSION_ELIGIBILITY_UNVERIFIED')
        self.assertEqual(s['conditional_bars'],3)
        self.assertFalse(r['training_ready'])
        self.assertEqual(p,before)

    def test_late_prints_do_not_prove_non_cas(self):
        r=assess(payload(75,day=DAY,now=NOW))
        self.assertEqual(r['status'],'SESSION_REVIEW')
        self.assertEqual(r['sessions'][0]['conditional_present'],3)

    def test_internal_gap_still_reported(self):
        p=payload(day=DAY,now=NOW);p['rows'].pop(20)
        r=assess(p)
        self.assertEqual(r['missing_in_observed_sessions'],1)
        self.assertEqual(r['status'],'COVERAGE_REVIEW')

    def test_unknown_tail_no_network_no_new_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=DatasetStore(Path(tmp)/'d.sqlite')
            old=payload(day=DAY,now=NOW);saved=st.save(old);service=svc()
            r=repair(service,saved['dataset_id'],NOW,st)
            self.assertEqual(r['status'],'SESSION_ELIGIBILITY_REQUIRED')
            service.broker.transport.request.assert_not_called()
            service.broker._sdk.assert_not_called()
            self.assertEqual(len(st.inventory()),1)
            self.assertEqual(st.read(saved['dataset_id']),old)

    def test_internal_repair_does_not_import_auction_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=DatasetStore(Path(tmp)/'d.sqlite')
            p=payload(day=DAY,now=NOW);p['rows'].pop(20)
            saved=st.save(p);service=svc()
            def response(method,path,request):
                interval=int(request['interval'])
                data=raw(interval,75 if interval==5 else 375)
                data['timestamp']=[int((DAY+timedelta(minutes=interval*i)).timestamp())
                                   for i in range(len(data['timestamp']))]
                return data
            service.broker.transport.request.side_effect=response
            r=repair(service,saved['dataset_id'],NOW,st)
            self.assertEqual(r['repair']['added_rows'],1)
            self.assertEqual(r['valid_rows'],72)
            self.assertEqual(r['readiness']['status'],'SESSION_REVIEW')
            self.assertEqual(len(st.read(saved['dataset_id'])['rows']),71)

    def test_current_day_partial_window(self):
        now=DAY.replace(hour=10,minute=12)
        p=payload(11,day=DAY,now=now)
        s=assess(p)['sessions'][-1]
        self.assertEqual(s['expected_regular_bars'],11)
        self.assertEqual(s['conditional_bars'],0)
        self.assertEqual(s['missing_regular_bars'],0)

    def test_other_segments_do_not_inherit_cash_cas(self):
        for segment,kind in [('IDX_I','INDEX'),('NSE_FNO','FUTIDX'),('BSE_EQ','EQUITY')]:
            self.assertEqual(cash_session_bounds({'segment':segment,'instrument':kind},DAY.date())[:2],(930,930))

    def test_window_start_inside_conditional_tail_keeps_review(self):
        p=payload(day=DAY,now=DAY.replace(day=25,hour=15,minute=17))
        p['manifest']['requested_days']=2
        r=assess(p)
        s=r['sessions'][0]
        self.assertEqual(s['date'],'2026-11-23')
        self.assertEqual(s['expected_regular_bars'],0)
        self.assertEqual(s['conditional_bars'],2)
        self.assertTrue(r['session_eligibility_required'])
