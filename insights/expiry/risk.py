"""The guide's risk control for the Expiry tool: how much one trade and one day may lose, a pause after two losses in a row, and the lots that fit.

The capital is the one the user typed; nothing is assumed without it. The day's result is the one of today's paper trades (technical/paper.py), because the app places
no orders and does not read the real account. Limits are gates: once one is reached, the Expiry tool says NO TRADE. Never more lots to win a loss back.
"""
from __future__ import annotations

import json
import math
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

from insights.config import IST

DEFAULT = dict(capital=None, trade_pct=.5, day_pct=1., max_trades=3, pause_minutes=60)
LIMITS = dict(capital=(10_000, 1e9), trade_pct=(.1, 5.), day_pct=(.2, 10.), max_trades=(1, 20), pause_minutes=(0, 375))
LOSSES = 2                            # this many in a row start the pause


def _rs(x):
    return f"₹{abs(x):,.0f}"


class Risk:
    def __init__(self, root, trades=lambda: [], clock=None):
        """trades(): the paper trades, each dict(status, opened, closed, pnl_net)."""
        self.path, self.trades = Path(root)/'expiry'/'risk.json', trades
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()

    def settings(self):
        try:
            d = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            d = {}
        return {k: d.get(k, v) if isinstance(d, dict) else v for k, v in DEFAULT.items()}

    def save(self, new):
        """Keeps what was typed, inside the limits; raises ValueError with what is wrong."""
        if not isinstance(new, dict) or set(new)-set(DEFAULT):
            raise ValueError('Only capital, risk a trade, loss a day, trades a day and the pause can be set.')
        out = self.settings()
        for k, v in new.items():
            if k == 'capital' and v in (None, ''):
                out[k] = None
                continue
            try:
                x = float(v)
            except (TypeError, ValueError):
                raise ValueError(f'{k.replace("_", " ")} must be a number.') from None
            lo, hi = LIMITS[k]
            if not math.isfinite(x) or not lo <= x <= hi:
                raise ValueError(f'{k.replace("_", " ")} must be between {lo:,g} and {hi:,g}.')
            out[k] = int(x) if k in ('max_trades', 'pause_minutes') else x
        if out['trade_pct'] > out['day_pct']:
            raise ValueError('The risk of one trade cannot be more than the loss allowed a day.')
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(out), 'utf-8')
            os.replace(tmp, self.path)
        return out

    def state(self, now=None):
        """The settings with today's paper result and the gates that are in force now."""
        now = (now or self.clock()).astimezone(IST)
        s, today = self.settings(), str(now.date())
        rows = [t for t in self.trades() if str(t.get('opened'))[:10] == today]
        done = sorted((t for t in rows if t.get('status') != 'open' and t.get('closed')), key=lambda t: t['closed'])
        net, row = sum(t.get('pnl_net') or 0 for t in done), 0
        for t in reversed(done):
            if (t.get('pnl_net') or 0) >= 0:
                break
            row += 1
        gates = []
        if s['capital'] and net <= -s['capital']*s['day_pct']/100:
            gates.append(f"Loss limit of the day reached: {_rs(net)} lost on paper, {_rs(s['capital']*s['day_pct']/100)} is allowed")
        if len(rows) >= s['max_trades']:
            gates.append(f"{len(rows)} paper trades were started today; your limit is {s['max_trades']}")
        if row >= LOSSES and s['pause_minutes']:
            until = datetime.fromisoformat(done[-1]['closed']).astimezone(IST)+timedelta(minutes=s['pause_minutes'])
            if now < until:
                gates.append(f'{row} losing trades in a row: pause until {until:%H:%M}')
        return dict(s, today=dict(net=round(net), trades=len(rows), losses_in_a_row=row), gates=gates, per_trade=s['capital'] and round(s['capital']*s['trade_pct']/100),
                    per_day=s['capital'] and round(s['capital']*s['day_pct']/100))

    def lots(self, entry, stop, lot, cost=0., half=False, now=None):
        """Whole lots whose loss at the stop, with costs, stays inside the limit, rounded down. None without a capital or levels."""
        s = self.settings()
        if not s['capital'] or not entry or not stop or not lot or entry <= stop:
            return None
        allowed, one = s['capital']*s['trade_pct']/100*(.5 if half else 1.), (entry-stop)*lot+(cost or 0.)
        n = int(allowed//one)
        text = (f"{n} lot{'s' if n > 1 else ''}: {_rs(n*one)} at risk, {_rs(allowed)} is allowed"+(' (half size for a score of 70 to 79)' if half else '') if n else
                f"One lot risks {_rs(one)}, more than the {_rs(allowed)} you allow"+(' (half size for a score of 70 to 79)' if half else ''))
        return dict(lots=n, units=n*lot, risk=round(n*one), one_lot=round(one), allowed=round(allowed), needs=round(n*lot*entry), text=text)
