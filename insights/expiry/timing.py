"""When each index really moves, and when a bought option only loses time value (the user, 1 January 2027: "find at which times big players are entering
and then only big moves occur, remember those timings ... then only provide signals").

Measured with timing_study.py on five-minute candles: how large a half hour's high-to-low range is against the average half hour of the same day, and its
share of the day's volume. The five indices over three years (the earlier period to 30 November 2025 and the year after gave the same picture); Crude Oil
on its January contract's candles from 15 September to 11 December 2026, in two halves that agreed.

MOVES      the times with more movement than the day's average in both periods.
SIGNALS    the part of them in which a call may be given. For the indices 09:45 to 10:45: on past NIFTY options the trades on which all the tools agreed
           made +4.6% and +9.5% each there (47 and 27 trades), about zero in the middle of the day, and lost after 13:15 in both periods. The last move, from
           14:45, is too close to the 15:15 exit, and the first half hour has too few candles to read. Crude's option trades cannot be tested.
"""
from __future__ import annotations

NSE, MCX = 'NSE', 'MCX'
MOVES = {NSE: ((555, 645), (885, 915)), MCX: ((840, 900), (1110, 1350))}
SIGNALS = {NSE: ((585, 645),), MCX: ((840, 900), (1110, 1350))}
SIZE = {NSE: 'the first half hour moves twice as much as an average one and carries 14 to 17% of the day\'s volume; 11:15 to 14:15 moves a tenth to a fifth less than average',
        MCX: 'from 18:30, when America trades, a half hour moves a quarter more than average; before 11:00 about half as much'}
# Half-hour range against the day's average: earlier period, later period; the volume share (later period, per cent).
PROFILE = {
    'NIFTY': ((1.91, 2.03, 14.6), (1.29, 1.14, 7.7), (1.09, 1.03, 6.4), (.95, .88, 6.2), (.89, .87, 6.1), (.82, .86, 5.9), (.84, .87, 5.8), (.81, .85, 5.6), (.86, .89, 5.6), (.91, .91, 6.1), (.95, .96, 7.5), (1.07, 1.08, 14.0), (.61, .62, 8.7)),
    'BANKNIFTY': ((2.01, 2.14, 15.7), (1.26, 1.10, 8.4), (1.11, 1.03, 6.5), (.95, .90, 5.9), (.89, .87, 5.7), (.81, .84, 5.6), (.82, .90, 5.6), (.81, .88, 5.6), (.86, .89, 5.5), (.89, .90, 6.0), (.92, .93, 7.4), (1.01, 1.01, 13.8), (.65, .61, 8.6)),
    'FINNIFTY': ((2.04, 2.13, 14.0), (1.27, 1.15, 7.8), (1.10, 1.02, 6.4), (.97, .91, 6.1), (.89, .88, 6.0), (.80, .85, 5.8), (.82, .88, 5.8), (.80, .86, 5.8), (.85, .87, 5.9), (.88, .90, 6.4), (.91, .92, 7.7), (1.02, 1.02, 14.2), (.66, .61, 8.4)),
    'MIDCPNIFTY': ((2.18, 2.24, 17.3), (1.37, 1.24, 9.1), (1.13, 1.04, 6.9), (.98, .92, 6.1), (.89, .83, 5.5), (.83, .84, 5.4), (.80, .80, 5.2), (.78, .81, 5.1), (.81, .84, 5.2), (.82, .85, 5.5), (.85, .91, 6.9), (.99, 1.08, 13.6), (.56, .60, 8.6)),
    'SENSEX': ((1.96, 2.12, 17.0), (1.27, 1.13, 8.9), (1.08, 1.03, 7.6), (.94, .88, 6.9), (.88, .87, 7.1), (.80, .85, 6.5), (.83, .87, 6.2), (.80, .84, 5.9), (.85, .87, 5.5), (.89, .90, 5.9), (.94, .95, 7.5), (1.09, 1.08, 10.0), (.67, .62, 5.8)),
    'CRUDEOIL': ((1.09, .87, 4.8), (.53, .53, 1.8), (.49, .54, 1.5), (.54, .68, 1.6), (.87, .90, 2.2), (.81, .82, 1.8), (.85, .74, 1.6), (1.0, 1.0, 2.5), (.93, 1.0, 2.4), (.98, 1.11, 2.8), (1.34, 1.18, 3.3), (1.08, 1.20, 4.6), (1.06, .94, 4.0),
                 (.86, .95, 2.9), (.88, 1.04, 2.7), (1.08, .95, 3.0), (.93, .89, 3.4), (.92, .88, 3.5), (1.05, .88, 3.4), (1.25, 1.31, 5.4), (1.21, 1.32, 6.4), (1.12, 1.22, 5.3), (1.20, 1.28, 4.8), (1.20, 1.29, 5.0), (1.18, 1.24, 4.9), (1.40, 1.14, 4.4),
                 (1.21, 1.32, 5.0), (.87, 1.11, 4.3), (1.11, .82, 3.6)),
}


def market(name):
    return MCX if str(name).upper().startswith('CRUDE') else NSE


def clock(m):
    return f'{m//60:02d}:{m % 60:02d}'


def spans(windows):
    return ' and '.join(f'{clock(a)} to {clock(b)}' for a, b in windows)


def _in(windows, m):
    return next(((a, b) for a, b in windows if a <= m < b), None)


def signal_time(name, now):
    """May a call be given now?"""
    return _in(SIGNALS[market(name)], now.hour*60+now.minute) is not None


def moving(name, now):
    """Is this one of the times in which the index moves? A watch note may come then, also before the first signal time."""
    return _in(MOVES[market(name)], now.hour*60+now.minute) is not None


def state(name, now, closes=None):
    """What the clock says for this index: moving or quiet, and when the next signal time starts. `closes`: today's closing minute, when it is early."""
    mk, m = market(name), now.hour*60+now.minute
    windows = [(a, min(b, closes) if closes else b) for a, b in SIGNALS[mk] if not closes or a < closes]
    moves = [(a, min(b, closes) if closes else b) for a, b in MOVES[mk] if not closes or a < closes]
    sig, mov = _in(windows, m), _in(moves, m)
    later = next((w for w in windows if w[0] > m), None)
    if sig:
        word, text = 'SIGNAL TIME', f'Movement time until {clock(sig[1])}. A call may be given now, if every check is met.'
    elif mov:
        word = 'MOVING'
        text = 'This index moves now, but ' + (f'a call is given only from {clock(later[0])}: there are too few candles to read before that.' if later and later[0] <= mov[1] else 'it is too late in the day for a new option.')
    else:
        word = 'QUIET TIME'
        text = 'Small moves now, so a bought option mostly loses time value. ' + (f'The next signal time is {clock(later[0])} to {clock(later[1])}.' if later else 'No more calls today.')
    return dict(word=word, text=text, moving=bool(mov), signal=bool(sig), until=clock(sig[1]) if sig else None, next=clock(later[0]) if later else None,
                moves=[[clock(a), clock(b)] for a, b in moves], signals=[[clock(a), clock(b)] for a, b in windows], about=SIZE[mk])


def profile(name, closes=None):
    """Half-hour bars for the screen: [{at, size, volume, moving}], none after an early close."""
    mk = market(name)
    start = 540 if mk == MCX else 555
    return [dict(at=clock(start+30*i), size=round((a+b)/2, 2), volume=v, moving=_in(MOVES[mk], start+30*i) is not None) for i, (a, b, v) in enumerate(PROFILE.get(str(name).upper(), ())) if not closes or start+30*i < closes]
