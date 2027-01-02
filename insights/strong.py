"""Strong stocks: the one short list at the top of Intraday, Swing Trades, Positional and Multibagger.

The user, 30 December 2026: in Intraday show only the most probable momentum shares, buy and sell; in Swing and Positional
strong shares; in Multibagger the best 3 to 5-year growth companies with high ROCE; check fundamentals and technicals, and
show no duplicates. The existing lists stay on their tabs, folded below this one.

How a share gets here:
  technicals     the evening table (smart_money/strong_tech.py): stage, RS rating, trend checks, RSI, average range
  fundamentals   the checklist on the company's published statements (fundamentals/strength.py), read by fundamentals/book.py
  Intraday       the quote round of the 300 most traded shares every 2 minutes (smart_money/footprints.py), no extra requests
What was measured before this was shown: strong_study.py, results in smart_money/results.py (STRONG_*).

No duplicates: a share is one row however many lists found it (they are named in the row), and Swing, Positional and
Multibagger never show the same share: it goes to the tab whose holding time fits it best, and the others say where it is.
Every pick is written down with its day and price, so the tab also shows what the picks did.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST
from insights.fundamentals.scorecard import points
from insights.smart_money import results as R
from insights.smart_money.stretch import circuit
from insights.smart_money.view import LISTS

LONG = ('multibagger', 'swing', 'positional')                    # the order in which a share finds its one place
SHOWN = dict(swing=10, positional=10, multibagger=12)
HOLD = dict(swing=20, positional=60, multibagger=250)            # sessions a pick is followed
LEAST_CR = dict(swing=5., positional=5., multibagger=1.)
STOP_ATR = dict(swing=2., positional=3.)
STRETCHED = 25.                                                  # % from the 20-day average: the tested rule is to go AGAINST it
SIDE = 5                                                         # intraday picks a side
CHECKS = (dtime(10, 30),)                                        # the tested decision time
EARLY, OUT = dtime(9, 30), dtime(15, 15)


def _f(x):
    return isinstance(x, (int, float)) and x == x and abs(x) != float('inf')


def _load(path, empty):
    try:
        return json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return empty


def _save(path, data):
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
        os.replace(tmp, path)
    except OSError:
        pass


# ------------------------------------------------------------------------------------ swing, positional, multibagger
def trending(r):
    """Stage 2, RS rating 70 or more and at least 6 of the 7 trend checks."""
    return r.get('stage') == 2 and (r.get('rs') or 0) >= 70 and (r.get('checks') or 0) >= 6


def technical_score(r):
    """0-100 from strength, trend, closeness to the high and buying volume."""
    parts = [(.45, points(r.get('rs'), 50, 97)), (.2, points(r.get('checks'), 3, 7)), (.2, points(r.get('off_high'), -30, -2)), (.15, points(r.get('updown'), .7, 1.8))]
    got = [(w, p) for w, p in parts if p is not None]
    return round(sum(w*p for w, p in got)/sum(w for w, _ in got)) if got else 0


def fundamental_score(b):
    """0-100: the checklist (half) and how high the figures are (half)."""
    m = b.get('figures') or {}
    if not b.get('of'):
        return 0
    capital = points(m.get('roe5'), 8, 22) if m.get('financial') else points(m.get('roce3'), 8, 30)
    got = [p for p in (capital, points(m.get('sales3'), 0, 25), points(m.get('profit3'), 0, 30), points(m.get('q_profit'), -10, 40)) if p is not None]
    return round(50*b['met']/b['of']+.5*(sum(got)/len(got) if got else 0))


def fits(tab, r, b):
    """Does the share meet the tab's rule? r: its technical row, b: its fundamentals."""
    if (r.get('value_cr') or 0) < LEAST_CR[tab]:
        return False
    if tab == 'multibagger':
        return bool(b.get('compounder')) and _f(r.get('sma200')) and r['close'] > r['sma200']
    if not trending(r) or b.get('verdict') != 'STRONG':
        return False
    return tab == 'positional' or 40 <= (r.get('rsi') or 0) <= 65


def plan(tab, r):
    """Entry, stop and three targets (1, 2 and 3 times the risk) from the share's own average range; none for a holding of years."""
    a, c = r.get('atr'), r.get('close')
    if tab not in STOP_ATR or not _f(a) or not _f(c) or a <= 0:
        return {}
    stop = c-STOP_ATR[tab]*a
    if stop <= 0:
        return {}
    return dict(entry=round(c, 2), entry_high=round(c+.5*a, 2), stop=round(stop, 2), risk_pct=round(100*(c-stop)/c, 1), **{f'target{k}': round(c+k*(c-stop), 2) for k in (1, 2, 3)})


def pick(table, book):
    """tab -> its rows, best first, and the names that also fit but are shown on another tab."""
    out, taken = {}, {}
    fitting = {tab: [] for tab in LONG}
    for r in table:
        b = book.get(r['symbol'])
        if not b:
            continue
        for tab in LONG:
            if fits(tab, r, b):
                ts, fs = technical_score(r), fundamental_score(b)
                w = .3 if tab == 'multibagger' else .5
                fitting[tab].append(dict(r, b=b, technical=ts, fundamental=fs, score=round(w*ts+(1-w)*fs)))
    for tab in LONG:
        rows, other = [], []
        for x in sorted(fitting[tab], key=lambda x: (-x['score'], x['symbol'])):
            if x['symbol'] in taken:
                other.append(dict(symbol=x['symbol'], tab=taken[x['symbol']]))
            elif len(rows) < SHOWN[tab]:
                rows.append(x)
                taken[x['symbol']] = tab
        out[tab] = dict(rows=rows, other=other, met=len(fitting[tab]))
    return out


def wanted(table):
    """The shares whose statements the lists need, the strongest first."""
    up = sorted((r for r in table if trending(r) and (r.get('value_cr') or 0) >= 5), key=lambda r: -(r.get('rs') or 0))
    rest = sorted((r for r in table if _f(r.get('sma200')) and r['close'] > r['sma200'] and (r.get('value_cr') or 0) >= 10), key=lambda r: -(r.get('rs') or 0))
    down = sorted((r for r in table if (r.get('value_cr') or 0) >= 50), key=lambda r: -(r.get('value_cr') or 0))
    return list(dict.fromkeys(r['symbol'] for r in up+rest+down))


def facts(b):
    """The figures behind the verdict, for the row."""
    m = b.get('figures') or {}
    return dict(verdict=b.get('verdict', 'UNKNOWN'), met=b.get('met', 0), of=b.get('of', 0), checks=b.get('checks', []), read=b.get('read'), url=b.get('url'),
                name=b.get('name'), sector=b.get('sector'), mcap=b.get('mcap'), pe=b.get('pe'), peg=b.get('peg'),
                **{k: m.get(k) for k in ('financial', 'year', 'quarter', 'roce', 'roce3', 'roe', 'roe5', 'sales3', 'profit3', 'sales5', 'profit5', 'q_sales', 'q_profit', 'de', 'cover', 'cash',
                                         'promoters', 'promoters_ch')})


def why(tab, r):
    """The technical reasons in plain words."""
    out = [f"RS rating {r['rs']:.0f}: stronger than {r['rs']:.0f}% of liquid shares" if _f(r.get('rs')) else None,
           f"up-trend for {r['age']:.0f} sessions" if r.get('stage') == 2 and _f(r.get('age')) else None,
           f"{abs(r['off_high']):.0f}% below its 52-week high" if _f(r.get('off_high')) else None,
           f"RSI {r['rsi']:.0f}" if _f(r.get('rsi')) else None,
           f"volume on up days {r['updown']:.1f}x that on down days" if (r.get('updown') or 0) >= 1.2 else None]
    return [x for x in out if x]


# -------------------------------------------------------------------------------------------------- intraday
def momentum(rows, tech, book, now, rule=None):
    """The shares moving with force right now, best first: {'BUY': [...], 'SELL': [...]}. rows: the quote round."""
    rule = rule or R.STRONG_INTRADAY['rule']
    moves = [r['change'] for r in rows if _f(r.get('change'))]
    out = dict(BUY=[], SELL=[])                                       # A buy whose statements are not read yet is marked, and never taken.
    if len(moves) < 40:
        return out
    market = float(np.median(moves))
    for r in rows:
        t = tech.get(r['symbol'])
        if not t or not _f(t.get('range20')) or t['range20'] <= 0 or not all(_f(r.get(k)) for k in ('price', 'change', 'rvol', 'quote_vwap')):
            continue
        lead = (r['change']-market)/t['range20']
        side = 'BUY' if lead > 0 else 'SELL'
        s = 1 if lead > 0 else -1
        need = rule[side]
        if abs(lead) < need['lead'] or r['rvol'] < need['rvol'] or s*(r['price']-r['quote_vwap']) <= 0:
            continue
        rs, b = t.get('rs'), book.get(r['symbol']) or {}
        verdict = b.get('verdict', 'UNKNOWN')
        if need['strong'] and verdict not in ('STRONG', 'UNKNOWN'):
            continue
        if _f(t.get('ma20')) and s*(r['price']/t['ma20']-1)*100 >= STRETCHED:
            continue                                                 # So far from its average the tested rule trades the other way.
        gap = min(.015, max(.0035, s*(r['price']-r['quote_vwap'])/r['price']))
        state, text = circuit(side, r['price'], r.get('upper'), r.get('lower'), r.get('fno', False))
        if state == 'DO NOT TRADE':
            continue
        out[side].append(dict(symbol=r['symbol'], id=r.get('id'), side=side, price=r['price'], change=r['change'], lead=round(lead, 2), vs_market=round(r['change']-market, 2),
                              rvol=r['rvol'], vwap=r['quote_vwap'], stop=round(r['price']*(1-s*gap), 2), risk_pct=round(100*gap, 2),
                              **{f'target{k}': round(r['price']*(1+s*k*gap), 2) for k in (1, 2, 3)}, rs=rs, stage=t.get('stage'), verdict=verdict,
                              score=round(abs(lead)*r['rvol'], 2), circuit=state, circuit_text=text, lists=[]))
    for side in out:
        out[side].sort(key=lambda x: -x['score'])
    return out


class Strong:
    def __init__(self, home, root, book, live=None, extra=None, fno=None, clock=None):
        """book: fundamentals/book.Book; live: the last quote round of the busy shares or None; extra: symbol -> (side, name of
        the other intraday lists it is on)."""
        self.home, self.root, self.book = Path(home), Path(root), book
        self.live, self.extra, self.fno = live or (lambda: None), extra or (lambda: []), fno or (lambda: set())
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()
        self._table = (None, dict(rows=[]))

    def table(self):
        """The evening's technical table, read again when it changes."""
        path = self.home/'strong_tech.json'
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return dict(rows=[])
        if self._table[0] != stamp:
            self._table = (stamp, _load(path, dict(rows=[])))
        return self._table[1]

    # ---- the three longer tabs
    def tab(self, name):
        if name not in LONG:
            raise ValueError('Unknown tab')
        t = self.table()
        base = dict(tab=name, tested=R.STRONG_TEXT[name], measured=R.STRONG.get(name), hold=HOLD[name])
        if not t['rows']:
            return dict(base, status='WAITING', rows=[], note='The list is built with the evening update.')
        book = self.book.rows()
        waiting = self.book.ask(wanted(t['rows']))
        got = pick(t['rows'], book)
        self._journal(got, t['asof'])
        fno, rows = self.fno() or set(), []
        for x in got[name]['rows']:
            rows.append(dict(symbol=x['symbol'], close=x['close'], change=x['change'], score=x['score'], technical=x['technical'], fundamental=x['fundamental'], rs=x['rs'],
                             rsi=x['rsi'], value_cr=x['value_cr'], lists=[LISTS[n][0] if n in LISTS else n for n in x['lists']], why=why(name, x), facts=facts(x['b']), fno=_norm(x['symbol']) in fno, **plan(name, x)))
        checked = sum(1 for r in t['rows'] if r['symbol'] in book)
        return dict(base, status='OK', asof=t['asof'], market=t.get('market'), rows=rows, other=got[name]['other'], met=got[name]['met'], checked=checked, waiting=waiting,
                    reading=self.book.reading(), reading_note=self.book.note, record=self.record(name))

    def _journal(self, got, asof):
        """A pick is written down the first evening it is shown; the same share again only after the last one ended."""
        path = self.home/'strong_journal.json'
        with self._lock:
            book = _load(path, [])
            days = sorted({x['day'] for x in book}|{asof})
            new = []
            for tab in LONG:
                last = {x['symbol']: x['day'] for x in book if x['tab'] == tab}
                for r in got[tab]['rows']:
                    s = r['symbol']
                    if s in last and (last[s] >= asof or len([d for d in days if d > last[s]]) < HOLD[tab]):
                        continue
                    new.append(dict(tab=tab, symbol=s, day=asof, score=r['score']))
            if new:
                _save(path, (book+new)[-6000:])

    def record(self, tab):
        """What the picks did since the close of the day they were listed, against the average liquid share."""
        mine = [x for x in _load(self.home/'strong_journal.json', []) if x['tab'] == tab]
        if not mine:
            return dict(n=0)
        try:
            with np.load(self.home/'panel.npz', allow_pickle=False) as z:
                days, col = z['days'].astype(str), {s: j for j, s in enumerate(z['symbols'].astype(str))}
                c, v = z['close'].astype(float), z['volume'][-20:].astype(float)
        except (OSError, KeyError, ValueError):
            return dict(n=0)
        liquid = np.nanmean(c[-20:]*v, axis=0) >= 1e7
        out = []
        for x in mine:
            i, j = int(np.searchsorted(days, x['day'])), col.get(x['symbol'])
            k = min(i+HOLD[tab], len(days)-1)
            if j is None or i >= len(days) or days[i] != x['day'] or k <= i or not np.isfinite(c[i, j]) or not np.isfinite(c[k, j]):
                continue
            out.append(dict(symbol=x['symbol'], day=x['day'], sessions=k-i, change=round(100*(c[k, j]/c[i, j]-1), 2), market=round(float(np.nanmean(np.clip(100*(c[k, liquid]/c[i, liquid]-1), -60, 100))), 2)))
        if not out:
            return dict(n=0)
        return dict(n=len(out), since=min(x['day'] for x in out), mean=round(float(np.mean([x['change'] for x in out])), 2), market=round(float(np.mean([x['market'] for x in out])), 2),
                    beat=int(round(100*np.mean([x['change'] > x['market'] for x in out]))), rows=sorted(out, key=lambda x: x['day'], reverse=True)[:30])

    # ---- intraday
    @property
    def day_path(self):
        return self.home/'strong_day.json'

    def tick(self, now=None):
        """Called after each quote round: takes the picks at the tested times and follows them to 15:15."""
        now = now or self.clock()
        got = self.live()
        if not got or got.get('day') != str(now.date()):
            return
        with self._lock:
            state = _load(self.day_path, {})
            if state.get('day') != str(now.date()):
                state = dict(day=str(now.date()), picks=[], checks=[])
            price = {r['symbol']: r['price'] for r in got['rows']}
            for x in state['picks']:
                p = price.get(x['symbol'])
                if x['state'] != 'OPEN' or not _f(p):
                    continue
                s = 1 if x['side'] == 'BUY' else -1
                stopped = s*(p-x['stop']) <= 0
                x['last'] = p
                x['net'] = round(100*s*(p/x['entry']-1)-R.STRONG_INTRADAY['cost'], 2)
                if stopped or now.time() >= OUT:
                    x.update(state='STOPPED' if stopped else 'CLOSED', closed=now.isoformat(timespec='minutes'))
            due = [c for c in CHECKS if now.time() >= c and c.strftime('%H:%M') not in state['checks']]
            if due and now.time() < dtime(12, 0):
                state['checks'] = [c.strftime('%H:%M') for c in CHECKS if now.time() >= c]
                have = {x['symbol'] for x in state['picks']}
                for side, rows in self._now(got, now).items():
                    room = SIDE-sum(1 for x in state['picks'] if x['side'] == side)
                    known = [r for r in rows if r['symbol'] not in have and not (R.STRONG_INTRADAY['rule'][side]['strong'] and r['verdict'] != 'STRONG')]
                    for r in known[:max(0, min(room, R.STRONG_INTRADAY['take']))]:
                        state['picks'].append(dict(r, entry=r['price'], at=now.isoformat(timespec='minutes'), state='OPEN', last=r['price'], net=-R.STRONG_INTRADAY['cost']))
            _save(self.day_path, state)

    def _now(self, got, now):
        fno = self.fno() or set()
        rows = [dict(r, fno=_norm(r['symbol']) in fno) for r in got['rows']]
        out = momentum(rows, {r['symbol']: r for r in self.table()['rows']}, self.book.rows(), now)
        also = {}
        for s, side, name in self.extra():
            also.setdefault((s, side), []).append(name)
        for side in out:
            for x in out[side]:
                x['lists'] = also.get((x['symbol'], side), [])
        return out

    def intraday(self, now=None):
        now = now or self.clock()
        got, state, book = self.live(), _load(self.day_path, {}), self.book.rows()
        today = str(now.date())
        base = dict(tab='intraday', tested=R.STRONG_TEXT['intraday'], measured=R.STRONG_INTRADAY, checks=[c.strftime('%H:%M') for c in CHECKS], day=state.get('day'), today=today)
        shown = []
        for x in state.get('picks', []):
            # Picks saved before 30 Dec, 9 pm have no targets: the same 1, 2 and 3 times the risk, from their entry and stop.
            t = {f'target{k}': round(x['entry']+k*(x['entry']-x['stop']), 2) for k in (1, 2, 3)}
            shown.append(dict(t, **x, facts=facts(book.get(x['symbol']) or {})))
        out = dict(base, picks=shown, now=dict(BUY=[], SELL=[]), status='WAITING', checked=(got or {}).get('checked'))
        if got and got.get('day') == today and EARLY <= now.time() < OUT:
            live = self._now(got, now)
            have = {x['symbol'] for x in shown} if state.get('day') == today else set()
            out['now'] = {side: [dict(r, facts=facts(book.get(r['symbol']) or {})) for r in rows if r['symbol'] not in have][:SIDE] for side, rows in live.items()}
            out['status'] = 'LIVE'
            self.book.ask([r['symbol'] for rows in live.values() for r in rows if r['verdict'] == 'UNKNOWN'])
        return out


def _norm(s):
    return ''.join(ch for ch in str(s).upper() if ch.isalnum())
