"""Why there is an entry or not, in plain words (the user, 1 January 2027: "fix the gaps to avoid any false signals, it should clearly explain the reasons").

One sentence or two for each of the four tools of the plan (agree.py), from the same numbers the tools decided on. Nothing is decided here.
"""
from __future__ import annotations

WAY = dict(CE='a rise', PE='a fall')
TRIGGER = {
    'breakout and retest': 'price broke a level, came back to it and it held',
    'fvg retest': 'price came back to a fair value gap and it held',
    'order-block retest': 'price came back to an order block and it held',
    'vwap reclaim': 'price climbed back above the VWAP',
    'vwap rejection': 'price fell back below the VWAP',
    'liquidity sweep reversal': 'price took out a level, came straight back and turned',
    'confirmed momentum expansion': 'strong candles with volume',
}
WHO = {'Long calls (call buying)': 'call buying', 'Call writing (short calls)': 'call writing', 'Call short covering': 'call sellers leaving', 'Call long unwinding': 'call buyers leaving',
       'Long puts (put buying)': 'put buying', 'Put writing (short puts)': 'put writing', 'Put short covering': 'put sellers leaving', 'Put long unwinding': 'put buyers leaving'}
RISE = {'Long calls (call buying)', 'Call short covering', 'Put writing (short puts)', 'Put long unwinding'}


def count(x):
    """Open interest as people say it: 1.45 crore, 12.4 lakh, or 1,250."""
    return '—' if not isinstance(x, (int, float)) else f'{x/1e7:+,.2f} crore' if abs(x) >= 1e7 else f'{x/1e5:+,.1f} lakh' if abs(x) >= 1e5 else f'{x:+,.0f}'


def join(xs):
    xs = [str(x) for x in xs]
    return ', '.join(xs[:-1])+' and '+xs[-1] if len(xs) > 1 else ''.join(xs)


def _stop(x):
    x = str(x).strip()
    return x if x.endswith(('.', '!', '?')) else x+'.'


def expiry_tool(side, gates, trigger, levels, near=None):
    """near: how many per cent away the stop is, when that is too close."""
    if gates:
        more = f' Also: {_stop(gates[1])}' if len(gates) > 1 else ''
        return f'It blocks the {side}: {_stop(gates[0])}{more}'
    if trigger and levels and near is not None:
        return f'There is an entry ({trigger}), but its stop is only {near:.1f}% away. The ordinary swings of an option reach a stop that close: below 8% these trades lost in the test, so it waits for a better entry.'
    if trigger and levels:
        what = TRIGGER.get(str(trigger).lower())
        return f'The entry is there: {what} ({trigger}).' if what else f'The entry is there: {trigger}.'
    return ('No entry on the price yet. Price must first break a level and come back to it, or turn '+('up' if side == 'CE' else 'down')+' at a price gap, an order block or the VWAP. Buying before that is a guess.')


def strike_reading(side, sides, strike=None):
    at = f' at the {strike:g} strike' if isinstance(strike, (int, float)) else ''
    other = 'PE' if side == 'CE' else 'CE'
    if sides is None:
        return 'Not read yet. It is read when this index is on the screen, or as soon as the other three tools agree.'
    if not sides:
        return f'Too few candles of today{at} to read it. It needs the first 20 to 30 minutes.'
    n = sum(s == side for s in sides)
    if sides[-1] == other:
        return f'Open interest and the option prices{at} point to the {other} now, the opposite of the {side}.'
    if len(sides) >= 3 and n == len(sides):
        return f'Open interest and the option prices{at} have pointed to the {side} on all of the last {n} five-minute candles.'
    if sides[-1] == side:
        return f'It points to the {side}{at}, but only on {n} of the last {max(3, len(sides))} five-minute candles. It must hold for three: a quick flip is how false signals start.'
    return f'Open interest and the option prices{at} point to neither side now.'


def smart_money(side, built, faint):
    if not built.get('available'):
        return _stop(built.get('reason') or 'Open interest near the money could not be read')
    d = built.get('day') or {}
    nums = f"Near the money since yesterday: calls {count(d.get('ce_added'))}, puts {count(d.get('pe_added'))}." if d.get('ce_added') is not None and d.get('pe_added') is not None else ''
    if faint:
        return f'{nums} That change is too small to read, so it counts for nothing yet.'.strip()
    way = {'BULLISH': True, 'BEARISH': False}.get(built.get('side'))
    if way is None:
        mixed = built.get('side') == 'MIXED' and built.get('agree')
        return f"{nums} {'The day and the last hour point different ways' if mixed else 'Neither side leads'}, so it backs nobody now.".strip()
    who = [WHO[k] for k, v in sorted((d.get('who') or {}).items(), key=lambda kv: -abs(kv[1])) if k in WHO and (k in RISE) == way][:2]
    return f"{nums} {'Mostly '+join(who)+', which' if who else 'That'} supports {WAY['CE' if way else 'PE']}{'' if way == (side == 'CE') else f', so it is against the {side}'}.".strip()


def seven_checks(side, checks, need):
    if not checks:
        return 'Not read yet.'
    names = lambda s: [x['name'] for x in checks if x['state'] == s]
    yes, no = names('YES'), [x for x in checks if x['state'] == 'NO']
    out = f"{len(yes)} of {len(checks)} back the {side}"+(f": {join(yes)}." if yes else '.')
    if no:
        out += ' Against it: '+' '.join(f"{x['name']} ({str(x['text']).strip().rstrip('.')})." if x.get('text') else f"{x['name']}." for x in no[:2])
        out += f" Also against it: {join([x['name'] for x in no[2:]])}." if no[2:] else ''
    elif len(yes) < need:
        out += f' At least {need} are needed.'
    return out


def summary(v, when):
    """(why, what to do) of the plan as a whole."""
    side, rows = v['side'], v['tools']
    no, wait = [x['name'] for x in rows if x['state'] == 'NO'], [x['name'] for x in rows if x['state'] == 'WAIT']
    quiet = when and not when['signal']
    if v['status'] == 'CONFIRMED':
        return f'All four tools point to the {side} in a movement time.', f"Buy only up to the \"not above\" price. Everything out at SL1."
    if v['status'] in ('MARKET CLOSED', 'EXPIRY DAY'):
        return v['why'], 'Nothing now.'
    if v['status'] == 'WAIT FOR THE TIME':
        return f'All four tools point to the {side}, but this is not a signal time. {when["text"]}', 'Wait. If they still agree in the signal time, the call comes by itself.'
    out = f"{v['agree']} of 4 tools back the {side}."+(f" Against it: {join(no)}." if no else '')+(f" Not yet: {join(wait)}." if wait else '')
    if quiet:
        out += f" It is also not a signal time{': the next one starts at '+when['next'] if when.get('next') else ' any more today'}."
    return out, 'Do not buy now. The call comes by itself when all four agree in a signal time.'
