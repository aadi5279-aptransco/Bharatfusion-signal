"""The Technical Analysis tab on the server: one analysis per share at a time, reused for 60 seconds, each one saved with
its date, price and decision so it can be checked against what the price did later."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from insights.config import IST
from insights.technical import data as DA, report, results
from insights.technical.paper import PaperBook
from insights.technical.stock_paper import StockTickets
from insights.technical.strike_oi import StrikeOI

SYMBOL = re.compile(r'^[A-Z0-9][A-Z0-9&_ .-]{0,39}$')


QUICK = ('NIFTY', 'NIFTY 50', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'CRUDEOIL', 'CRUDE OIL')      # read in the background, so their report is kept


class TechnicalTab:
    def __init__(self, service, holidays=None):
        self.service = service
        self.holidays = holidays or (lambda: None)
        self.home = Path(service.root)/'technical'
        self._lock = threading.Lock()
        self._busy = {}
        self._cache = {}
        self.last = {}
        self.paper = PaperBook(service.root, service.broker, self._open_now, notify=self._tell)
        self.paper.resume()
        self.tickets = StockTickets(service, self.paper, self._open_now)
        self.strike = StrikeOI(service, self, self._open_now)

    def _tell(self, *message):
        centre = getattr(self.service, 'event_center', None)
        if centre is not None:
            centre.publish(*message)

    def _open_now(self, item, now):
        kind = item.get('kind')
        return DA.market_open(now, self.holidays(), dict(kind='commodity') if kind == 'commodity' else dict(segment='IDX_I'))

    def paper_open(self, symbol, style, now=None):
        """Paper-trade one lot on the option card of the latest analysis of `symbol` (index or Crude Oil)."""
        s = str(symbol or '').strip().upper()
        if style not in ('intraday', 'swing') or not SYMBOL.match(s):
            raise ValueError('Choose the intraday or swing option of an analysed index or Crude Oil.')
        with self._lock:
            hit = self._cache.get(s)
        if not hit:
            raise ValueError(f'Analyse {s} first, then press Paper trade on its option card.')
        return self.paper.open(hit[1], style, now)

    def strike_paper(self, index, strike, expiry=None, now=None):
        """Paper-trade one lot of the side the strike reading chose; a fresh reading is taken first."""
        with self.strike.lock:
            self.strike.cache.clear()
        r = self.strike.analyse(index, strike, expiry, now)
        if not r.get('card'):
            raise ValueError(r.get('gate') or 'The reading says wait now, so there is no side to paper trade.')
        if not r['card'].get('lot'):
            raise ValueError('The lot size of this contract is not loaded yet; try again in a minute.')
        if not (r['card'].get('levels') or {}).get('stop'):
            raise ValueError('The stop could not be worked out from the option chart just now; try again in a minute.')
        return self.paper.open(r, 'intraday', now)

    def expiry_paper(self, name, expiry=None, now=None, six=False):
        """Paper-trade one lot of the expiry tool's BUY CE / BUY PE card, after a fresh read (insights/expiry). six: the candidate of the six engines."""
        r = self.service.expiry.analyse(name, expiry or None, now, refresh=True)
        c = r.get('card') or {}
        if six:
            x = r.get('intel') or {}
            if x.get('candidate') not in ('CE', 'PE'):
                raise ValueError('The Expiry tool says NO TRADE now: '+((x.get('gates') or [x.get('reason') or 'no candidate'])[0]))
            o, lv = x['contract'], x['levels']
            c = dict(signal='BUY '+x['candidate'], option=dict(type=x['candidate'], symbol=o.get('symbol'), strike=o['strike'], security_id=o.get('sid'), lot=o.get('lot')), levels=lv)
        if not str(c.get('signal', '')).startswith('BUY'):
            raise ValueError('The expiry tool says NO TRADE now, so there is nothing to paper trade.')
        o, lv = c.get('option') or {}, c.get('levels') or {}
        if not o.get('lot'):
            raise ValueError('The lot size of this contract is not loaded yet; try again in a minute.')
        segment = 'MCX_COMM' if r['kind'] == 'commodity' else 'BSE_FNO' if r.get('exchange') == 'BSE' else 'NSE_FNO'
        card = dict(style='intraday', side=o['type'], contract=o.get('symbol'), strike=o.get('strike'), expiry=r['expiry'],
                    security_id=o.get('security_id'), segment=segment, exchange=r.get('exchange'), kind=r['kind'], lot=o['lot'],
                    levels=dict(entry=lv.get('entry'), stop=lv.get('stop'), targets=lv.get('targets')), underlying=r['name'],
                    underlying_stop=lv.get('underlying_stop'), status='Confirmed', square_off=self._square_off(r['kind'], now))
        report_ = dict(built=r['built'], symbol=r['name'], options=[card], underlying_id=r.get('underlying_id'),
                       underlying_segment=r.get('underlying_segment'))
        return self.paper.open(report_, 'intraday', now)

    def call_paper(self, name, now=None):
        """Paper-trade one lot of the open steady call of Index Options, with its own stop and targets (insights/expiry/live.py)."""
        now = (now or datetime.now(IST)).astimezone(IST)
        desk = self.service.expiry.desk
        c = next((x for x in desk._today(str(name or '').upper(), now) if x['status'] == 'OPEN'), None)
        if not c:
            raise ValueError('There is no open call on this index now.')
        if c['stage'] or c['half']:
            raise ValueError('This call has already reached SL1 or a target; wait for the next one.')
        item = desk._item(c['name'], now)[0]
        card = dict(style='intraday', side=c['side'], contract=c['contract'], strike=c['strike'], expiry=c['expiry'], security_id=c['security_id'], segment=c['segment'], exchange=c['exchange'],
                    kind=c['kind'], lot=c['lot'], levels=dict(entry=c['entry'], stop=c['sl1'], targets=c['targets']), underlying=c['name'], underlying_stop=c['underlying']['sl2'], status='Confirmed',
                    square_off=self._square_off(c['kind'], now))
        return self.paper.open(dict(built=now.isoformat(), symbol=c['name'], options=[card], underlying_id=str(item['id']), underlying_segment=item['segment']), 'intraday', now)

    @staticmethod
    def _square_off(kind, now):
        if kind != 'commodity':
            return '15:15'
        m = DA.mcx_close((now or datetime.now(IST)).astimezone(IST).date())-15
        return f'{m//60:02d}:{m % 60:02d}'

    def paper_close(self, trade_id, now=None):
        if not re.match(r'^[0-9a-f]{10}$', str(trade_id or '')):
            raise ValueError('No open paper trade with that id.')
        return self.paper.close(trade_id, now)

    def _path(self, *parts):
        p = self.home.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def analyse(self, symbol, refresh=False, now=None):
        s = str(symbol or '').strip().upper()
        if not SYMBOL.match(s):
            raise ValueError('Enter an NSE symbol such as RELIANCE, an index such as NIFTY, or CRUDEOIL.')
        with self._lock:
            hit = self._cache.get(s)
            if hit and not refresh and time.monotonic()-hit[0] < 60:
                return hit[1]
            gate = self._busy.setdefault(s, threading.Lock())
        with gate:                                        # Two clicks on one share fetch its candles once.
            with self._lock:
                hit = self._cache.get(s)
                if hit and time.monotonic()-hit[0] < 5:
                    return hit[1]
            out = report.run(self.service, s, now, self.holidays())
            out['tested'] = results.TESTED
            with self._lock:
                self._cache = {k: v for k, v in self._cache.items() if time.monotonic()-v[0] < 600}
                self._cache[out['symbol']] = self._cache[s] = (time.monotonic(), out)
                if s in QUICK:
                    self.last[s] = self.last[out['symbol']] = out
            self._save(out)
            return out

    def kept(self, symbol, now=None):
        """The last report of an index or Crude Oil, which the strike reading has made in the background, or None when it is too old."""
        from insights.ready import usable
        with self._lock:
            r = self.last.get(str(symbol or '').strip().upper())
        now = (now or datetime.now(IST)).astimezone(IST)
        age = usable(r.get('built'), r.get('market'), self._open_now(dict(kind='commodity' if 'CRUDE' in r['symbol'].upper() else 'index'), now), now, 600) if r else None
        return None if age is None else dict(r, kept=age)

    def _save(self, r):
        if not r.get('timeframes') and not (r.get('overview') or {}).get('available'):
            return                                        # no candles were read (Dhan down): keep the last good saved report
        try:
            self._path('reports', f"{r['symbol']}.json").write_text(json.dumps(r, ensure_ascii=False), 'utf-8')
            path = self._path('journal.json')
            with self._lock:
                try:
                    rows = json.loads(path.read_text('utf-8'))
                except (OSError, ValueError):
                    rows = []
                d = r.get('decision') or {}
                ov = r.get('overview') or {}
                rows = [x for x in rows if not (x['symbol'] == r['symbol'] and x['day'] == ov.get('session'))]
                rows.append(dict(symbol=r['symbol'], name=r.get('name'), day=ov.get('session'), built=r.get('built'), price=ov.get('price'),
                                 decision=d.get('primary'), classification=d.get('classification'), zone=d.get('zone'),
                                 direction=ov.get('direction')))
                path.write_text(json.dumps(rows[-300:], ensure_ascii=False), 'utf-8')
        except OSError:
            pass                                          # Saving is a convenience; the analysis is still returned.

    def saved(self):
        try:
            rows = json.loads(self._path('journal.json').read_text('utf-8'))
        except (OSError, ValueError):
            rows = []
        return dict(rows=list(reversed(rows))[:40], tested=results.TESTED, now=datetime.now(IST).isoformat(timespec='seconds'))
