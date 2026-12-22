"""Single-price days and later price breaks must not create or erase evidence."""
import unittest

import pandas as pd

from insights.config import IST
from insights.exchange_calendar import session_kind
from insights.pattern_engine import evidence


def history(rows):
    days = [d for d in pd.date_range('2025-01-01', periods=len(rows)*2, tz=IST) if session_kind(d.date()) == 'REGULAR'][:len(rows)]
    return pd.DataFrame([(*r, 3_000_000. if i == 270 else 1_000_000.) for i, r in enumerate(rows)], columns=['open', 'high', 'low', 'close', 'volume'], index=pd.DatetimeIndex(days))


def confirmed(frame, now=None):
    at = now or frame.index[-1]+pd.Timedelta(hours=16)
    return {p['pattern'] for p in evidence(frame, 'daily', at, set(), tick_size=.05)['patterns'] if p['geometry_confirmed']}


class CandleEvidenceTests(unittest.TestCase):
    def test_a_day_locked_at_its_circuit_cannot_confirm_a_breakout(self):
        quiet = [(100, 102, 98, 100)]*270
        self.assertIn('52-week Breakout', confirmed(history(quiet+[(101, 103.5, 100.5, 103.2)])))
        self.assertEqual(confirmed(history(quiet+[(103.2, 103.2, 103.2, 103.2)])), set())

    def test_a_later_bonus_does_not_change_what_was_known_earlier(self):
        frame = history([(100, 102, 98, 100)]*270+[(101, 103.5, 100.5, 103.2)]+[(50, 51, 49, 50)]*5)
        now = frame.index[270]+pd.Timedelta(hours=16)
        self.assertEqual(evidence(frame, 'daily', now, set(), tick_size=.05), evidence(frame.iloc[:271], 'daily', now, set(), tick_size=.05))


if __name__ == '__main__':
    unittest.main()