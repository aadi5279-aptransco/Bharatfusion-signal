"""One plan for the index on the screen: entry, SL1, SL2 and three targets, confirmed only when every tool of Index Options points the same way in a movement
time (the user, 1 January 2027: "no false signals, only after pure analysis").

The tools, each for the side of the expiry tool's own setup:
  Expiry tool     an entry trigger on the price, and nothing of its checks against it (the market must be open, no expiry day), with a stop at least 8% of the
                  option's price away: closer ones lost 3.5% a trade to November 2025, and none of the tested calls in a signal time had one
  Strike reading  the change in OI and the price at the money say the same side now and ten minutes ago as well (three five-minute candles)
  Smart money     the call and put buildup is on the side, and it is a clear one (at least 2% of the open interest near the money, as in all 128 tested trades)
  Seven checks    none against it, three or more for it
On past NIFTY options (agree_study.py, out at SL1 with everything) these trades made +1.1% of the premium each to November 2025 (128 trades, profit factor 1.12)
and +2.6% in the year after (81 trades, 1.27), the only option rule of this app that was above zero in both. Between 09:45 and 10:45: +4.6% (47) and +9.5% (27).
The ranges still include zero, and only NIFTY could be tested.
"""
from __future__ import annotations

from insights.expiry import entry_check as EC, reasons as RE, stops as ST, timing as TM

TOOLS = ('Expiry tool', 'Strike reading', 'Smart money', 'Seven checks')
NEED_YES = 3
ROOM = .08                              # a stop closer than this part of the option's price is no entry: ordinary swings reach it (agree_study.py)
TESTED = dict(
    NIFTY='Made money in both test periods on past NIFTY options, after costs: +4.6% a trade (47 trades, to Nov 2025) and +9.5% (27, the year after) at these times. Few trades, so a lead, not proof. About a third of them won.',
    OTHER='This rule could be tested on NIFTY only, where it made money in both periods (74 trades at these times). On this index it is not tested.',
    CRUDEOIL='Not tested on Crude Oil: Dhan keeps no prices of expired crude options. On NIFTY the same rule made money in both periods (74 trades at the movement times). Paper trade it first.')
CLOSED = 'The market is closed'
FAINT = 'NO CLEAR BUILDUP'


def tested(name):
    return TESTED['NIFTY' if name == 'NIFTY' else 'CRUDEOIL' if TM.market(name) == TM.MCX else 'OTHER']


def _row(name, ok, side, text):
    return dict(name=name, state='YES' if ok else 'NO' if ok is False else 'WAIT', side=side, text=text)


def view(r, sides=None, now=None, closes=None, strike=None):
    """`r`: an analysis of the expiry engine. `sides`: the strike reading's side on the last three candles, oldest first, or None when it was not read.
    `strike`: the strike it was read at. Every tool carries its reason in plain words (reasons.py)."""
    card, check, built = r.get('card') or {}, r.get('entry_check') or {}, r.get('buildup') or {}
    side = card.get('side')
    if side not in ('CE', 'PE'):
        return dict(available=False, name=r.get('name'), reason=(card.get('reasons') or ['Not read yet.'])[0], built=r.get('built'))
    other = 'PE' if side == 'CE' else 'CE'
    gates = [g for g in card.get('gates') or [] if not g.startswith(CLOSED)]
    lv, trig = card.get('levels'), card.get('trigger')
    near = round(100*(1-lv['stop']/lv['entry']), 1) if lv and lv.get('entry') and lv.get('stop') is not None and lv['stop'] > lv['entry']*(1-ROOM) else None
    rows = [_row(TOOLS[0], False if gates else True if lv and trig and near is None else None, side, RE.expiry_tool(side, gates, trig, lv, near))]
    last = sides[-1] if sides else None
    rows.append(_row(TOOLS[1], True if sides and len(sides) >= 3 and all(s == side for s in sides) else False if last == other else None, last, RE.strike_reading(side, sides, strike)))
    lean = {'BULLISH': 'CE', 'BEARISH': 'PE'}.get(built.get('side')) if built.get('available') else None
    faint = built.get('buildup') == FAINT
    rows.append(_row(TOOLS[2], None if faint else True if lean == side else False if lean == other else None, None if faint else lean, RE.smart_money(side, built, faint)))
    c = (check.get('sides') or {}).get(side) or {}
    yes = [x['name'] for x in c.get('checks') or [] if x['state'] == EC.YES]
    against = [x['name'] for x in c.get('checks') or [] if x['state'] == EC.NO]
    rows.append(_row(TOOLS[3], None if not c else False if against else True if len(yes) >= NEED_YES else None, side if yes and not against else None,
                     RE.seven_checks(side, c.get('checks'), NEED_YES)))
    agree = sum(x['state'] == 'YES' for x in rows)
    live, day = r.get('market') == 'LIVE', (r.get('expiries') or [''])[0] == str(r.get('built'))[:10]
    when = TM.state(r.get('name'), now, closes) if now else None
    plan = ST.two(lv) if lv else ST.two(c.get('levels'))
    o = card.get('option') or {}
    confirmed = agree == len(rows) and live and not day and bool(lv) and (when is None or when['signal'])
    if not live:
        status, why = 'MARKET CLOSED', 'The levels are for review. They change when the market opens.'
    elif day:
        status, why = 'EXPIRY DAY', 'No option is bought on expiry day (your rule of 18 December).'
    elif confirmed:
        status, why = 'CONFIRMED', 'All four tools agree, in a movement time.'
    elif agree == len(rows):
        status, why = 'WAIT FOR THE TIME', when['text']
    else:
        status, why = 'DO NOT ENTER', ''
    why, todo = RE.summary(dict(side=side, tools=rows, agree=agree, status=status, why=why), when)
    return dict(available=True, name=r.get('name'), side=side, tools=rows, agree=agree, of=len(rows), status=status, why=why, todo=todo, confirmed=confirmed, built=r.get('built'), spot=r.get('spot'),
                expiry=r.get('expiry'), levels=plan, strike=(plan or {}).get('strike') or o.get('strike'), contract=o.get('symbol'), security_id=o.get('sid') or o.get('security_id'), lot=o.get('lot') or r.get('lot'),
                trigger=trig, underlying=dict(entry=(lv or {}).get('underlying_entry'), stop=(lv or {}).get('underlying_stop'), targets=[t['price'] for t in (lv or {}).get('underlying_targets') or []]),
                timing=when, tested=tested(r.get('name')))


def others_agree(v):
    """Everything but the strike reading, which costs three requests, already says yes: it is worth reading."""
    return v.get('available') and all(x['state'] == 'YES' for x in v['tools'] if x['name'] != TOOLS[1])
