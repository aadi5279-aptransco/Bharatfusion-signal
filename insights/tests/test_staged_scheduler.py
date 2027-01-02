"""Scheduled broad liquidity discovery and five-minute shortlist monitoring."""
import tempfile,unittest
from datetime import datetime
from unittest.mock import Mock,patch
from insights.service import InsightsService
from insights.config import IST
from insights.tests.test_liquidity_shortlist import Broker

class SchedulingTests(unittest.TestCase):
    def prepare(self,root):
        b=Broker();s=InsightsService(b,root);s.liquidity.pause=0
        for name in ('dashboard','scan_intraday','scan_fo','scan_swing_shortlist','scan_index_options','scan_btst','scan_btst_closing','reconcile_outcomes'):setattr(s,name,Mock(return_value={}))
        return s,b
    def test_all_refresh_slots_and_only_shortlist_checks_between(self):
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root);at=lambda h,m:datetime(2026,11,12,h,m,tzinfo=IST)
            with patch('insights.service._holiday_set',return_value=set()):
                s.run_due(at(9,40));self.assertEqual(len(b.calls),0);s.scan_fo.assert_not_called()
                for count,(h,m) in enumerate(((9,45),(10,0),(11,0),(12,0),(13,0),(14,0),(15,0)),1):
                    s.run_due(at(h,m));self.assertEqual(len(b.calls),count)
                    calls=s.scan_intraday.call_count
                    s.run_due(at(h,m));self.assertEqual(s.scan_intraday.call_count,calls)
                    s.run_due(at(h,m+5));self.assertEqual(len(b.calls),count)
                    self.assertEqual(s.scan_intraday.call_count,calls+1)
                self.assertEqual(s.scan_intraday.call_count,s.scan_fo.call_count)
                self.assertEqual(s.scan_fo.call_count,s.scan_swing_shortlist.call_count)
    def test_delayed_tick_and_late_start_do_not_replay_old_slots(self):
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root);at=lambda m:datetime(2026,11,12,12,m,tzinfo=IST)
            with patch('insights.service._holiday_set',return_value=set()):
                s.run_due(at(17));self.assertEqual(len(b.calls),1);self.assertEqual(s.scan_intraday.call_count,1)
                s.run_due(at(18));self.assertEqual(s.scan_intraday.call_count,1)
                s.run_due(at(21));self.assertEqual(s.scan_intraday.call_count,2);self.assertEqual(len(b.calls),1)
    def test_the_dashboard_comes_first_after_a_start(self):
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root);order=[]
            for name in ('dashboard','scan_index_options','scan_intraday'):setattr(s,name,Mock(side_effect=lambda now,n=name:order.append(n) or {}))
            s.refresh_liquidity=Mock(side_effect=lambda now:order.append('liquidity'))
            with patch('insights.service._holiday_set',return_value=set()):
                s.run_due(datetime(2026,11,12,12,16,tzinfo=IST));self.assertEqual(order,['dashboard','scan_index_options','liquidity','scan_intraday'])
                s.run_due(datetime(2026,11,12,12,17,tzinfo=IST));self.assertEqual(order.count('dashboard'),1)
                s.run_due(datetime(2026,11,12,12,21,tzinfo=IST));self.assertEqual(order.count('dashboard'),2)
    def test_the_fno_scan_runs_beside_the_others_and_never_twice_at_once(self):
        import threading
        from insights.service import Beside
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root);at=lambda m:datetime(2026,11,12,12,m,tzinfo=IST);go,began,stop,failed=threading.Event(),threading.Event(),threading.Event(),[]
            self.addCleanup(stop.set);self.addCleanup(go.set)
            def slow(now):
                s._breathe('fo-liquidity-monitor')                        # from another thread: it must not open the lock of the round
                began.set();go.wait(10);raise ValueError('made up')
            s._beside=Beside(slow,stop,failed.append)
            with patch('insights.service._holiday_set',return_value=set()):
                done=s.run_due(at(16))['completed']
                self.assertIn('fo-liquidity-monitor (beside)',done);self.assertIn('swing-liquidity-monitor',done)      # did not wait for it
                self.assertTrue(began.wait(5));s.scan_fo.assert_not_called()
                self.assertNotIn('fo-liquidity-monitor (beside)',s.run_due(at(21))['completed'])                        # still at work
                go.set()
                for _ in range(200):
                    if failed and not s._beside.busy:break
                    threading.Event().wait(.02)
                self.assertEqual([str(x) for x in failed],['made up'])
                self.assertIn('fo-liquidity-monitor (beside)',s.run_due(at(26))['completed'])
    def test_the_dashboard_keeps_its_own_five_minutes_while_a_scan_runs(self):
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root);at=lambda h,m,sec=30:datetime(2026,11,12,h,m,sec,tzinfo=IST)
            with patch('insights.service._holiday_set',return_value=set()):
                s._job_lock.acquire()                                     # a long scan holds the queue
                try:self.assertEqual([s.keep_dashboard(at(*t)) for t in ((9,18),(12,16),(12,17),(12,20,4),(12,20,12),(15,31),(15,36))],[False,True,False,False,True,True,False])
                finally:s._job_lock.release()
                self.assertEqual(s.dashboard.call_count,3)
                s.run_due(at(12,21));self.assertEqual(s.dashboard.call_count,3)   # the round of the scans does not make it again
                s.dashboard.side_effect=ValueError('no answer')
                with self.assertRaises(ValueError):s.keep_dashboard(at(12,26))
                s.dashboard.side_effect=None;self.assertTrue(s.keep_dashboard(at(12,26,40)))    # a failed one is made again
                self.assertFalse(s.keep_dashboard(datetime(2026,11,10,12,16,tzinfo=IST)))       # a holiday
    def test_holiday_and_overlap_do_not_request_quotes(self):
        with tempfile.TemporaryDirectory() as root:
            s,b=self.prepare(root)
            with patch('insights.service._holiday_set',return_value=set()):
                s.run_due(datetime(2026,11,10,10,0,tzinfo=IST));self.assertFalse(b.calls)
                s._job_lock.acquire()
                try:s.run_due(datetime(2026,11,12,10,0,tzinfo=IST));self.assertFalse(b.calls)
                finally:s._job_lock.release()
