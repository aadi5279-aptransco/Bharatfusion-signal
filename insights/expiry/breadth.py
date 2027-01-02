"""How many shares of an index rise, and which sectors carry it: from NSE's own member lists (read once a week) and the quote round the app makes every two minutes
(smart_money/footprints.py). No request to Dhan. Each share counts the same: NSE's file carries no weights, so this is breadth, not the index's points.

BSE gives no such file for the SENSEX; the NIFTY 50 stands in for it and the text says so. Crude Oil has no members. A share is shown the breadth of the NIFTY 50
and of its own sector.
"""
from __future__ import annotations

import csv
import io
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen

from insights.config import IST
from insights.nifty500 import constituents

FILES = dict(NIFTY=('ind_nifty50list.csv', 45), BANKNIFTY=('ind_niftybanklist.csv', 10), FINNIFTY=('ind_niftyfinancelist.csv', 15), MIDCPNIFTY=('ind_niftymidcapselect_list.csv', 20),
             NIFTY100=('ind_nifty100list.csv', 90))                   # NIFTY100: which shares are popular (insights/my_rules.py)
TITLES = dict(NIFTY='NIFTY 50', BANKNIFTY='BANK NIFTY', FINNIFTY='FINNIFTY', MIDCPNIFTY='MIDCAP SELECT', NIFTY100='NIFTY 100')
HOSTS = ('https://nsearchives.nseindia.com/content/indices/', 'https://www.niftyindices.com/IndexConstituent/')
WEEK, OLD, AGAIN = 7*86400, 45*86400, 6*3600
FRESH = 600                       # seconds a quote round counts
COVER = .7                        # part of the members that must have a quote


def _norm(s):
    return ''.join(c for c in str(s).upper() if c.isalnum())


def members(text, least):
    """[(symbol, sector)] of NSE's file, checked like the NIFTY 500 list."""
    constituents(text, least, 'Index')
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    return [(r['Symbol'].strip().upper(), (r.get('Industry') or '').strip()) for r in reader if not r['Symbol'].upper().startswith('DUMMY')]


def _download(name):
    problem = None
    for host in HOSTS:
        try:
            with urlopen(Request(host+FILES[name][0], headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/csv'}), timeout=15) as r:
                text = r.read(300_000).decode('utf-8-sig')
            members(text, FILES[name][1])
            return text
        except Exception as exc:
            problem = exc
    raise ValueError(type(problem).__name__)


class Breadth:
    def __init__(self, root, quotes, clock=None, fetch=_download):
        """quotes(): the last quote round, dict(checked, day, rows=[dict(symbol, change, ...)]) or None."""
        self.path, self.quotes, self.fetch = Path(root)/'expiry'/'index_members.json', quotes, fetch
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock, self._lists, self._tried = threading.Lock(), None, {}

    def lists(self):
        """{index: [(symbol, sector)]}; a list older than a week is read again, one older than 45 days is not used."""
        with self._lock:
            if self._lists is None:
                try:
                    self._lists = json.loads(self.path.read_text('utf-8'))
                except (OSError, ValueError):
                    self._lists = {}
            now, new = time.time(), False
            for name in FILES:
                have = self._lists.get(name) or {}
                if now-have.get('at', 0) < WEEK or now-self._tried.get(name, -1e12) < AGAIN:
                    continue
                self._tried[name] = now
                try:
                    self._lists[name] = dict(at=now, rows=members(self.fetch(name), FILES[name][1]))
                    new = True
                except Exception:
                    continue                             # the last list stays until it is too old
            if new:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
                    tmp.write_text(json.dumps(self._lists), 'utf-8')
                    os.replace(tmp, self.path)
                except OSError:
                    pass
            return {n: x['rows'] for n, x in self._lists.items() if now-x.get('at', 0) < OLD}

    def read(self, name, kind='index'):
        """dict(up_pct, up, down, average, sectors, text) or None when it is not known now."""
        if kind == 'commodity':
            return None
        got = self.quotes() or {}
        now = self.clock().astimezone(IST)
        try:
            age = (now-datetime.fromisoformat(got['checked'])).total_seconds()
        except (KeyError, TypeError, ValueError):
            return None
        if got.get('day') != str(now.date()) or not 0 <= age <= FRESH:
            return None
        lists, use = self.lists(), name if name in FILES else 'NIFTY'
        rows = lists.get(use)
        if not rows:
            return None
        moved = {_norm(r['symbol']): r.get('change') for r in got.get('rows') or []}
        have = [(s, sector, moved.get(_norm(s))) for s, sector in rows]
        have = [x for x in have if isinstance(x[2], (int, float)) and x[2] == x[2]]
        if len(have) < COVER*len(rows):
            return None
        up = sum(c > 0 for *_, c in have)
        sectors = {}
        for _, sector, c in have:
            sectors.setdefault(sector or 'Other', []).append(c)
        sectors = sorted((dict(name=k, average=round(sum(v)/len(v), 2), shares=len(v), up=sum(c > 0 for c in v)) for k, v in sectors.items()), key=lambda x: -x['average']*x['shares'])
        pct = 100*up/len(have)
        text = f"{up} of {len(have)} {TITLES[use]} shares are up"+(' (the SENSEX has no member file; the NIFTY 50 stands in)' if name == 'SENSEX' else '')
        out = dict(up_pct=round(pct, 1), up=up, down=sum(c < 0 for *_, c in have), of=len(have), index=TITLES[use], average=round(sum(c for *_, c in have)/len(have), 2), text=text, sectors=sectors, checked=got['checked'])
        if kind == 'share':
            mine = next((sector for n in lists.values() for s, sector in n if _norm(s) == _norm(name)), None)
            own = next((x for x in sectors if x['name'] == mine), None)
            if own:
                out['own_sector'] = own
        return out
