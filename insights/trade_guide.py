"""Plain instructions that follow a listed trade as the price moves.

A layer on top of the strategies: it never changes a signal, entry, stop, target or exit. It reads the trade's plan
(the tested rules), its current state and the latest price, and says what the plan asks for now and what to watch
next. Ideas that were not part of the test are labelled "not tested".
"""
from __future__ import annotations


def _f(x):
    return isinstance(x, (int, float)) and x == x


def _r(side, entry, stop, price):
    risk = (entry-stop) if side == 'BUY' else (stop-entry)
    if not (_f(price) and _f(entry) and _f(stop)) or risk <= 0:
        return None
    return round(((price-entry) if side == 'BUY' else (entry-price))/risk, 2)


def rupees(x):
    return '—' if not _f(x) else f'₹{x:,.2f}'


def guide(plan, price=None, minutes_left=None, sessions_left=None):
    """plan: side, entry, stop, target (tested exit or None), target2 (reference), state, entry_by (text),
    exit_rule (text), tested (True if the levels were tested). Returns dict(tone, headline, steps, r)."""
    side, entry, stop = plan['side'], plan['entry'], plan['stop']
    target, state = plan.get('target'), plan.get('state') or 'WAITING'
    buy = side == 'BUY'
    word, opposite = ('buy', 'sell') if buy else ('sell short', 'buy back')
    above = 'above' if buy else 'below'
    r = _r(side, entry, stop, price)
    risk = abs(entry-stop) if _f(entry) and _f(stop) else None
    size = (f'Size it so the stop costs what you accept to lose: quantity = money at risk ÷ {rupees(risk)} '
            f'(the gap between entry and stop).') if risk else None
    steps = []
    if state == 'WAITING':
        dist = None if not (_f(price) and _f(entry)) else round(100*((entry-price) if buy else (price-entry))/price, 2)
        if _f(price) and ((buy and price <= stop) or (not buy and price >= stop)):
            return dict(tone='warn', r=None, headline=f'Cancelled: the price reached the stop side ({rupees(stop)}) before the entry.',
                        steps=['Do not enter this setup; the plan is void.', 'Wait for a new signal.'])
        if dist is not None and dist <= 0:
            head = f'Entry level {rupees(entry)} is being crossed now: the plan says {word} {above} it.'
        elif dist is not None and dist <= .5:
            head = f'Close to the entry: {dist}% away from {rupees(entry)}. Get ready.'
        else:
            head = f'Wait. {word.capitalize()} only {above} {rupees(entry)}' + (f' ({dist}% away).' if dist is not None else '.')
        steps.append(f'Place a stop-{"buy" if buy else "sell"} order a little {above} {rupees(entry)}, or watch and act only when the price trades {above} it.')
        steps.append(f'Stop-loss {rupees(stop)}' + (f', target {rupees(target)} (the tested exit).' if _f(target) else ' (the tested exit is time-based).'))
        if size:
            steps.append(size)
        if plan.get('entry_by'):
            steps.append(f"If the price has not crossed the entry by {plan['entry_by']}, skip the trade (tested rule).")
        return dict(tone='wait', r=None, headline=head, steps=steps)
    if state == 'IN TRADE':
        tgt_r = _r(side, entry, stop, target) if _f(target) else None
        if r is not None and r <= -.7:
            head = f'In trade, close to the stop: {r}R. Keep the stop at {rupees(stop)}; never move it further away.'
            tone = 'warn'
        elif r is not None and tgt_r and r >= .8*tgt_r:
            head = f'In trade and near the target {rupees(target)}: {r}R. Keep the target order in place.'
            tone = 'good'
        elif r is not None and r > 0:
            head = f'In trade and working: {r}R. Hold to the plan.'
            tone = 'good'
        else:
            head = f'In trade: {r if r is not None else "—"}R. Hold to the plan; the stop is {rupees(stop)}.'
            tone = 'neutral'
        steps.append(f'Stop {rupees(stop)}' + (f' · target {rupees(target)} (tested exit)' if _f(target) else '') +
                     (f' · {plan["exit_rule"]}' if plan.get('exit_rule') else '') + '.')
        if _f(plan.get('target2')):
            steps.append(f"Target 2 {rupees(plan['target2'])} is a reference only (not tested).")
        if r is not None and r >= 1:
            steps.append('Not tested: some traders move the stop to the entry after +1R to protect capital; it changes the measured result.')
        if minutes_left is not None and minutes_left <= 20:
            steps.append(f'{minutes_left} minutes to the closing rule: if neither level is hit, {opposite} at the close of the trade window.')
        if sessions_left is not None:
            steps.append(f'{sessions_left} session(s) left before the time exit.')
        return dict(tone=tone, r=r, headline=head, steps=steps)
    done = dict(
        TARGET=('good', f'Target reached: the tested exit. Book the profit' + (f' ({plan["net"]:+.2f}% after costs).' if _f(plan.get('net')) else '.')),
        STOP=('bad', f'Stop hit at {rupees(stop)}: exit. This loss was planned (about −1R).'),
        CLOSED=('neutral', 'Closed by the time rule' + (f' ({plan["net"]:+.2f}% after costs).' if _f(plan.get('net')) else '.')),
        TIME=('neutral', 'Closed by the time rule' + (f' ({plan["net"]:+.2f}% after costs).' if _f(plan.get('net')) else '.')),
        GAPPED=('warn', 'The price jumped past the entry: skipped, no chasing (tested rule).'),
        **{'NO BREAK': ('neutral', 'The entry level was not crossed in time: no trade (tested rule).')},
        CANCELLED=('warn', 'Cancelled: the stop side was reached before the entry.'),
        EXPIRED=('neutral', 'The entry level was not crossed within the waiting time: no trade.'),
        SKIP=('neutral', 'The stop is outside 1–12% of the entry: not a tested trade, watch only.'),
    )
    tone, head = done.get(state, ('neutral', state))
    steps = ['Nothing more to do on this trade.']
    if state == 'STOP':
        steps.append('Do not re-enter the same setup right away; wait for a fresh signal.')
    return dict(tone=tone, r=r, headline=head, steps=steps)
