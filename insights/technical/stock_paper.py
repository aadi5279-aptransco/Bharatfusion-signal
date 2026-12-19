"""A paper CE or PE on an F&O stock picked in the F&O Stocks tab: ATM strike, premium stop and targets, one lot.

The person chooses the stock and the side; this module only prices the trade. On completed 15-minute candles of the stock
the stop goes just beyond the last opposite swing (a CE's stop under the last swing low) when that is 0.6 to 2 ATR away,
otherwise 1 ATR away; targets sit at liquidity (today's and yesterday's high and low, swing points) at least 1R, 2R and
3R away (insights/technical/plan.targets). The strike is the listed one nearest the stock price on the nearest monthly
expiry with at least 2 days left, and the premium levels come from insights/technical/options.option_card (Black's
formula at the strike's implied volatility). Three Dhan requests: 15-minute candles, the expiry list, one option chain.
"""
from __future__ import annotations

import time
from datetime import datetime

from insights.config import IST
from insights.technical import options as OPT, plan as PL, smc, ta

MIN_DAYS = 2
STOCK_NOTE = ('Not back-tested: you pick the stock and the side; the app only prices the trade. Dhan keeps no prices of expired '
              'options, so stock option trades cannot be tested. Paper-trade first and judge the live result.')
KEEP_SECONDS = 120
SIDES = {'CE': 1, 'PE': -1}


def stock_plan(f, s, side):
    """Market-entry intraday plan on 15-minute features `f` and their structure `s`."""
    x = f.iloc[-1]
    spot, a = float(x.close), float(x.atr)
    kind = 'L' if side > 0 else 'H'
    swings = [w['price'] for w in (s.get('internal_swings') or [])+(s.get('swings') or []) if w['kind'] == kind and (spot-w['price'])*side > 0]
    stop, how = None, None
    for p in sorted(set(swings), key=lambda p: abs(spot-p)):
        d = abs(spot-p)+.1*a
        if .6*a <= d <= 2*a:
            stop, how = spot-side*d, f'just {"below" if side > 0 else "above"} the last 15-minute swing {"low" if side > 0 else "high"} {p:.2f}'
            break
    if stop is None:
        stop, how = spot-side*a, 'one 15-minute ATR away (no swing point 0.6 to 2 ATR away)'
    last_day = f.index[-1].date()
    days = sorted({t.date() for t in f.index})
    today = f[[t.date() == last_day for t in f.index]]
    prev = f[[t.date() == days[-2] for t in f.index]] if len(days) > 1 else f.iloc[:0]
    levels = [float(v) for v in (today.high.max(), today.low.min(), prev.high.max() if len(prev) else None, prev.low.min() if len(prev) else None) if v == v and v]
    levels += [w['price'] for w in s.get('swings') or []]
    tg = PL.targets(spot, stop, side, levels)
    return dict(style='intraday', side=side, status='Selected', entry=round(spot, 2), stop=round(stop, 2), targets=tg,
                how=f'Your {"CE" if side > 0 else "PE"} choice; underlying stop {how}.', reason=None)


def pick_expiry(expiries, today):
    days = sorted({str(x)[:10] for x in expiries})
    return next((d for d in days if (datetime.fromisoformat(d).date()-today).days >= MIN_DAYS), None)


class StockTickets:
    def __init__(self, service, book, open_now):
        self.service = service
        self.book = book
        self.open_now = open_now
        self._kept = {}

    def choices(self, now=None):
        """F&O stocks the F&O Stocks tab lists today, each with the side its list points to."""
        svc = self.service
        out, seen = [], set()

        def add(sym, side, source):
            from insights.service import _norm
            k = _norm(str(sym or ''))
            if k and k not in seen:
                seen.add(k)
                out.append(dict(symbol=str(sym).upper(), side=side, source=source))
        try:
            for p in svc.snapshot('fo-stocks').get('signals') or []:
                d = str(p.get('direction') or p.get('side') or p.get('bias') or '')
                add(p.get('underlying'), 'PE' if any(w in d.upper() for w in ('SELL', 'BEAR', 'DOWN', 'PE', 'SHORT')) else 'CE', 'Top 8 F&O picks')
        except Exception:
            pass
        try:
            retest = getattr(svc, 'option_retest', None)
            for r in sorted((retest.records or {}).values(), key=lambda r: r.get('at', ''), reverse=True) if retest else []:
                if r.get('group') == 'share' and r.get('state') != 'CLOSED':
                    add(r.get('symbol'), 'CE' if r.get('side', 1) > 0 else 'PE', 'Option retest signals')
        except Exception:
            pass
        try:
            tab = svc.smart_money_tab('fno')
            for s in (tab.get('live') or {}).get('signals') or []:
                add(s.get('symbol'), 'PE' if str(s.get('side', '')).upper() in ('SELL', '-1') else 'CE', 'Smart money live')
            for lst in tab.get('lists') or []:
                for r in (lst.get('rows') or [])[:15]:
                    add(r.get('symbol'), 'CE', lst.get('title') or 'Smart money lists')
        except Exception:
            pass
        return dict(rows=out[:80], note='Stocks listed in this tab today with the side their list points to. You can also type any F&O stock.')

    def preview(self, symbol, side, now=None):
        now = (now or datetime.now(IST)).astimezone(IST)
        sym, opt = str(symbol or '').strip().upper(), str(side or '').upper()
        if opt not in SIDES:
            raise ValueError('Choose CE or PE.')
        kept = self._kept.get((sym, opt))
        if kept and time.monotonic()-kept[0] < KEEP_SECONDS:
            return kept[1]
        from insights.service import _norm
        fno = self.service.fno_symbols()
        if fno is not None and _norm(sym) not in fno:
            raise ValueError(f'{sym} has no stock options on NSE. Pick a stock from the list.')
        item = self.service._lookup(sym)
        if not item or item.get('segment') != 'NSE_EQ':
            raise ValueError(f'{sym} was not found in the Dhan instrument list.')
        raw = self.service.broker.history(item, now, minutes=15, lookback_days=10)
        if raw is None or len(raw) < 40:
            raise ValueError('Not enough 15-minute candles from Dhan for this stock just now.')
        f = ta.features(raw, intraday=True)
        s = smc.analyse(f, 5, 2)
        plan = stock_plan(f, s, SIDES[opt])
        expiry = pick_expiry(self.service.broker.expiry_list(item), now.date())
        if not expiry:
            raise ValueError('No option expiry with at least two days left.')
        chain = self.service.broker.option_chain(item, expiry)
        rows = OPT.chain_rows(chain)
        spot = OPT._f((chain or {}).get('last_price')) or plan['entry']
        if abs(spot/plan['entry']-1) < .05:                      # Move the plan to the live price.
            shift = spot-plan['entry']
            plan = dict(plan, entry=round(spot, 2), stop=round(plan['stop']+shift, 2),
                        targets=[dict(t, price=round(t['price']+shift, 2)) for t in plan['targets']])
        try:
            import data as legacy
            master = getattr(legacy, '_MASTER', None)
        except Exception:
            master = None

        def lot_for(leg, strike, o, exp):
            try:
                from insights.data_layer.tab_terms import contract_terms
                return contract_terms(master, item, leg.get('security_id'), exp, strike, o).get('lot_size') or 1
            except Exception:
                return 1
        live = self.open_now(dict(kind='share'), now)
        card = OPT.option_card('intraday', plan, rows, expiry, spot, now, 'share', sym, lot_for, 'NSE', 930, live)
        card.update(plan_how=plan['how'], tested=STOCK_NOTE)
        report = dict(built=now.isoformat(timespec='seconds'), symbol=sym, underlying_id=str(item['id']),
                      underlying_segment='NSE_EQ', options=[card], card=card, market='LIVE' if live else 'CLOSED')
        self._kept[(sym, opt)] = (time.monotonic(), report)
        return report

    def open(self, symbol, side, now=None):
        report = self.preview(symbol, side, now)
        view = self.book.open(report, 'intraday', now)
        self._kept.pop((str(symbol).strip().upper(), str(side).upper()), None)
        return view
