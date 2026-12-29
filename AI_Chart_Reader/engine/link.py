"""Optional, read-only link to the BharatSignal app on this PC, for candle dates and period levels.

The Chart Reader asks the app by symbol: the candles of a timeframe, the period levels (previous week, previous day,
current day, opening range, previous month, previous quarter), the drawings with a guide (zones, trendlines, channels,
pitchfork, Fibonacci), the higher timeframes, and for a share the company view (its fundamental report and technical
analysis combined). The app answers from Dhan's candles and its saved reports. No account data, no orders. Only an
address on this PC is accepted, and no proxy is used.

Settings (environment): CHART_READER_APP_URL (default http://127.0.0.1:8765), CHART_READER_APP_LINK=0 turns it off.
Without the app the picture is still read; dates and period levels are then DATA INSUFFICIENT.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError

DEFAULT_URL = 'http://127.0.0.1:8765'
LOCAL = ('127.0.0.1', 'localhost', '::1')
TTL = {'levels': 60.0, 'candles': 20.0, 'drawings': 20.0, 'mtf': 20.0, 'company': 300.0, 'verdict': 30.0, 'options': 60.0}
WAIT = {'levels': 30.0, 'candles': 20.0, 'drawings': 30.0, 'mtf': 45.0, 'company': 20.0, 'verdict': 20.0, 'options': 10.0}   # the app reads Dhan first: its first answer can take 10-20 s
PREPARING_TTL = 15.0    # a company view whose technical side is still being made is asked again soon


class AppLink:
    def __init__(self, url=None, enabled=None, timeout=None, opener=None):
        url = (url or os.getenv('CHART_READER_APP_URL') or DEFAULT_URL).strip().rstrip('/')
        parts = urllib.parse.urlsplit(url)
        self.url = url
        self.local = parts.scheme == 'http' and parts.hostname in LOCAL
        on = os.getenv('CHART_READER_APP_LINK', '1').strip() != '0' if enabled is None else bool(enabled)
        self.enabled = on and self.local
        self.why_off = None if self.enabled else (
            'The link to the BharatSignal app is turned off (CHART_READER_APP_LINK=0).' if not on else
            f'CHART_READER_APP_URL must be an http address on this PC (127.0.0.1 or localhost), not {url}.')
        self.timeout = timeout
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.lock = threading.Lock()
        self.cache = {}
        self.last_ok = None
        self.last_error = None

    def _get(self, path, params, ttl, wait):
        if not self.enabled:
            return None, self.why_off
        key = (path, tuple(sorted(params.items())))
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1], hit[2]
        url = self.url + path + '?' + urllib.parse.urlencode(params)
        body, err = None, None
        try:
            req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'AI-Chart-Reader'})
            with self.opener.open(req, timeout=self.timeout or wait) as r:
                body = json.loads(r.read(4_000_000).decode('utf-8'))
            self.last_ok, self.last_error = time.time(), None
        except HTTPError as exc:
            try:
                msg = json.loads(exc.read(20_000).decode('utf-8')).get('error')
            except Exception:
                msg = None
            err = msg or f'The BharatSignal app answered {exc.code}.'
            if exc.code == 404:
                err = 'The BharatSignal app on this PC is older than the Chart Reader link: run its SETUP_ON_THIS_PC.bat.'
            self.last_ok = time.time()
        except (URLError, OSError, ValueError) as exc:
            slow = isinstance(exc, TimeoutError) or 'timed out' in str(exc)
            err = (f'The BharatSignal app did not answer within {round(self.timeout or wait)} s (Dhan may be slow): tried again '
                   'with a later picture.' if slow else
                   f'The BharatSignal app is not reachable at {self.url}: start it for candle dates and period levels.')
            self.last_error = f'{type(exc).__name__}: {exc}'[:200]
        with self.lock:
            self.cache = {k: v for k, v in self.cache.items() if time.monotonic() - v[0] < 600}
            # failures are kept briefly so a stopped app is not asked again for every picture
            self.cache[key] = (time.monotonic() - (ttl - 10 if err and body is None else 0), body, err)
        return body, err

    def levels(self, symbol, opening=15):
        return self._get(f"/api/v1/chart-link/levels/{urllib.parse.quote(str(symbol), safe='')}",
                         {'opening': int(opening)}, TTL['levels'], WAIT['levels'])

    def candles(self, symbol, tf, count=300):
        return self._get(f"/api/v1/chart-link/candles/{urllib.parse.quote(str(symbol), safe='')}",
                         {'tf': tf, 'count': int(count)}, TTL['candles'], WAIT['candles'])

    def drawings(self, symbol, tf, count=400):
        """Zones, trendlines, channels, a pitchfork, Fibonacci and a guide, from Dhan's completed candles."""
        return self._get(f"/api/v1/chart-link/drawings/{urllib.parse.quote(str(symbol), safe='')}",
                         {'tf': tf, 'count': int(count)}, TTL['drawings'], WAIT['drawings'])

    def mtf(self, symbol, tf):
        """The chart's timeframe and the higher ones, built at the same moment (insights/chart_link.mtf)."""
        return self._get(f"/api/v1/chart-link/mtf/{urllib.parse.quote(str(symbol), safe='')}", {'tf': tf},
                         TTL['mtf'], WAIT['mtf'])

    def verdict(self, symbol):
        """Today's tested lists in the app that include this share (insights/service.chart_verdict)."""
        return self._get(f"/api/v1/chart-link/verdict/{urllib.parse.quote(str(symbol), safe='')}", {}, TTL['verdict'], WAIT['verdict'])

    def company(self, symbol):
        """The share's saved fundamental report and today's technical analysis combined (insights/combined.py): an investment
        decision and the trading signals, kept apart. The app never reads a company page for this."""
        return self._made_in_background('company', symbol)

    def options(self, symbol):
        """Call buildup against put buildup and the OI walls of an index or crude oil (insights/expiry/buildup.py). The app
        answers from its last five-minute read of the option chain, or starts one and says so."""
        return self._made_in_background('options', symbol)

    def _made_in_background(self, what, symbol):
        path = f"/api/v1/chart-link/{what}/{urllib.parse.quote(str(symbol), safe='')}"
        body, err = self._get(path, {}, TTL[what], WAIT[what])
        if body and body.get('preparing'):
            with self.lock:
                key = (path, ())
                if key in self.cache:
                    self.cache[key] = (time.monotonic() - (TTL[what] - PREPARING_TTL),) + self.cache[key][1:]
        return body, err

    def state(self):
        return {'enabled': self.enabled, 'url': self.url, 'why_off': self.why_off,
                'last_answer': self.last_ok, 'last_error': self.last_error}
