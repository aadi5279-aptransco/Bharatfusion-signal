"""The one lock every Dhan scan shares, with the scheduled scans let in first.

Background batches (Positional, Scanner) take the lock for each request and keep it while they wait for a rate slot,
so during their 240-second batches, which start every five minutes, the lock was free only for moments. The scheduler
tried once every 20 seconds without waiting and found it busy: after a restart at 10:08 on 17 Dec 2026 the Dashboard,
Index Options and Intraday tabs were not saved again for over 15 minutes. A caller that asks with priority=True now
waits for the lock, and while it waits the other callers step aside instead of taking it again.
"""
from __future__ import annotations

import threading
import time


class JobLock:
    def __init__(self):
        self._lock = threading.Lock()
        self._count = threading.Lock()
        self._waiting = 0

    def acquire(self, blocking=True, timeout=-1, priority=False):
        if priority:
            with self._count:
                self._waiting += 1
            try:
                return self._lock.acquire(blocking, timeout) if blocking else self._lock.acquire(False)
            finally:
                with self._count:
                    self._waiting -= 1
        if self._waiting:                       # A scheduled scan is waiting: step aside.
            if not blocking:
                return False
            end = None if timeout is None or timeout < 0 else time.monotonic()+timeout
            while self._waiting:
                if end is not None and time.monotonic() >= end:
                    return False
                time.sleep(.02)
            if end is not None:
                timeout = max(0., end-time.monotonic())
        return self._lock.acquire(blocking, timeout) if blocking else self._lock.acquire(False)

    def release(self):
        self._lock.release()

    def locked(self):
        return self._lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
