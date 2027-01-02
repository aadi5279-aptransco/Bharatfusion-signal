"""What the Expiry tool saw through a day: the timeline of positions and traps, and the replay of a past day, from its own snapshots (store.py, twenty days)."""
from __future__ import annotations

from datetime import datetime

from insights.config import IST
from insights.expiry import chain as CH
from insights.expiry.reasons import count

HALF_HOUR = 1700                     # seconds between two looks at the biggest change
BIG = .08                            # a change of this part of the strike's open interest is an event
PCR = .1
STRADDLE = .1


def _at(ts):
    return datetime.fromtimestamp(ts, IST).strftime('%H:%M')


def _near(s, n=6):
    rows = sorted(s['rows'], key=lambda r: abs(r[0]-(s['spot'] or 0)))[:2*n+1]
    return {r[0]: r for r in rows}


def timeline(snaps, reads=()):
    """[dict(at, kind, side, text)] of one day, the newest first. `snaps`: the day's snapshots, `reads`: its readings (intel), both oldest first."""
    out = []
    say = lambda ts, kind, text, side=0: out.append((ts, dict(at=_at(ts), kind=kind, side=side, text=text)))
    snaps = [s for s in snaps if s.get('spot') and s.get('rows')]
    if snaps:
        s = snaps[0]
        sup, res = CH.snapshot_walls(s['rows'], s['spot'])
        say(s['ts'], 'Start', f"First reading at {s['spot']:,.2f}: most puts at {sup or 0:,.0f}, most calls at {res or 0:,.0f}, straddle ₹{s.get('straddle') or 0:,.1f}")
        walls, pcr, straddle, base = (sup, res), s.get('pcr'), s.get('straddle'), s
        wait = None
        for s in snaps[1:]:
            now = CH.snapshot_walls(s['rows'], s['spot'])
            if now != walls and now == wait:                       # seen twice: not a flicker between two strikes of the same size
                for i, (word, up) in enumerate((('Put support', 1), ('Call resistance', 1))):
                    if now[i] and walls[i] and now[i] != walls[i]:
                        side = 1 if now[i] > walls[i] else -1
                        say(s['ts'], 'Walls', f"{word} moved {'up' if side > 0 else 'down'} from {walls[i]:,.0f} to {now[i]:,.0f}", side)
                walls = now
            wait = now
            if s.get('pcr') and pcr and abs(s['pcr']-pcr) >= PCR:
                side = 1 if s['pcr'] > pcr else -1
                say(s['ts'], 'Put-call ratio', f"Put-call ratio {'rose' if side > 0 else 'fell'} from {pcr:.2f} to {s['pcr']:.2f}", side)
                pcr = s['pcr']
            if s.get('straddle') and straddle and abs(s['straddle']/straddle-1) >= STRADDLE:
                rise = s['straddle'] > straddle
                say(s['ts'], 'Straddle', f"ATM straddle {'up' if rise else 'down'} {abs(100*(s['straddle']/straddle-1)):.0f}% to ₹{s['straddle']:,.1f}: {'bigger moves are paid for' if rise else 'option buyers are losing time value'}")
                straddle = s['straddle']
            if s['ts']-base['ts'] >= HALF_HOUR:
                was, is_ = _near(base), _near(s)
                moved = [(is_[k][c]-was[k][c], k, c) for k in was.keys() & is_.keys() for c in (1, 2) if was[k][c] and is_[k][c]]
                if moved:
                    d, k, c = max(moved, key=lambda x: abs(x[0]))
                    if abs(d) >= BIG*was[k][c]:
                        price = (is_[k][c+2] or 0)-(was[k][c+2] or 0)
                        name, bias = CH.position('CE' if c == 1 else 'PE', 100*price/was[k][c+2] if was[k][c+2] else None, d, was[k][c])
                        say(s['ts'], 'Positions', f"{k:,.0f} {'calls' if c == 1 else 'puts'}: open interest {count(d)} in half an hour"+(f' ({name.lower()})' if bias else ''), 1 if bias > 0 else -1 if bias < 0 else 0)
                base = s
    last = None
    for r in reads:
        if last is not None and r['regime'] != last['regime']:
            say(r['ts'], 'Regime', f"Market regime: {r['regime'].lower()} (before: {last['regime'].lower()})")
        if last is None or r['decision'] != last['decision']:
            if r['decision'] != 'NO TRADE':
                say(r['ts'], 'Candidate', f"{r['decision']} candidate with {r[r['decision'].lower()]} of 100", 1 if r['decision'] == 'CE' else -1)
            elif last is not None:
                say(r['ts'], 'Candidate', f"{last['decision']} candidate ended"+(f": {r['gates'][0]}" if r.get('gates') else ''))
        for t in r.get('traps') or []:
            if last is None or t not in (last.get('traps') or []):
                say(r['ts'], 'Trap', t)
        last = r
    return [x for _, x in sorted(out, key=lambda x: -x[0])]


def replay(snaps, reads):
    """One line for each reading of a past day, with what the underlying did in the hour after it."""
    spots = [(s['ts'], s['spot']) for s in snaps if s.get('spot')]
    out = []
    for r in reads:
        s = min((x for x in snaps if abs(x['ts']-r['ts']) <= 400), key=lambda x: abs(x['ts']-r['ts']), default={})
        later = min((x for x in spots if 3300 <= x[0]-r['ts'] <= 4500), key=lambda x: abs(x[0]-r['ts']-3600), default=None)
        sup, res = CH.snapshot_walls(s['rows'], s['spot']) if s.get('rows') and s.get('spot') else (None, None)
        out.append(dict(at=_at(r['ts']), spot=r['spot'], ce=r['ce'], pe=r['pe'], steps=max(r['steps_ce'], r['steps_pe']), decision=r['decision'], regime=r['regime'], gate=(r.get('gates') or [None])[0], straddle=s.get('straddle'),
                        iv=s.get('iv'), pcr=s.get('pcr'), support=sup, resistance=res, hour=round(100*(later[1]/r['spot']-1), 2) if later and r['spot'] else None))
    return out
