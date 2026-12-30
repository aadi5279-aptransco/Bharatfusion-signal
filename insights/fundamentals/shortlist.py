"""Scorecard shortlists for the Positional and Multibagger tabs.

The candidates come from the tested lists (trend template leaders and multi-year breakouts held up in both test periods;
Multibagger also takes the imported QGLP research list first). Their company pages are read in the background one
every 20 seconds and kept for 7 days, so a week's shortlists cost a few dozen page reads; any refusal pauses reading
for 6 hours. The list keeps the tested order (RS rating); the scorecard and investor views are a second opinion.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta

from insights.config import IST

SIZE = 12
GAP = 20.0
KEEP_DAYS = 7
PAUSE = timedelta(hours=6)
LISTS = dict(positional=('leaders', 'multiyear'), multibagger=('multiyear', 'leaders', 'accumulation'))
MIN_VALUE_CR = dict(positional=5., multibagger=1.)


def candidates(daily, style, qglp=None):
    """Symbols in the tested order: RS rating, then traded value; QGLP research picks first for Multibagger."""
    rows = {}
    for key in LISTS[style]:
        for r in (daily or {}).get('lists', {}).get(key, []):
            if (r.get('value_cr') or 0) >= MIN_VALUE_CR[style]:
                rows.setdefault(r['symbol'], dict(r, lists=[]))['lists'].append(key)
    order = sorted(rows.values(), key=lambda r: (-(r.get('rs') or 0), -(r.get('value_cr') or 0)))
    first = []
    if style == 'multibagger' and qglp:
        first = [s for s, q in sorted(qglp.items(), key=lambda x: (x[1].get('rank') or 1e9)) if q.get('status') == 'QUALIFIED'][:4]
    out = list(dict.fromkeys(first+[r['symbol'] for r in order]))[:SIZE]
    return out, {r['symbol']: r for r in order}


def summary(r, style_row=None):
    sc = r['scorecard']
    return dict(symbol=r['symbol'], name=r['name'], day=r['asof'], price=r['price'], rating=r['rating'], quality=r['quality'],
                fair=r['valuation'].get('intrinsic'), upside=r['valuation'].get('upside'),
                pillars={k: v['score'] for k, v in sc['pillars'].items()}, overall={k: v['score'] for k, v in sc['overall'].items()},
                personas=[dict(name=p['name'], verdict=p['verdict'], passed=p['passed'], of=p['of']) for p in sc['personas']],
                fits=sc['fits'])


class Shortlists:
    def __init__(self, fundamentals, daily, qglp=lambda: None, sleep=time.sleep, gap=GAP, turn=None):
        self.turn = turn or threading.Lock()          # Shared with fundamentals/book.py: one page at a time from the source.
        self.fa, self.daily, self.qglp, self.sleep, self.gap = fundamentals, daily, qglp, sleep, gap
        self._lock = threading.Lock()
        self._worker = None
        self.paused_until = None
        self.note = None

    def _file(self, symbol):
        return self.fa._path('shortlist', f'{symbol}.json')

    def cached(self, symbol, now):
        try:
            d = json.loads(self._file(symbol).read_text('utf-8'))
            if (now.date()-datetime.fromisoformat(d['day']).date()).days < KEEP_DAYS:
                return d
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def snapshot(self, style, now=None):
        now = now or datetime.now(IST)
        if style not in LISTS:
            raise ValueError('style must be positional or multibagger')
        daily = self.daily() or {}
        if daily.get('status') != 'OK':
            return dict(style=style, rows=[], note='The positional lists are built each evening; the shortlist follows them.')
        symbols, rows = candidates(daily, style, self.qglp())
        out, missing = [], []
        for s in symbols:
            c = self.cached(s, now)
            base = rows.get(s, {})
            item = dict(symbol=s, rs=base.get('rs'), lists=base.get('lists', ['qglp']), close=base.get('close'))
            if c:
                item.update(c)
            else:
                missing.append(s)
            out.append(item)
        self._start(missing)
        self._journal(style, out, now)
        running = self._worker is not None and self._worker.is_alive()
        return dict(style=style, asof=daily.get('asof'), rows=out, reading=running, waiting=len(missing), note=self.note,
                    paused_until=self.paused_until.isoformat(timespec='minutes') if self.paused_until else None)

    def _start(self, missing):
        now = datetime.now(IST)
        if not missing or (self.paused_until and now < self.paused_until):
            return
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._read, args=(list(missing),), name='fa-shortlist', daemon=True)
            self._worker.start()

    def _read(self, symbols):
        for i, s in enumerate(symbols):
            now = datetime.now(IST)
            if self.cached(s, now):
                continue
            with self.turn:
                try:
                    r = self.fa.analyse(s, now, save=False, max_age=KEEP_DAYS)
                    self._file(s).write_text(json.dumps(summary(r), ensure_ascii=False, default=str), 'utf-8')
                    self.note = None
                except PermissionError:
                    self.paused_until = now+PAUSE
                    self.note = 'The statements source asked us to slow down; reading paused for 6 hours.'
                    return
                except Exception as exc:
                    self._file(s).write_text(json.dumps(dict(symbol=s, day=str(now.date()), error=f'{type(exc).__name__}: {str(exc)[:120]}')), 'utf-8')
                if i < len(symbols)-1:
                    self.sleep(self.gap)

    def _journal(self, style, rows, now):
        """One line per share per day, so the scorecard can be checked against later prices."""
        done = [r for r in rows if r.get('overall')]
        if not done:
            return
        path = self.fa._path('scorecard_journal.json')
        with self._lock:
            try:
                book = json.loads(path.read_text('utf-8'))
            except (OSError, ValueError):
                book = []
            have = {(x['day'], x['style'], x['symbol']) for x in book}
            day = str(now.date())
            new = [dict(day=day, style=style, symbol=r['symbol'], price=r.get('price'), overall=r['overall'].get(style), rs=r.get('rs'),
                        fits=r.get('fits')) for r in done if (day, style, r['symbol']) not in have]
            if new:
                path.write_text(json.dumps((book+new)[-20000:], ensure_ascii=False), 'utf-8')
