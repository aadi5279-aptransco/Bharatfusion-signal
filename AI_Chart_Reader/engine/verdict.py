"""One verdict on every chart: STRONG BUY, STRONG SELL or NO TRADE (the user, 21 Dec 2026).

STRONG comes only from a rule whose back-test after costs had a profit factor of at least 1.1 on BOTH test periods:
  from the BharatSignal app, for a linked NSE share: the 09:30 and 09:40 big-money footprint Top 5 (PF 1.11 / 1.37 and
      1.24 / 1.60) and the shares stretched 25% from their 20-day average at 09:30 (PF 1.44 / 1.26), while today's trade
      is still open (waiting for its break, or in trade);
  from the picture itself, on a daily chart of a share: the same 25% stretch from the average of the last 20 closes.
The chart's own trap and trend checks did not pass on both periods (signals.VERDICTS: the best, a daily bear trap, had
PF 1.20 then 1.04), so they never make a STRONG call; under NO TRADE they are shown as a watch-only lean. Nothing is ordered.
A share at or near its circuit limit is NO TRADE whatever the rule says (28 Dec 2026): there may be no way in or out.
"""
from __future__ import annotations

STRETCH = .25
LIVE = ('WAITING', 'IN TRADE', 'OPEN')
STRETCH_TESTED = ('Tested on every NSE share trading 10 crore a day, Jan 2024 – Dec 2026, in at the open and out at the close: '
                  '+0.65% a trade after costs, 57% won (profit factor 1.44), then +0.39%, 54% won (1.26) on the later year.')
BANDS = (5, 10, 20)
DAILY = ('1D', 'D', 'daily', 'Daily', '1 day')


def picture_stretch(reading, tf, instrument=None):
    """The 25% stretch rule on a daily chart's own candles: the price against the average of the 20 closes before it."""
    if str(tf or '') not in DAILY or (instrument or {}).get('kind') in ('index', 'commodity', 'option', 'future'):
        return None
    items = [c for c in (reading.get('candles') or {}).get('items') or [] if isinstance(c.get('c'), (int, float))]
    if len(items) < 21:
        return None
    price = items[-1]['c']
    ma = sum(c['c'] for c in items[-21:-1]) / 20
    if not ma or abs(price / ma - 1) < STRETCH:
        return None
    dev = price / ma - 1
    return dict(rule='Stretched 25% from the 20-day average (read off this daily chart)', side='SELL' if dev > 0 else 'BUY',
                entry=round(price, 2), stop=None, target=None, state='OPEN', stretch=round(100 * dev, 1),
                exit_rule="Out at today's close. No stop was tested. A split the chart does not adjust for would look like this: check.",
                passes=True, tested=STRETCH_TESTED, source='picture')


def picture_locked(reading):
    """The last daily candle sits on its high or low after a move of 5, 10 or 20%: most likely locked at a circuit."""
    items = [c for c in (reading.get('candles') or {}).get('items') or [] if isinstance(c.get('c'), (int, float))]
    if len(items) < 2 or not items[-2]['c']:
        return None
    last, day = items[-1], 100 * (items[-1]['c'] / items[-2]['c'] - 1)
    if min(abs(abs(day) - b) for b in BANDS) > .25:
        return None
    edge = last.get('h') if day > 0 else last.get('l')
    if not isinstance(edge, (int, float)) or abs(last['c'] / edge - 1) > .001:
        return None
    return f"It looks locked at its {'upper' if day > 0 else 'lower'} circuit ({day:+.1f}% on the day, closing at the {'high' if day > 0 else 'low'}): you may not be able to get in or out."


def _lean(reading):
    """The chart's own warnings, newest first, as a watch-only lean (they did not pass on both periods)."""
    out = []
    for s in sorted((reading.get('signals') or {}).get('items') or [], key=lambda s: s.get('candles_ago', 99))[:3]:
        d = s.get('dir')
        out.append(f"{s.get('kind')} ({'up' if d == 1 else 'down' if d == -1 else 'neutral'}, {s.get('candles_ago', '?')} candles ago)")
    return out


def decide(reading, app=None, tf=None, instrument=None, why_no_app=None):
    rules = [dict(r, source='BharatSignal app') for r in (app or {}).get('rules') or []
             if r.get('passes') and r.get('state') in LIVE and r.get('side') in ('BUY', 'SELL')]
    done = [r for r in (app or {}).get('rules') or [] if r.get('passes') and r.get('state') not in LIVE]
    pic = picture_stretch(reading, tf, instrument)
    if pic:
        rules.append(pic)
    lean = _lean(reading)
    base = dict(lean=lean, lean_note='Watch-only: these checks of the chart did not pass their back-test on both periods.' if lean else None,
                checked=(app or {}).get('checked'))
    stuck = next((r.get('exit_rule') for r in (app or {}).get('rules') or [] if r.get('state') == 'DO NOT TRADE'), None) or (picture_locked(reading) if pic else None)
    if stuck:
        return dict(base, call='NO TRADE', why=['Do not trade it today. ' + stuck])
    if not rules:
        why = ['No tested rule picks this chart now.']
        if done:
            why.append('Today\'s ' + ', '.join(f"{r['rule']} ({r['side']}): {str(r.get('state')).lower()}" for r in done) + '.')
        elif app is None:
            why.append(why_no_app or 'The tested lists come from the BharatSignal app; without it only a daily chart\'s 25% stretch can be checked.')
        return dict(base, call='NO TRADE', why=why)
    sides = {r['side'] for r in rules}
    if len(sides) > 1:
        return dict(base, call='NO TRADE', rules=rules, why=['Tested rules disagree on this share today: ' +
                                                               '; '.join(f"{r['rule']} says {r['side']}" for r in rules) + '.'])
    side = sides.pop()
    main = rules[0]
    waiting = main.get('state') == 'WAITING'
    return dict(base, call='STRONG BUY' if side == 'BUY' else 'STRONG SELL', side=side, entry=main.get('entry'), stop=main.get('stop'),
                target=main.get('target'), exit_rule=main.get('exit_rule'), rules=rules, waiting=waiting,
                why=[f"{r['rule']}: {r['side']}" + (f" · {r['tested']}" if r.get('tested') else '') for r in rules])
