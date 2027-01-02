"""The shared Dhan scan lock lets a scheduled scan in while a background batch keeps taking it (insights/job_lock.py)."""
import threading
import time
import unittest

from insights.job_lock import JobLock


class JobLockTests(unittest.TestCase):
    def test_scheduled_scan_gets_in_while_a_batch_hammers_the_lock(self):
        lock, stop, turns = JobLock(), threading.Event(), [0]

        def batch():                                  # Like the Positional scanner: lock per request, held while waiting.
            while not stop.is_set():
                if lock.acquire(timeout=.2):
                    try:
                        time.sleep(.05)
                        turns[0] += 1
                    finally:
                        lock.release()
        t = threading.Thread(target=batch, daemon=True)
        t.start()
        time.sleep(.2)
        start = time.monotonic()
        got = lock.acquire(timeout=5, priority=True)    # ...a scheduled scan now waits and is let in first.
        self.assertTrue(got)
        self.assertLess(time.monotonic()-start, 1.)
        before = turns[0]
        time.sleep(.3)
        self.assertEqual(turns[0], before)              # The batch waits while the scheduled scan holds the lock.
        lock.release()
        time.sleep(.3)
        self.assertGreater(turns[0], before)            # And carries on afterwards.
        stop.set()
        t.join(2)

    def test_plain_lock_behaviour(self):
        lock = JobLock()
        self.assertTrue(lock.acquire(blocking=False))
        self.assertTrue(lock.locked())
        self.assertFalse(lock.acquire(timeout=.05))
        lock.release()
        with lock:
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())


    def test_the_scheduler_breathes_between_jobs_and_the_lock_says_who_waits(self):
        # Found live on 21 Dec 2026: a scheduler tick held the lock through every job (2.5 of every 5 minutes, over 4
        # minutes after a mid-session start) and the Positional scan scanned 0 of 50 shares all session.
        from insights.service import InsightsService
        lock = JobLock()
        tick = type('Tick', (), {})()
        tick._job_lock, tick._tick_holds = lock, True
        self.assertTrue(lock.acquire(priority=True))
        got = []

        def batch():
            while not got:
                if lock.acquire(timeout=.2):
                    got.append(threading.current_thread().name)
                    time.sleep(.1)
                    lock.release()
        t = threading.Thread(target=batch, name='PositionalScan')
        t.start()
        time.sleep(.3)
        self.assertTrue(lock.others_waiting())
        self.assertIn('PositionalScan', lock.usage()['asking'])
        InsightsService._breathe(tick)                    # between two jobs: the batch gets one turn
        t.join(2)
        self.assertEqual(got, ['PositionalScan'])
        self.assertTrue(tick._tick_holds)
        self.assertTrue(lock.locked())                    # and the scheduler holds it again
        self.assertEqual(lock.usage()['held_by'], threading.current_thread().name)
        lock.release()
        u = lock.usage()
        self.assertIn('PositionalScan', u['holders'])
        self.assertIsNone(u['held_by'])
        InsightsService._breathe(type('Idle', (), {'_job_lock': lock, '_tick_holds': False})())   # nothing held: no-op


if __name__ == '__main__':
    unittest.main()
