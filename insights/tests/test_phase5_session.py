"""Accelerated regular trading-day replay using the production schedulers and a fixture broker."""
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from insights.alpha.research_program import Program
from insights.config import IST
from insights.service import InsightsService
from insights.tests.test_liquidity_shortlist import Broker


class SessionReplay(unittest.TestCase):
    def test_full_day_dispatch_idempotence_and_after_close_ingest(self):
        start=datetime(2026,11,19,8,tzinfo=IST)
        with TemporaryDirectory() as tmp:
            broker=Broker()
            svc=InsightsService(broker,tmp)
            svc.liquidity.pause=0
            svc.nifty500.resolve=Mock(return_value=(broker.items,{'mapped':len(broker.items)}))
            names=('scan_premarket','dashboard','scan_intraday','scan_fo','scan_swing_shortlist',
                   'scan_index_options','scan_btst','scan_btst_closing','reconcile_outcomes','scan_longterm')
            for name in names:
                setattr(svc,name,Mock(return_value={}))
            program=Program(svc,tmp)
            program.switch(dict(receipt_id='a'*64,report_id='b'*64,securities={'I':{'id':'12'}},lineage=[]),start,True)
            with patch('insights.service._holiday_set',return_value=set()), patch.object(program,'archive',return_value=('c'*64,None)) as archive:
                for minutes in range(0,491,5):
                    now=start+timedelta(minutes=minutes)
                    svc.run_due(now)
                    program.tick(now,set())
                    count=tuple(getattr(svc,n).call_count for n in names)
                    svc.run_due(now)
                    program.tick(now,set())
                    self.assertEqual(tuple(getattr(svc,n).call_count for n in names),count,now.isoformat())
                self.assertEqual(svc.scan_premarket.call_args_list[0].args[0],start)
                self.assertEqual(len(broker.calls),7)
                self.assertEqual(svc.scan_index_options.call_args_list[-1].args[0].strftime('%H:%M'),'15:30')
                self.assertEqual(svc.scan_longterm.call_count,1)
                self.assertEqual(archive.call_count,2)  # one intraday and one daily archive
                self.assertEqual(len(program.registry.records(('INGEST',))),1)
                self.assertTrue(program.registry.audit())
                self.assertFalse(svc._last_error,svc._last_error)
