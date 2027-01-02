"""The list that leads Swing Trades, Positional and Multibagger: shares that follow the user's own rules (2 January 2027).

  Swing        smart_money/base_entry.py: strong shares in a base, bought above the base's high, SL at most 8%, trailed; only companies whose sales grow
  Positional   fundamentals/rules.py (the seven rules for investing), all met or one missed narrowly, and the share is in an up-trend now
  Multibagger  the same rules, the shares that are not on the two other tabs today

A share is shown once: on Swing Trades first, then Positional, because their moment is now; the others say where it is. Nothing is left out in silence: a card names the rule that is missed and the list says how many
companies have been read. What the rules did on past prices is on every list (RESULTS, from base_entry_study.py and rules_study.py)."""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from time import monotonic

from insights import files
from insights.config import IST
from insights.fundamentals import rules as R
from insights.smart_money import base_entry as B
from insights.strong import _f, plan as trade_plan, trending

SHOWN = 12
BUSY = 100                                  # the most traded shares count as popular

INVEST = dict(
    watch=True, line='not reliable in the two test periods. Companies that met every rule were too few to judge. Watch only.',
    text='One year after the first session of each month, F&O shares whose company page is saved, against the average of the same shares. First starts December 2023 to November 2024, then December 2024 to '
         'December 2025. The months overlap, so this is about two independent years: a direction, not proof.',
    rows=[dict(name='Not a popular share', met='+8.1% | +6.5%', missed='-12.3% | -9.2%', said='helped both times'),
          dict(name='Not cyclical or commodity', met='+2.3% | +0.6%', missed='-4.9% | -2.0%', said='helped both times'),
          dict(name='Growing', met='-1.4% | -0.2%', missed='-3.4% | -1.4%', said='helped a little both times'),
          dict(name='P/E under 30', met='-5.7% | +3.0%', missed='+2.7% | -1.4%', said='mixed; fewer deep falls in the second year (8% against 19%)'),
          dict(name='Low debt', met='+3.9% | -3.4%', missed='0.0% | +3.0%', said='mixed'),
          dict(name='High ROE for 10 years', met='-2.0% | -5.5%', missed='-0.9% | +4.3%', said='did not help'),
          dict(name='Cash above 80% of profit', met='-2.1% | -3.8%', missed='+10.3% | +9.2%', said='did not help'),
          dict(name='All rules, or one missed', met='-1.2% | +2.2%', missed='-2.6% | -0.8%', said='mixed')])
SWING = dict(
    watch=True, line='made 1.0% a trade to November 2025 (2.9% with growing sales) and lost 2.1% (1.7%) in the year after. Watch only.',
    text='Every NSE share in the evening table, after 0.5% costs. 60 sessions of base at most 25% deep, RS rating 80 or more, bought above the base, SL at most 8%, trailed by steps of the risk. '
         'Chosen on July 2024 to November 2025, then the year after was read once.',
    rows=[dict(name='Your rules', met='+0.99% (269 trades, profit factor 1.27)', missed='-2.13% (307, 0.57)', said='did not last'),
          dict(name='Only companies with growing sales', met='+2.89% (80, 1.95)', missed='-1.73% (100, 0.63)', said='did not last'),
          dict(name='The same without trailing the SL', met='-0.84%', missed='-1.96%', said='trailing helped in the first period only'),
          dict(name='The SL at the low of the base, however far', met='-2.23%', missed='-0.29%', said='the small SL helped in the first period only')])


def _norm(s):
    return ''.join(c for c in str(s).upper() if c.isalnum())


class MyRules:
    def __init__(self, home, book, table, large, broker=None, live=lambda now: False, fno=lambda: set(), clock=None, tell=None):
        """book: fundamentals/book.Book; table(): the evening's technical rows; large(): the NIFTY 100 symbols or an empty set; live(now): is the market open?; tell(uid, title, body, tab): the bell and the desktop."""
        self.home, self.book, self.table, self.large, self.broker, self.live, self.fno = Path(home), book, table, large, broker, live, fno
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()
        self._quotes = dict(at=-1e9, data={})
        self.tell, self._looked = tell or (lambda *a: None), -1e9

    # ------------------------------------------------------------------------------------------------ investing
    def popular(self, rows):
        """symbol -> (is it popular, why)."""
        try:
            large = {_norm(s) for s in self.large() or ()}
        except Exception:
            large = set()
        place = {r['symbol']: k for k, r in enumerate(sorted(rows, key=lambda r: -(r.get('value_cr') or 0)), 1)}

        def one(s):
            if _norm(s) in large:
                return True, 'in the NIFTY 100'
            n = place.get(s)
            if n is None:
                return (None, '') if not large else (False, 'little traded')
            return (True, f'no. {n} by traded value') if n <= BUSY else (False if large else None, f'no. {n} by traded value')
        return one

    def companies(self):
        """Every company that meets all the rules, then those that miss one narrowly; the faster growing profit first."""
        t, out = self.table(), []
        rows = {r['symbol']: r for r in t.get('rows', [])}
        popular = self.popular(t.get('rows', []))
        for s, b in self.book.rows().items():
            m, r = b.get('invest'), rows.get(s)
            if not m or not r:
                continue
            pe, page = b.get('pe'), b.get('page_price')
            if _f(pe) and _f(page) and page > 0 and .6 < r['close']/page < 1.7:      # the page's P/E at the evening's price; a larger step is a split or an old page
                pe = round(pe*r['close']/page, 1)
            got = R.checks(m, b.get('sector'), b.get('industry'), popular(s), pe)
            j = R.judge(got)
            if not j['all'] and not j['near']:
                continue
            out.append(dict(symbol=s, name=b.get('name'), sector=b.get('industry') or b.get('sector'), close=r['close'], change=r.get('change'), pe=pe, mcap=b.get('mcap'), rs=r.get('rs'), stage=r.get('stage'),
                            above200=round(100*(r['close']/r['sma200']-1), 1) if _f(r.get('sma200')) and r['sma200'] > 0 else None, met=j['met'], of=j['of'], missed=[r['check'] for r in got if r['ok'] is False], checks=got,
                            roe=m['roe'], sales3=m['sales3'], profit3=m['profit3'], de=m['de'], cash=m['cash'], year=m['year'], read=b.get('read'), url=b.get('url'), verdict=b.get('verdict'),
                            rising=bool(trending(r) or (r.get('stage') == 2 and _f(r.get('sma200')) and r['close'] > r['sma200'])), tech=r, rank=(not j['all'], -(m['profit3'] or 0))))
        return sorted(out, key=lambda x: (x['rank'], x['symbol']))

    def invest(self, name):
        t = self.table()
        base = dict(tab=name, tested=INVEST, rules=R.__doc__.split('\n\n')[1])
        if not t.get('rows'):
            return dict(base, status='WAITING', rows=[], note='The list is made with the evening update.')
        found = self.companies()
        waiting = self.book.ask([r['symbol'] for r in sorted(t['rows'], key=lambda r: -(r.get('value_cr') or 0))[BUSY:900]])
        swing = {r['symbol'] for r in (B.load(self.home) or {}).get('rows', []) if r['state'] in ('WAITING', 'IN TRADE') and self.sales(self.book.rows().get(r['symbol']))[0]}
        place = {x['symbol']: 'swing' if x['symbol'] in swing else 'positional' if x['rising'] else 'multibagger' for x in found}
        here = [x for x in found if place[x['symbol']] == name][:SHOWN]
        since, fno, rows = self._first(name, here, t['asof']), self.fno() or set(), []
        for x in here:
            more = trade_plan('positional', x['tech']) if name == 'positional' else {}
            rows.append(dict({k: v for k, v in x.items() if k not in ('tech', 'rank')}, fno=_norm(x['symbol']) in fno, since=since.get(x['symbol']), **more))
        return dict(base, status='OK', asof=t['asof'], rows=rows, met=len(found), all=sum(x['met'] == x['of'] for x in found), other=[dict(symbol=s, tab=t) for s, t in place.items() if t != name],
                    read=sum(1 for b in self.book.rows().values() if b.get('invest')), waiting=waiting, reading=self.book.reading(), reading_note=self.book.note)

    def _first(self, tab, rows, asof):
        """symbol -> the day a share came on the list and the change since; the list is written down so that its record can be checked."""
        path = self.home/'my_rules_journal.json'
        with self._lock:
            try:
                book = json.loads(path.read_text('utf-8'))
            except (OSError, ValueError):
                book = {}
            mine = book.setdefault(tab, {})
            new = False
            for x in rows:
                if x['symbol'] not in mine:
                    mine[x['symbol']] = dict(day=asof, price=x['close'])
                    new = True
            if new:
                try:
                    tmp = path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(book), 'utf-8')
                    files.swap(tmp, path)
                except OSError:
                    pass
        out = {}
        for x in rows:
            was = mine[x['symbol']]
            step = x['close']/was['price'] if was['price'] else None
            out[x['symbol']] = dict(day=was['day'], change=round(100*(step-1), 1) if step and .5 < step < 2 else None)      # a larger step can be a split: no figure then
        return out

    # ---------------------------------------------------------------------------------------------------- swing
    def sales(self, b):
        """(do the sales grow? , the figures in words)"""
        m = (b or {}).get('figures') or {}
        y, q = m.get('sales3'), m.get('q_sales')
        if not _f(y) or not _f(q):
            return None, ''
        return y >= 10 and q > 0, f'sales {y:+.0f}% a year over 3 years, {q:+.0f}% in the last quarter'

    def today(self, r, q):
        """Today's price on an evening row: bought or stopped out since, by the same rule. The SL is raised on closing prices, in the evening."""
        px, hi, op = q.get('last_price'), q.get('day_high'), q.get('day_open')
        if not px:
            return r
        r = dict(r, price=px)
        if r['state'] == 'WAITING' and max(hi or px, px) > r['high']:
            if op and op > r['high']*(1+B.CHASE):
                return dict(r, state='GAPPED')
            entry = round(max(op or r['high'], r['high']), 2)
            stop = round(B.first_stop(entry, r['low'], B.PLAN['far']) or r['stop'], 2)
            risk = entry-stop
            r.update(state='IN TRADE', entry=entry, stop=stop, now_stop=stop, risk_pct=round(100*risk/entry, 1), entry_day='today', **{f'target{k}': round(entry+k*risk, 2) for k in (1, 2, 3)})
        elif r['state'] == 'WAITING' and px < r['low']:
            return dict(r, state='CANCELLED')
        if r['state'] == 'IN TRADE':
            r['gain'] = round(100*(px/r['entry']-1), 1)
            if px <= r['now_stop']:
                r.update(state='STOP', exit=px, net=round(r['gain']-B.COST, 2), day='today')
        return r

    def quotes(self, rows, now):
        items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', symbol=r['symbol']) for r in rows if r.get('id')]
        if items and self.broker is not None and monotonic()-self._quotes['at'] > 60:
            self._quotes['at'] = monotonic()
            try:
                got = self.broker.market_quotes(items[:500], now)
            except Exception:
                got = {}
            if got:
                self._quotes['data'] = got
            else:
                self._quotes['at'] -= 50                  # refused or empty: the last prices stay, and it is asked again in ten seconds
        return self._quotes['data']

    def swing(self):
        d, now = B.load(self.home), self.clock()
        base = dict(tab='swing', tested=SWING, rules=B.__doc__.split('\n\n')[1], trail=B.TRAILS[B.PLAN['trail']], hold=B.PLAN['hold'], days=B.PLAN['days'], wait=B.WAIT)
        if d is None:
            return dict(base, status='WAITING', rows=[], note='The bases are being worked out. This takes about a minute the first time, then it is done every evening.')
        book, unread, rows, done, slow = self.book.rows(), [], [], [], 0
        mine = []
        for r in d['rows']:
            good, text = self.sales(book.get(r['symbol']))
            if good is None:
                unread.append(r)
            elif good:
                mine.append(dict(r, sales=text, sector=(book[r['symbol']] or {}).get('industry')))
            else:
                slow += 1
        waiting = self.book.ask([r['symbol'] for r in unread if r['state'] in ('WAITING', 'IN TRADE')])
        quoted = self.live(now) and str(now.date()) > d['asof']
        prices = self.quotes([r for r in mine if r['state'] in ('WAITING', 'IN TRADE')], now) if quoted else {}
        fno = self.fno() or set()
        for r in mine:
            r = self.today(r, prices.get(str(r.get('id'))) or {}) if quoted else r
            r['fno'] = _norm(r['symbol']) in fno
            if r['state'] in ('WAITING', 'IN TRADE'):
                r['step'] = self.step(r)
                last = r.get('price') or r['close']
                r['away'] = round(100*(r['high']/last-1), 1) if r['state'] == 'WAITING' and last else None
                rows.append(r)
            elif r['state'] in ('STOP', 'TIME'):
                done.append({k: r.get(k) for k in ('symbol', 'state', 'entry', 'exit', 'net', 'day')})
        rows.sort(key=lambda r: (r['state'] != 'WAITING', r['away'] if r['away'] is not None else 0, -(r.get('rs') or 0)))
        return dict(base, status='OK', asof=d['asof'], live=quoted, rows=rows, done=done, slow=slow, unread=len(unread), waiting=waiting, reading=self.book.reading(), reading_note=self.book.note)

    def tick(self, now):
        """After each round of the app: says when a base is bought by the rule, when an SL is hit, and once an evening where the SL moved up."""
        if monotonic()-self._looked < 60:
            return
        self._looked = monotonic()
        d = B.load(self.home)
        if d is None:
            return
        if self.live(now) and str(now.date()) > d['asof']:
            day, was = now.date().isoformat(), {(r['symbol'], r['listed']): r for r in d['rows']}
            got = self.swing()
            for r in got['rows']:
                if r['state'] == 'IN TRADE' and r.get('entry_day') == 'today':
                    self.tell(f"my-rules:{r['symbol']}:{r['listed']}:bought", f"{r['symbol']} broke out of its base", f"Your swing rule: entry ₹{r['entry']:,.2f}, SL ₹{r['stop']:,.2f} ({r['risk_pct']:.1f}%), targets "
                              + ' / '.join(f"₹{r[f'target{k}']:,.2f}" for k in (1, 2, 3))+'. Watch only: the rule lost in the last test year. No order is placed.', 'Swing Trades')
            for r in got['done']:
                before = next((x for (s, _), x in was.items() if s == r['symbol'] and x['state'] == 'IN TRADE'), None)
                if r['day'] == 'today' and r['state'] == 'STOP' and before:
                    self.tell(f"my-rules:{r['symbol']}:{day}:stop", f"{r['symbol']}: SL of your swing rule hit", f"At ₹{r['exit']:,.2f}, entry was ₹{r['entry']:,.2f}: {r['net']:+.1f}% after costs. No order is placed.", 'Swing Trades')
        self._evening(d)

    def _evening(self, d):
        path, rows, book = self.home/'my_rules_stops.json', {}, self.book.rows()
        for r in d['rows']:
            if r['state'] == 'IN TRADE' and self.sales(book.get(r['symbol']))[0]:
                rows[r['symbol']] = r['now_stop']
        try:
            old = json.loads(path.read_text('utf-8'))
        except (OSError, ValueError):
            old = {}
        if old.get('asof') == d['asof']:
            return
        moved = [(s, x) for s, x in sorted(rows.items()) if s in old.get('stops', {}) and x > old['stops'][s]+.005]
        try:
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(asof=d['asof'], stops=rows)), 'utf-8')
            files.swap(tmp, path)
        except OSError:
            return
        if moved:
            self.tell(f"my-rules:stops:{d['asof']}", f"SL moved up on {len(moved)} share{'s' if len(moved) > 1 else ''} of your swing rules", ', '.join(f'{s} to ₹{x:,.2f}' for s, x in moved[:8])+('' if len(moved) <= 8 else f' and {len(moved)-8} more')+'.', 'Swing Trades')

    @staticmethod
    def step(r):
        """What the trailing rule asks for next, in one sentence."""
        if r['state'] == 'WAITING':
            return f"Buy only when it trades above ₹{r['high']:,.2f}. Then the SL is ₹{r['stop']:,.2f}, {r['risk_pct']:.1f}% away."
        risk = r['entry']-r['stop']
        n = round((r['now_stop']-r['entry'])/risk) if risk > 0 else -1            # -1: the first SL, 0: at the entry, 1: at target 1 ...
        goal = r['entry']+(n+2)*risk
        where = 'your entry' if n+1 == 0 else f'₹{r["entry"]+(n+1)*risk:,.2f}'
        return f"SL now ₹{r['now_stop']:,.2f}. When it has traded at ₹{goal:,.2f}, move the SL to {where} that evening."

    def tab(self, name):
        if name == 'swing':
            return self.swing()
        if name in ('positional', 'multibagger'):
            return self.invest(name)
        raise ValueError('Unknown tab')
