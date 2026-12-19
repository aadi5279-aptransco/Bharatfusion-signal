"""Sector-led intraday lists: the sectors moving up and the shares to buy in them, the sectors falling and the shares to
sell in them. A layer on top of the Intraday tab; it changes no existing list.

Input is the quote round the huge-volume footprint scanner already makes every 2 minutes for the 300 most traded shares
(insights/smart_money/footprints.py), so the lists cost no extra quote requests. Shares are grouped by their NIFTY 500
industry. A sector is moving up when its median share is ahead of the median of all shares by RULE['margin'] and at least
RULE['breadth'] of its shares are up (falling: the mirror image). In each of the two strongest (weakest) sectors, the
shares that lead it, trade on the right side of the day's VWAP with RULE['rvol'] times their usual volume are kept; the
best few are then checked on completed five-minute candles (Smart Money Concepts: opening-range break, the last break of
structure, and the nearest fair value gap or order block as a pullback entry). That costs one candle request per
checked share, at most CHECK shares every 5 minutes.

Levels follow the back-test in insights/sector_flow_study.py: enter near the price, stop beyond the VWAP (0.35% to 1.5%
away), target 2R, out at 15:15. RESULT holds what that test measured; the lists are watch-only when it lost money.
"""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from insights.config import IST
from insights.technical import plan as PL, smc, ta

# Chosen on EARLIER (Jan 2024 - Nov 2025) in insights/sector_flow_study.py and written down before LATER was read once.
RULE = dict(start=600, margin=.006, breadth=.75, rvol=1.5, orb=False, target_r=2.)
RESULT = dict(
    buy=dict(watch_only=True, earlier='+0.06%', later='-0.03%', trades=(552, 328), won=(34, 33),
             text='BUY list, tested at 10:00 on 120 F&O shares after 0.1% costs: +0.06% a trade on Jan 2024 - Nov 2025 (552 trades) '
                  'and -0.03% on Dec 2025 - Dec 2026 (328 trades, 33% won). It lost on the later period: WATCH-ONLY.'),
    sell=dict(watch_only=False, earlier='+0.06%', later='+0.08%', trades=(321, 214), won=(40, 36),
              text='SELL list, same test: +0.06% a trade on Jan 2024 - Nov 2025 (321 trades) and +0.08% on Dec 2025 - Dec 2026 '
                   '(214 trades, 36% won). Positive in both periods, but each 95% range includes zero: a lead, not proven.'),
    note='Measured: enter at 10:00 at the next candle, stop beyond the VWAP, hold to 15:15 (no target). Of 384 versions '
         'compared on the earlier period none was dependably profitable, so the simplest rule for both sides was kept. '
         'Lists made after 10:00 use the same rule but were not tested at those times.')
DAY_FILE = 'sector_flow_day.json'
TOP_SECTORS, PER_SECTOR, CHECK, MIN_MEMBERS = 2, 3, 8, 4
KEEP_SECONDS = 120
LAST_ENTRY = 14*60+30


def industry_map(root):
    try:
        raw = json.loads((Path(root)/'nifty500_constituents.json').read_text('utf-8'))['csv']
        return {r['Symbol'].upper(): r['Industry'] for r in csv.DictReader(io.StringIO(raw)) if r.get('Industry')}
    except (OSError, ValueError, KeyError):
        return {}


def _f(v):
    try:
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def sectors(rows, industry, rule=RULE):
    """The sector table and, for each side, the sectors that pass, from quote rows (change in %, vs previous close)."""
    ok = [r for r in rows if _f(r.get('change')) is not None and industry.get(str(r.get('symbol', '')).upper())]
    if len(ok) < 40:
        return [], [], []
    mkt = float(np.median([r['change'] for r in ok]))
    groups = {}
    for r in ok:
        groups.setdefault(industry[str(r['symbol']).upper()], []).append(r)
    table = []
    for name, m in groups.items():
        if len(m) < MIN_MEMBERS:
            continue
        ch = [r['change'] for r in m]
        med = float(np.median(ch))
        rv = [r['rvol'] for r in m if _f(r.get('rvol'))]
        table.append(dict(sector=name, members=len(m), change=round(med, 2), vs_market=round(med-mkt, 2),
                          breadth=round(100*float(np.mean([c > 0 for c in ch]))), rvol=round(float(np.median(rv)), 2) if rv else None,
                          up=sum(c > 0 for c in ch), down=sum(c < 0 for c in ch)))
    table.sort(key=lambda t: -t['vs_market'])
    rising = [t for t in table if t['vs_market'] >= 100*rule['margin'] and t['breadth'] >= 100*rule['breadth']]
    falling = [t for t in reversed(table) if t['vs_market'] <= -100*rule['margin'] and t['breadth'] <= 100*(1-rule['breadth'])]
    for t in table:
        t['market'] = round(mkt, 2)
        t['state'] = state(t, rising, falling)
    # Only the two strongest (weakest) sectors give shares to trade, as in the back-test; every passing sector is labelled.
    return table, rising[:TOP_SECTORS], falling[:TOP_SECTORS]


def state(t, rising, falling):
    """Moving up / Falling pass the tested rule. Strong / Weak need the lead over the market AND most shares agreeing;
    a sector ahead of a falling market with most of its shares down is only In line, not Strong."""
    if t in rising:
        return 'Moving up'
    if t in falling:
        return 'Falling'
    if t['vs_market'] > 0 and t['breadth'] >= 50:
        return 'Strong'
    if t['vs_market'] < 0 and t['breadth'] <= 50:
        return 'Weak'
    return 'In line'


def candidates(rows, industry, sector, side, rule=RULE):
    """Shares of `sector` that lead it in the direction `side`, above (below) VWAP with enough volume."""
    m = [r for r in rows if industry.get(str(r.get('symbol', '')).upper()) == sector['sector'] and _f(r.get('change')) is not None]
    out = []
    for r in m:
        p, vw, rv = _f(r.get('price')), _f(r.get('quote_vwap')), _f(r.get('rvol'))
        if not p or not vw or (r['change']-sector['change'])*side < 0 or (p-vw)*side <= 0 or (rv or 0) < rule['rvol']:
            continue
        out.append(r)
    out.sort(key=lambda r: -side*r['change'])
    return out[:PER_SECTOR]


def levels(price, vwap, side, rule=RULE):
    """Entry near the price; stop beyond the VWAP with 0.1% room (0.35% to 1.5% away); targets 1R, 2R, 3R. None when too wide."""
    risk = max(abs(price-vwap)+.001*price, .0035*price)
    if risk > .015*price or (price-vwap)*side <= 0:
        return None
    stop = price-side*risk
    return dict(entry=round(price, 2), stop=round(stop, 2), target1=round(price+side*risk, 2), target2=round(price+side*rule['target_r']*risk, 2),
                target3=round(price+side*3*risk, 2), risk_pct=round(100*risk/price, 2))


def confirm(f, side):
    """SMC check on completed five-minute candles of today: opening-range break, the last break of structure, and the
    nearest fair value gap or order block on the trade's side as a pullback entry."""
    today = f[[t.date() == f.index[-1].date() for t in f.index]]
    if len(today) < 7:
        return dict(ok=False, checks=[dict(name='Enough five-minute candles today', ok=False)])
    x = ta.features(f, intraday=True)
    s = smc.analyse(x, 5, 2)
    orh, orl = float(today.high.iloc[:6].max()), float(today.low.iloc[:6].min())
    last = float(today.close.iloc[-1])
    orb = last > orh if side > 0 else last < orl
    ev = [e for e in (s.get('internal_events') or [])+(s.get('events') or []) if e.get('t', 0) >= len(x)-len(today)]
    bos = bool(ev) and max(ev, key=lambda e: e.get('t', 0))['dir'] == side
    zone = None
    for z in (s.get('fvgs') or [])+(s.get('blocks') or []):
        if z.get('side', z.get('dir')) == side and z.get('valid', True) and (last-float(z['high' if side > 0 else 'low']))*side >= 0:
            if zone is None or abs(last-(z['low']+z['high'])/2) < abs(last-(zone['low']+zone['high'])/2):
                zone = z
    checks = [dict(name=f'Broke the 09:15-09:45 range {"high" if side > 0 else "low"} ({orh if side > 0 else orl:.2f})', ok=orb),
              dict(name='Last five-minute break of structure is ' + ('up' if side > 0 else 'down'), ok=bos)]
    out = dict(ok=orb and bos, checks=checks, opening_high=round(orh, 2), opening_low=round(orl, 2),
               trend={1: 'up', -1: 'down'}.get(s.get('trend'), 'sideways'))
    if zone:
        out['pullback'] = dict(name=zone.get('type') or zone.get('name') or 'zone', low=round(float(zone['low']), 2), high=round(float(zone['high']), 2))
    return out


class SectorFlow:
    def __init__(self, service, prints, is_open=lambda now: True):
        self.service = service
        self.prints = prints              # footprints scanner with everything()
        self.is_open = is_open
        self.lock = threading.Lock()
        self._kept = None
        self._checked = {}

    def _candles(self, sym, sid, now):
        hit = self._checked.get(sym)
        if hit and time.monotonic()-hit[0] < 300:
            return hit[1]
        item = dict(segment='NSE_EQ', id=sid, kind='stock', instrument='EQUITY', symbol=sym)
        try:
            f = self.service.broker.history(item, now, minutes=5, lookback_days=4)
        except Exception:
            f = None
        self._checked[sym] = (time.monotonic(), f)
        return f

    def snapshot(self, now=None):
        now = (now or datetime.now(IST)).astimezone(IST)
        with self.lock:
            if self._kept and time.monotonic()-self._kept[0] < KEEP_SECONDS:
                return self._kept[1]
        out = self.build(now)
        with self.lock:
            self._kept = (time.monotonic(), out)
        return out

    def build(self, now):
        base = dict(rule=dict(RULE), result=RESULT, built=now.isoformat(timespec='seconds'))
        got = self.prints.everything() if self.prints else None
        if not got or got.get('day') != str(now.date()):
            return dict(base, status='WAITING', message='Waiting for the first quote round of the day (every 2 minutes from 09:20).',
                        sectors=[], buy=[], sell=[])
        minute = now.hour*60+now.minute
        rows, industry = got['rows'], industry_map(self.service.root)
        table, up, down = sectors(rows, industry)
        base.update(sectors=table, up=[t['sector'] for t in up], down=[t['sector'] for t in down], checked=got['checked'],
                    market=table[0]['market'] if table else None, universe=len(rows))
        if minute < RULE['start']:
            return dict(base, status='EARLY', message=f'Sectors are shown now; buy and sell lists start at {RULE["start"]//60:02d}:{RULE["start"] % 60:02d}, '
                                                      'when the first hour has shown which sectors lead.', buy=[], sell=[])
        lists, budget = {}, CHECK
        for side, chosen in ((1, up), (-1, down)):
            picks = []
            for sec in chosen:
                for r in candidates(rows, industry, sec, side):
                    lv = levels(r['price'], r['quote_vwap'], side)
                    if not lv:
                        continue
                    pick = dict(symbol=r['symbol'], sector=sec['sector'], side='BUY' if side > 0 else 'SELL', price=r['price'],
                                change=r['change'], vs_sector=round(r['change']-sec['change'], 2), vwap=r['quote_vwap'],
                                rvol=r['rvol'], **lv, state='WATCH')
                    if budget > 0:
                        budget -= 1
                        f = self._candles(r['symbol'], r['id'], now)
                        c = confirm(f, side) if f is not None and len(f) else None
                        if c:
                            pick.update(smc=c, state='SMC CONFIRMED' if c['ok'] else 'SMC NOT YET')
                    if minute >= LAST_ENTRY:
                        pick['state'] = 'LATE'
                    pick['why'] = (f"{sec['sector']} is {'up' if side > 0 else 'down'} {abs(sec['change']):.2f}% "
                                   f"({sec['vs_market']:+.2f}% against the market, {sec['breadth']}% of its shares up); "
                                   f"{r['symbol']} {'leads' if side > 0 else 'trails'} it at {r['change']:+.2f}% with {r['rvol']}x usual volume, "
                                   f"{'above' if side > 0 else 'below'} VWAP {r['quote_vwap']}")
                    picks.append(pick)
            lists['buy' if side > 0 else 'sell'] = picks
        msg = None
        if not up and not down:
            msg = 'No sector is clearly ahead of or behind the market right now; no lists.'
        ten = self._ten(now, minute, lists, {r['symbol']: r for r in rows})
        return dict(base, status='LIVE' if self.is_open(now) else 'CLOSED', message=msg, ten=ten, **lists)

    # The lists of the tested moment (the first build from 10:00, before 10:15), followed until 15:15 with the quote rounds.
    def _ten(self, now, minute, lists, prices):
        path = Path(self.service.root)/'sector_flow'/DAY_FILE
        try:
            day = json.loads(path.read_text('utf-8'))
        except (OSError, ValueError):
            day = {}
        if day.get('day') != str(now.date()):
            day = dict(day=str(now.date()), picks=None)
        if day['picks'] is None and RULE['start'] <= minute < RULE['start']+15:
            day['picks'] = [dict(p, taken=now.isoformat(timespec='minutes'), state='IN TRADE', last=p['price']) for p in lists.get('buy', [])+lists.get('sell', [])]
        for p in day['picks'] or []:
            if p['state'] != 'IN TRADE':
                continue
            q = prices.get(p['symbol']) or {}
            px = _f(q.get('price'))
            if px:
                p['last'] = px
            side = 1 if p['side'] == 'BUY' else -1
            if (p['last']-p['stop'])*side <= 0:
                p.update(state='STOP', exit=p['stop'])
            elif minute >= 15*60+15:
                p.update(state='CLOSED 15:15', exit=p['last'])
            p['move'] = round(100*side*((p.get('exit') or p['last'])/p['entry']-1), 2)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(day), 'utf-8')
        except OSError:
            pass
        return day['picks']
