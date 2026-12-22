"""The one lock every Dhan scan shares, with the scheduled scans let in first.

Background batches (Positional, Scanner) take the lock for each request and keep it while they wait for a rate slot,
so during their 240-second batches, which start every five minutes, the lock was free only for moments. The scheduler
tried once every 20 seconds without waiting and found it busy: after a restart at 10:08 on 17 Dec 2026 the Dashboard,
Index Options and Intraday tabs were not saved again for over 15 minutes. A caller that asks with priority=True now
waits for the lock, and while it waits the other callers step aside instead of taking it again.
"""
from __future__ import annotations

from collections import deque
import threading
import time


class JobLock:
    def __init__(self):
        self._lock = threading.Lock()
        self._count = threading.Lock()
        self._waiting = 0
        # Who held the lock and for how long, so a scan that never gets a turn shows up (Positional scanned 0 of 50
        # all through the session on 21 Dec 2026). Kept for the last 15 minutes only.
        self._held = deque(maxlen=4000)
        self._since = None
        self._holder = None
        self._asking = {}                       # thread name -> (since, priority) while it waits for the lock

    def acquire(self, blocking=True, timeout=-1, priority=False):
        me = threading.current_thread().name
        self._asking.setdefault(me, (time.monotonic(), priority))
        try:
            return self._acquire(blocking, timeout, priority)
        finally:
            self._asking.pop(me, None)

    def _acquire(self, blocking, timeout, priority):
        if priority:
            with self._count:
                self._waiting += 1
            try:
                return self._took(self._lock.acquire(blocking, timeout) if blocking else self._lock.acquire(False))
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
        return self._took(self._lock.acquire(blocking, timeout) if blocking else self._lock.acquire(False))

    def _took(self, got):
        if got:
            self._since, self._holder = time.monotonic(), threading.current_thread().name
        return got

    def others_waiting(self):
        """Is a thread other than this one waiting for the lock?"""
        me = threading.current_thread().name
        return any(k != me for k in list(self._asking))

    def release(self):
        if self._since is not None:
            self._held.append((self._since, time.monotonic(), self._holder))
            self._since = None
        self._lock.release()

    def usage(self, window=300.):
        """Share of the last `window` seconds the lock was held, and by which threads (seconds each)."""
        now = time.monotonic()
        start = now-window
        spans = [(a, b, who) for a, b, who in list(self._held) if b > start]
        if self._since is not None:
            spans.append((self._since, now, self._holder))
        by = {}
        for a, b, who in spans:
            by[who] = by.get(who, 0.)+min(b, now)-max(a, start)
        busy = sum(by.values())
        return dict(window_s=window, busy_share=round(min(1., busy/window), 3),
                    holders={k: round(v, 1) for k, v in sorted(by.items(), key=lambda kv: -kv[1])},
                    held_by=self._holder if self._since is not None else None, doing=getattr(self, 'doing', None),
                    held_for_s=round(now-self._since, 1) if self._since is not None else None,
                    priority_waiting=self._waiting,
                    asking={k: dict(for_s=round(now-a, 1), priority=pr) for k, (a, pr) in list(self._asking.items())})

    def locked(self):
        return self._lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
