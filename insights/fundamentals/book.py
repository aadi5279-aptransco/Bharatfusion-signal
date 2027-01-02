"""The fundamentals of every share whose company page has been read, ready for the lists (insights/strong.py).

The pages are the ones the Fundamental Analysis tab keeps (fundamentals/pages). Statements change once a quarter, so a page
is good until the next quarter should be out, and 100 days at most. Missing pages are read in the background in the order the
lists ask for them, one every 20 seconds together with the scorecard shortlists (one turn for both), at most DAILY a day, and
any refusal stops reading for 6 hours."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from insights import files
from insights.config import IST
from insights.fundamentals import growth as G, rules as R, strength as X

GAP = 20.
DAILY = 150
OLD = 100                                # days
PAUSE = timedelta(hours=6)
FRESH = 25                               # days a page is kept although a newer quarter is due: results come out over weeks


def next_quarter_due(column):
    """The day the results of the quarter after 'Sep 2026' should be public."""
    d = X.ended(column)
    if d is None:
        return None
    m, y = d.month+3, d.year
    m, y = (m-12, y+1) if m > 12 else (m, y)
    names = {v: k for k, v in X.MONTHS.items()}
    return X._public(f'{names[m]} {y}', True)


def stale(day, quarter, today):
    """True when a page read on `day`, whose newest quarter is `quarter`, should be read again."""
    age = (today-date.fromisoformat(day)).days
    due = next_quarter_due(quarter) if quarter else None
    return age > OLD or (age >= FRESH and due is not None and today >= due)


class Book:
    def __init__(self, fundamentals, sleep=time.sleep, gap=GAP, clock=None):
        self.fa, self.sleep, self.gap = fundamentals, sleep, gap
        self.clock = clock or (lambda: datetime.now(IST))
        self.turn = threading.Lock()                  # One page at a time, whoever asks.
        self.paused_until, self.note = None, None
        self._lock = threading.Lock()
        self._rows, self._stamps, self._worker = {}, {}, None
        self._read = (None, 0)
        self._loaded, self._written = False, -1e9

    @property
    def folder(self):
        return Path(self.fa.home)/'pages'

    def _failed(self):
        try:
            return json.loads((Path(self.fa.home)/'pages_missing.json').read_text('utf-8'))
        except (OSError, ValueError):
            return {}

    def _row(self, path):
        d = json.loads(path.read_text('utf-8'))
        st = d['statements']
        m = X.measure(st)
        top = st.get('top') or {}
        row = dict(symbol=path.stem, name=st.get('name') or path.stem, sector=st.get('sector'), industry=st.get('industry'), read=d['day'], url=d.get('url'),
                   mcap=top.get('Market Cap'), pe=top.get('Stock P/E'), page_price=top.get('Current Price'), book_value=top.get('Book Value'), figures=m, **X.judge(m))
        g = (m or {}).get('profit3')
        row['peg'] = round(row['pe']/g, 2) if X._f(row['pe']) and X._f(g) and g > 0 and row['pe'] > 0 else None
        row['compounder'] = X.compounder(m, row['peg'])
        row['growing'] = G.measure(st)
        row['invest'] = R.measure(st)
        return row

    # The finished figures are kept in one file: working them out again for every company took 20 to 30 seconds at each start of the app, when it has most to do.
    @property
    def _file(self):
        return Path(self.fa.home)/'pages_figures.json'

    @staticmethod
    def _rules():
        """Changes with the code that makes the figures, so an update never shows old ones."""
        return hashlib.sha256(b''.join(Path(m).read_bytes() for m in (__file__, G.__file__, R.__file__, X.__file__))).hexdigest()

    def _load(self):
        self._loaded = True
        try:
            d = json.loads(self._file.read_text('utf-8'))
            if d['rules'] == self._rules():
                self._stamps = {s: x[0] for s, x in d['rows'].items()}
                self._rows = {s: x[1] for s, x in d['rows'].items()}
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            self._stamps, self._rows = {}, {}

    def _keep(self):
        self._written = time.monotonic()
        rows = {}
        for s, r in self._rows.items():
            try:
                if self._stamps.get(s) and json.loads(json.dumps(r)) == r:                # only what comes back exactly as it was
                    rows[s] = [self._stamps[s], r]
            except (TypeError, ValueError):
                continue
        try:
            tmp = self._file.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(dict(rules=self._rules(), rows=rows)), 'utf-8')
            files.swap(tmp, self._file)
        except OSError:
            pass                                      # they are worked out again at the next start

    def rows(self):
        """symbol -> its fundamentals, read again only when a page changed."""
        with self._lock:
            if not self._loaded:
                self._load()
            seen, new = set(), 0
            for path in (self.folder.glob('*.json') if self.folder.exists() else ()):
                try:
                    stamp = path.stat().st_mtime_ns
                    seen.add(path.stem)
                    if self._stamps.get(path.stem) == stamp:
                        continue
                    self._rows[path.stem] = self._row(path)
                    self._stamps[path.stem] = stamp
                    new += 1
                except (OSError, ValueError, KeyError, TypeError, IndexError):
                    self._stamps[path.stem] = None
                    self._rows.pop(path.stem, None)
            for s in set(self._rows)-seen:
                self._rows.pop(s, None)
                self._stamps.pop(s, None)
            if new and time.monotonic()-self._written > 300:
                self._keep()
            return dict(self._rows)

    def missing(self, symbols):
        rows, today, failed = self.rows(), self.clock().date(), self._failed()
        out = []
        for s in dict.fromkeys(symbols):
            r = rows.get(s)
            if r and not stale(r['read'], (r['figures'] or {}).get('quarter'), today):
                continue
            if s in failed and (today-date.fromisoformat(failed[s])).days < 30:
                continue
            out.append(s)
        return out

    def reading(self):
        return self._worker is not None and self._worker.is_alive()

    def ask(self, symbols):
        """Starts reading what is missing, unless it is running, paused or done for today. Returns how many are missing."""
        need, now = self.missing(symbols), self.clock()
        day, n = self._read
        if os.getenv('BHARATSIGNAL_READ_PAGES', '1') == '0':          # A second copy of the app on the same folder: one reads.
            return len(need)
        if not need or self.reading() or (self.paused_until and now < self.paused_until) or (day == now.date() and n >= DAILY):
            return len(need)
        self._worker = threading.Thread(target=self._work, args=(need,), name='fa-book', daemon=True)
        self._worker.start()
        return len(need)

    def _work(self, symbols):
        for s in symbols:
            now = self.clock()
            day, n = self._read if self._read[0] == now.date() else (now.date(), 0)
            if n >= DAILY:
                self.note = f'{DAILY} company pages read today; the rest follow tomorrow.'
                return
            with self.turn:
                try:
                    self.fa.statements(s, now, refresh=True)
                    self.note = None
                except PermissionError:
                    self.paused_until = now+PAUSE
                    self.note = 'The statements source asked us to slow down; reading paused for 6 hours.'
                    return
                except Exception:                     # No page for this share, or no answer: asked again in a month.
                    failed = dict(self._failed(), **{s: str(now.date())})
                    try:
                        (Path(self.fa.home)/'pages_missing.json').write_text(json.dumps(failed), 'utf-8')
                    except OSError:
                        pass
                self._read = (now.date(), n+1)
                self.sleep(self.gap)
