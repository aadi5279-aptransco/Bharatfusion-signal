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


if __name__ == '__main__':
    unittest.main()
