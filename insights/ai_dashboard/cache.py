"""Bounded, per-key cache. Concurrent readers share a download and retain its original timestamp."""
from collections import OrderedDict
from datetime import datetime
import threading
import time

from insights.config import IST
from .market import SourceError


class Cache:
    def __init__(self, capacity=64):
        self.entries = OrderedDict()
        self.busy = set()
        self.lock = threading.Condition()
        self.capacity = capacity

    def load(self, key, ttl, fn, partial_ttl=None):
        with self.lock:
            if key in self.busy:
                existing = self.entries.get(key)
                if existing and existing[1] is not None:
                    return existing[1], existing[2], "Refresh in progress"
                # Coalesce the two views that need the same benchmark or membership.
                if not self.lock.wait_for(lambda: key not in self.busy, timeout=35):
                    raise SourceError("The source is still responding. Retry shortly.")
            old = self.entries.get(key)
            if old and time.monotonic() < old[0]:
                self.entries.move_to_end(key)
                if old[1] is None:
                    raise SourceError(old[3])
                return old[1:]
            if len(self.busy) >= 10:
                if old and old[1] is not None:
                    return old[1], old[2], "Showing the prior snapshot during refresh"
                raise SourceError("A data request is already running. Retry shortly.")
            self.busy.add(key)
        try:
            try:
                data = fn()
                stamp, issue, lifetime = datetime.now(IST).isoformat(timespec="seconds"), None, ttl
                if partial_ttl and data.get("strategy_note"):
                    lifetime = min(lifetime, partial_ttl)
            except (SourceError, KeyError, OSError, ValueError, TypeError, IndexError) as exc:
                data, stamp = (old[1], old[2]) if old else (None, None)
                issue = str(exc) if isinstance(exc, SourceError) else "Source data could not be read"
                lifetime = min(ttl, 25)
            with self.lock:
                self.entries[key] = (time.monotonic() + lifetime, data, stamp, issue)
                self.entries.move_to_end(key)
                while len(self.entries) > self.capacity:
                    self.entries.popitem(last=False)
            if data is None:
                raise SourceError(issue)
            return data, stamp, issue
        finally:
            with self.lock:
                self.busy.discard(key)
                self.lock.notify_all()
