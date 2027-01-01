"""The expiry engine: reads Dhan (read-only), analyses one underlying, keeps snapshots, refreshes on NSE and MCX hours,
raises alerts and ranks the F&O stocks. No order is ever placed.

Per underlying, one analysis costs about eight Dhan reads: the candles (1, 5, 15, 60 minutes and daily; the broker keeps
intraday candles for three minutes), the future's five-minute candles with OI, one option chain (Dhan allows one every
three seconds; the broker keeps it 30 seconds) and the expiry list (kept an hour). The background worker reads the five
indices every five minutes on NSE hours (two minutes after the app's own five-minute scans), Crude Oil every five
minutes on MCX hours, the F&O stock futures in one quote read every ten minutes and the chains of the strongest eight
stocks every fifteen.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from insights.config import IST
from insights.data_layer.transport import first
from insights.expiry import agree as AG, buildup as BU, history as HI, intel as IN
from insights.expiry import entry_check as EC, stops as ST
from insights.expiry import traps as TR
from insights.expiry import chain as CH, diverge as DIV, futures as FU, price as PR, radar as RD, setup as SU
from insights.expiry.store import Store
from insights.technical import data as DA, options as OPT
from insights.technical.report import clean, resolve

log = logging.getLogger(__name__)
INDICES = ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX')
COMMODITIES = {'CRUDEOIL': 100, 'CRUDEOILM': 10}         # lot in barrels (Dhan's file says 1 for crude options)
VIX = dict(id='21', segment='IDX_I', instrument='INDEX', kind='volatility', symbol='India VIX')
MAX_OI_CHANGE = 60.                                       # % in a day: more means the two readings are of different contracts
KEEP = 45                                                 # seconds an analysis is reused
NOTE = ('Research from read-only Dhan market data, not investment advice. Institutional activity is inferred from public '
        'price, volume and open interest; it does not prove who traded. No order is placed by this app.')


def _norm(s):
    return ''.join(c for c in str(s or '').upper() if c.isalnum())


def mcx_item(now, root, expiry=None, master=None):
    """The MCX future behind `root` options (CRUDEOIL or CRUDEOILM): the first future expiring on or after the options."""
    if master is None:
        import data as legacy
        master = getattr(legacy, '_MASTER', None)
    if master is None or not len(master):
        return None, 'The contract list is still loading; try again in a minute.'
    oil = master[(master.UNDERLYING_SYMBOL == root) & (master.EXCH_ID == 'MCX') & master.INSTRUMENT.isin(['OPTFUT', 'FUTCOM'])]
    ends = oil.SM_EXPIRY_DATE.astype(str).str[:10]
    options = sorted(e for e in ends[oil.INSTRUMENT == 'OPTFUT'].unique() if e >= now.date().isoformat())
    if not options:
        return None, f'No {root} options are listed in today\'s Dhan contract list.'
    first = expiry or options[0]
    fut = oil[(oil.INSTRUMENT == 'FUTCOM') & (ends >= first)].assign(end=ends).sort_values('end')
    if not len(fut):
        return None, f'No {root} future is listed for the {first} options.'
    row = fut.iloc[0]
    return dict(id=str(row.SECURITY_ID).removesuffix('.0'), segment='MCX_COMM', instrument='FUTCOM', symbol=root, ticker=root,
                kind='commodity', expiry=row.end), None


def years_left(expiry, close_minute, now):
    end = datetime.fromisoformat(expiry).replace(hour=close_minute//60, minute=close_minute % 60, tzinfo=IST)
    return max((end-now).total_seconds(), 600)/(365*86400)


class ExpiryEngine:
    def __init__(self, service, holidays=None, clock=None):
        self.service = service
        self.holidays = holidays or (lambda: None)
        self.clock = clock or (lambda: datetime.now(IST))
        self.store = Store(service.root)
        self.lock = threading.Lock()
        self.cache = {}
        self._inputs, self._inputs_lock = {}, threading.Lock()
        self._reading_missing, self._missing_at = False, -1e9
        self.futures_rows = {}                           # every F&O future's build-up of the last read, by plain symbol
        self._tables = {}                                # index -> its last option chain, to give index levels as option prices
        self.latest = {}
        self.nearest = {}                 # as latest, but never an expiry somebody picked by hand
        self._asked, self._why = {}, {}   # the AI Chart Reader's questions: when a read was started, why it failed
        self.agreed, self._agreeing = {}, set()          # index -> what all the tools say together (agree.py)
        self.stocks = dict(status='Waiting for the first NSE scan', bullish=[], bearish=[], deep=[], updated_at=None)
        self._gates = {}
        self._stop = threading.Event()
        self._thread = None
        self._done = set()
        self._seeded = False
        from insights.expiry.breadth import Breadth
        from insights.expiry.risk import Risk
        self.breadth = Breadth(service.root, lambda: getattr(service, '_quote_round', lambda: None)())
        self.risk = Risk(service.root, lambda: list(getattr(getattr(getattr(service, 'technical', None), 'paper', None), 'trades', ())), self.clock)
        self._events = (-1e9, [])
        from insights.expiry.live import Desk
        self.desk = Desk(self)                           # the 30-second prices and the steady calls of Index Options

    # ------------------------------------------------------------------ resolving
    def resolve(self, name, now, expiry=None):
        """(item for candles and chain, kind, display name, exchange, future item or None, lot or None)."""
        key = _norm(name)
        if not key or len(key) > 30:
            raise ValueError('Enter an index (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX), an F&O stock or CRUDEOIL.')
        from insights.service import _norm as snorm
        if key in COMMODITIES or key == 'CRUDE':
            root = 'CRUDEOIL' if key == 'CRUDE' else key
            self.service.instruments()
            item, why = mcx_item(now, root, expiry)
            if item is None:
                raise ValueError(why)
            return item, 'commodity', root, 'MCX', item, COMMODITIES[root]
        item = resolve(self.service, name, now, snorm)
        if item.get('segment') == 'IDX_I':
            opt = OPT.underlying(item, 'index', snorm)
            if opt is None:
                raise ValueError(f"{name.upper()} has no listed options. Indices with options: {', '.join(INDICES)}.")
            try:
                fut = self.service.broker.index_future(item, now)
            except Exception:
                fut = None
            return item, 'index', opt, 'BSE' if opt == 'SENSEX' else 'NSE', fut, None
        if item.get('kind') != 'stock' or not item.get('future') or not item.get('options'):
            raise ValueError(f'{name.upper()} is not in NSE F&O today, so it has no options to analyse.')
        disp = str(item.get('ticker') or '').strip() or str(item['future'].get('symbol', '')).split('-')[0] or item['symbol']
        return item, 'share', disp.upper(), 'NSE', item['future'], None

    def expiries(self, item, kind, now):
        got = sorted({str(x)[:10] for x in self.service.broker.expiry_list(item) if str(x)[:10] >= now.date().isoformat()})
        if not got:
            raise ValueError('Dhan lists no current option expiry for this underlying.')
        return got

    def _lot(self, item, kind, sid, expiry, strike, side, fixed):
        if fixed:
            return fixed
        if kind == 'share':
            for o in item.get('options') or []:
                if str(o.get('id')) == str(sid) or (o.get('expiry') == expiry and abs(float(o.get('strike', 0))-strike) < 1e-6 and o.get('side') == side):
                    return int(o['lot'])
        try:
            import data as legacy
            master = getattr(legacy, '_MASTER', None)
        except Exception:
            master = None
        got = OPT.lot_size([master], item, sid, expiry, strike, side)
        if not got and master is None:
            got = OPT.lot_size([OPT.saved_master(self.service.root)], item, sid, expiry, strike, side)
        return got

    # ------------------------------------------------------------------ one analysis
    def analyse(self, name, expiry=None, now=None, refresh=False, alert=False):
        now = (now or self.clock()).astimezone(IST)
        ck = (_norm(name), expiry or '')
        with self.lock:
            hit = self.cache.get(ck)
            if hit and not refresh and time.monotonic()-hit[0] < KEEP:
                return hit[1]
            gate = self._gates.setdefault(ck, threading.Lock())
        with gate:
            with self.lock:
                hit = self.cache.get(ck)
                if hit and time.monotonic()-hit[0] < 5:
                    return hit[1]
            out = self._analyse(name, expiry, now)
            with self.lock:
                self.cache = {k: v for k, v in self.cache.items() if time.monotonic()-v[0] < 900}
                self.cache[ck] = (time.monotonic(), out)
                if out.get('ok'):
                    self.latest[out['name']] = out
                    if not expiry:
                        self.nearest[out['name']] = out
        if alert and out.get('ok'):
            self._alerts(out, now)
        return out

    def _analyse(self, name, expiry, now):
        t0 = time.monotonic()
        broker = self.service.broker
        item, kind, disp, exchange, fut_item, fixed_lot = self.resolve(name, now, expiry)
        exps = self.expiries(item, kind, now)
        open_m, close_m = DA.hours(item, now.date())
        if expiry and expiry not in exps:
            raise ValueError(f"{expiry} is not a listed expiry for {disp}. Listed: {', '.join(exps[:6])}.")
        if not expiry:
            expiry = exps[0]
            # After 15:00 on expiry day (NSE) the next expiry is the one that can still be traded tomorrow.
            if expiry == now.date().isoformat() and len(exps) > 1 and kind != 'commodity' and now.hour*60+now.minute >= 15*60:
                expiry = exps[1]
        if kind == 'commodity' and expiry != item.get('expiry'):
            item2, _ = mcx_item(now, disp, expiry)
            item = fut_item = item2 or item
        live = DA.market_open(now, self.holidays(), dict(kind='commodity') if kind == 'commodity' else dict(segment='IDX_I'))
        began, ended = (now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()+60*m for m in (open_m, close_m+5))      # only readings of the session are compared
        notes = []
        raw, why, forming, fetched = DA.frames(broker, item, now)
        t1 = time.monotonic()
        if any('429' in str(x) for x in why.values()):
            self.desk.rest()
        f_fut = None
        if fut_item:
            try:
                f_fut = broker.history(fut_item, now, minutes=5, lookback_days=6, oi=True)
            except Exception as exc:
                notes.append(f'Futures candles with OI unavailable ({type(exc).__name__}).')
        vol_raw = None
        if kind == 'index' and f_fut is not None and len(f_fut):
            base = f_fut[['open', 'high', 'low', 'close', 'volume']]
            vol_raw = {'5m': base, '15m': DA.bucket(base, 15, now, open_m, close_m)}
        P = PR.analyse(raw, vol_raw, now, open_m, kind == 'index')
        # Option chain
        chain_note = None
        ch = dict(table=dict(rows=[]))
        opt_spot = None
        years = years_left(expiry, DA.mcx_close(datetime.fromisoformat(expiry).date()) if kind == 'commodity' else 15*60+30, now)
        try:
            craw = broker.option_chain(item, expiry)
            rows = OPT.chain_rows(craw)
            opt_spot = CH.pos((craw or {}).get('last_price'))
        except Exception as exc:
            rows = {}
            chain_note = f'The option chain could not be read from Dhan ({type(exc).__name__}); showing DATA UNAVAILABLE.'
        candle_spot = P.get('price')
        spot = candle_spot
        if kind == 'index' and opt_spot and candle_spot and abs(opt_spot/candle_spot-1) < .03 and live:
            spot = opt_spot                                       # The chain carries the live index price.
        if kind == 'share' and opt_spot and candle_spot and abs(opt_spot/candle_spot-1) < .05 and live:
            spot = opt_spot
        # Crude options follow the future analysed here (the first one expiring on or after them); Dhan's chain can quote
        # another month's price as its underlying, so the future's own price is used and the chain's IV and greeks are
        # worked out again from the premiums when the two disagree by more than 0.5%.
        opt_under = spot
        basis = 0.
        trust = True
        if opt_spot and spot and abs(opt_spot/spot-1) > .005 and kind != 'index':
            trust = False
            notes.append(f'Dhan\'s chain quotes the underlying at {opt_spot:,.2f} against {spot:,.2f} on the candles; IV and greeks were '
                         'worked out again from the option premiums.')
        snap_first = prev = None
        flows = {}
        built = dict(available=False, reason='No option chain to read.')
        if rows and opt_under:
            tab = CH.table(rows, opt_under, years, trust)
            atm = CH.atm_view(tab, opt_under, years)
            walls = CH.walls(tab['rows'], opt_under, tab['step'])
            pc = CH.pcr(tab['rows'], tab['atm'], tab['step'])
            ch = dict(table=tab, walls=walls, pcr=pc, max_pain=CH.max_pain(tab['rows']), bias=CH.bias(tab['rows'], tab['atm'], tab['step']),
                      atm=atm, gamma=CH.gamma(tab, opt_under, years), unusual=CH.unusual(tab['rows'], tab['atm'], tab['step']),
                      pinning=CH.pinning(tab, opt_under, years*365), sensitivity=CH.sensitivity(tab, opt_under))
            compact = CH.compact(tab)
            day = now.date().isoformat()
            snap_first = self.store.first(disp, expiry, day, began, ended)
            prev = self.store.previous(disp, expiry, now.timestamp())
            if prev and prev.get('day') == day:
                flows = CH.snapshot_change(compact, prev['rows'])
            if snap_first:
                s0, r0 = CH.snapshot_walls(snap_first['rows'], snap_first['spot'] or opt_under)
                s1, r1 = (walls.get('support') or {}).get('strike'), (walls.get('resistance') or {}).get('strike')
                mg = dict(support_from=s0, support_to=s1, resistance_from=r0, resistance_to=r1,
                          support_shift=(s1-s0) if s0 and s1 else None, resistance_shift=(r1-r0) if r0 and r1 else None,
                          since=datetime.fromtimestamp(snap_first['ts'], IST).strftime('%H:%M'))
                parts = []
                if mg['support_shift']:
                    parts.append(f"put support moved {'up' if mg['support_shift'] > 0 else 'down'} {s0:g} -> {s1:g}")
                if mg['resistance_shift']:
                    parts.append(f"call resistance moved {'up' if mg['resistance_shift'] > 0 else 'down'} {r0:g} -> {r1:g}")
                mg['text'] = ('Since ' + mg['since'] + ': ' + '; '.join(parts)) if parts else f"Walls unchanged since {mg['since']}"
                if snap_first.get('pcr') and pc.get('oi'):
                    mg['pcr_from'] = snap_first['pcr']
                ch['migration'] = mg
                if snap_first.get('iv') and atm.get('iv'):
                    ch['iv_change'] = round(100*(atm['iv']/snap_first['iv']-1), 1)
            if not self._seeded:
                self._seed_iv()
            ch['iv_rank'] = self.store.iv_rank(disp, atm.get('iv'), day)
            if live or now.hour*60+now.minute >= close_m:
                self.store.record_iv(disp, day, atm.get('iv'))
            self.store.save(disp, expiry, now.timestamp(), day, opt_under, tab['atm'], atm.get('straddle'), atm.get('iv'), pc.get('oi'),
                            (walls.get('support') or {}).get('strike'), (walls.get('resistance') or {}).get('strike'), compact)
            try:                                         # which side is built, the walls and the plan (buildup.py)
                old = self.store.hour_ago(disp, expiry, day, now.timestamp(), since=began)
                built = BU.guide(tab, walls, opt_under, compact, old['rows'] if old else None,
                                 datetime.fromtimestamp(old['ts'], IST).strftime('%H:%M') if old else None,
                                 expiry_day=bool(exps) and exps[0] == day, live=live,
                                 # The stop and target limits were set on NIFTY (IV about 12): crude moves more, so they widen with its IV.
                                 scale=min(4., max(1., (atm.get('iv') or 30.)/12.)) if kind == 'commodity' else 1.)
                for p in built.get('plans') or []:       # the same plan as option prices, at the strike nearest to its entry
                    p['levels'] = self._option_levels(tab, p['option'], p['entry'], p['stop'], [p['target']], opt_under, years, 1, exchange)
            except Exception:
                log.exception('call/put buildup failed for %s', disp)
                built = dict(available=False, reason='The buildup could not be worked out from this chain.')
        elif not chain_note:
            chain_note = 'The option chain came back empty.'
        if chain_note:
            ch['reason'] = chain_note
            notes.append(chain_note)
        t2 = time.monotonic()
        fut = FU.read(f_fut, kind, spot) if f_fut is not None else dict(available=False, reason='No futures contract or candles.')
        V = (P.get('frames') or {}).get('V') if P.get('available') else None
        div_rows = DIV.table(P['frames']['A'], V, fut, ch.get('bias'), kind == 'index') if P.get('available') else []
        radar = RD.scan(P, fut, ch, V) if P.get('available') else []
        first_info = dict(straddle=snap_first['straddle'], spot=snap_first['spot'], time=datetime.fromtimestamp(snap_first['ts'], IST).strftime('%H:%M')) if snap_first else None
        trap = RD.traps(P, fut, ch, flows, first_info) if P.get('available') else {}
        xtraps = []
        if P.get('available'):
            try:                                         # the trap check must never stop the rest of the analysis
                w_ = ch.get('walls') or {}
                vol5 = (V or {}).get('5m', {}).get('f') if kind == 'index' else P['frames']['A']['5m']['f']
                xtraps = TR.find(P['frames']['A']['5m']['f'], now, levels=P.get('levels'), vol=vol5,
                                 walls=dict(call=(w_.get('resistance') or {}).get('strike'), put=(w_.get('support') or {}).get('strike')),
                                 straddle=(ch.get('atm') or {}).get('straddle'), first=first_info, open_=open_m)
            except Exception:
                log.exception('expiry-day trap check failed for %s', disp)
                xtraps = [dict(rule='Trap check unavailable', side=0, at=None,
                               text='the trap check could not run on this data, so expiry-day traps were not checked')]
        fresh_candles = True
        if live and P.get('available'):
            age = (now-datetime.fromisoformat(P['asof'])).total_seconds()
            fresh_candles = age <= 15*60
        atm_row = next((r for r in ch['table'].get('rows', []) if r['strike'] == ch['table'].get('atm')), None)
        data = dict(chain_fresh=bool(ch['table'].get('rows')), candles_fresh=P.get('available', False) and fresh_candles,
                    futures_oi=bool(fut.get('available') and fut['day'].get('oi_pct') is not None),
                    greeks=bool(atm_row and atm_row['ce'].get('delta') is not None))
        lot = None
        if atm_row:
            leg = atm_row['ce']
            lot = self._lot(item, kind, leg.get('sid'), expiry, atm_row['strike'], 'CE', fixed_lot)
        for p in built.get('plans') or []:
            if p.get('levels') and lot:
                p['levels'] = self._option_levels(ch['table'], p['option'], p['entry'], p['stop'], [p['target']], opt_under, years, lot, exchange)
        if ch['table'].get('rows') and opt_under and kind != 'share':
            self._tables[disp] = dict(tab=ch['table'], spot=opt_under, expiry=expiry, years=years, lot=lot or 1, exchange=exchange, built=now)
        ctx = dict(now=now, spot=spot and round(spot, 2), opt_spot=opt_under, basis=basis, expiry=expiry, years=years, lot=lot,
                   exchange=exchange, live=live, days_left=years*365, kind=kind, expiry_traps=xtraps,
                   expiry_day=bool(exps) and exps[0] == now.date().isoformat())     # the underlying expires today
        card = SU.decide(disp, kind, P, fut, ch, radar, trap, div_rows, data, ctx)
        if card.get('option', {}).get('strike') is not None and card['option'].get('strike') != (atm_row or {}).get('strike'):
            o = card['option']
            card['option']['lot'] = self._lot(item, kind, o.get('security_id'), expiry, o['strike'], o['type'], fixed_lot) or lot
        if not lot:
            notes.append('The lot size could not be read yet; rupees per lot use 1 unit until the contract list loads.')
        if ctx['expiry_day']:
            notes.append(SU.EXPIRY_DAY_NOTE)
        entry = dict(available=False, reason='Candles or option prices unavailable.')
        if P.get('available') and ch['table'].get('rows'):
            try:                                         # the seven checks before an entry (entry_check.py)
                if kind == 'index':
                    flow, vix = self.market_inputs(now)
                elif kind == 'share':                    # the share's own volume footprint (fno_movers.py)
                    movers = getattr(self.service, 'movers', None)
                    flow, vix = movers.footprint(disp) if movers else None, None
                else:
                    flow, vix = dict(score=None, reason='NSE reports FII and PRO for its index contracts only'), None
                entry = EC.check(P, ch, fut, div_rows, radar, built, flow, vix, ctx, trap)
            except Exception:
                log.exception('entry check failed for %s', disp)
                entry = dict(available=False, reason='The entry check could not be worked out on this data.')
        day_ = now.date().isoformat()
        intel = self._intel(P, ch, fut, radar, trap, xtraps, built, V, dict(ctx, name=disp, expiries=exps, data=data, close=close_m, past=self.store.day_of(disp, expiry, day_, began, ended)))
        if intel.get('available'):
            intel['key_levels'] = IN.key_levels(P, raw, now, self.store.last_expiry(disp, day_))
        out = dict(ok=True, name=disp, kind=kind, exchange=exchange, expiry=expiry, expiries=exps[:8], intel=intel, built=now.isoformat(timespec='seconds'),
                   market='LIVE' if live else 'CLOSED', spot=ctx['spot'], option_underlying=opt_under and round(opt_under, 2),
                   futures=fut, card=card, data=data, notes=notes, disclaimer=NOTE,
                   underlying_id=str(item.get('id') or ''), underlying_segment=item.get('segment'),
                   price=self._price_out(P), chain=self._chain_out(ch, flows, opt_under), radar=radar, traps=trap,
                   divergences=div_rows, lot=lot, missing=why, buildup=built, entry_check=entry,
                   timing=dict(candles=round(t1-t0, 1), chain=round(t2-t1, 1), total=round(time.monotonic()-t0, 1)))
        out = clean(out)
        if card.get('signal', '').startswith('BUY') and live:
            self._issue(out, now)
        self._keep_reading(out, now)
        return out

    def _event_soon(self, now):
        """Text of an economic event from 45 minutes before to 15 minutes after it, from the app's calendar (and the user's own entries), or None."""
        if time.monotonic()-self._events[0] > 300:
            try:
                self._events = (time.monotonic(), self.service.event_center.snapshot()['events'])
            except Exception:
                self._events = (time.monotonic(), [])
        for x in self._events[1]:
            left = x['at']-now.timestamp()
            if -900 <= left <= 2700 and (x.get('source') == 'User schedule' or x.get('tag') in ('Rates / inflation', 'Growth / policy')):
                return f"Event at {datetime.fromtimestamp(x['at'], IST):%H:%M}: {x['title'][:80]}. No new entry from 45 minutes before to 15 minutes after it"
        return None

    def _intel(self, P, ch, fut, radar, trap, xtraps, built, V, ctx):
        """The six engines of the user's guide (intel.py) on what was read, with breadth, VIX, the calendar and the risk limits."""
        now, kind, name = ctx['now'], ctx['kind'], ctx['name']
        try:
            vix = None
            if kind != 'commodity':
                vix = self.market_inputs(now)[1] if kind == 'index' else self._inputs.get('vix')
                vix = vix and dict(vix, text=f"India VIX {vix['value']} ({vix['change']:+.1f}%)")
            vol = (V or {}).get('5m', {}).get('f') if kind == 'index' else P['frames']['A']['5m']['f'] if P.get('available') else None
            risk = self.risk.state(now)
            got = IN.read(P, ch, fut, radar, trap, xtraps, built, dict(ctx, vol=vol, breadth=self.breadth.read(name, kind), vix=vix,
                                                                     event=self._event_soon(now), risk_gates=risk['gates']))
            lv = got.get('levels')
            if lv:
                best = got['scores'][got['side']]
                got['size'] = self.risk.lots(lv['entry'], lv.get('sl1') or lv['stop'], ctx.get('lot'), lv.get('cost_per_lot') or 0., half=IN.CANDIDATE <= best < IN.STRONG)
            got['risk'] = risk
            if got.get('available') and got['contract'].get('strike') is not None:
                got['contract']['symbol'] = SU._symbol(name, ctx['expiry'], got['contract'], got['side'])
            return IN.settle(got, None)
        except Exception:
            log.exception('the six engines failed for %s', name)
            return dict(available=False, reason='The six engines could not be worked out on this data.')

    def _keep_reading(self, out, now):
        """Every reading of the live market is kept for the timeline and the replay; a new candidate goes into the live record."""
        x = out.get('intel') or {}
        if not x.get('available') or out['market'] != 'LIVE':
            return
        day, lv, c = now.date().isoformat(), x.get('levels') or {}, x['contract']
        self.store.save_read(out['name'], out['expiry'], now.timestamp(), day, out['spot'], dict(ce=x['scores']['CE'], pe=x['scores']['PE'], steps_ce=x['steps']['CE'], steps_pe=x['steps']['PE'], decision=x['candidate'] or 'NO TRADE',
                             regime=x['regime']['name'], gates=x['gates'][:3], traps=[f"{t['name']}: {t['seen']}"[:200] for t in x['traps'][:4]]))
        if x['candidate']:                                   # with the plan's answer at that moment, so the record shows both
            sid = hashlib.sha1(f"six|{out['name']}|{day}|{x['side']}|{c['strike']}|{lv.get('trigger')}".encode()).hexdigest()[:12]
            self.store.add_signal(sid, out['name'], day, now.timestamp(), dict(rule='six', confirmed=x['decision'] != 'NO TRADE', name=out['name'], expiry=out['expiry'], side=x['side'], strike=c['strike'], score=x['scores'][x['side']], entry=lv.get('entry'),
                                  stop=lv.get('sl1') or lv.get('stop'), targets=lv.get('targets'), trigger=lv.get('trigger'), regime=x['regime']['name'], spot=out['spot'], expiry_day=x['expiry_day'], hour=now.hour, kind=out['kind']))

    def history(self, name, day=None, expiry=None):
        """The timeline of today or the replay of a kept day for one underlying."""
        now, key = self.clock().astimezone(IST), _norm(name)
        key = 'CRUDEOIL' if key == 'CRUDE' else key
        days = self.store.read_days(key)
        today = now.date().isoformat()
        day = day or (days[0][0] if days else today)
        expiry = expiry or next((e for d, e, _ in days if d == day), None)
        open_m, close_m = DA.hours(dict(kind='commodity') if key in COMMODITIES else {}, datetime.fromisoformat(day).date())
        start = datetime.fromisoformat(day).replace(tzinfo=IST).timestamp()
        snaps, reads = (self.store.day_of(key, expiry, day, start+60*open_m, start+60*close_m+300), self.store.reads(key, expiry, day)) if expiry else ([], [])
        return dict(name=key, day=day, today=today, expiry=expiry, days=[dict(day=d, expiry=e, readings=n) for d, e, n in days][:40], timeline=HI.timeline(snaps, reads), replay=HI.replay(snaps, reads), disclaimer=NOTE)

    @staticmethod
    def short(r):
        """The six engines in one line, for the lists of F&O Stocks."""
        x = (r or {}).get('intel') or {}
        if not x.get('available'):
            return None
        return dict(decision=x['decision'], candidate=x['candidate'], side=x['side'], score=x['scores'][x['side']], other=min(x['scores'].values()), band=x['band'], steps=x['steps'][x['side']], regime=x['regime']['name'],
                    gate=(x['gates'] or [None])[0], symbol=x['contract'].get('symbol'), built=r['built'])

    def candidates(self, stocks=False):
        """The best three readings of the indices and Crude Oil, or of the F&O shares, by the six engines; NO TRADE is an answer."""
        now, out = self.clock().astimezone(IST), []
        for name, r in list(self.latest.items() if stocks else self.nearest.items()):
            x = r.get('intel') or {}
            if (r['kind'] == 'share') != stocks or not x.get('available') or str(r['built'])[:10] != now.date().isoformat() and not stocks:
                continue
            age = (now-datetime.fromisoformat(r['built'])).total_seconds()
            if r['market'] == 'LIVE' and age > 1800:
                continue
            lv, c = x.get('levels') or {}, x['contract']
            out.append(dict(name=r['name'], built=r['built'], market=r['market'], decision=x['decision'], candidate=x['candidate'], side=x['side'], band=x['band'], score=x['scores'][x['side']], other=min(x['scores'].values()), steps=x['steps'][x['side']],
                            need=x['need'], regime=x['regime']['name'], gate=(x['gates'] or [None])[0], symbol=c.get('symbol'), strike=c.get('strike'), entry=lv.get('entry'), sl1=lv.get('sl1') or lv.get('stop'), sl2=lv.get('sl2'),
                            targets=lv.get('targets'), spot=r['spot'], expiry=r['expiry'], lot=c.get('lot')))
        out.sort(key=lambda x: (x['decision'] == 'NO TRADE', x['candidate'] is None, -x['score'], -x['steps']))
        return dict(rows=out[:3], read=len(out), trades=sum(x['decision'] != 'NO TRADE' for x in out), need=dict(score=IN.CANDIDATE, steps=IN.CORE_NEED), result=IN.RESULT, now=now.isoformat(timespec='seconds'), disclaimer=NOTE)

    @staticmethod
    def _price_out(P):
        if not P.get('available'):
            return dict(available=False, reason=P.get('reason'))
        keep = ('available', 'price', 'asof', 'htf', 'htf_word', 'exec', 'exec_word', 'conflict', 'smc5', 'smc15', 'levels', 'liquidity',
                'breakouts', 'vwap', 'volume_source')
        out = {k: P.get(k) for k in keep}
        out['regimes'] = {t: P['regimes'][t] for t in PR.TFS if t in P['regimes']}
        return out

    @staticmethod
    def _chain_out(ch, flows, spot):
        tab = ch.get('table') or {}
        if not tab.get('rows'):
            return dict(available=False, reason=ch.get('reason'))
        heat = []
        for r in CH.near(tab['rows'], tab['atm'], tab['step'], 10):
            fc, fp = flows.get(r['strike'], (None, None))
            row = dict(strike=r['strike'])
            for s, f in (('ce', fc), ('pe', fp)):
                l = r[s]
                row[s] = dict(oi=l.get('oi'), oi_chg=l.get('oi_chg'), oi_chg_pct=l.get('oi_chg_pct'), ltp=l.get('ltp'), chg_pct=l.get('chg_pct'),
                              iv=l.get('iv'), vol=l.get('vol'), delta=l.get('delta'), gamma=l.get('gamma'), theta=l.get('theta'), vega=l.get('vega'),
                              bid=l.get('bid'), ask=l.get('ask'), bid_qty=l.get('bid_qty'), ask_qty=l.get('ask_qty'), spread_pct=l.get('spread_pct'),
                              position=l.get('position'), flow=f)
            heat.append(row)
        return dict(available=True, atm=tab['atm'], step=tab['step'], forward=tab['forward'] and round(tab['forward'], 2), spot=spot,
                    pcr=ch.get('pcr'), max_pain=ch.get('max_pain'), walls=ch.get('walls'), bias=ch.get('bias'), atm_view=ch.get('atm'),
                    gamma=ch.get('gamma'), unusual=ch.get('unusual'), pinning=ch.get('pinning'), migration=ch.get('migration'),
                    iv_rank=ch.get('iv_rank'), iv_change=ch.get('iv_change'), sensitivity=ch.get('sensitivity'), heatmap=heat,
                    flows_since=bool(flows))

    # ------------------------------------------------------------------ signals and alerts
    def _issue(self, out, now):
        c = out['card']
        lv = c.get('levels') or {}
        key = f"{out['name']}|{now.date()}|{c['side']}|{c['option'].get('strike')}|{c.get('trigger')}"
        sid = hashlib.sha1(key.encode()).hexdigest()[:12]
        self.store.add_signal(sid, out['name'], now.date().isoformat(), now.timestamp(),
                              dict(name=out['name'], expiry=out['expiry'], side=c['side'], strike=c['option'].get('strike'), score=c['score'],
                                   entry=lv.get('entry'), stop=lv.get('stop'), targets=lv.get('targets'), trigger=c.get('trigger'),
                                   spot=out['spot'], expiry_day=out['expiry'] == now.date().isoformat(), hour=now.hour, kind=out['kind']))

    def reconcile(self, now=None):
        """Check open signals against the premiums in later snapshots (five-minute samples, so touches between them are missed)."""
        now = (now or self.clock()).astimezone(IST)
        for sid, u, ts, card in self.store.open_signals():
            side = 'ce' if card['side'] == 'CE' else 'pe'
            idx = 3 if side == 'ce' else 4
            path = self.store.path_of(u, card['expiry'], ts+1)
            result = None
            for t, spot, rows in path:
                row = next((r for r in rows if r[0] == card['strike']), None)
                p = row[idx] if row else None
                if p is None or card.get('entry') is None:
                    continue
                if p <= card['stop']:
                    result = dict(exit=p, why='stop', at=t)
                    break
                tg = card.get('targets') or []
                if len(tg) > 1 and p >= tg[1]:
                    result = dict(exit=p, why='target 2', at=t)
                    break
            day_end = datetime.fromisoformat(datetime.fromtimestamp(ts, IST).date().isoformat()).replace(hour=15, minute=15, tzinfo=IST)
            if result is None and card.get('kind') != 'commodity' and now >= day_end and path:
                last = [r for t, s, rows in path if t <= day_end.timestamp() for r in rows if r[0] == card['strike']]
                if last:
                    result = dict(exit=last[-1][idx], why='square-off 15:15', at=day_end.timestamp())
            if result and result['exit'] is not None and card.get('entry'):
                result['pct'] = round(100*(result['exit']/card['entry']-1), 2)
                self.store.close_signal(sid, result)

    def performance(self):
        """The live record of issued signals: the old nine-part card, and under 'six' the candidates of the six engines."""
        every = self.store.signals(400)
        out = self._record([r for r in every if r['card'].get('rule') != 'six'])
        out['six'] = dict(self._record([r for r in every if r['card'].get('rule') == 'six']), study=IN.RESULT)
        return self._studies(out)

    @staticmethod
    def _record(rows):
        """Win rate, averages, drawdown and groups of one rule's signals (gross of costs, five-minute samples)."""
        done = [r for r in rows if r['outcome']]
        out = dict(issued=len(rows), closed=len(done), open=len(rows)-len(done), rows=rows[:40])
        if done:
            pct = [r['outcome']['pct'] for r in done]
            wins = [p for p in pct if p > 0]
            loss = [p for p in pct if p <= 0]
            out.update(win_rate=round(100*len(wins)/len(pct), 1), avg_win=round(sum(wins)/len(wins), 2) if wins else None,
                       avg_loss=round(sum(loss)/len(loss), 2) if loss else None,
                       profit_factor=round(sum(wins)/abs(sum(loss)), 2) if loss and sum(loss) else None,
                       expectancy=round(sum(pct)/len(pct), 2))
            total = top = fall = 0.
            for p in reversed(pct):                                  # oldest first
                total += p
                top = max(top, total)
                fall = max(fall, top-total)
            out['drawdown'] = round(fall, 1)
            by = {}
            for r in done:
                for key in (f"{r['card']['side']}", 'Expiry day' if r['card'].get('expiry_day') else 'Non-expiry day', f"{r['card'].get('hour', 0):02d}:00", r['card'].get('regime')):
                    if key is None:
                        continue
                    by.setdefault(key, []).append(r['outcome']['pct'])
            out['by'] = {k: dict(n=len(v), avg=round(sum(v)/len(v), 2), win=round(100*sum(p > 0 for p in v)/len(v), 1)) for k, v in by.items()}
        return out

    def _studies(self, out):
        try:
            import json
            p = Path(self.service.root)/'expiry'/'study'/'earlier.json'
            out['backtest'] = json.loads(p.read_text('utf-8')) if p.exists() else None
            q = Path(self.service.root)/'expiry'/'study'/'later.json'
            out['backtest_later'] = json.loads(q.read_text('utf-8')) if q.exists() else None
            t = Path(self.service.root)/'expiry'/'study'/'traps.json'
            if t.exists():
                from insights.expiry import trap_study as TS
                out['traps'] = TS.summary(json.loads(t.read_text('utf-8')))
        except (OSError, ValueError):
            out['backtest'] = None
        return out

    def _alerts(self, out, now):
        ec = getattr(self.service, 'event_center', None)
        if ec is None or out['kind'] != 'share':         # Index Options alerts only for its steady calls (live.py)
            return
        c = out['card']
        tab = 'F&O Stocks'
        day = now.date().isoformat()
        try:
            x = out.get('intel') or {}                   # the six engines, as on the screen; the older checklist sends nothing any more
            if x.get('decision') in ('CE', 'PE'):
                lv, o = x['levels'], x['contract']
                key = f"expiry:{out['name']}:{day}:{x['decision']}"
                if self.store.once(key, now.timestamp()):
                    ec.publish(key, f"Expiry tool: {x['decision']} candidate {o.get('symbol')} ({x['scores'][x['side']]} of 100)",
                               f"Entry ₹{lv['entry']:,.2f}, SL1 ₹{lv.get('sl1') or lv['stop']:,.2f}, SL2 ₹{lv.get('sl2') or lv['stop']:,.2f}, targets "+' / '.join(f'₹{t:,.2f}' for t in lv['targets'])
                               +f". {lv['trigger']}. Not tested on shares: paper trade only. No order is placed.", tab)
            # One message a share and direction a day, and its end only when that one was told: 30 came in 18 minutes on 1 January 2027, several for one share.
            for r in out.get('radar') or []:
                if r['state'] in ('CONFIRMED', 'INVALIDATED') and r['side'] != 'neutral':
                    share = f"expiry-radar:{out['name']}:{day}:{r['side']}"
                    key = f"{share}:{r['name']}:{r['state']}"
                    if r['state'] == 'CONFIRMED':
                        send = self.store.once(share, now.timestamp())
                        self.store.once(f"{share}:{r['name']}:told", now.timestamp()) if send else None
                    else:
                        send = self.store.seen(f"{share}:{r['name']}:told") and self.store.once(key, now.timestamp())
                    if send:
                        ec.publish(key, f"Big Move Radar — {out['name']} {r['name']} ({r['side']}) {r['state']}",
                                   '; '.join(r['evidence'][:3])+'. Research only; no order placed.', tab)
        except Exception as exc:
            log.warning('Expiry alert failed (%s)', type(exc).__name__)

    def _seed_iv(self):
        """Fill NIFTY's ATM IV history from the downloaded expired-option candles (the strike study), once."""
        self._seeded = True
        try:
            from insights.technical import strike_oi_study as ST
            p = ST.HOME/'NIFTY_CALL_ATM.pkl'
            if not p.exists():
                return
            f = pd.read_pickle(p)
            if 'iv' not in f:
                return
            d = f['iv'].groupby(f.index.normalize()).last().dropna()
            self.store.seed_iv('NIFTY', [(str(k.date()), float(v)) for k, v in d.items() if v > 0])
        except Exception as exc:
            log.warning('IV history seed skipped (%s)', type(exc).__name__)

    # ------------------------------------------------------------------ all the tools together
    def agree(self, name, now=None, ask=False):
        """What the tools of Index Options say together about `name`, from its last read. The strike reading costs three requests: it is asked for when
        the index is on the screen, or when everything else already agrees."""
        r = self.nearest.get(name)
        if not r:
            return None
        now = (now or self.clock()).astimezone(IST)
        closes = DA.mcx_close(now.date()) if name in COMMODITIES else None
        v = AG.view(r, None, now, closes)
        if v.get('available') and (ask or AG.others_agree(v)) and not self.desk.resting():
            try:
                strike = self.service.technical.strike.analyse(name, now=now)
                v = AG.view(r, strike.get('held') or [], now, closes, strike['strike'])
                v['strike_read'] = dict(strike=strike['strike'], side=strike['side'], score=strike['score'], verdict=strike['verdict'])
            except Exception as exc:
                v['tools'][1]['text'] = str(exc)[:120] if isinstance(exc, ValueError) else f'Could not be read just now ({type(exc).__name__})'
        v['at'] = now.isoformat(timespec='seconds')
        with self.lock:
            self.agreed[name] = v
            if r.get('intel'):
                r['intel'].update(IN.settle(r['intel'], v))
        if v.get('confirmed'):
            self.desk.give(name, r, v, now)
        return v

    def backs(self, symbol, side, now=None):
        """Does the plan of this index say CONFIRMED on the same side just now? The other tools of Index Options send a message only then: on 1 January 2027 the bell
        announced a NIFTY CE from an older rule while the plan said there is no call. Their signals stay in their own lists."""
        name = re.sub(r'[^A-Z]', '', str(symbol).upper())
        name = dict(MIDCAPNIFTY='MIDCPNIFTY', NIFTYBANK='BANKNIFTY', CRUDE='CRUDEOIL', BSESENSEX='SENSEX').get(name, name)
        want = 'CE' if str(side).upper() in ('CE', 'BUY', 'LONG', 'BULLISH', 'UP', '1') else 'PE' if str(side).upper() in ('PE', 'SELL', 'SHORT', 'BEARISH', 'DOWN', '-1') else None
        v = self.agreed.get(name) or {}
        if not want or not v.get('confirmed') or v.get('side') != want:
            return False
        return 0 <= ((now or self.clock()).astimezone(IST)-datetime.fromisoformat(v['built'])).total_seconds() <= 600

    def agreement(self, name, now):
        """The last answer for the screen; a missing or old one is worked out in the background."""
        v, r = self.agreed.get(name), self.nearest.get(name)
        unread = not r and not self.desk.resting() and time.monotonic()-self._asked.get('tools '+name, -1e9) > 60      # the index was just chosen: read it now
        if unread:
            self._asked['tools '+name] = time.monotonic()
        old = unread or r and (v is None or v.get('built') != r['built'] or (v.get('available') and v['tools'][1]['side'] is None and v['tools'][1]['state'] == 'WAIT' and not v.get('asked')))
        if old and name not in self._agreeing:
            self._agreeing.add(name)

            def run():
                try:
                    first()                              # somebody is looking at it
                    if not self.nearest.get(name):
                        self.analyse(name)
                    got = self.agree(name, ask=True)
                    if got:
                        got['asked'] = True
                except Exception as exc:
                    log.warning('The tools of %s could not be compared (%s)', name, type(exc).__name__)
                finally:
                    self._agreeing.discard(name)
            threading.Thread(target=run, name='ToolsTogether', daemon=True).start()
        return v if v and r and v.get('built') == r['built'] else AG.view(r, None, now, DA.mcx_close(now.date()) if name in COMMODITIES else None) if r else v

    # ------------------------------------------------------------------ dashboard
    def summary(self):
        tiles = []
        for name in INDICES+('CRUDEOIL',):
            r = self.latest.get(name)
            if not r:
                tiles.append(dict(name=name, available=False))
                continue
            c, chn, fut = r['card'], r['chain'], r['futures']
            w = (chn.get('walls') or {}) if chn.get('available') else {}
            rad = r.get('radar') or []
            tiles.append(dict(name=name, available=True, built=r['built'], market=r['market'], expiry=r['expiry'], spot=r['spot'],
                              trend=(r['price'] or {}).get('htf_word'), exec=(r['price'] or {}).get('exec_word'),
                              atm=chn.get('atm'), pcr=(chn.get('pcr') or {}).get('oi'),
                              max_call=((w.get('max_call_oi') or [{}])[0]).get('strike'), max_put=((w.get('max_put_oi') or [{}])[0]).get('strike'),
                              futures=FU.agreement(fut)[1] if fut.get('available') else 'Unavailable',
                              iv=(chn.get('atm_view') or {}).get('iv'), move=(chn.get('atm_view') or {}).get('move_straddle'),
                              bias=c.get('direction'), signal=c.get('signal'), score=c.get('score'), scores=c.get('scores'),
                              bullish=sum(1 for x in rad if x['side'] == 'bullish' and x['state'] in ('DEVELOPING', 'CONFIRMED')),
                              bearish=sum(1 for x in rad if x['side'] == 'bearish' and x['state'] in ('DEVELOPING', 'CONFIRMED')),
                              fresh=all((r.get('data') or {}).values())))
        return dict(tiles=tiles, stocks=dict(status=self.stocks['status'], updated_at=self.stocks['updated_at'],
                                              bullish=len(self.stocks['bullish']), bearish=len(self.stocks['bearish'])),
                    now=self.clock().isoformat(timespec='seconds'), disclaimer=NOTE, not_proven=SU.NOT_PROVEN)

    def _read_missing(self, names):
        """The tab was opened before the first round: read these one after the other in the background (all at once they only
        wait for each other's turn at Dhan)."""
        with self.lock:
            if not names or self._reading_missing or time.monotonic()-self._missing_at < 120:
                return
            self._reading_missing, self._missing_at = True, time.monotonic()

        def run():
            try:
                for name in names:
                    if not self.nearest.get(name):
                        try:
                            self.analyse(name)
                        except Exception as exc:
                            log.info('Entry check %s skipped (%s)', name, type(exc).__name__)
            finally:
                self._reading_missing = False
        threading.Thread(target=run, name='ExpiryAsk', daemon=True).start()

    @staticmethod
    def _option_levels(tab, opt, entry, stop, targets, spot, years, lot, exchange):
        """An index plan as option prices: the strike nearest to the index entry, the premium expected there, the small stop and
        always three targets. The plan's own index targets come first; a missing one is a further 60% of the first distance."""
        rows = [r for r in tab.get('rows') or [] if (r[opt.lower()].get('mid') or 0) > 0]
        good = lambda v: isinstance(v, (int, float)) and v == v
        s = 1 if opt == 'CE' else -1
        if not rows or not good(entry) or not good(stop):
            return None
        away = sorted({round(s*(t-entry), 4) for t in targets if good(t) and s*(t-entry) > 0})[:3]
        if not away:
            return None
        while len(away) < 3:
            away.append(away[-1]+.6*away[0])
        row = min(rows, key=lambda r: abs(r['strike']-entry))
        lv = SU.premium_levels(row[opt.lower()], row['strike'], opt, tab.get('forward') or spot, spot, years, entry, stop, [dict(price=entry+s*d) for d in away], lot, exchange)
        return dict(lv, strike=row['strike'], option=opt) if lv else None

    def option_prices(self, items, now=None):
        """Setups given as index levels (spot_entry, spot_sl, spot_t1, spot_t2 and a CE or PE side) with the same trade as option prices
        added, from the last chain read of their index. Older than 15 minutes: left out, and the row keeps its index levels."""
        now = now or self.clock()
        out = []
        for x in items or []:
            name = {'NIFTY50': 'NIFTY', 'NIFTYBANK': 'BANKNIFTY', 'NIFTYFINSERVICE': 'FINNIFTY', 'NIFTYFINANCIALSERVICES': 'FINNIFTY', 'NIFTYMIDCAPSELECT': 'MIDCPNIFTY',
                    'NIFTYMIDSELECT': 'MIDCPNIFTY', 'BSESENSEX': 'SENSEX'}.get(_norm(x.get('underlying')), _norm(x.get('underlying')))
            t = self._tables.get(name)
            if t and x.get('side') in ('CE', 'PE') and x.get('spot_entry') is not None and (now-t['built']).total_seconds() < 900:
                try:
                    x = dict(x, option_levels=self._option_levels(t['tab'], x['side'], x['spot_entry'], x['spot_sl'], [x.get('spot_t1'), x.get('spot_t2')], t['spot'], t['years'], t['lot'], t['exchange']))
                except Exception:
                    log.exception('option prices failed for %s', name)
            out.append(x)
        return out

    def market_inputs(self, now):
        """(FII and PRO since the last expiry, India VIX), read once for all indices: VIX every 4 minutes, its past year once a
        day, the NSE report every 10 minutes from the app's own store."""
        with self._inputs_lock:
            kept, clock = self._inputs, time.monotonic()
            if clock-kept.get('flow_at', -1e9) > 600:
                try:
                    kept['flow'] = EC.participant_flow(self.service.participant_trend(now))
                except Exception as exc:
                    kept['flow'] = dict(score=None, reason=f'NSE participant report unavailable ({type(exc).__name__})')
                kept['flow_at'] = clock
            if clock-kept.get('vix_at', -1e9) > 240:
                try:
                    today = now.date()
                    if kept.get('vix_day') != today:
                        d = self.service.broker.daily(VIX, now, days=400)
                        kept['vix_closes'], kept['vix_day'] = [float(c) for c, t in zip(d.close, d.index) if t.date() < today], today
                    live = None
                    try:
                        f = self.service.broker.history(VIX, now, minutes=5, lookback_days=4)
                        live = float(f.close.iloc[-1]) if len(f) and f.index[-1].date() == today else None
                    except Exception:
                        pass                             # yesterday's close is used, and the text shows no change today
                    kept['vix'] = EC.vix_view(kept['vix_closes'], live)
                except Exception:
                    kept['vix'] = None
                kept['vix_at'] = clock
            return kept['flow'], kept['vix']

    def _open_now(self, name, now):
        return bool(DA.market_open(now, self.holidays(), dict(kind='commodity') if name in COMMODITIES else dict(segment='IDX_I')))

    def entry_board(self):
        """The seven checks of every index and Crude Oil, from the last five-minute read. `market` is the market now, not at the
        read: a read of 15:28 must not say CHECKS MET in the evening."""
        rows, now = [], self.clock().astimezone(IST)
        for name in INDICES+('CRUDEOIL',):
            r, live = self.nearest.get(name), self._open_now(name, now)
            market = 'LIVE' if live else 'CLOSED'
            if not r:
                rows.append(dict(name=name, available=False, market=market, reason='Being read now; it shows in about a minute.'))
                continue
            c = r.get('entry_check') or dict(available=False, reason='Not read yet.')
            if not live and c.get('sides'):
                c = dict(c, sides={k: dict(x, word='MARKET CLOSED') if x['word'] == 'CHECKS MET' else x for k, x in c['sides'].items()})
            rows.append(dict(c, name=name, spot=r.get('spot'), expiry=r['expiry'], built=r['built'], market=market, lot=r.get('lot')))
        # The open markets first: in the evening Crude Oil, which used to wait behind five closed indices.
        self._read_missing([r['name'] for r in sorted(rows, key=lambda r: r['market'] != 'LIVE') if not r['available'] and not self.nearest.get(r['name'])])
        return dict(rows=rows, names=list(EC.NAMES), need=EC.NEED, tested=EC.TESTED, stop_rule=ST.TEXT, disclaimer=NOTE, now=now.isoformat(timespec='seconds'))

    def buildup(self):
        """The call/put buildup, walls and plan of every index and Crude Oil, from the last five-minute read."""
        rows = []
        for name in INDICES+('CRUDEOIL',):
            r = self.nearest.get(name)
            rows.append(dict(name=name, available=False, reason='Not read yet: refreshed every 5 minutes in market hours.') if not r else
                        dict(r.get('buildup') or {}, name=name, expiry=r['expiry'], built=r['built'], market=r['market']))
        return dict(rows=rows, tested=BU.TESTED, stop_rule=ST.TEXT, disclaimer=NOTE, now=self.clock().isoformat(timespec='seconds'))

    def kept(self, name):
        """For a page that just opened: the last background reading of the nearest expiry, or None when it is too old."""
        from insights.ready import usable
        now, key = self.clock().astimezone(IST), _norm(name)
        key = 'CRUDEOIL' if key == 'CRUDE' else key
        r = self.nearest.get(key)
        age = usable(r['built'], r['market'], self._open_now(key, now), now, 400) if r else None
        return None if age is None else dict(r, kept=age)

    def recent(self, name, max_age=330):
        """For the AI Chart Reader: the last read when it is fresh (or the market is closed), else a new one is started in the
        background and the answer says so. A chart asks again with every picture, so it must never cost a read each time."""
        now = self.clock().astimezone(IST)
        key = _norm(name)
        key = 'CRUDEOIL' if key == 'CRUDE' else key
        r = self.nearest.get(key)
        age = (now-datetime.fromisoformat(r['built'])).total_seconds() if r else None
        stale = r is None or (age > max_age and (r['market'] == 'LIVE' or age > 6*3600))
        with self.lock:
            ask = stale and time.monotonic()-self._asked.get(key, -1e9) > 60
            if ask:
                self._asked[key] = time.monotonic()
        if ask:

            def run():
                try:
                    self.analyse(name)
                    self._why.pop(key, None)
                except Exception as exc:
                    self._why[key] = str(exc)[:200] if isinstance(exc, ValueError) else f'The option chain could not be read ({type(exc).__name__}); tried again with a later picture.'
            threading.Thread(target=run, name='ExpiryAsk', daemon=True).start()
        why = self._why.get(key)
        if r is None:
            return dict(available=False, preparing=why is None, name=key, reason=why or 'The option chain is being read; it shows with a later picture.')
        return dict(r.get('buildup') or dict(available=False), name=r['name'], expiry=r['expiry'], built=r['built'], market=r['market'],
                    age_s=round(age), stale=bool(stale))

    # ------------------------------------------------------------------ F&O stocks
    def _stock_items(self):
        return [x for x in self.service.instruments() if x.get('kind') == 'stock' and x.get('future')]

    def fill_baseline(self, now, limit=260, pace=0.):
        """The previous session's closing price and OI of stock futures that have none saved, from the last five-minute candle of
        that session. Run before 09:15 (or after the close); in market hours only a few, `pace` seconds apart.

        Not from the daily candles: around a monthly expiry Dhan's daily candles of the next contract carry the expiring one's
        price and OI. On 30 Dec 2026 the January contracts were compared with December's last OI and nearly every share
        showed a build-up of several hundred per cent."""
        prev_day = self._prev_session(now)
        if not prev_day:
            return prev_day, {}
        base = self.store.baseline(prev_day)
        missing = [x for x in self._stock_items() if str(x['future']['id']) not in base]
        got = []
        for x in missing[:limit]:
            try:
                d = self.service.broker.history(x['future'], now, minutes=5, lookback_days=6, oi=True)
                d = d[d.index.date == datetime.fromisoformat(prev_day).date()]
                d = d[d.oi > 0] if 'oi' in d else d[:0]
                if len(d):
                    got.append((str(x['future']['id']), float(d.close.iloc[-1]), float(d.oi.iloc[-1])))
            except Exception:
                continue
            if pace:
                time.sleep(pace)
        if got:
            self.store.save_baseline(prev_day, got)
            base.update({sid: (c, oi) for sid, c, oi in got})
        return prev_day, base

    def stock_radar(self, now=None, fill=120):
        """Stage 1: every F&O stock future in one batched quote read, classified by price and OI against the previous
        session (saved closing values, else the last five-minute candle; in market hours at most `fill` of those). A saved base that
        would mean an impossible change is thrown away and read again in the next round."""
        now = (now or self.clock()).astimezone(IST)
        items = self._stock_items()
        futs = [dict(x['future'], kind='future') for x in items]
        quotes = {}
        for i in range(0, len(futs), 400):
            quotes.update(self.service.broker.market_quotes(futs[i:i+400], now) or {})
        live = DA.market_open(now, self.holidays(), dict(segment='IDX_I'))
        prev_day, base = self.fill_baseline(now, limit=fill if live else 260, pace=.5 if live else 0.)
        rows, wrong = [], []
        for x in items:
            q = quotes.get(str(x['future']['id']))
            b = base.get(str(x['future']['id']))
            if not q or not b or not q.get('oi'):
                continue
            pc, po = b
            ltp = q.get('last_price')
            p_pct = 100*(ltp/pc-1) if pc and ltp else None
            o_pct = 100*(float(q['oi'])/po-1) if po else None
            if o_pct is not None and abs(o_pct) > MAX_OI_CHANGE and self.store.once(f"base:{prev_day}:{x['future']['id']}", now.timestamp()):
                wrong.append(str(x['future']['id']))     # Once a share and day: an expiring contract can really lose this much.
                continue
            cls = FU.classify(p_pct, o_pct, *FU.FLAT['share'][:2])
            named = str(x.get('ticker') or '').strip() or str(x['future'].get('symbol', '')).split('-')[0] or x['symbol']
            if p_pct is not None and o_pct is not None:
                for n in (named, str(x['future'].get('symbol', '')).split('-')[0]):
                    self.futures_rows[_norm(n)] = dict(label=cls['label'], bias=cls['bias'], price_pct=cls['price_pct'], oi_pct=cls['oi_pct'], volume=q.get('volume'), at=now.isoformat(timespec='seconds'))
            if not cls['bias']:
                continue
            strength = cls['bias']*(min(abs(p_pct), 5)/5*.5+min(abs(o_pct), 15)/15*.5)
            disp = str(x.get('ticker') or '').strip() or str(x['future'].get('symbol', '')).split('-')[0] or x['symbol']
            rows.append(dict(symbol=disp.upper(), label=cls['label'], price_pct=cls['price_pct'], oi_pct=cls['oi_pct'], strength=round(strength, 3),
                             ltp=ltp, volume=q.get('volume')))
        if wrong:
            self.store.drop_baseline(prev_day, wrong)
            log.warning('%d saved futures OI values were not plausible and are read again', len(wrong))
        bull = sorted((r for r in rows if r['strength'] > 0), key=lambda r: -r['strength'])
        bear = sorted((r for r in rows if r['strength'] < 0), key=lambda r: r['strength'])
        missing = sum(1 for x in items if str(x['future']['id']) not in base or str(x['future']['id']) in wrong)
        note = f' ({missing} still without a previous-session OI; filled before 09:15)' if missing else ''
        with self.lock:
            self.stocks.update(status=(f'{len(rows)} of {len(items)} F&O stock futures show a clear build-up against {prev_day}' if rows else
                                       'No clear futures build-up yet') + note + ('' if live else ' · market closed: the day\'s build-up'),
                               bullish=bull[:15], bearish=bear[:15], updated_at=now.isoformat(timespec='seconds'), universe=len(items),
                               quoted=len(quotes), baseline_day=prev_day)
        return self.stocks

    def stock_deep(self, now=None, n=4):
        """Stage 2: the full engine on the strongest `n` bullish and `n` bearish stocks, ranked by score, then liquidity."""
        now = (now or self.clock()).astimezone(IST)
        picks = [r['symbol'] for r in self.stocks['bullish'][:n]]+[r['symbol'] for r in self.stocks['bearish'][:n]]
        movers = getattr(self.service, 'movers', None)
        if movers:                                       # The likely big movers first (fno_movers.py), then the strongest build-ups, eight in all.
            try:
                picks = list(dict.fromkeys(movers.wanted()+[s for pair in zip(self.stocks['bullish'], self.stocks['bearish']) for s in (pair[0]['symbol'], pair[1]['symbol'])]))[:2*n]
            except Exception:
                log.exception('big movers could not be ranked')
        cards = []
        for s in picks:
            try:
                r = self.analyse(s, now=now, refresh=True, alert=True)
            except Exception as exc:
                cards.append(dict(name=s, error=str(exc)[:160]))
                continue
            c = r['card']
            cards.append(dict(name=r['name'], signal=c.get('signal'), direction=c.get('direction'), score=c.get('score'), scores=c.get('scores'),
                              classification=c.get('classification'), symbol=(c.get('option') or {}).get('symbol'),
                              premium=(c.get('option') or {}).get('premium'), spread_pct=(c.get('option') or {}).get('spread_pct'),
                              futures=FU.agreement(r['futures'])[1] if (r.get('futures') or {}).get('available') else 'Unavailable',
                              trend=(r.get('price') or {}).get('htf_word'), gates=(c.get('gates') or [])[:2], built=r['built'], six=self.short(r)))
        cards.sort(key=lambda x: (-(x.get('score') or 0), x.get('spread_pct') or 99))
        with self.lock:
            self.stocks['deep'] = cards
            self.stocks['deep_at'] = now.isoformat(timespec='seconds')
        return cards

    def save_closing_baseline(self, now):
        """After the NSE close: today's closing price and OI of every stock future, the baseline for tomorrow."""
        items = [x for x in self.service.instruments() if x.get('kind') == 'stock' and x.get('future')]
        futs = [dict(x['future'], kind='future') for x in items]
        quotes = {}
        for i in range(0, len(futs), 400):
            quotes.update(self.service.broker.market_quotes(futs[i:i+400], now) or {})
        rows = [(sid, q['last_price'], float(q['oi'])) for sid, q in quotes.items() if q.get('last_price') and q.get('oi')]
        if rows:
            self.store.save_baseline(now.date().isoformat(), rows)
        return len(rows)

    def _prev_session(self, now):
        from insights.exchange_calendar import session_kind
        d = now.date()
        for _ in range(10):
            d -= timedelta(days=1)
            try:
                if d.weekday() < 5 and session_kind(d, self.holidays() or ()) in ('REGULAR', 'FULL'):
                    return d.isoformat()
            except Exception:
                if d.weekday() < 5:
                    return d.isoformat()
        return None

    # ------------------------------------------------------------------ background schedule
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.desk.start()
        self._thread = threading.Thread(target=self._loop, name='ExpiryEngine', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.desk.stop()

    def _loop(self):
        while not self._stop.wait(20):
            try:
                self.tick()
            except Exception as exc:
                log.warning('Expiry engine pass delayed (%s)', type(exc).__name__)

    def tick(self, now=None):
        now = (now or self.clock()).astimezone(IST)
        if not self.service.broker.configured():
            return []
        done, tried = [], set()
        m = now.hour*60+now.minute
        day = now.date().isoformat()
        nse = DA.market_open(now, self.holidays(), dict(segment='IDX_I'))
        mcx = DA.market_open(now, self.holidays(), dict(kind='commodity'))
        slot = m//5
        if self.desk.resting():                          # Dhan refuses candles just now: asking on would keep it going
            return done
        if nse and m >= 9*60+20 and m % 5 >= 2:
            key = (day, 'indices', slot)
            if key not in self._done:
                self._done.add(key)
                was = first(True)                        # before the share scans at Dhan: a call may hang on it
                for name in INDICES:
                    tried.add(name)
                    try:
                        self.analyse(name, now=now, refresh=True, alert=True)
                        self.agree(name, now, ask=True)        # every index, so its tools are ready before it is picked
                        done.append(name)
                    except Exception as exc:
                        log.info('Expiry %s skipped (%s)', name, type(exc).__name__)
                first(was)
        # Before the F&O stock scan, which takes minutes: crude used to wait behind it.
        if mcx and m % 5 >= 2 and (day, 'crude', slot) not in self._done:
            self._done.add((day, 'crude', slot))
            tried.add('CRUDEOIL')
            was = first(True)
            try:
                self.analyse('CRUDEOIL', now=now, refresh=True, alert=True)
                self.agree('CRUDEOIL', now, ask=True)
                done.append('CRUDEOIL')
            except Exception as exc:
                log.info('Expiry crude skipped (%s)', type(exc).__name__)
            first(was)
        # Right after the start every market is read at once, and a closed one once after its close, so the tools are there when the tab is opened.
        for name in INDICES+('CRUDEOIL',):
            r = self.nearest.get(name)
            if r and ((mcx if name == 'CRUDEOIL' else nse) or r['market'] != 'LIVE') or name in tried or (day, 'rest', name, m//15) in self._done:
                continue
            self._done.add((day, 'rest', name, m//15))
            try:
                self.analyse(name, now=now, refresh=True)
                self.agree(name, now, ask=True)
                done.append(name+' read')
            except Exception as exc:
                log.info('Expiry %s skipped (%s)', name, type(exc).__name__)
        if nse and m >= 9*60+20 and m % 5 >= 2:
            if m >= 9*60+25 and (day, 'stocks', m//10) not in self._done:
                self._done.add((day, 'stocks', m//10))
                try:
                    self.stock_radar(now)
                    done.append('stock radar')
                except Exception as exc:
                    log.warning('Stock radar skipped (%s)', type(exc).__name__)
            if m >= 9*60+30 and (day, 'deep', m//15) not in self._done and self.stocks['updated_at']:
                self._done.add((day, 'deep', m//15))
                self.stock_deep(now)
                done.append('stock deep')
        if m % 5 == 4 and (day, 'reconcile', slot) not in self._done:
            self._done.add((day, 'reconcile', slot))
            self.reconcile(now)
        regular_day = now.weekday() < 5
        try:
            from insights.exchange_calendar import session_kind
            regular_day = session_kind(now.date(), self.holidays() or ()) in ('REGULAR', 'FULL')
        except Exception:
            pass
        if regular_day and 8*60+30 <= m < 9*60+14 and (day, 'prefill') not in self._done:
            self._done.add((day, 'prefill'))           # Before the open, so the 09:25 radar needs no candles in market hours.
            try:
                self.fill_baseline(now)
                done.append('baseline prefill')
            except Exception as exc:
                log.warning('Baseline prefill skipped (%s)', type(exc).__name__)
        if regular_day and 15*60+36 <= m <= 23*60 and (day, 'stocks-close') not in self._done and (day, 'baseline') in self._done:
            self._done.add((day, 'stocks-close'))       # The day's build-up for an evening review, once.
            try:
                self.stock_radar(now)
                self.stock_deep(now)
                done.append('stock close review')
            except Exception as exc:
                log.warning('Closing stock review skipped (%s: %s)', type(exc).__name__, str(exc)[:120])
        if 15*60+32 <= m <= 23*60 and (day, 'baseline') not in self._done:
            try:
                from insights.exchange_calendar import session_kind
                regular = session_kind(now.date(), self.holidays() or ()) in ('REGULAR', 'FULL')
            except Exception:
                regular = now.weekday() < 5
            self._done.add((day, 'baseline'))
            if regular:
                try:
                    done.append(f'baseline {self.save_closing_baseline(now)}')
                except Exception as exc:
                    log.warning('Closing baseline skipped (%s)', type(exc).__name__)
        if len(self._done) > 5000:
            self._done = {k for k in self._done if k[0] == day}
        return done
