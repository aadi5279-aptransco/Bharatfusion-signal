"""An old Pre-Market list is rebuilt in the background (found live on 22 Dec 2026: started at 09:12, the rebuild ran inside
the scheduler and held the scan lock past the 09:15 open for over 12 minutes, so no tab was saved until it ended)."""
from datetime import datetime
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights.config import IST
from insights import premarket_setups as ps
from insights.service import InsightsService
from insights.tests.test_premarket_8am import MockDailyBroker


def table(folder, last='2026-11-12', names=('GAIN', 'LOSS'), n=90):
    """A small evening price table with made-up prices, like smart_money/panel.npz."""
    days = pd.bdate_range(end=last, periods=n).strftime('%Y-%m-%d').to_numpy().astype(str)
    close = np.linspace(100, 130, n)[:, None]*np.ones((1, len(names)))
    (Path(folder)/'smart_money').mkdir(parents=True, exist_ok=True)
    np.savez(Path(folder)/'smart_money'/'panel.npz', days=days, symbols=np.array(names), open=close-.5, high=close+1, low=close-1, close=close, volume=np.full_like(close, 9e6))


class EveningTableTests(unittest.TestCase):
    """31 December 2026: Dhan refused 216 of 220 shares and the four others were kept as the whole list for two days."""
    AT = datetime(2026, 11, 12, 20, 0, tzinfo=IST)

    def test_only_a_table_that_has_the_session_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(ps.evening_table(folder, '2026-11-12'))                       # no table yet
            table(folder, last='2026-11-11')
            self.assertIsNone(ps.evening_table(folder, '2026-11-12'))                       # still yesterday's
            table(folder, last='2026-11-13')
            read = ps.evening_table(folder, '2026-11-12')                                    # a newer table: nothing after the session is seen
            self.assertEqual(str(read('gain').index[-1].date()), '2026-11-12')
            self.assertIsNone(read('NOT THERE'))
            self.assertEqual(list(read('GAIN').columns), ['open', 'high', 'low', 'close', 'volume'])

    def test_a_share_that_did_not_trade_that_day_is_left_to_dhan(self):
        with tempfile.TemporaryDirectory() as folder:
            table(folder); p = Path(folder)/'smart_money'/'panel.npz'
            with np.load(p) as z: data = {k: z[k] for k in z.files}
            for c in ('open', 'high', 'low', 'close', 'volume'): data[c][-1, 1] = np.nan
            np.savez(p, **data); read = ps.evening_table(folder, '2026-11-12')
            self.assertIsNotNone(read('GAIN')); self.assertIsNone(read('LOSS'))

    def test_the_list_is_made_from_the_table_without_asking_dhan(self):
        with tempfile.TemporaryDirectory() as folder, patch('insights.service._holiday_set', return_value=set()):
            svc = InsightsService(MockDailyBroker(), folder)
            names = tuple(x.get('ticker', x['symbol']) for x in svc.instruments() if x.get('kind') == 'stock')
            table(folder, names=names)
            with patch.object(svc.broker, 'daily', side_effect=AssertionError('no request is needed')):
                got = svc.scan_premarket(self.AT)
            self.assertEqual((got['assessed'], got['unavailable_count'], got['previous_session']), (len(names), 0, '2026-11-12'))

    def test_a_list_with_few_shares_is_not_the_whole_one_and_never_replaces_a_fuller_one(self):
        self.assertFalse(ps.complete(dict(assessed=4, coverage_pct=1.8))); self.assertFalse(ps.complete({}))
        self.assertTrue(ps.complete(dict(assessed=219, coverage_pct=99.5))); self.assertFalse(ps.complete(dict(assessed=219, coverage_pct=99.5, mixed_data_dates=True)))
        with tempfile.TemporaryDirectory() as folder, patch('insights.service._holiday_set', return_value=set()):
            svc = InsightsService(MockDailyBroker(), folder); whole = svc.scan_premarket(self.AT)
            self.assertGreater(whole['assessed'], 1)
            good = svc.broker.daily; only = next(x['id'] for x in svc.instruments() if x.get('kind') == 'stock')
            def refuse(item, *a, **k):
                if item['id'] != only: raise ValueError('refused')
                return good(item, *a, **k)
            with patch.object(svc.broker, 'daily', side_effect=refuse): svc.scan_premarket(self.AT)
            self.assertEqual(svc.snapshot('pre-market')['assessed'], whole['assessed'])

    def test_after_a_start_at_the_weekend_it_waits_for_the_table_but_not_for_ever(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as folder, patch('insights.service._holiday_set', return_value=set()):
            svc = InsightsService(MockDailyBroker(), folder); at = datetime(2026, 11, 14, 11, 0, tzinfo=IST)
            sm = dict(asof='2026-11-12'); svc.smart_money = SimpleNamespace(expected_day=lambda now: '2026-11-13', has_history=lambda: True, daily=lambda: sm)
            self.assertTrue(svc._evening_table_coming(at, '2026-11-13'))
            sm['asof'] = '2026-11-13'; self.assertFalse(svc._evening_table_coming(at, '2026-11-13'))      # it is there
            sm['asof'] = '2026-11-12'; svc._born -= 1300; self.assertFalse(svc._evening_table_coming(at, '2026-11-13'))   # twenty minutes are over


class BackgroundRebuildTests(unittest.TestCase):
    def test_rebuild_runs_outside_the_scheduler_and_lets_scheduled_scans_first(self):
        with tempfile.TemporaryDirectory() as folder, patch('insights.service._holiday_set', return_value=set()):
            svc = InsightsService(MockDailyBroker(), folder)
            at = datetime(2026, 11, 13, 9, 12, tzinfo=IST)
            self.assertTrue(svc._job_lock.acquire(priority=True))          # a scheduled scan holds the lock
            with patch('insights.service.datetime') as clock:
                clock.now.return_value = at
                clock.combine, clock.min = datetime.combine, datetime.min
                self.assertTrue(svc._start_premarket_rebuild(at, 'test'))
                self.assertFalse(svc._start_premarket_rebuild(at, 'test'))     # one rebuild at a time
                time.sleep(.4)
                self.assertTrue(svc.premarket_rebuilding())                  # waiting for its turn, not holding the lock
                self.assertEqual(svc._job_lock.usage()['held_by'], threading.current_thread().name)
                svc._job_lock.release()
                svc._premarket_thread.join(10)
            self.assertFalse(svc.premarket_rebuilding())
            got = svc.snapshot('pre-market')
            self.assertEqual((got['assessed'], got['previous_session']), (2, '2026-11-12'))
            self.assertEqual(got['gainers'][0]['symbol'], 'GAIN')
            self.assertEqual(svc._manual_refresh['pre-market']['status'], 'REBUILDING IN THE BACKGROUND')

    def test_start_after_nine_hands_the_rebuild_to_the_background(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder, patch('insights.service._holiday_set', return_value=set()):
            svc = InsightsService(MockDailyBroker(), folder)
            svc.scan_premarket = Mock(return_value=dict(assessed=2))
            svc._start_premarket_rebuild = Mock(return_value=True)
            out = svc.run_due(datetime(2026, 11, 13, 9, 12, tzinfo=IST))
            self.assertEqual(out['status'], 'PRE-MARKET WATCHLIST REBUILDING IN THE BACKGROUND')
            svc.scan_premarket.assert_not_called()                          # not inside the scheduler's tick
            svc._start_premarket_rebuild.assert_called_once()
    def test_live_confirmation_waits_its_turn_with_priority(self):
        from types import SimpleNamespace
        from insights.job_lock import JobLock
        from insights.premarket_followthrough import PremarketFollowthrough
        with tempfile.TemporaryDirectory() as folder:
            from pathlib import Path
            lock = JobLock()
            mon = PremarketFollowthrough(SimpleNamespace(root=Path(folder), _job_lock=lock), lambda: set())
            lock.acquire(priority=True)                                     # a scheduled scan holds it for 3 s
            threading.Timer(3., lock.release).start()
            self.assertEqual(mon.call(lambda: 'read'), 'read')               # waited instead of giving up after 2 s
    def test_fifteen_minute_candles_built_from_five_minute_ones(self):
        import pandas as pd
        from insights.premarket_followthrough import fifteen_from, completed
        idx = pd.date_range('2026-11-13 09:15', '2026-11-13 09:50', freq='5min', tz=IST)
        five = pd.DataFrame(dict(open=range(1, 9), high=[x + .5 for x in range(1, 9)], low=[x - .5 for x in range(1, 9)],
                                 close=[x + .2 for x in range(1, 9)], volume=[100] * 8), index=idx, dtype=float)
        got = fifteen_from(five)
        self.assertEqual([t.strftime('%H:%M') for t in got.index], ['09:15', '09:30', '09:45'])
        self.assertEqual(got.iloc[0].tolist(), [1., 3.5, .5, 3.2, 300.])
        # At 09:55 the 09:45 bar has only two of its three candles: it is not used.
        used = completed(got, datetime(2026, 11, 13, 9, 55, tzinfo=IST), 15)
        self.assertEqual([t.strftime('%H:%M') for t in used.index], ['09:15', '09:30'])
    def test_live_setups_are_watch_only_after_their_back_test(self):
        from types import SimpleNamespace
        from pathlib import Path
        from insights.premarket_followthrough import PremarketFollowthrough, BACKTEST
        self.assertTrue(BACKTEST['watch_only'])
        self.assertLess(BACKTEST['earlier']['profit_factor'], 1.1)
        with tempfile.TemporaryDirectory() as folder:
            mon = PremarketFollowthrough(SimpleNamespace(root=Path(folder), _job_lock=threading.Lock()), lambda: set())
            self.assertIn('watch-only', mon.snapshot(datetime(2026, 11, 13, 10, 0, tzinfo=IST))['backtest']['label'])


if __name__ == '__main__':
    unittest.main()
