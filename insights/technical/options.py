"""CE or PE at the ATM strike for an index or Crude Oil plan, with the premium stop and targets in rupees.

A buy plan on the underlying becomes BUY CE, a sell plan BUY PE (options are bought, never written). The strike is the
listed one nearest the plan's entry, so it is at the money when the entry is reached. The expiry is the nearest one that
is not today for an intraday plan and the first with at least a week left for a swing plan, so time decay does not
decide the trade. Premiums at the plan's entry, stop and targets come from Black's formula (insights/option_math.py)
at the strike's implied volatility, with the forward from put-call parity, and are shifted to the quoted premium.
Two option-chain requests at most (one per expiry); the broker caches and spaces them.
"""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta

from insights import option_math as BS
from insights.technical import option_math as OM

INDEX_OPTIONS = {'NIFTY': 'NIFTY', 'NIFTY50': 'NIFTY', 'BANKNIFTY': 'BANKNIFTY', 'NIFTYBANK': 'BANKNIFTY',
                 'FINNIFTY': 'FINNIFTY', 'NIFTYFINSERVICE': 'FINNIFTY', 'NIFTYFINANCIALSERVICES': 'FINNIFTY',
                 'MIDCPNIFTY': 'MIDCPNIFTY', 'NIFTYMIDCAPSELECT': 'MIDCPNIFTY', 'SENSEX': 'SENSEX'}
CRUDE_LOT = 100            # Dhan's file says 1 for crude oil options; one lot is 100 barrels.
ELAPSED = dict(intraday=.1, swing=3.)          # Days assumed to pass before the stop or a target is reached.
SWING_DAYS = 7
NOT_TESTED = ('Not back-tested: Dhan keeps no prices of expired options, so this option version cannot be tested. '
              'The plan it follows lost money after costs on NSE shares and was not tested on indices or crude oil; '
              "the app's separate index option retest signals lost 0.69% a trade after costs (1,449 trades, Dec 2025 - Dec 2026). "
              'WATCH-ONLY: use it as research, not as a signal.')


def _f(v):
    try:
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def underlying(item, kind, norm):
    """The option underlying's name, or None when no options are listed on it."""
    if kind == 'commodity':
        return 'CRUDEOIL'
    if kind != 'index':
        return None
    for v in (item.get('symbol'), item.get('ticker'), item.get('display_name')):
        if v and norm(v) in INDEX_OPTIONS:
            return INDEX_OPTIONS[norm(v)]
    return None


def pick_expiries(expiries, today):
    """(intraday expiry, swing expiry) as ISO dates, or None for a style with no suitable expiry."""
    days = sorted({str(x)[:10] for x in expiries if str(x)[:10] > today.isoformat()})
    if not days:
        return None, None
    swing = next((d for d in days if (datetime.fromisoformat(d).date()-today).days >= SWING_DAYS), None)
    return days[0], swing


_SAVED = {}
TERMS = ['SECURITY_ID', 'SM_EXPIRY_DATE', 'UNDERLYING_SECURITY_ID', 'UNDERLYING_SYMBOL', 'EXCH_ID', 'INSTRUMENT', 'OPTION_TYPE',
         'STRIKE_PRICE', 'LOT_SIZE', 'TICK_SIZE']


def saved_master(root=None):
    """Option rows of the instrument master the data layer saved on disk (refreshed each morning), read once. Used for lot
    sizes while the app's own copy is still downloading after a start, so a card never shows a lot of 1 by mistake."""
    key = str(root)
    if key not in _SAVED:
        import io
        from contextlib import closing
        import pandas as pd
        from insights.phase5_corpus import open_cache
        try:
            with closing(open_cache(root)) as db:
                raw = db.execute('SELECT csv FROM instrument_master WHERE id=1').fetchone()[0]
            m = pd.read_csv(io.BytesIO(raw), dtype=str, low_memory=False, usecols=lambda c: c in TERMS).fillna('')
            _SAVED[key] = m[m.INSTRUMENT.isin(['OPTIDX', 'OPTSTK'])].reset_index(drop=True)
        except Exception:
            _SAVED[key] = None
    return _SAVED[key]


def lot_size(masters, item, sid, expiry, strike, side):
    """The contract's lot from the first master that lists it, or None."""
    from insights.data_layer.tab_terms import contract_terms
    for m in masters:
        if m is None:
            continue
        try:
            got = contract_terms(m, item, sid, expiry, strike, side).get('lot_size')
        except Exception:
            got = None
        if got:
            return int(got)
    return None


def chain_rows(chain):
    """{strike: {'CE': leg, 'PE': leg}} from a Dhan option chain."""
    out = {}
    for k, v in ((chain or {}).get('oc') or {}).items():
        s = _f(k)
        if s is None or not isinstance(v, dict):
            continue
        out[s] = {side: v.get(side.lower()) for side in ('CE', 'PE') if isinstance(v.get(side.lower()), dict)}
    return out


def _mid(leg):
    bid, ask, last = _f(leg.get('top_bid_price')), _f(leg.get('top_ask_price')), _f(leg.get('last_price'))
    if bid and ask and ask >= bid > 0:
        return (bid+ask)/2, ask-bid, bid, ask
    return (last if last and last > 0 else None), None, bid, ask


def _expires(day, kind, close_minutes):
    m = close_minutes if kind == 'commodity' else 930
    return datetime.combine(datetime.fromisoformat(day).date(), dtime(m//60, m % 60))


SEGMENT = dict(NSE='NSE_FNO', BSE='BSE_FNO', MCX='MCX_COMM')


def option_card(style, plan, rows, expiry, spot, now, kind, name, lot_for, exchange, close_minutes, live):
    """One option suggestion for one plan."""
    card = dict(style=style, underlying=name, expiry=expiry)
    side = plan.get('side')
    if side not in (1, -1) or plan.get('entry') is None or plan.get('stop') is None:
        card.update(side=None, action='No option trade', reason=plan.get('reason') or 'The plan has no entry.')
        return card
    opt = 'CE' if side > 0 else 'PE'
    status = plan.get('status')
    card.update(side=opt, status=status)
    if not expiry:
        card.update(action='No option trade', reason='No listed expiry has enough time left for a ' + style + ' trade.')
        return card
    exp_at = _expires(expiry, kind, close_minutes)
    years = max((exp_at-now.replace(tzinfo=None)).total_seconds(), 3600)/(365*86400)
    # Forward from the at-the-money CE and PE (put-call parity); crude options follow their own month's future.
    atm = OM.nearest_strike(rows, spot)
    ce, pe = rows.get(atm, {}).get('CE') or {}, rows.get(atm, {}).get('PE') or {}
    fwd = BS.forward(_mid(ce)[0], _mid(pe)[0], atm, years, spot) if atm is not None else spot
    basis = fwd-spot if kind == 'commodity' else 0.
    entry = float(plan['entry'])
    strike = OM.nearest_strike([k for k, v in rows.items() if v.get(opt)], entry+basis)
    if strike is None:
        card.update(action='No option trade', reason='The option chain lists no ' + opt + ' strikes.')
        return card
    leg = rows[strike][opt]
    prem, spread, bid, ask = _mid(leg)
    iv = _f(leg.get('implied_volatility'))
    sigma = iv/100 if iv and iv > 0 else (BS.implied(prem, fwd, strike, years, opt) if prem else None)
    g = leg.get('greeks') or {}
    lot = lot_for(leg, strike, opt, expiry)
    cost = OM.round_cost(prem, lot, exchange, spread) if prem else 0.
    worth = None
    if prem and sigma:
        now_model = BS.price(fwd, strike, years, sigma, opt)

        def worth(price, days):
            left = max(years-days/365, .5/365)
            est = prem+BS.price(fwd+price-spot, strike, left, sigma, opt)-now_model
            return max(OM.MIN_TICK, round(est/OM.MIN_TICK)*OM.MIN_TICK)
    lv = OM.levels(side, spot, plan, dict(premium=prem, delta=_f(g.get('delta')), gamma=_f(g.get('gamma')), theta=_f(g.get('theta'))),
                   lot, ELAPSED[style], cost, worth)
    when = datetime.fromisoformat(expiry).strftime('%d %b').upper()
    contract = f'{name} {when} {strike:g} {opt}'
    if status in ('Confirmed', 'Developing'):
        action = f'BUY {opt}'
    elif status == 'Watchlist':
        action = f'Wait, then BUY {opt}'
    elif status == 'Selected':
        action = f'BUY {opt} (your pick)'
    else:
        action = f'No trade now ({opt} if it changes)'
    card.update(action=action, contract=contract, strike=strike, premium=prem and round(prem, 2), bid=bid, ask=ask,
                spread=spread and round(spread, 2), iv=round(sigma*100, 1) if sigma else None, lot=lot,
                oi=_f(leg.get('oi')), volume=_f(leg.get('volume')), days=round(years*365, 1), forward=round(fwd, 2),
                atm_now=OM.nearest_strike(rows, spot+basis), levels=lv, reason=plan.get('reason') or plan.get('how'),
                underlying_entry=plan['entry'], underlying_stop=plan['stop'],
                underlying_targets=[t['price'] for t in plan.get('targets', [])], expiry_label=f'{when} expiry',
                square_off='15:15' if kind != 'commodity' else f'{(close_minutes-15)//60:02d}:{(close_minutes-15) % 60:02d}',
                tested=NOT_TESTED, security_id=str(leg.get('security_id') or '') or None, segment=SEGMENT[exchange],
                kind=kind, exchange=exchange)
    notes = []
    if lv is None:
        notes.append('The premium could not be estimated from the chain, so no rupee levels are shown.')
    if not live:
        notes.append('The market is closed: premiums are the last traded prices and will open differently.')
    if not (card['oi'] or 0) or not (card['volume'] or 0):
        notes.append('This contract shows little open interest or volume; check the bid and ask before trading.')
    if prem and spread and spread/prem > .03:
        notes.append(f'The bid-ask gap is {100*spread/prem:.1f}% of the premium; a limit order is needed.')
    if basis:
        notes.append(f'These options follow a later crude future priced {fwd:,.0f}; the levels were moved by its {basis:+,.0f} difference.')
    card['note'] = ' '.join(notes) or None
    return card


def suggest(broker, item, kind, plans, spot, now, norm, master=None, close_minutes=930, live=True, root=None):
    """Option cards for the intraday and swing plans, or ([], note) when no options are listed or the chain fails."""
    name = underlying(item, kind, norm)
    if name is None:
        return [], ('Options are listed on NIFTY, BANK NIFTY, FINNIFTY, MIDCAP NIFTY, SENSEX and Crude Oil only.'
                    if kind == 'index' else None)
    if not spot:
        return [], 'No current price to choose a strike from.'
    exchange = 'MCX' if kind == 'commodity' else 'BSE' if name == 'SENSEX' else 'NSE'
    try:
        intra, swing = pick_expiries(broker.expiry_list(item), now.date())
    except Exception:
        return [], 'Option expiries could not be read from Dhan just now; try Refresh.'
    chains, seen = {}, {}

    def rows_for(expiry):
        if expiry and expiry not in chains:
            try:
                raw = broker.option_chain(item, expiry)
                chains[expiry] = chain_rows(raw)
                seen[expiry] = _f((raw or {}).get('last_price'))
            except Exception:
                chains[expiry] = {}
        return chains.get(expiry) or {}

    def lot_for(leg, strike, opt, expiry):
        if kind == 'commodity':
            return CRUDE_LOT
        got = lot_size([master], item, leg.get('security_id'), expiry, strike, opt)
        if not got and master is None and root is not None:     # The app's copy is still downloading after a start.
            got = lot_size([saved_master(root)], item, leg.get('security_id'), expiry, strike, opt)
        return got or 1

    by = {p.get('style'): p for p in plans}
    cards = []
    candle_spot, spot_live = spot, False
    for style, expiry in (('intraday', intra), ('swing', swing)):
        p = by.get(style)
        if not p:
            continue
        rows = rows_for(expiry)
        # While the market is open the chain carries the index's live price; the last completed candle can be
        # yesterday's close at 09:15 or a minute old later. Crude chains quote their own month's future, so they keep
        # the candle price and the parity basis.
        lp = seen.get(expiry)
        if live and kind == 'index' and not spot_live and lp and lp > 0 and abs(lp/candle_spot-1) < .03:
            spot, spot_live = lp, True
        if expiry and not rows:
            cards.append(dict(style=style, side=None, action='No option trade', underlying=name, expiry=expiry,
                              reason='The option chain could not be read from Dhan just now; try Refresh.'))
            continue
        card = option_card(style, p, rows, expiry, spot, now, kind, name, lot_for, exchange, close_minutes, live)
        card['spot_live'] = spot_live
        cards.append(card)
    if any(c.get('lot') == 1 for c in cards if c.get('side') and kind != 'commodity'):
        for c in cards:
            if c.get('lot') == 1:
                c['note'] = ((c.get('note') or '')+' The lot size could not be read; rupees are shown for one unit.').strip()
    return cards, ('Buy options only: a CE for a buy plan, a PE for a sell plan. The premium levels are estimates from '
                   'the option chain at the moment of analysis; exit when the underlying closes beyond its stop even if '
                   'the premium stop has not been touched.')
