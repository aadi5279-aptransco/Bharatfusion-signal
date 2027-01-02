"""Every list is ready before its tab is opened (the user, 1 January 2027).

The strategies have always run by themselves, but a part of the screen was made only when somebody looked at it: lists that ask Dhan for the last prices, the
charts of the indices, the movers of Analyse, and the company pages behind Strong stocks. One thread now asks the app for these answers the way a page does,
one after the other, and keeps the last one; a page that opens gets it at once. The index tools keep their own last reading, made every five minutes by the expiry
engine (`kept=1` on their addresses); the page shows that and reads a new one straight after.

An answer that is too old, or that says a list is still being made, is never served from here: the page then waits for a new one, as before.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from urllib.parse import parse_qsl, urlencode

log = logging.getLogger(__name__)
M = '/api/v1/market-insights/'
INDEX = ('NIFTY', 'BANKNIFTY', 'SENSEX', 'FINNIFTY', 'MIDCPNIFTY', 'CRUDE OIL')
# address, seconds between two rounds while a market is open and while all are closed, served to every request (else only to a page that just opened)
JOBS = tuple((M+u, 60, 300, True) for u in ('strong/intraday', 'strong/swing', 'strong/positional', 'strong/multibagger', 'my-rules/swing', 'my-rules/positional', 'my-rules/multibagger', 'growth-swing', 'own-setups/swing',
                                            'own-setups/positional', 'weekly-watch', 'swing-setups', 'analyse/choices'))
JOBS += tuple(('/api/v1/fundamentals/shortlist/'+u, 120, 300, True) for u in ('positional', 'multibagger'))
JOBS += tuple((M+u+urlencode(dict(symbol=s, **more)), 180, 1800, False) for s in INDEX for u, more in (('analyse/renko?', {}), ('analyse/chart?', dict(tf='5m'))))
MARK = 'X-Ready'                        # the thread's own requests: not served from here, and behind the clicks at Dhan
GRACE = 45                              # seconds a round may be late before its answer is too old
AGAIN = 20                              # seconds until a failed or unfinished answer is asked for again
BUSY = ('WAITING', 'LOADING', 'BUILDING', 'UNAVAILABLE')


def address(path, query=''):
    """(address without kept=1, was it a page that just opened?)"""
    parts = parse_qsl(query, keep_blank_values=True)
    rest = sorted((k, v) for k, v in parts if k != 'kept')
    return path+('?'+urlencode(rest) if rest else ''), ('kept', '1') in parts


def usable(built, was, live, now, seconds):
    """May a reading made at `built`, with the market `was` LIVE or CLOSED, be shown to a page that opens now? (age in seconds, or None)."""
    try:
        age = (now-datetime.fromisoformat(built)).total_seconds()
    except (TypeError, ValueError):
        return None
    return round(age) if 0 <= age <= (seconds if live else 12*3600) and (live or was != 'LIVE') else None


class Ready:
    def __init__(self, app, live=lambda: True, jobs=JOBS, clock=time.monotonic):
        self.app, self.live, self.clock = app, live, clock
        self.jobs = {address(*url.partition('?')[::2])[0]: (url, a, b, always) for url, a, b, always in jobs}
        self.kept, self.due, self.took = {}, {k: -1e9+i for i, k in enumerate(self.jobs)}, {}      # the first round follows the order of the list
        self._stop, self._thread = threading.Event(), None

    def every(self, key):
        return self.jobs[key][1 if self.live() else 2]

    def step(self):
        """Ask for the answer that waited longest; None when nothing is due."""
        key = min(self.due, key=self.due.get)
        if self.due[key] > self.clock():
            return None
        began = self.clock()
        wait = self.every(key)
        try:
            r = self.app.test_client().get(self.jobs[key][0], headers={MARK: '1'})
            body, d = r.get_data(), r.get_json(silent=True) if r.status_code == 200 else None
        except Exception as exc:
            log.info('%s could not be made ready (%s)', key, type(exc).__name__)
            body, d = b'', None
        if isinstance(d, dict) and d.get('status') not in BUSY:
            self.kept[key] = (began, body)
        else:
            self.kept.pop(key, None)
            wait = AGAIN if self.live() else 6*AGAIN
        self.took[key] = round(self.clock()-began, 2)
        self.due[key] = self.clock()+wait
        return key

    def answer(self, path, query=''):
        """(JSON text, age in seconds) for a page, or None when it must be worked out now."""
        key, opened = address(path, query)
        job, got = self.jobs.get(key), self.kept.get(key)
        if not job or not got or not (job[3] or opened):
            return None
        age = self.clock()-got[0]
        return (got[1], round(age)) if age <= self.every(key)+GRACE else None

    def start(self):
        if self._thread:
            return

        def loop():
            self._stop.wait(5)                                       # the first page comes first
            while not self._stop.is_set():
                try:
                    did = self.step()
                except Exception as exc:                             # one list must never stop the others
                    log.warning('Lists could not be made ready (%s)', type(exc).__name__)
                    did = None
                self._stop.wait(.2 if did else 1.)
        self._thread = threading.Thread(target=loop, name='ReadyLists', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
