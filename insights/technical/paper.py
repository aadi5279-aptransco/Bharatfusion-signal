"""Paper trades of one lot on the option cards of the Technical Analysis tab, with live profit and loss.

Nothing here places an order. A paper trade is opened from the latest analysis kept on the server (never from prices
sent by the screen), filled at the live ask (the last price when no ask is quoted), and followed with one Dhan quote
request for all open trades every 10 seconds while one is open. It is closed at the live bid, by these rules:

  * the premium falls to the stop, or the underlying trades beyond the plan's underlying stop;
  * the premium reaches target 1: the stop moves to the entry; target 2: the stop moves to target 1; target 3: exit;
  * intraday trades at the square-off time (15:15, or 15 minutes before MCX closes); swing trades at that time on
    expiry day; the person can also close a trade at any time.

One lot cannot be split, so the plan's thirds at T1/T2/T3 become a stop that steps up behind each target.

When nobody looked for over two minutes (the app was closed, or Dhan did not answer), the one-minute candles of the option
and of its underlying are followed first, so a stop, a target or the square-off ends the trade at its own time and price and
not at the price of the next start. A finished trade leaves the table of open trades at once and goes to the past trades;
for ten minutes one line tells how it ended.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from insights.config import IST
from insights.data_layer.transport import first, quick
from insights.technical import option_math as OM

TICK_SECONDS = 10
FRESH_SECONDS = 600            # An analysis older than this must be refreshed before a paper trade is opened.
KEEP_CLOSED = 300
GAP_SECONDS = 120              # Not seen for longer than this: the candles of the time in between are followed first.
GAP_TRIES = 3
RECENT_SECONDS = 600           # How long the line about the last finished trade stays.
MINUTE = timedelta(minutes=1)


def _f(v):
    try:
        v = float(v)
        return v if v == v and v > 0 else None
    except (TypeError, ValueError):
        return None


def quotes(broker, wanted):
    """{(segment, id): dict(last, bid, ask, traded)} for (segment, id) pairs in one Dhan request; {} on failure."""
    wire = getattr(broker, 'transport', None)
    if wire is None or not wanted or not getattr(broker, 'configured', lambda: True)():
        return {}
    body = {}
    for seg, sid in set(wanted):
        try:
            body.setdefault(seg, []).append(int(sid))
        except (TypeError, ValueError):
            continue
    try:
        data = (wire.request('POST', '/marketfeed/quote', body) or {}).get('data') or {}
    except Exception:
        return {}
    out = {}
    for seg, rows in data.items():
        if not isinstance(rows, dict):
            continue
        for sid, q in rows.items():
            if not isinstance(q, dict):
                continue
            depth = q.get('depth') or {}

            def top(side):
                return next((_f(x.get('price')) for x in depth.get(side) or [] if _f(x.get('price'))), None)
            out[seg, str(sid)] = dict(last=_f(q.get('last_price')), bid=top('buy'), ask=top('sell'),
                                      traded=q.get('last_trade_time'))
    return out


def _minutes(hhmm):
    h, m = str(hhmm or '15:15').split(':')
    return int(h)*60+int(m)


def _when(s):
    return datetime.fromisoformat(s).astimezone(IST)


def due(t):
    """When the trade must be over: the square-off time of its day, or of the expiry day for a swing trade."""
    day = _when(t['opened']).date() if t['style'] == 'intraday' else datetime.fromisoformat(t['expiry']).date()
    m = _minutes(t['square_off'])
    return datetime(day.year, day.month, day.day, m//60, m % 60, tzinfo=IST)


class PaperBook:
    def __init__(self, root, broker, is_open=lambda item, now: True, clock=None, background=True, notify=None):
        self.path = Path(root)/'technical'/'paper_options.json'
        self.broker = broker
        self.is_open = is_open
        self.clock = clock or (lambda: datetime.now(IST))
        self.background = background
        self.lock = threading.RLock()
        self.thread = None
        self.last_tick = 0.
        self.error = None
        self.notify = notify           # (uid, title, text, tab) when a trade ends by its rules
        self.misses = {}
        try:
            self.trades = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            self.trades = []

    # -------------------------------------------------------------- files

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            open_ = [t for t in self.trades if t['status'] == 'open']
            closed = [t for t in self.trades if t['status'] != 'open'][-KEEP_CLOSED:]
            self.trades = closed+open_
            tmp.write_text(json.dumps(self.trades, ensure_ascii=False), 'utf-8')
            tmp.replace(self.path)
        except OSError:
            pass

    # -------------------------------------------------------------- open and close

    def open(self, report, style, now=None):
        """Open one lot on the option card for `style` of a saved analysis. Raises ValueError with a reason."""
        now = (now or self.clock()).astimezone(IST)
        built = report.get('built')
        try:
            age = (now-datetime.fromisoformat(built).astimezone(IST)).total_seconds() if built else None
        except ValueError:
            age = None
        if age is None or age > FRESH_SECONDS:
            raise ValueError('This analysis is more than 10 minutes old; press Refresh first.')
        card = next((c for c in report.get('options') or [] if c.get('style') == style), None)
        lv = (card or {}).get('levels')
        if not card or not card.get('side') or not lv or not card.get('security_id'):
            raise ValueError('There is no option to paper trade for this plan.')
        under = dict(id=report.get('underlying_id'), segment=report.get('underlying_segment'))
        if not self.is_open(dict(kind=card.get('kind'), segment=under['segment']), now):
            raise ValueError('Paper trades open only while the market is open.')
        with self.lock:
            if any(t['status'] == 'open' and t['security_id'] == card['security_id'] and t['style'] == style for t in self.trades):
                raise ValueError('A paper trade on this contract is already open.')
        q = quotes(self.broker, [(card['segment'], card['security_id'])]+([(under['segment'], under['id'])] if under['id'] else []))
        oq = q.get((card['segment'], str(card['security_id']))) or {}
        fill = oq.get('ask') or oq.get('last')
        if not fill:
            raise ValueError('Dhan returned no live price for this option; try again in a moment.')
        stop, targets = lv['stop'], list(lv['targets'])
        if fill <= stop:
            raise ValueError(f'The premium {fill:.2f} is already at or below the stop {stop:.2f}.')
        if targets and fill >= targets[0]:
            raise ValueError(f'The premium {fill:.2f} is already past target 1 ({targets[0]:.2f}); the move has happened.')
        spread = (oq['ask']-oq['bid']) if oq.get('ask') and oq.get('bid') else None
        lot = int(card.get('lot') or 1)
        uq = q.get((under['segment'], str(under['id']))) or {}
        trade = dict(id=uuid.uuid4().hex[:10], status='open', opened=now.isoformat(timespec='seconds'), symbol=report.get('symbol'),
                     style=style, contract=card['contract'], side=card['side'], strike=card.get('strike'), expiry=card.get('expiry'),
                     security_id=str(card['security_id']), segment=card['segment'], exchange=card.get('exchange', 'NSE'),
                     kind=card.get('kind'), lot=lot, entry=round(fill, 2), planned_entry=lv['entry'], first_stop=stop, stop=stop,
                     targets=targets, stage=0, cost=OM.round_cost(fill, lot, card.get('exchange', 'NSE'), spread),
                     underlying=card.get('underlying'), underlying_id=under['id'], underlying_segment=under['segment'],
                     underlying_entry=uq.get('last'), underlying_stop=card.get('underlying_stop'),
                     underlying_side=1 if card['side'] == 'CE' else -1, plan_status=card.get('status'),
                     square_off=card.get('square_off') or '15:15', last=fill, bid=oq.get('bid'), ask=oq.get('ask'),
                     underlying_last=uq.get('last'), quoted_at=now.isoformat(timespec='seconds'), best=fill, worst=fill,
                     events=[dict(at=now.isoformat(timespec='seconds'), text=f'Paper BUY 1 lot ({lot}) at {fill:.2f}')])
        with self.lock:
            self.trades.append(trade)
            self._save()
        self._start()
        return self.view(now, tick=False)

    def close(self, trade_id, now=None, reason='Closed by you'):
        now = (now or self.clock()).astimezone(IST)
        with self.lock:
            t = next((x for x in self.trades if x['id'] == trade_id), None)
            if not t or t['status'] != 'open':
                raise ValueError('No open paper trade with that id.')
        q = quotes(self.broker, [(t['segment'], t['security_id'])]).get((t['segment'], t['security_id'])) or {}
        with self.lock:
            self._mark(t, q, now)
            self._exit(t, now, reason)
            self._save()
        return self.view(now, tick=False)

    # -------------------------------------------------------------- following

    def _mark(self, t, q, now):
        if q.get('last') or q.get('bid'):
            t.update(last=q.get('last') or t['last'], bid=q.get('bid'), ask=q.get('ask'), quoted_at=now.isoformat(timespec='seconds'))
        px = self._exit_price(t)
        t['best'], t['worst'] = max(t['best'], px), min(t['worst'], px)

    @staticmethod
    def _exit_price(t):
        return t.get('bid') or t.get('last') or t['entry']

    def _exit(self, t, now, reason, price=None):
        px = round(price or self._exit_price(t), 2)
        gross = (px-t['entry'])*t['lot']
        t.update(status='closed', exit=px, closed=now.isoformat(timespec='seconds'), exit_reason=reason,
                 pnl=round(gross, 0), pnl_net=round(gross-t['cost'], 0))
        t['events'].append(dict(at=now.isoformat(timespec='seconds'), text=f'Paper SELL at {px:.2f}: {reason}'))
        self.misses.pop(t['id'], None)
        if self.notify and reason != 'Closed by you':
            try:
                self.notify(f"paper:{t['id']}:closed", f"Paper trade closed: {t['contract']}",
                            f"{reason}, sold at ₹{px:,.2f} ({now:%d %b %H:%M}). Result ₹{t['pnl_net']:+,.0f} after costs. Ready for a new paper trade. No order was placed.",
                            'Index Options' if t.get('kind') in ('index', 'commodity') else 'F&O Stocks')
            except Exception:                      # A message must never stop the book.
                pass

    def _step(self, t, k, at, px):
        """Target k+1 (not the last one) is reached: the stop moves up behind it."""
        t['stage'] = k+1
        t['stop'] = t['entry'] if k == 0 else t['targets'][k-1]
        t['events'].append(dict(at=at.isoformat(timespec='seconds'), text=f'Target {k+1} reached at {px:.2f}; stop moved to {t["stop"]:.2f}'))

    def _rules(self, t, now):
        """Apply the stop, targets and time exits to one open trade."""
        px = self._exit_price(t)
        tg = t['targets']
        for k in range(t['stage'], len(tg)):
            if px < tg[k]:
                break
            if k == len(tg)-1:
                return self._exit(t, now, f'Target {k+1} reached')
            self._step(t, k, now, px)
        if px <= t['stop']:
            return self._exit(t, now, 'Stop-loss hit' if t['stage'] == 0 else 'Trailing stop hit')
        u, us = t.get('underlying_last'), t.get('underlying_stop')
        if t['stage'] == 0 and u and us and (u-us)*t['underlying_side'] <= 0:
            return self._exit(t, now, f"{t['underlying']} crossed its stop {us:,.2f}")
        if now >= due(t):
            return self._exit(t, now, self._time_reason(t))

    @staticmethod
    def _time_reason(t):
        return 'Square-off time' if t['style'] == 'intraday' else 'Expiry day square-off'

    # -------------------------------------------------------------- the time nobody looked

    def _candles(self, t, now, whole=True):
        """One-minute candles since the trade was last seen: [(start, open, high, low, close, underlying high, underlying low)].
        None when Dhan did not answer. With `whole` the candles of the underlying must be there too."""
        seen, end = _when(t['quoted_at']), min(now, due(t)+MINUTE)
        kind = t.get('kind')
        item = dict(id=t['security_id'], segment=t['segment'], symbol=t['contract'], kind='option',
                    instrument='OPTFUT' if kind == 'commodity' else 'OPTIDX' if kind == 'index' else 'OPTSTK')
        ask = dict(minutes=1, lookback_days=max(1, (end.date()-seen.date()).days+1))
        try:
            f = self.broker.history(item, end, **ask)
        except Exception:
            return None
        u, seg = None, t.get('underlying_segment')
        if t.get('underlying_id') and t.get('underlying_stop') and t['stage'] == 0:
            try:
                u = self.broker.history(dict(id=str(t['underlying_id']), segment=seg, symbol=t.get('underlying'),
                                             instrument={'IDX_I': 'INDEX', 'MCX_COMM': 'FUTCOM'}.get(seg, 'EQUITY'),
                                             kind={'IDX_I': 'index', 'MCX_COMM': 'commodity'}.get(seg, 'stock')), end, **ask)
            except Exception:
                if whole:
                    return None
        side = {} if u is None else {k: (float(h), float(l)) for k, h, l in zip(u.index, u.high, u.low)}
        return [(k.to_pydatetime(), float(o), float(h), float(l), float(c), *side.get(k, (None, None)))
                for k, o, h, l, c in zip(f.index, f.open, f.high, f.low, f.close) if k >= seen]

    def _replay(self, t, rows, now):
        """Follow the trade through candles. In one candle the stop counts before a target, because the order inside it is unknown."""
        end, tg, us = due(t), t['targets'], t.get('underlying_stop')
        for at, o, h, l, c, uh, ul in rows:
            if at >= end:
                break
            then = at+MINUTE
            if l <= t['stop']:
                return self._exit(t, then, 'Stop-loss hit' if t['stage'] == 0 else 'Trailing stop hit', min(o, t['stop']))
            far = ul if t['underlying_side'] > 0 else uh
            if t['stage'] == 0 and us and far and (far-us)*t['underlying_side'] <= 0:
                return self._exit(t, then, f"{t['underlying']} crossed its stop {us:,.2f}", c)
            for k in range(t['stage'], len(tg)):
                if h < tg[k]:
                    break
                if k == len(tg)-1:
                    return self._exit(t, then, f'Target {k+1} reached', max(o, tg[k]))
                self._step(t, k, then, tg[k])
            if c <= t['stop']:
                return self._exit(t, then, 'Trailing stop hit', t['stop'])
            t.update(last=c, bid=None, ask=None, quoted_at=then.isoformat(timespec='seconds'), best=max(t['best'], h), worst=min(t['worst'], l))
        if now >= end:
            seen = _when(t['quoted_at'])
            old = (end-seen).total_seconds() > GAP_SECONDS
            self._exit(t, end, self._time_reason(t)+(f', last price seen {seen:%d %b %H:%M}' if old else ''))

    def tick(self, now=None, force=False):
        """Fetch quotes for every open trade (at most once per TICK_SECONDS unless forced) and apply the rules."""
        now = (now or self.clock()).astimezone(IST)
        with self.lock:
            # A swing trade is not asked for at night; a trade that should be over is always looked at.
            live = [t for t in self.trades if t['status'] == 'open' and (now >= due(t) or self._running(t, now))]
            if not live or (not force and time.monotonic()-self.last_tick < TICK_SECONDS-.5):
                return
            self.last_tick = time.monotonic()
        unseen = [t for t in live if (now-_when(t['quoted_at'])).total_seconds() > GAP_SECONDS and hasattr(self.broker, 'history')]
        found = {t['id']: self._candles(t, now, self.misses.get(t['id'], 0) < GAP_TRIES-1) for t in unseen}
        wanted = {(t['segment'], t['security_id']) for t in live}
        wanted |= {(t['underlying_segment'], str(t['underlying_id'])) for t in live if t.get('underlying_id')}
        q = quotes(self.broker, sorted(wanted))
        with self.lock:
            self.error = None if q else 'No live quote from Dhan just now; the last prices are shown.'
            for t in live:
                if t['status'] != 'open':
                    continue
                if t['id'] in found:
                    rows, n = found[t['id']], self.misses.get(t['id'], 0)+1
                    if rows is None and n < GAP_TRIES:
                        self.misses[t['id']] = n       # Asked again in the next round; its last seen price stays until then.
                        continue
                    self.misses.pop(t['id'], None)
                    self._replay(t, rows or [], now)
                    if t['status'] != 'open':
                        continue
                self._mark(t, q.get((t['segment'], t['security_id'])) or {}, now)
                uq = q.get((t.get('underlying_segment'), str(t.get('underlying_id')))) or {}
                if uq.get('last'):
                    t['underlying_last'] = uq['last']
                if q or not self._running(t, now):
                    self._rules(t, now)
            self._save()

    def _running(self, t, now):
        return self.is_open(dict(kind=t.get('kind'), segment=t.get('underlying_segment')), now)

    def _start(self):
        if not self.background or (self.thread and self.thread.is_alive()):
            return

        def loop():
            first()                                # An open trade does not wait behind the share scans at Dhan.
            quick()
            while True:
                with self.lock:
                    if not any(t['status'] == 'open' for t in self.trades):
                        return
                try:
                    self.tick()
                except Exception as exc:          # Following must never stop the app.
                    self.error = f'Following paused: {type(exc).__name__}'
                time.sleep(TICK_SECONDS)
        self.thread = threading.Thread(target=loop, name='technical-paper', daemon=True)
        self.thread.start()

    def resume(self):
        """Called at start-up: keep following trades left open when the app stopped."""
        self._start()

    # -------------------------------------------------------------- screen

    def view(self, now=None, tick=True):
        now = (now or self.clock()).astimezone(IST)
        if tick and not (self.thread and self.thread.is_alive()):       # The thread reads the prices; the page does not wait for Dhan.
            try:
                if self.background and any(t['status'] == 'open' for t in self.trades):
                    self._start()
                else:
                    self.tick(now)
            except Exception:
                self.error = 'Live prices could not be read just now.'
        with self.lock:
            rows = []
            for t in reversed(self.trades):
                r = dict(t)
                if t['status'] == 'open':
                    px = self._exit_price(t)
                    gross = (px-t['entry'])*t['lot']
                    r.update(mark=px, pnl=round(gross, 0), pnl_net=round(gross-t['cost'], 0),
                             pnl_pct=round(100*(px/t['entry']-1), 1))
                else:
                    r['pnl_pct'] = round(100*(t['exit']/t['entry']-1), 1)
                rows.append(r)
            open_ = [r for r in rows if r['status'] == 'open']
            closed = [r for r in rows if r['status'] != 'open']
            today = now.date().isoformat()
            done_today = [r for r in closed if (r.get('closed') or '')[:10] == today]
            last = max(closed, key=lambda r: r.get('closed') or '', default=None)
            if last and not (0 <= (now-_when(last['closed'])).total_seconds() < RECENT_SECONDS and not any(r['opened'] > last['closed'] for r in rows)):
                last = None
            return dict(open=open_, closed=closed[:60], recent=last, now=now.isoformat(timespec='seconds'), error=self.error,
                        totals=dict(open_net=sum(r['pnl_net'] for r in open_), today_net=sum(r['pnl_net'] for r in done_today),
                                    closed_net=sum(r['pnl_net'] for r in closed), closed=len(closed),
                                    won=sum(1 for r in closed if r['pnl_net'] > 0)),
                        rules='Paper only: no order is placed. Filled at the live ask, closed at the live bid, one lot. Stop steps to the '
                              'entry at T1 and to T1 at T2; exit at T3, at the stop, when the underlying crosses its stop, or at square-off, '
                              'also when the app was closed then. '
                              'Profit and loss is after estimated brokerage, taxes and the bid-ask gap.')
